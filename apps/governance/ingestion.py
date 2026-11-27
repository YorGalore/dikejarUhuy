"""Ingestion & normalization (§4.4, FR-3.2/3.3): persist normalized crawler items
as Mention rows, deduplicated per project and linked to a normalized Author.

Deduplication is keyed on `(project, source_identity)` rather than on `external_id`
alone. A globally unique external id meant the second tenant to see the same post was
silently denied its own row: `get_or_create` found the first tenant's row and returned
it, so the second scan reported zero new mentions with nothing raised or logged.

Interim sentiment/emotion come from the lexicon scorer in `scraping` until the
NLP Analytics service lands (Workstream C); the classifier is swappable behind
this boundary.
"""
import logging

from django.db import transaction
from django.utils import timezone

from apps.analytics import actors, attribution, comment_intel, drivers, location, taxonomy
from apps.analytics.identity import source_identity_for
from apps.analytics.models import Author, Mention
from apps.analytics.nlp import default_pipeline
from apps.analytics.payloads import store_payload

logger = logging.getLogger(__name__)


def _author_for(platform, handle):
    handle = (handle or "").strip() or "tidak_dikenal"
    author, _ = Author.objects.get_or_create(
        platform=platform, handle=handle, defaults={"display_name": handle}
    )
    return author


@transaction.atomic
def ingest_items(project, platform, items):
    """Persist a batch of normalized items. Returns a summary dict."""
    created = 0
    duplicates = 0
    classifier = default_pipeline()
    # Built once per batch: each pipeline construction re-reads runtime settings
    # and would otherwise repeat that work for every item ingested.
    attributor = attribution.default_pipeline()
    driver_pipeline = drivers.default_pipeline()
    comment_pipeline = comment_intel.default_pipeline()
    # Built once per batch: re-reading every province and regency per mention would
    # turn 5.785 rows into 5.785 table scans.
    location_matcher = location.Matcher()
    for item in items:
        external_id = item.get("external_id")
        # The snippet is what gets stored, so it is what gets hashed. Hashing the full
        # `content` here would produce an identity the backfill migration could never
        # reproduce for any post over 500 characters.
        content = item.get("content", "") or ""
        snippet = content[:500]
        # The provider's stated time, or `None`. The identity is hashed from this value
        # so that re-ingesting an item with no timestamp produces the same identity
        # instead of a new one every time. A display value is substituted afterwards.
        posted_at = item.get("posted_at")
        identity = source_identity_for(
            external_id=external_id,
            platform_slug=platform.slug,
            author_handle=(item.get("author") or "").strip() or "tidak_dikenal",
            posted_at=posted_at,
            content_snippet=snippet,
        )
        # Scoped to the project: the same post seen by two tenants is two rows, not a
        # duplicate. A global check here is what caused F-03.
        existing = Mention.objects.filter(
            project=project, source_identity=identity
        ).first()
        if existing is not None:
            duplicates += 1
            # A row collected before `0026` has no payload even though the provider is
            # still serving the same item. Fill it in once, and never overwrite: the
            # stored `captured_at` and `checksum` record when PANTAU first held these
            # bytes, and restating that with a later capture would misdate the evidence.
            if not existing.payload_checksum:
                raw_item = item.get("_raw")
                if raw_item:
                    try:
                        store_payload(existing, raw_item)
                    except ValueError as exc:
                        logger.warning(
                            "Payload untuk mention %s ditolak: %s", existing.pk, exc
                        )
            continue

        result = classifier.classify(content)
        author = _author_for(platform, item.get("author"))
        parent = None
        parent_external_id = item.get("parent_external_id")
        if parent_external_id:
            parent = Mention.objects.filter(
                project=project, external_id=parent_external_id
            ).first()
        mention = Mention.objects.create(
            project=project,
            platform=platform,
            external_id=external_id,
            source_identity=identity,
            # The moment PANTAU fetched this row — not when it was published.
            collected_at=timezone.now(),
            collector=platform.method or "",
            author=author,
            author_handle=author.handle,
            content_snippet=snippet,
            sentiment=result.sentiment,
            sentiment_confidence=result.confidence,
            sentiment_model=result.model_version,
            emotion=result.emotions[0] if result.emotions else Mention.EMOTION_TRUST,
            emotion_labels=result.emotions,
            # Display value only: the identity above was hashed from the provider's
            # value, which may be `None`. The column is non-null, so a fallback is
            # supplied here rather than before hashing.
            posted_at=posted_at or _now(),
            engagement_count=item.get("engagement_count", 0) or 0,
            reach_estimate=item.get("reach", 0) or 0,
            source_url=item.get("url") or None,
            matched_keyword=item.get("matched_keyword", ""),
            is_scraped=True,
            content_type=item.get("content_type", Mention.CONTENT_POST),
            parent=parent,
            reported_comment_count=(
                (item.get("engagement") or {}).get("comments", 0) or 0
            ),
        )
        # Store the provider's raw item before any enrichment. Enrichment below can
        # fail and is allowed to; the payload must not be conditional on it, because a
        # mention whose payload is missing is exactly the row the evidence panel cannot
        # defend. `_raw` is popped so it never reaches the database as part of a model
        # field, and its absence (older callers, fixtures) is not an error.
        raw_item = item.get("_raw")
        if raw_item:
            try:
                store_payload(mention, raw_item)
            except ValueError as exc:
                # Rejected payload: empty, or over the size ceiling. Losing the payload
                # is bad; losing the mention because of it is worse, and the panel will
                # honestly report "Belum dihitung" for this row.
                logger.warning("Payload untuk mention %s ditolak: %s", mention.pk, exc)
        # Auto-assign to the Issue Taxonomy where the content confidently matches;
        # anything unmatched surfaces in the manual review queue (FR-3A.2/3A.3).
        taxonomy.auto_label(mention)        # Apply only tenant-configured public/organizational actor rules, plus
        # configured government-program rules, while the mention is ingested.
        actors.tag_mention(mention)
        actors.tag_program(mention)
        # Decide who the sentiment is aimed at. Enrichment failure must never
        # cost us the mention itself — a post that lands with sentiment but no
        # attribution is recoverable by backfill; one that never lands is not.
        try:
            attribution.attribute(mention, pipeline=attributor)
        except Exception:
            logger.exception("Attribution failed for mention %s", mention.pk)
        # Drivers run after attribution: a post can be negative toward one entity
        # while positive overall, and that still needs a reason attached.
        try:
            drivers.label(mention, pipeline=driver_pipeline)
        except Exception:
            logger.exception("Driver labeling failed for mention %s", mention.pk)
        try:
            comment_intel.enrich(mention, pipeline=comment_pipeline)
        except Exception:
            logger.exception("Comment enrichment failed for mention %s", mention.pk)
        # Location last: it is the only stage whose output is read as a fact rather
        # than a judgement, so it runs after every stage that might rewrite the text.
        # A mention that lands without a location is recoverable by a later pass.
        try:
            location.enrich(mention, matcher=location_matcher)
        except Exception:
            logger.exception("Location derivation failed for mention %s", mention.pk)
        created += 1
    return {"created": created, "duplicates": duplicates}


def _now():
    from django.utils import timezone

    return timezone.now()
