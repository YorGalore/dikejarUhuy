"""The collection chain, tested end to end rather than part by part.

Why this file exists
--------------------
Every component in this chain already has unit tests: the Apify normaliser, the
ingestion dedup, the payload writer, the feed view. Each of those tests passes.
That is exactly the situation in which a broken chain survives longest, because
no single test ever asks whether the pieces still fit together — the normaliser
is tested with a hand-built record, the ingest path with a hand-built item, and
the payload writer with a hand-built mention. A field renamed between two of
them breaks nothing that any of them asserts.

So these tests deliberately start at the network boundary and stop at the
rendered page. They stub exactly one thing — `_run_and_fetch_items`, the single
function that touches the internet — and let everything else be the real code.

The two tenants, three projects
-------------------------------
The plan for this wave requires at least two tenants and several projects in
every scenario, including **two projects inside one tenant**. That combination is
where project-scoped deduplication fails in a way tenant-scoped code cannot see:
code that filters by `project__tenant` still merges two projects of the same
tenant. A fixture with one project per tenant would pass while the bug lives.

What this file still does not cover
-----------------------------------
`test_data_survives_a_worker_that_dies_mid_run` reproduces a run abandoned
mid-flight and clears it by hand, because the age-based reclaim in
`orchestrator._reclaim_abandoned_runs` is time-triggered and this file would
otherwise have to fake thirty minutes of wall clock. The reclaim itself is
covered directly in `test_lease_recovery.py`; this file keeps proving the part
that matters here — that deduplication does not depend on the ledger, so a
reclaimed run cannot duplicate rows.
"""

from unittest import mock

from django.test import TestCase
from django.utils import timezone

from apps.analytics.models import Mention, MentionRawPayload
from apps.core.models import Platform, Project, Tenant
from apps.governance import apify_crawler, orchestrator, scraping
from apps.governance.models import (
    CollectionRun,
    MonitoredDomain,
    MonitoringKeyword,
)

# Two provider items with genuinely different bodies. `_external_id` hashes the
# URL into 48 bits, so near-identical URLs are the one way to make two distinct
# posts collide by accident; these do not.
APIFY_ITEMS = [
    {
        "url": "https://x.com/warga_a/status/1001",
        "text": "Distribusi pangan berjalan baik di Kulon Progo",
        "author": {"userName": "warga_a"},
        "createdAt": "2026-10-20T08:00:00.000Z",
        "likeCount": 12,
        "retweetCount": 3,
        "replyCount": 1,
        "viewCount": 900,
    },
    {
        "url": "https://x.com/warga_b/status/1002",
        "text": "Harga pangan naik dan warga kecewa dengan distribusi",
        "author": {"userName": "warga_b"},
        "createdAt": "2026-10-20T09:00:00.000Z",
        "likeCount": 5,
    },
]

RSS_FEED = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
  <title>Portal Uji</title>
  <item>
    <title>Program pangan desa diluncurkan</title>
    <link>https://uji.portal/berita/pangan</link>
    <description>Warga menyambut program pangan desa.</description>
    <pubDate>Mon, 20 Oct 2026 08:00:00 +0700</pubDate>
  </item>
