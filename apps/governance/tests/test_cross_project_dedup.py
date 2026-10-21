"""A mention's identity belongs to a project, not to the database.

What bug class this catches
---------------------------
Two tenants monitoring the same news site is the ordinary case for this product, not an
edge case: a provincial government and a national ministry both follow the same portal.
Today `Mention.external_id` and `Mention.source_url` are globally unique, and both write
paths look a mention up without narrowing to the project that owns it —
`scraping.run_scan` at `scraping.py:166` and `ingestion.ingest_items` at
`ingestion.py:40`.

The consequence is silent data loss, not an error. When project B scans an article
project A already has, `get_or_create` finds A's row, returns `created=False`, and B is
simply never given a mention. Nothing is raised, nothing is logged, and the scan reports
zero new mentions — which is indistinguishable from "the feed had nothing new".

Why the existing tests do not catch it
-------------------------------------
`test_scraping.py::test_rerun_does_not_duplicate_mentions` and
`test_ingestion.py::test_ingest_dedups_by_external_id` both assert that a repeat *within
one project* is suppressed. That is the correct behaviour, and it is also exactly what
the bug produces when the second scan comes from a different project. Correct and
incorrect behaviour are indistinguishable to those tests, so they stay green either way.
Scoping is the only thing that separates them, and no test has ever varied the project.

These tests are expected to fail until the schema change lands
--------------------------------------------------------------
Fixing only the lookups is not enough: with `unique=True` still on both columns,
project B's insert would raise `IntegrityError` instead of being silently skipped. The
unique constraints and the lookups have to change together, which is the point of F-03
and of migration `0025`. Do not weaken these assertions to make them pass — a green
suite here that tolerates one shared row across two tenants is worse than a red one.
"""

from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.analytics.models import Mention
from apps.core.models import Platform, Project, Tenant
from apps.core.seed import seed_core
from apps.governance.ingestion import ingest_items
from apps.governance.models import MonitoredDomain, MonitoringKeyword
from apps.governance.scraping import run_scan

ARTICLE_URL = "https://contoh-berita.co.id/artikel-bersama"
ARTICLE_TITLE = "Distribusi pangan berhasil di wilayah timur"


class TwoProjectFixture(TestCase):
    """Two tenants watching the same source, which is the case that breaks."""

    def setUp(self):
        self.tenant_a, self.project_a = seed_core()
        self.platform = Platform.objects.get(slug="berita")

        self.tenant_b = Tenant.objects.create(name="Instansi B")
        self.project_b = Project.objects.create(tenant=self.tenant_b, name="Proyek B")

    def assert_each_project_owns_its_own_row(self, **lookup):
        """Both projects must have a row, and they must be different rows.

        Written as one assertion because the failure this guards against is exactly the
        case where the second project has *no* row of its own while the first one does.
        """
        mention_a = Mention.objects.filter(project=self.project_a, **lookup).first()
        mention_b = Mention.objects.filter(project=self.project_b, **lookup).first()

        self.assertIsNotNone(
            mention_a,
            f"the first project lost its mention, which means the test setup is wrong "
            f"rather than the code: {lookup}",
        )
        self.assertIsNotNone(
            mention_b,
            f"the second project was given no mention for {lookup}. It scanned the same "
            f"source and matched the same keyword, so it is entitled to its own row.",
        )
        self.assertNotEqual(
            mention_a.pk,
            mention_b.pk,
            "both projects resolved to the same database row, so one tenant's mention is "
            "being counted as another tenant's",
        )
        return mention_a, mention_b


