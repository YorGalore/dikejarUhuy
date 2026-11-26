from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.analytics.models import Mention
from apps.core.models import AnalystProfile, Platform, Project, Tenant

User = get_user_model()


class FeedViewTest(TestCase):
    def setUp(self):
        self.x = Platform.objects.create(slug="x", display_name="X")
        self.ig = Platform.objects.create(slug="instagram", display_name="Instagram")
        self.tenant_a = Tenant.objects.create(name="Instansi A")
        self.tenant_b = Tenant.objects.create(name="Instansi B")
        self.project_a = Project.objects.create(tenant=self.tenant_a, name="Proyek A")
        self.project_b = Project.objects.create(tenant=self.tenant_b, name="Proyek B")

        self._mention(self.project_a, self.x, "@pos_a", Mention.SENTIMENT_POSITIVE)
        self._mention(self.project_a, self.ig, "@neg_a", Mention.SENTIMENT_NEGATIVE)
        self._mention(self.project_b, self.x, "@only_b", Mention.SENTIMENT_POSITIVE)

        self.super_admin = self._user("super", AnalystProfile.ROLE_SUPER_ADMIN, self.tenant_a)
        self.analyst = self._user("analis", AnalystProfile.ROLE_ANALYST, self.tenant_a)

    def _mention(self, project, platform, handle, sentiment, **overrides):
        values = {
            "project": project,
            "platform": platform,
            "author_handle": handle,
            "content_snippet": "teks",
            "sentiment": sentiment,
            "emotion": Mention.EMOTION_TRUST,
            "posted_at": timezone.now(),
        }
        values.update(overrides)
        return Mention.objects.create(
            **values,
        )

    def _user(self, name, role, tenant):
        user = User.objects.create(username=name)
        AnalystProfile.objects.update_or_create(
            user=user, defaults={"tenant": tenant, "role": role}
        )
        return user

    def test_analyst_has_feed_access_by_default(self):
        # ISS-FW-001: sentiment correction (FR-5.3) is core Analyst work, so read
        # access to the feed it operates on must not require a manual grant.
        self.client.force_login(self.analyst)
        response = self.client.get(reverse("analytics:feed"))
        self.assertEqual(response.status_code, 200)

    def test_viewer_has_read_only_feed_access_by_default(self):
        # Feed joined DASHBOARD_PAGES (ISS-FW-001), so Peninjau's default read
        # access follows too — consistent with every other dashboard page.
        # Write access (sentiment correction) stays blocked; see test_correction.py.
        viewer = self._user("peninjau", AnalystProfile.ROLE_VIEWER, self.tenant_a)
        self.client.force_login(viewer)
        response = self.client.get(reverse("analytics:feed"))
        self.assertEqual(response.status_code, 200)

    def test_super_admin_sees_feed(self):
        self.client.force_login(self.super_admin)
        response = self.client.get(reverse("analytics:feed"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "@pos_a")

    def test_feed_is_tenant_scoped(self):
        self.client.force_login(self.super_admin)
        response = self.client.get(reverse("analytics:feed"))
        self.assertContains(response, "@pos_a")
        self.assertNotContains(response, "@only_b")

    def test_feed_filters_by_platform(self):
        self.client.force_login(self.super_admin)
        response = self.client.get(reverse("analytics:feed"), {"platform": "instagram"})
        self.assertContains(response, "@neg_a")
        self.assertNotContains(response, "@pos_a")

    def test_feed_filters_by_sentiment(self):
        self.client.force_login(self.super_admin)
        response = self.client.get(reverse("analytics:feed"), {"sentiment": "negative"})
        self.assertContains(response, "@neg_a")
        self.assertNotContains(response, "@pos_a")

    def test_feed_filters_by_author(self):
        self.client.force_login(self.super_admin)
        response = self.client.get(reverse("analytics:feed"), {"author": "pos_a"})
        self.assertContains(response, "@pos_a")
        self.assertNotContains(response, "@neg_a")

    def test_feed_filters_by_inclusive_date_range(self):
        old = self._mention(
            self.project_a,
            self.x,
            "@old_a",
            Mention.SENTIMENT_NEUTRAL,
            posted_at=timezone.now() - timezone.timedelta(days=10),
        )
        today = timezone.localdate()
        self.client.force_login(self.super_admin)

        response = self.client.get(
            reverse("analytics:feed"),
            {"from": today.isoformat(), "to": today.isoformat()},
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, old.author_handle)
        self.assertContains(response, "@pos_a")
        self.assertContains(response, f'value="{today.isoformat()}"')

    def test_feed_filters_by_content_and_type(self):
        self._mention(
            self.project_a,
            self.x,
            "@commenter",
            Mention.SENTIMENT_NEUTRAL,
            content_snippet="keluhan transportasi warga",
            matched_keyword="transportasi",
            content_type=Mention.CONTENT_COMMENT,
        )
        self.client.force_login(self.super_admin)

        response = self.client.get(
            reverse("analytics:feed"),
            {"q": "transportasi", "content_type": Mention.CONTENT_COMMENT},
        )

        self.assertContains(response, "@commenter")
        self.assertNotContains(response, "@pos_a")

    def test_feed_export_links_preserve_active_filters(self):
        self.client.force_login(self.super_admin)

        response = self.client.get(
            reverse("analytics:feed"),
            {"platform": "x", "sentiment": Mention.SENTIMENT_POSITIVE},
        )

        self.assertContains(response, "platform=x&amp;sentiment=positive&amp;format=csv")

    def test_feed_does_not_link_to_legacy_demo_source(self):
        mention = Mention.objects.filter(project=self.project_a).first()
        mention.source_url = "https://demo.pantau.local/kulon-progo/berita/13"
        mention.save(update_fields=["source_url"])

        self.client.force_login(self.super_admin)
        response = self.client.get(reverse("analytics:feed"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            'href="https://demo.pantau.local/kulon-progo/berita/13"',
        )


class MentionEvidencePanelTest(TestCase):
    """F-04: a label in the feed must be traceable to its origin.

    The bug these tests catch is the panel quietly filling gaps with whatever is
    at hand. Components that were never recorded for the existing corpus —
    collection time and payload checksum — and the tempting shortcut is to print
    `posted_at` in the collection-time slot. That would be a
    fabricated provenance record, which is worse than an honest gap, because a
    reader cannot tell the difference. These tests pin the gap to the wording and
    assert the wrong value is absent."""

    def setUp(self):
        self.platform = Platform.objects.create(
            slug="kompas", display_name="Kompas.com",
            method=Platform.METHOD_APIFY, channel_type=Platform.CHANNEL_NEWS,
        )
        self.tenant = Tenant.objects.create(name="Pemkab Kulon Progo")
        self.project = Project.objects.create(tenant=self.tenant, name="Monitoring Media")
        self.other_tenant = Tenant.objects.create(name="Instansi Lain")
        self.other_project = Project.objects.create(
            tenant=self.other_tenant, name="Proyek Lain"
        )
        self.mention = self._mention(
            self.project, "@pemkab_kulonprogo",
            content_snippet="Warga mengeluhkan banjir di Kulon Progo",
            source_url="https://kompas.com/berita/banjir-kulon-progo",
        )
        self.user = User.objects.create(username="analis_bukti")
        AnalystProfile.objects.update_or_create(
            user=self.user, defaults={"tenant": self.tenant, "role": AnalystProfile.ROLE_ANALYST}
        )
        self.client.force_login(self.user)

    def _mention(self, project, handle, **overrides):
        values = {
            "project": project,
            "platform": self.platform,
            "author_handle": handle,
            "content_snippet": "teks",
            "sentiment": Mention.SENTIMENT_NEGATIVE,
            "emotion": Mention.EMOTION_ANGER,
            "posted_at": timezone.datetime(
                2024, 3, 17, 9, 45, tzinfo=timezone.timezone.utc
            ),
        }
        values.update(overrides)
        return Mention.objects.create(**values)

    def test_every_mention_renders_the_provenance_panel(self):
        response = self.client.get(reverse("analytics:feed"))

        self.assertEqual(response.content.count(b'class="feed-provenance"'), 1)

    def test_panel_names_the_six_proposal_fields_and_the_payload_row(self):
        """§3.2 names six components; the payload row is the seventh (F-02).

        The payload row is not decoration: a checksum without the bytes it covers
        is a number nobody can check. It is asserted separately from the six so
        that a future edit that drops it fails with a message saying which one.
        """
        response = self.client.get(reverse("analytics:feed"))

        for label in (
            "Sumber",
            "Waktu koleksi",
            "URL asli",
            "Ringkasan payload",
            "Checksum",
            "Model analisis",
        ):
            self.assertContains(response, f"<dt>{label}</dt>")

        self.assertContains(response, "<dt>Muatan mentah</dt>")

    def test_summary_does_not_claim_a_component_count(self):
        """The hint said "6 komponen" while rendering seven.

        A count in the summary is a claim about the panel's own contents, and it
        goes stale the moment a row is added. Prose that can silently become
        untrue is the failure mode this project exists to remove, so the summary
        states no number at all.
        """
        response = self.client.get(reverse("analytics:feed"))

        self.assertNotContains(response, "6 komponen")
        self.assertContains(response, "buka rincian")

    def test_original_url_is_shown_as_text_not_only_as_a_link(self):
        response = self.client.get(reverse("analytics:feed"))

        self.assertContains(
            response,
            '<a class="feed-provenance-url" href="https://kompas.com/berita/banjir-kulon-progo"',
        )

    def test_checksum_is_rendered_with_a_copy_affordance(self):
        response = self.client.get(reverse("analytics:feed"))

        self.assertContains(response, "Belum dihitung")
        self.assertContains(response, "data-provenance-copy")
        self.assertContains(response, 'aria-live="polite"')

    def test_missing_collected_at_is_stated_not_faked(self):
        response = self.client.get(reverse("analytics:feed"))
        panel = self._panel_html(response)

        self.assertIn("Tidak tercatat", panel)
        self.assertIn("bukan waktu koleksi", panel)
        # The collection-time row must not borrow posted_at. Assert against the
        # row itself rather than the whole panel, and accept every rendering the
        # template could plausibly produce, so the test fails on the bug rather
        # than on one date format.
        row = self._row_html(panel, "Waktu koleksi")
        self.assertIn("Tidak tercatat", row)
        for rendered in ("17 Mar 2024", "2024-03-17", "17/03/2024", "09:45", "16:45", "Mar 17"):
            self.assertNotIn(rendered, row, msg=f"posted_at leaked as collection time via {rendered!r}")

    def test_panel_reports_each_analysis_model_that_produced_the_row(self):
        self.mention.sentiment_model = "indobert-sentimen-v2"
        self.mention.comment_intel_model = "toxicity-id-v3"
        self.mention.save(update_fields=["sentiment_model", "comment_intel_model"])

        response = self.client.get(reverse("analytics:feed"))

        self.assertContains(response, "indobert-sentimen-v2")
        self.assertContains(response, "toxicity-id-v3")
        self.assertContains(response, "Sentimen")
        self.assertContains(response, "Analisis komentar")

    def test_panel_does_not_leak_another_tenants_mention(self):
        self._mention(
            self.other_project, "@dinas_lain",
            source_url="https://kompas.com/berita/rahasia-instansi-lain",
        )

        response = self.client.get(reverse("analytics:feed"))

        self.assertContains(response, "@pemkab_kulonprogo")
        self.assertNotContains(response, "@dinas_lain")
        self.assertNotContains(response, "rahasia-instansi-lain")

    def test_panel_adds_no_queries_per_row(self):
        def count_for(mention_count):
            Mention.objects.all().delete()
            for index in range(mention_count):
                self._mention(self.project, f"@pelapor_{index}")
            self.client.force_login(self.user)
            with CaptureQueriesContext(connection) as captured:
                self.client.get(reverse("analytics:feed"))
            return len(captured)

        one = count_for(1)
        five = count_for(5)

        # Reading m.project inside the panel would add one query per row, because
        # project is absent from select_related. Any per-row growth fails here.
        self.assertEqual(one, five)

    def _panel_html(self, response):
        html = response.content.decode()
        start = html.index('class="feed-provenance"')
        end = html.index("</details>", start)
        return html[start:end]

    def _row_html(self, panel, label):
        """Isolate one labelled row so an assertion cannot pass on another row's text."""
        start = panel.index(f"<dt>{label}</dt>")
        start = panel.rindex('class="feed-provenance-row"', 0, start)
        end = panel.index("</dd>", start)
        return panel[start:end]

    def test_collected_at_is_rendered_when_recorded(self):
        """A row with real collection metadata must show it, not "Tidak tercatat".

        The panel is the one place a reader checks whether a number is traceable. If
        it keeps saying "Tidak tercatat" for rows that *do* have collected_at, the
        feature exists in the database and not in the product — and no query-count or
        model test would notice.
        """
        collected = timezone.datetime(
            2026, 10, 21, 16, 25, 53, tzinfo=timezone.timezone.utc
        )
        self.mention.collected_at = collected
        self.mention.collector = "internal"
        self.mention.save(update_fields=["collected_at", "collector"])

        response = self.client.get(reverse("analytics:feed"))
        row = self._row_html(self._panel_html(response), "Waktu koleksi")

        self.assertNotIn("Tidak tercatat", row)
        # Rendered in Asia/Jakarta (UTC+7), so 16:25 UTC is 23:25 on the same day.
        self.assertIn("21 Okt 2026", row)
        self.assertIn("23:25", row)

    def test_missing_collected_at_stays_honest_for_old_rows(self):
        """Rows without collection metadata must not borrow posted_at."""
        self.assertIsNone(self.mention.collected_at)

        response = self.client.get(reverse("analytics:feed"))
        row = self._row_html(self._panel_html(response), "Waktu koleksi")

        self.assertIn("Tidak tercatat", row)
        # posted_at is 17 Mar 2024; it must not appear in the collection-time slot.
        self.assertNotIn("17 Mar 2024", row)

    def test_collector_is_named_when_known_and_absent_otherwise(self):
        self.mention.collector = "internal"
        self.mention.save(update_fields=["collector"])

        response = self.client.get(reverse("analytics:feed"))
        panel = self._panel_html(response)

        self.assertIn("kolektor: internal", panel)

    def test_collector_is_absent_for_rows_with_no_recorded_collector(self):
        """Legacy rows must say the collector is unrecorded, not guess one."""
        self.assertEqual(self.mention.collector, "")

        response = self.client.get(reverse("analytics:feed"))
        row = self._row_html(self._panel_html(response), "Sumber")

        self.assertIn("kolektor tidak tercatat", row)