</channel></rss>"""


class TwoTenantFixture(TestCase):
    """Two tenants, three projects, one platform. Shared by every scenario."""

    def setUp(self):
        self.platform = Platform.objects.create(
            slug="x", display_name="X (Twitter)", method=Platform.METHOD_APIFY
        )
        self.tenant_a = Tenant.objects.create(name="Instansi A")
        self.tenant_b = Tenant.objects.create(name="Instansi B")
        self.project_a1 = Project.objects.create(tenant=self.tenant_a, name="Proyek A1")
        self.project_a2 = Project.objects.create(tenant=self.tenant_a, name="Proyek A2")
        self.project_b1 = Project.objects.create(tenant=self.tenant_b, name="Proyek B1")
        self.keyword_a1 = MonitoringKeyword.objects.create(
            project=self.project_a1, keyword="pangan"
        )

    def _collect(self, project=None, items=None, error=None):
        project = project or self.project_a1
        keywords = [MonitoringKeyword.objects.get_or_create(
            project=project, keyword="pangan"
        )[0]]
        patcher = mock.patch.object(
            apify_crawler,
            "_run_and_fetch_items",
            return_value=APIFY_ITEMS if items is None else items,
        )
        if error is not None:
            patcher = mock.patch.object(
                apify_crawler, "_run_and_fetch_items", side_effect=error
            )
        with patcher:
            return orchestrator.collect_platform(
                project, self.platform, keywords, "token-uji"
            )


class HappyPathTest(TwoTenantFixture):
    """Scenario 1: an item enters at the network edge and reaches the page."""

    def test_an_apify_item_becomes_a_mention_with_complete_provenance(self):
        run = self._collect()

        self.assertEqual(run.status, CollectionRun.STATUS_COMPLETED)
        self.assertEqual(run.items_found, 2)

        mention = Mention.objects.get(project=self.project_a1, author_handle="warga_a")

        # Identity is the provider's identifier, prefixed so the origin is readable.
        self.assertTrue(
            mention.source_identity.startswith("ext:tw-"),
            f"identitas bukan dari provider: {mention.source_identity!r}",
        )
        # The three provenance facts that must be written at collection time, not
        # reconstructed later. If any of these is missing on a freshly collected
        # row, the panel is telling the reader less than the collector knew.
        self.assertIsNotNone(mention.collected_at, "waktu koleksi tidak tercatat")
        self.assertEqual(mention.collector, "apify")
        self.assertTrue(mention.payload_checksum, "checksum tidak tercatat")

        payload = mention.raw_payload
        self.assertTrue(payload.is_intact, "checksum tidak cocok dengan byte tersimpan")
        self.assertEqual(mention.payload_checksum, payload.checksum)

    def test_the_payload_is_the_providers_item_not_our_normalised_record(self):
        """A checksum over our own parser output would prove only that it is stable.

        The claim the evidence panel makes is "this is what the platform sent", so
        the stored bytes must still carry provider-only fields such as `likeCount`,
        which `extract_platform_content` reads but does not keep on the mention.
        """
        self._collect()
        mention = Mention.objects.get(project=self.project_a1, author_handle="warga_a")

        stored = mention.raw_payload.payload
        self.assertIn("likeCount", stored)
        self.assertIn("x.com/warga_a/status/1001", stored)

    def test_the_same_row_reaches_the_feed_and_the_evidence_panel(self):
        """The end of the chain. Everything above is invisible to a reader without it."""
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        from apps.core.models import AnalystProfile

        self._collect()
        mention = Mention.objects.get(project=self.project_a1, author_handle="warga_a")

        user = get_user_model().objects.create(username="analis_rantai")
        AnalystProfile.objects.update_or_create(
            user=user,
            defaults={"tenant": self.tenant_a, "role": AnalystProfile.ROLE_ANALYST},
        )
        self.client.force_login(user)

        response = self.client.get(reverse("analytics:feed"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, mention.payload_checksum)
        self.assertContains(response, f"{mention.raw_payload.byte_size} byte")
        self.assertContains(response, "kolektor: apify")

        # The collection time is rendered in the project's timezone, so the expected
        # string is derived the same way rather than by formatting the raw UTC value.
        # Asserting "Tidak tercatat" is absent is the part that matters: a freshly
        # collected row must not be shown the honest-gap wording reserved for rows
        # that predate provenance.
        local = timezone.localtime(mention.collected_at)
        self.assertContains(response, local.strftime("%H:%M"))
        panel_start = response.content.decode().index('class="feed-provenance"')
        panel = response.content.decode()[panel_start:]
        collection_row = panel[panel.index("<dt>Waktu koleksi</dt>"):]
        self.assertNotIn("Tidak tercatat", collection_row[:400])


class FailureTest(TwoTenantFixture):
    """Scenarios 2-4: what a failure must and must not leave behind."""

    def test_a_timeout_leaves_no_mention_and_no_run_stuck_running(self):
        """Scenario 2. A failed fetch must not half-write anything.

        The dangerous shape is a `CollectionRun` left in `running`: the overlap
        guard reads that status, so a run that never finishes silently disables
        every future collection of that source.
        """
        run = self._collect(
            error=apify_crawler.ApifyCollectionError(
                "Apify actor request failed: timed out"
            )
        )

        self.assertEqual(run.status, CollectionRun.STATUS_FAILED)
        self.assertIn("timed out", run.error)
        self.assertIsNotNone(run.finished_at, "run gagal tanpa waktu selesai")
        self.assertEqual(Mention.objects.count(), 0, "kegagalan menyisakan sebutan")
        self.assertEqual(MentionRawPayload.objects.count(), 0)
        self.assertEqual(
            CollectionRun.objects.filter(status=CollectionRun.STATUS_RUNNING).count(),
            0,
        )

    def test_a_retry_after_a_failed_attempt_does_not_duplicate(self):
        """Scenario 3. The second attempt is where duplicates usually appear.

        The first attempt here fails before anything is stored, so the risk is not
        a partial row but a *second* full row: the retry must land on the same
        identity the first attempt would have produced.
        """
        keywords = [self.keyword_a1]
        with mock.patch.object(
            apify_crawler,
            "_run_and_fetch_items",
            side_effect=[
                apify_crawler.ApifyCollectionError("Apify actor request failed: 502"),
                APIFY_ITEMS,
            ],
        ):
            first = orchestrator.collect_platform(
                self.project_a1, self.platform, keywords, "token-uji"
            )
            second = orchestrator.collect_platform(
                self.project_a1, self.platform, keywords, "token-uji"
            )

        self.assertEqual(first.status, CollectionRun.STATUS_FAILED)
        self.assertEqual(second.status, CollectionRun.STATUS_COMPLETED)

        self.assertEqual(
            Mention.objects.filter(project=self.project_a1).count(),
            2,
            "percobaan ulang menggandakan sebutan",
        )
        self.assertEqual(MentionRawPayload.objects.count(), 2)

    def test_a_second_successful_run_of_the_same_items_creates_nothing(self):
        """The retry that matters most: the provider serves the same items twice."""
        self._collect()
        before = Mention.objects.filter(project=self.project_a1).count()

        run = self._collect()

        self.assertEqual(run.status, CollectionRun.STATUS_COMPLETED)
        self.assertEqual(run.items_found, 2)
        self.assertEqual(
            Mention.objects.filter(project=self.project_a1).count(),
            before,
            "pemindaian ulang membuat baris baru",
        )

    def test_data_survives_a_worker_that_dies_mid_run(self):
        """Scenario 4. Data lands, the ledger does not — and that gap is real.

        `ingest_items` commits before the run row is updated, so a process killed
        in between leaves the mentions stored and the run still `running`. That is
        the state this test reproduces, and it asserts the state rather than
        pretending it cannot happen: a killed process runs no `except` block, so
        nothing can write `failed` for it.

        The recovery is real but time-triggered (`orchestrator._reclaim_abandoned_runs`,
        covered in `test_lease_recovery.py`), so this test clears the row by hand
        rather than faking half an hour of clock. What it keeps proving is the half
        that matters here — deduplication does not depend on the ledger, so
        collecting again after a reclaim adds nothing.
        """
        real_save = CollectionRun.save
        calls = {"n": 0}

        def flaky_save(instance, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] >= 2:  # 1 = create, 2 = the final status write
                raise RuntimeError("worker mati sebelum mencatat status")
            return real_save(instance, *args, **kwargs)

        with mock.patch.object(CollectionRun, "save", flaky_save):
            with self.assertRaises(RuntimeError):
                self._collect()

        self.assertEqual(
            Mention.objects.filter(project=self.project_a1).count(),
            2,
            "data yang sudah tersimpan ikut hilang",
        )
        stuck = CollectionRun.objects.get(project=self.project_a1)
        self.assertEqual(stuck.status, CollectionRun.STATUS_RUNNING)
        self.assertIsNone(stuck.finished_at)

        # What the age-based reclaim would do once the lease has expired.
        CollectionRun.objects.filter(pk=stuck.pk).update(
            status=CollectionRun.STATUS_FAILED, finished_at=timezone.now()
        )
        rerun = self._collect()

        self.assertEqual(rerun.status, CollectionRun.STATUS_COMPLETED)
        self.assertEqual(
            Mention.objects.filter(project=self.project_a1).count(),
            2,
            "menjalankan ulang job yang sama menggandakan baris",
        )


class DedupAcrossProjectsTest(TwoTenantFixture):
    """Scenario 5, at the collection layer rather than through HTTP.

    Two projects in the *same* tenant is the case tenant-scoped code gets wrong,
    so it is asserted here as well as through the endpoints.
    """

    def test_the_same_post_is_stored_once_per_project(self):
        self._collect(project=self.project_a1)
        self._collect(project=self.project_a2)
        self._collect(project=self.project_b1)

        self.assertEqual(
            Mention.objects.filter(source_identity__startswith="ext:tw-").count(),
            6,
            "dua sebutan per proyek, tiga proyek",
        )
        for project in (self.project_a1, self.project_a2, self.project_b1):
            self.assertEqual(
                Mention.objects.filter(project=project).count(), 2, project.name
            )

    def test_one_project_does_not_lose_its_row_to_another(self):
        """The bug F-03 described: the second tenant silently got nothing."""
        first = self._collect(project=self.project_a1)
        second = self._collect(project=self.project_b1)

        self.assertEqual(first.items_found, 2)
        self.assertEqual(
            second.items_found, 2, "tenant kedua tidak menerima sebutannya sendiri"
        )


class ChecksumIntegrityTest(TwoTenantFixture):
    """Scenario 7, on payloads that arrived through the real ingest path."""

    def test_the_stored_checksum_is_reproducible_from_the_stored_bytes(self):
        self._collect()
        mention = Mention.objects.get(project=self.project_a1, author_handle="warga_a")
        payload = mention.raw_payload

        self.assertEqual(payload.recompute_checksum(), payload.checksum)
        self.assertEqual(payload.recompute_checksum(), mention.payload_checksum)

    def test_one_changed_byte_changes_the_checksum(self):
        """The half that makes the first half mean something.

        A hash that reproduces is only evidence if it also *fails* to reproduce
        when the bytes change. Without this direction, `sha256("")` would pass.
        """
        self._collect()
        mention = Mention.objects.get(project=self.project_a1, author_handle="warga_a")
        payload = mention.raw_payload
        original_checksum = payload.checksum

        MentionRawPayload.objects.filter(pk=payload.pk).update(
            payload=payload.payload + " "
        )

        tampered = MentionRawPayload.objects.get(pk=payload.pk)
        self.assertNotEqual(tampered.recompute_checksum(), original_checksum)
        self.assertFalse(tampered.is_intact)


class NewsCollectionPathTest(TwoTenantFixture):
    """The RSS path, because it stores a different kind of payload than Apify.

    Apify hands us a JSON object; the news adapter hands us an XML `<item>`. The
    payload writer treats them differently (JSON is re-encoded canonically, text
    is stored verbatim), so the chain has to be proven on this path too.
    """

    def setUp(self):
        super().setUp()
        self.news_platform = Platform.objects.create(
            slug="berita", display_name="Berita Daring", method=Platform.METHOD_INTERNAL
        )
        self.domain = MonitoredDomain.objects.create(
            project=self.project_a1,
            domain="uji.portal",
            adapter="RSS",
            status=MonitoredDomain.STATUS_ACTIVE,
            feed_url="https://uji.portal/feed/",
        )

    def test_an_rss_item_carries_its_own_xml_as_the_payload(self):
        with mock.patch.object(scraping, "_http_get", return_value=RSS_FEED):
            run = orchestrator.collect_news_source(
                self.project_a1, self.news_platform, self.domain, [self.keyword_a1]
            )

        self.assertEqual(run.status, CollectionRun.STATUS_COMPLETED)
        mention = Mention.objects.get(project=self.project_a1)

        self.assertEqual(mention.collector, "internal")
        self.assertIsNotNone(mention.collected_at)
        self.assertTrue(mention.source_identity.startswith("hash:"))
        self.assertTrue(mention.raw_payload.is_intact)
        # Verbatim provider XML, not a normalised record re-serialised.
        self.assertIn("<item>", mention.raw_payload.payload)
        self.assertIn("<pubDate>", mention.raw_payload.payload)

    def test_the_news_path_is_scoped_to_the_project_too(self):
        """The RSS ingest path has its own `get_or_create`, so it needs its own check.

        This was found by mutation testing: removing `project=project` from
        `scraping.run_scan`'s lookup left every other integration test green,
        because they all exercise the Apify path. The two paths are separate code
        and a guarantee proven on one says nothing about the other — which is the
        whole reason this file exists.
        """
        other_domain = MonitoredDomain.objects.create(
            project=self.project_a2,
            domain="uji.portal",
            adapter="RSS",
            status=MonitoredDomain.STATUS_ACTIVE,
            feed_url="https://uji.portal/feed/",
        )
        other_keyword = MonitoringKeyword.objects.create(
            project=self.project_a2, keyword="pangan"
        )

        with mock.patch.object(scraping, "_http_get", return_value=RSS_FEED):
            first = orchestrator.collect_news_source(
                self.project_a1, self.news_platform, self.domain, [self.keyword_a1]
            )
            second = orchestrator.collect_news_source(
                self.project_a2, self.news_platform, other_domain, [other_keyword]
            )

        self.assertEqual(first.items_found, 1)
        self.assertEqual(
            second.items_found,
            1,
            "proyek kedua tidak mendapat barisnya sendiri untuk artikel yang sama",
        )
        self.assertEqual(
            Mention.objects.filter(source_identity__startswith="hash:").count(), 2
        )
        for project in (self.project_a1, self.project_a2):
            self.assertEqual(
                Mention.objects.filter(project=project).count(), 1, project.name
            )