class NewsScanAcrossTwoProjectsTest(TwoProjectFixture):
    """`run_scan` is the path that silently drops the second project's article."""

    def setUp(self):
        super().setUp()
        self.domain_a = MonitoredDomain.objects.create(
            project=self.project_a,
            domain="contoh-berita.co.id",
            adapter="RSS",
            feed_url="https://contoh-berita.co.id/rss.xml",
        )
        self.domain_b = MonitoredDomain.objects.create(
            project=self.project_b,
            domain="contoh-berita.co.id",
            adapter="RSS",
            feed_url="https://contoh-berita.co.id/rss.xml",
        )
        self.keyword_a = MonitoringKeyword.objects.create(
            project=self.project_a, keyword="pangan"
        )
        self.keyword_b = MonitoringKeyword.objects.create(
            project=self.project_b, keyword="pangan"
        )

    def _feed(self):
        # `run_scan` copies `item["posted_at"]` straight onto the model, and
        # Mention.posted_at is a non-null DateTimeField. Returning None here would fail
        # as an IntegrityError during setup rather than as the assertion this test is
        # about, which is the difference between a useful red and a confusing one.
        return [
            {
                "title": ARTICLE_TITLE,
                "link": ARTICLE_URL,
                "description": "warga mengapresiasi program ini",
                "posted_at": timezone.now(),
            }
        ]

    @patch("apps.governance.scraping.fetch_feed")
    def test_the_second_project_still_gets_a_mention(self, mock_fetch):
        mock_fetch.return_value = self._feed()

        result_a = run_scan(
            project=self.project_a,
            platform=self.platform,
            domains=[self.domain_a],
            keywords=[self.keyword_a],
        )
        result_b = run_scan(
            project=self.project_b,
            platform=self.platform,
            domains=[self.domain_b],
            keywords=[self.keyword_b],
        )

        # Anti-vacuity: if the first scan had not produced anything, the second scan's
        # count would prove nothing. Assert the setup actually worked before judging it.
        self.assertEqual(
            result_a["new_mentions"], 1, "the first project's scan did not create a mention"
        )
        self.assertEqual(
            result_b["new_mentions"],
            1,
            "the second project's scan reported no new mentions, so it either lost the "
            "article to the first project's row or never matched it",
        )
        self.assert_each_project_owns_its_own_row(source_url=ARTICLE_URL)

    @patch("apps.governance.scraping.fetch_feed")
    def test_rescanning_within_one_project_still_does_not_duplicate(self, mock_fetch):
        """The behaviour the existing tests already cover, kept so the fix cannot buy
        cross-project correctness by breaking within-project deduplication."""
        mock_fetch.return_value = self._feed()

        run_scan(
            project=self.project_a,
            platform=self.platform,
            domains=[self.domain_a],
            keywords=[self.keyword_a],
        )
        second = run_scan(
            project=self.project_a,
            platform=self.platform,
            domains=[self.domain_a],
            keywords=[self.keyword_a],
        )

        self.assertEqual(second["new_mentions"], 0)
        self.assertEqual(
            Mention.objects.filter(
                project=self.project_a, source_url=ARTICLE_URL
            ).count(),
            1,
        )


class IngestionAcrossTwoProjectsTest(TwoProjectFixture):
    """`ingest_items` is the social-media path with the same defect."""

    def setUp(self):
        super().setUp()
        # seed_core() already created every platform, including "x". Creating it again
        # would fail on the slug unique constraint and turn a setup mistake into a
        # traceback that looks like the bug under test.
        self.platform_x = Platform.objects.get(slug="x")
        self.items = [
            {
                "external_id": "tw-bersama-1",
                "url": "https://x.com/u/1",
                "content": "Program pangan berhasil dan meningkat",
                "author": "warga_a",
                "engagement": {"likes": 10},
                "engagement_count": 12,
                "reach": 900,
                "platform": "x",
                "matched_keyword": "pangan",
            }
        ]

    def test_the_second_project_is_not_treated_as_a_duplicate(self):
        first = ingest_items(self.project_a, self.platform_x, self.items)
        second = ingest_items(self.project_b, self.platform_x, self.items)

        self.assertEqual(
            first["created"], 1, "the first project's ingestion did not create a mention"
        )
        self.assertEqual(
            second["duplicates"],
            0,
            "the second project was told its own first-ever ingestion was a duplicate of "
            "another tenant's mention",
        )
        self.assertEqual(second["created"], 1)
        self.assert_each_project_owns_its_own_row(external_id="tw-bersama-1")

    def test_reingesting_within_one_project_still_dedups(self):
        ingest_items(self.project_a, self.platform_x, self.items)
        again = ingest_items(self.project_a, self.platform_x, self.items)

        self.assertEqual(again["created"], 0)
        self.assertEqual(again["duplicates"], 1)
        self.assertEqual(
            Mention.objects.filter(
                project=self.project_a, external_id="tw-bersama-1"
            ).count(),
            1,
        )
