"""Provenance fields and per-project dedup identity (F-01, F-03, F-05).

Order matters here, and Django's autodetector does not get it right on its own: it
appends `AddConstraint` immediately after the `AddField`s, with nothing in between.
That would build the unique index over 5,780 rows that are all NULL — an index that
enforces nothing — and only then start filling values in, with no safety net to catch
a collision as it is written.

The order used instead is:

    1. add the three nullable columns
    2. backfill `source_identity` for existing rows
    3. add the unique constraint

`collected_at` is deliberately left NULL for every pre-existing row. That metadata was
never recorded, so it cannot be recovered, and filling it with `posted_at` would
produce a provenance record indistinguishable from a real one.

`collector` is left blank for every pre-existing row. It is tempting to derive it from
`Platform.method`, and an earlier draft of this migration did — but that produces
`collector='apify'` on 4,581 rows in a database where `CollectionRun.objects.count()`
is zero and no collection has ever run. Naming a collector for a row that was never
collected is a fabricated provenance fact, and it is exactly the kind of plausible
value this project exists to avoid. `collector` is filled by the ingestion paths, at
the moment a row is actually collected.
"""

import hashlib

from django.db import migrations, models
from django.db.models import Q


def _identity_for(*, external_id, platform_slug, author_handle, posted_at,
                  content_snippet):
    """Local copy of `analytics.identity.source_identity_for`.

    Duplicated on purpose: a migration must keep producing the same value forever,
    even if the live function is later changed. The two are held together by
    `test_identity_migration_matches_live_function`.
    """
    if external_id:
        return "ext:" + str(external_id)
    if posted_at is not None and posted_at.tzinfo is not None:
        from datetime import timezone as dt_timezone
        posted_at = posted_at.astimezone(dt_timezone.utc)
    parts = [
        platform_slug or "",
        author_handle or "",
        posted_at.isoformat() if posted_at else "",
        content_snippet or "",
    ]
    return "hash:" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def backfill_identity(apps, schema_editor):
    Mention = apps.get_model("analytics", "Mention")

    # Only rows that have no identity yet. Makes the migration idempotent: running it
    # again on an environment that already ingested new mentions must not overwrite
    # the identity those rows were given at write time.
    pending = (
        Mention.objects.filter(source_identity__isnull=True)
        .select_related("platform")
        .iterator()
    )

    for mention in pending:
        Mention.objects.filter(pk=mention.pk).update(
            source_identity=_identity_for(
                external_id=mention.external_id,
                platform_slug=mention.platform.slug if mention.platform_id else "",
                author_handle=mention.author_handle,
                posted_at=mention.posted_at,
                content_snippet=mention.content_snippet,
            ),
        )


def clear_identity(apps, schema_editor):
    """Reverse the backfill before the constraint is dropped.

    Not strictly required for the schema rollback to succeed, but it keeps the
    database in the state the previous migration expected: no half-filled provenance
    columns left behind if someone reverses and then re-applies.
    """
    Mention = apps.get_model("analytics", "Mention")
    Mention.objects.update(source_identity=None, collector="")


class Migration(migrations.Migration):

    dependencies = [
        ("analytics", "0024_escalationassessment"),
        ("core", "0008_project_comment_collection_db_defaults"),
    ]

    operations = [
        # 1. Columns first, all nullable so existing rows stay valid.
        migrations.AddField(
            model_name="mention",
            name="collected_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="mention",
            name="collector",
            field=models.CharField(blank=True, max_length=50),
        ),
        migrations.AddField(
            model_name="mention",
            name="source_identity",
            field=models.CharField(blank=True, max_length=80, null=True),
        ),
        # Uniqueness moves from the provider's identifier to a per-project identity.
        # `external_id` and `source_url` stay as attributes for tracing back to the
        # provider, but are no longer keys: globally unique meant the second tenant to
        # see an article was silently denied its own row.
        migrations.AlterField(
            model_name="mention",
            name="external_id",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AlterField(
            model_name="mention",
            name="source_url",
            field=models.URLField(blank=True, max_length=500, null=True),
        ),
        # 2. Fill identity for existing rows, before anything enforces uniqueness.
        migrations.RunPython(backfill_identity, clear_identity),
        # 3. Only now is there something to be unique about.
        migrations.AddConstraint(
            model_name="mention",
            constraint=models.UniqueConstraint(
                condition=Q(source_identity__isnull=False),
                fields=("project", "source_identity"),
                name="uniq_mention_project_source_identity",
            ),
        ),
    ]
