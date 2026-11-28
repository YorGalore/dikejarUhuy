"""Isolation, roles, and rollback — tested per endpoint, not per helper.

Why a separate file from the chain test
--------------------------------------
`test_integration_pipeline.py` follows one mention from the network to the page.
This file asks a different question: given that the chain works, can a reader in
one tenant reach another tenant's mention, and can a role do something its role
does not permit?

Both questions are about the *edges* of the system, and both have historically
been tested once, in one place. `scope_to_tenant` was covered by a helper test in
`apps/core`, which proves the helper filters correctly — not that each view calls
it. A view that forgets the call passes every existing test in the suite.

Why every endpoint and not just the feed
----------------------------------------
The feed is the most visible surface, so it is the one most likely to have been
written carefully. The risk lives in the paths nobody demos: the POST that
corrects a sentiment, the export that streams the whole corpus, the taxonomy
assignment. Each of those takes an ID straight from the URL.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.analytics.models import Mention, MentionRawPayload
from apps.core.models import AnalystProfile, Platform, Project, Tenant

User = get_user_model()


class TwoTenantEndpointFixture(TestCase):
    def setUp(self):
        self.platform = Platform.objects.create(
            slug="berita", display_name="Berita", method=Platform.METHOD_INTERNAL
        )
        self.tenant_a = Tenant.objects.create(name="Instansi A")
        self.tenant_b = Tenant.objects.create(name="Instansi B")
        self.project_a1 = Project.objects.create(tenant=self.tenant_a, name="Proyek A1")
        self.project_a2 = Project.objects.create(tenant=self.tenant_a, name="Proyek A2")
        self.project_b1 = Project.objects.create(tenant=self.tenant_b, name="Proyek B1")

        # Content strings are unique per tenant so a leak is greppable rather than
        # inferred from a count that another assertion might also move.
        self.mention_a = self._mention(
            self.project_a1, "@milik_a", "konten rahasia instansi A"
        )
        self.mention_b = self._mention(
            self.project_b1, "@milik_b", "konten rahasia instansi B"
        )

    def _mention(self, project, handle, text):
        return Mention.objects.create(
            project=project,
            platform=self.platform,
            author_handle=handle,
            content_snippet=text,
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=timezone.now(),
        )

    def _user(self, username, role, tenant=None):
        user = User.objects.create(username=username)
        AnalystProfile.objects.update_or_create(
            user=user, defaults={"tenant": tenant or self.tenant_a, "role": role}
        )
        return user

    def _panel_for(self, body, handle):
        """The evidence panel belonging to one mention, located by its author.

        Searching the whole page for a string is not enough once the feed holds
        more than one row: "Tidak tercatat" would be satisfied by *any* row's panel,
        including one that has nothing to do with the assertion. This returns the
        block that follows the given author handle, so an assertion cannot pass on
        a neighbour's markup.
        """
        card = body.index(handle)
        start = body.index('class="feed-provenance"', card)
        end = body.index("</details>", start)
        return body[start:end]


class CrossTenantEndpointTest(TwoTenantEndpointFixture):
    """Scenario 5: tenant A must not reach tenant B through any ID-based route."""

    def setUp(self):
        super().setUp()
        self.user_a = self._user("analis_a", AnalystProfile.ROLE_ANALYST)
        self.client.force_login(self.user_a)

    def test_correcting_another_tenants_sentiment_is_404(self):
        response = self.client.post(
            reverse("analytics:correct_sentiment", args=[self.mention_b.pk]),
            {"sentiment": Mention.SENTIMENT_POSITIVE},
        )

        self.assertEqual(response.status_code, 404)
        self.mention_b.refresh_from_db()
        self.assertEqual(
            self.mention_b.sentiment,
            Mention.SENTIMENT_NEUTRAL,
            "sentimen tenant lain berubah",
        )

    def test_correcting_own_tenant_mention_still_works(self):
        """The other direction, so a view that rejects everyone cannot pass.

        Without this, an implementation that returns 404 unconditionally would
        satisfy the test above while breaking the feature.
        """
        response = self.client.post(
            reverse("analytics:correct_sentiment", args=[self.mention_a.pk]),
            {"sentiment": Mention.SENTIMENT_POSITIVE},
        )

        self.assertEqual(response.status_code, 302)
        self.mention_a.refresh_from_db()
        self.assertEqual(self.mention_a.sentiment, Mention.SENTIMENT_POSITIVE)

    def test_the_feed_does_not_render_another_tenants_mention_or_checksum(self):
        payload = MentionRawPayload.objects.create(
            mention=self.mention_b,
            payload='{"text": "konten rahasia instansi B"}',
            checksum="b" * 64,
            byte_size=34,
            captured_at=timezone.now(),
        )
        self.mention_b.payload_checksum = payload.checksum
        self.mention_b.collected_at = timezone.now()
        self.mention_b.save(update_fields=["payload_checksum", "collected_at"])

        response = self.client.get(reverse("analytics:feed"))
        body = response.content.decode()

        self.assertIn("konten rahasia instansi A", body)
        self.assertNotIn("konten rahasia instansi B", body)
        # Criterion 8: not just the text. A leaked checksum would let a reader
        # confirm the existence of a record they cannot see.
        self.assertNotIn(payload.checksum, body)

    def test_the_export_does_not_stream_another_tenants_mention(self):
        response = self.client.get(reverse("analytics:export_mentions"), {"format": "csv"})
        body = b"".join(response.streaming_content).decode("utf-8")

        self.assertIn("@milik_a", body)
        self.assertNotIn("@milik_b", body)

    def test_taxonomy_assignment_of_another_tenants_mention_is_404(self):
        """Tenant admin, because the taxonomy page is not an analyst default.

        The issue below is real and belongs to the acting tenant, so the 404 can
        only come from the mention lookup. Passing a non-existent issue id would
        produce a 404 for the wrong reason and guard nothing.
        """
        from apps.analytics.models import Category, Issue, SubCategory

        category = Category.objects.create(name="Ekonomi")
        subcategory = SubCategory.objects.create(category=category, name="Pangan")
        issue = Issue.objects.create(
            subcategory=subcategory, name="Harga Pangan", keywords=["pangan"]
        )

        self.client.force_login(
            self._user("admin_a", AnalystProfile.ROLE_TENANT_ADMIN)
        )

        response = self.client.post(
            reverse("analytics:assign_issue", args=[self.mention_b.pk]),
            {"issue": issue.pk},
        )

        self.assertEqual(response.status_code, 404)

    def test_taxonomy_assignment_of_own_tenant_mention_still_works(self):
        """The allowed direction, using the same real issue."""
        from apps.analytics.models import Category, Issue, SubCategory

        category = Category.objects.create(name="Ekonomi")
        subcategory = SubCategory.objects.create(category=category, name="Pangan")
        issue = Issue.objects.create(
            subcategory=subcategory, name="Harga Pangan", keywords=["pangan"]
        )

        self.client.force_login(
            self._user("admin_a", AnalystProfile.ROLE_TENANT_ADMIN)
        )

        response = self.client.post(
            reverse("analytics:assign_issue", args=[self.mention_a.pk]),
            {"issue": issue.pk},
        )

        self.assertEqual(response.status_code, 302)
        # Assignment writes an `IssueLabel`, not `Mention.issue` — the label carries
        # the provenance of the decision (`source`, `decided_by`), which a bare FK
        # cannot. Asserting the FK here would fail against correct code.
        from apps.analytics.models import IssueLabel

        label = IssueLabel.objects.get(mention=self.mention_a)
        self.assertEqual(label.issue, issue)
        self.assertEqual(label.source, IssueLabel.SOURCE_MANUAL)


class RoleMatrixTest(TwoTenantEndpointFixture):
    """Scenario 6: both directions for every role, never only the denial.

    A test suite that only asserts "viewer is refused" passes against a view that
    refuses everybody. Each role therefore has at least one action it must be
    *allowed* to perform, and the roles that must be refused are refused for the
    reason the matrix gives, not by accident.
    """

    def setUp(self):
        super().setUp()
        self.users = {
            "super": self._user("super", AnalystProfile.ROLE_SUPER_ADMIN),
            "admin": self._user("admin", AnalystProfile.ROLE_TENANT_ADMIN),
            "analis": self._user("analis", AnalystProfile.ROLE_ANALYST),
            "peninjau": self._user("peninjau", AnalystProfile.ROLE_VIEWER),
        }

    def _post_sentiment(self, user):
        self.client.force_login(user)
        return self.client.post(
            reverse("analytics:correct_sentiment", args=[self.mention_a.pk]),
            {"sentiment": Mention.SENTIMENT_NEGATIVE},
        )

    def test_every_writer_role_may_correct_a_sentiment(self):
        for name in ("super", "admin", "analis"):
            with self.subTest(role=name):
                response = self._post_sentiment(self.users[name])
                self.assertEqual(
                    response.status_code, 302, f"{name} seharusnya diizinkan menulis"
                )

    def test_viewer_may_read_the_feed_but_may_not_write(self):
        """The two halves of the viewer role, which are easy to conflate.

        A viewer's whole purpose is to read, so the page gate must let it in. The
        write gate is separate (`require_writer_role`) and must still refuse it,
        otherwise a read-only role can quietly edit an auditable timeline.
        """
        self.client.force_login(self.users["peninjau"])

        self.assertEqual(self.client.get(reverse("analytics:feed")).status_code, 200)

        response = self.client.post(
            reverse("analytics:correct_sentiment", args=[self.mention_a.pk]),
            {"sentiment": Mention.SENTIMENT_NEGATIVE},
        )
        self.assertEqual(response.status_code, 403)
        self.mention_a.refresh_from_db()
        self.assertEqual(self.mention_a.sentiment, Mention.SENTIMENT_NEUTRAL)

    def test_export_is_denied_to_viewer_and_allowed_to_analyst(self):
        self.client.force_login(self.users["peninjau"])
        self.assertEqual(
            self.client.get(reverse("analytics:export_mentions")).status_code, 403
        )

        self.client.force_login(self.users["analis"])
        self.assertEqual(
            self.client.get(reverse("analytics:export_mentions")).status_code, 200
        )

    def test_taxonomy_is_denied_to_analyst_and_allowed_to_tenant_admin(self):
        self.client.force_login(self.users["analis"])
        self.assertEqual(
            self.client.get(reverse("analytics:taxonomy")).status_code, 403
        )

        self.client.force_login(self.users["admin"])
        self.assertEqual(
            self.client.get(reverse("analytics:taxonomy")).status_code, 200
        )


class LegacyRowTest(TwoTenantEndpointFixture):
    """Scenario 9: a row with no provenance at all must still be readable.

    This is the shape of all 5.780 pre-0025 rows: no `source_identity`, no
    `collected_at`, no `collector`, no payload. The risk is not that the panel
    looks empty — it is that the page raises on a row the backfill could not
    fill, which would take the whole feed down for a corpus that is mostly
    legacy.
    """

    def setUp(self):
        super().setUp()
        self.legacy = Mention.objects.create(
            project=self.project_a1,
            platform=self.platform,
            author_handle="@lama",
            content_snippet="sebutan lama tanpa provenance",
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=timezone.now(),
            source_identity=None,
            collected_at=None,
            collector="",
            payload_checksum="",
        )
        self.client.force_login(
            self._user("analis_lama", AnalystProfile.ROLE_ANALYST)
        )

    def test_the_feed_renders_a_legacy_row_and_says_what_is_missing(self):
        response = self.client.get(reverse("analytics:feed"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sebutan lama tanpa provenance")
        # All three gaps, each with its own wording. A single generic "tidak
        # tersedia" would hide which fact is missing.
        self.assertContains(response, "Tidak tercatat")
        self.assertContains(response, "Tidak tersimpan")
        self.assertContains(response, "Belum dihitung")

    def test_a_legacy_row_does_not_borrow_posted_at_as_its_collection_time(self):
        """The substitution that would make the gap invisible.

        `posted_at` is right there and looks like a collection time. Printing it
        would produce a panel indistinguishable from a row that really was
        collected, which is the failure the whole provenance pillar exists to
        prevent.
        """
        response = self.client.get(reverse("analytics:feed"))
        panel = self._panel_for(response.content.decode(), "@lama")

        collection_row = panel[panel.index("<dt>Waktu koleksi</dt>"):]
        self.assertIn("Tidak tercatat", collection_row)
        self.assertIn(
            "bukan waktu koleksi",
            collection_row,
            "panel tidak menjelaskan mengapa kosong",
        )
        # And the posted_at value itself must not appear in that row, in any
        # timezone. It is the exact value a helpful substitution would print.
        local = timezone.localtime(self.legacy.posted_at)
        self.assertNotIn(local.strftime("%H:%M"), collection_row[:400])

    def test_the_export_includes_legacy_rows(self):
        """F-05 must not fix the display by dropping rows from the export."""
        response = self.client.get(reverse("analytics:export_mentions"), {"format": "csv"})
        body = b"".join(response.streaming_content).decode("utf-8")

        self.assertIn("@lama", body)

    def test_a_legacy_row_does_not_break_the_page_for_rows_that_have_provenance(self):
        """Mixed corpus: the common state during a partial backfill.

        Both rows are on the same page and must each show their own truth — the
        collected one its checksum, the legacy one its honest gap. Asserting on the
        page as a whole would pass even if the panel rendered the wrong row's data,
        so each assertion is scoped to that row's own panel.
        """
        MentionRawPayload.objects.create(
            mention=self.mention_a,
            payload='{"ok": true}',
            checksum="a" * 64,
            byte_size=13,
            captured_at=timezone.now(),
        )
        Mention.objects.filter(pk=self.mention_a.pk).update(
            payload_checksum="a" * 64, collected_at=timezone.now(), collector="internal"
        )

        response = self.client.get(reverse("analytics:feed"))
        body = response.content.decode()

        self.assertEqual(response.status_code, 200)

        collected_panel = self._panel_for(body, "@milik_a")
        self.assertIn("a" * 64, collected_panel)
        self.assertNotIn("Tidak tersimpan", collected_panel)

        legacy_panel = self._panel_for(body, "@lama")
        self.assertIn("Tidak tersimpan", legacy_panel)
        self.assertNotIn("a" * 64, legacy_panel)
