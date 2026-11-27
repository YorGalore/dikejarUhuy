"""The schema guarantees behind per-project deduplication (F-03).

Why a separate file
-------------------
`test_cross_project_dedup.py` in `apps.governance` proves the two *ingestion paths*
behave correctly. This file proves the *schema* underneath them does, independently of
any code path. The distinction matters: a schema that permits duplicates can be
papered over by careful callers for months, and the day a new caller forgets to check
first, the data silently forks.

The constraint that matters is `(project, source_identity)`, and the property most
likely to be got wrong is its **condition**. `source_identity` is nullable, and the
constraint only applies to non-null values. Getting that wrong — making the column
`blank=True` without `null=True`, so it defaults to `''` — produces an
`IntegrityError` on the second mention in any project, which takes down the seeders,
the demo fixture, and 41 places in the test suite at once.
"""

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.analytics.identity import source_identity_for
from apps.analytics.models import Mention
from apps.core.models import Platform, Project, Tenant


class MentionIdentitySchemaTest(TestCase):
    def setUp(self):
        self.platform = Platform.objects.create(
            slug="x", display_name="X", method=Platform.METHOD_INTERNAL
        )
        self.tenant_a = Tenant.objects.create(name="Instansi A")
        self.tenant_b = Tenant.objects.create(name="Instansi B")
        self.project_a1 = Project.objects.create(tenant=self.tenant_a, name="Proyek A1")
        self.project_a2 = Project.objects.create(tenant=self.tenant_a, name="Proyek A2")
        self.project_b1 = Project.objects.create(tenant=self.tenant_b, name="Proyek B1")

    def _mention(self, project, *, source_identity="__computed__", external_id=None,
                 author_handle="@warga", content="teks", posted_at=None):
        posted_at = posted_at or timezone.now()
        if source_identity == "__computed__":
            source_identity = source_identity_for(
                external_id=external_id,
                platform_slug=self.platform.slug,
                author_handle=author_handle,
                posted_at=posted_at,
                content_snippet=content,
            )
        return Mention.objects.create(
            project=project,
            platform=self.platform,
            author_handle=author_handle,
            content_snippet=content,
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=posted_at,
            external_id=external_id,
            source_identity=source_identity,
        )

    # --- The mistake this schema was almost shipped with -------------------------

    def test_two_mentions_without_identity_coexist_in_one_project(self):
        """A null identity must not be treated as a duplicate of another null.

        This is the test that catches `blank=True` without `null=True`. With `''` as
        the default, the second create raises IntegrityError — and the same happens in
        every seeder and every test that creates two mentions in one project.
        """
        first = self._mention(self.project_a1, source_identity=None)
        second = self._mention(self.project_a1, source_identity=None, content="lain")

        self.assertIsNone(first.source_identity)
        self.assertIsNone(second.source_identity)
        self.assertEqual(
            Mention.objects.filter(project=self.project_a1).count(), 2
        )

    def test_seeded_rows_without_identity_do_not_collide(self):
        """The seeder path: many rows, no identity, one project."""
        Mention.objects.bulk_create([
            Mention(
                project=self.project_a1,
                platform=self.platform,
                author_handle=f"@demo_{index}",
                content_snippet="demo",
                sentiment=Mention.SENTIMENT_NEUTRAL,
                emotion=Mention.EMOTION_TRUST,
                posted_at=timezone.now(),
            )
            for index in range(25)
        ])
        self.assertEqual(
            Mention.objects.filter(project=self.project_a1).count(), 25
        )

    # --- The constraint itself ---------------------------------------------------

    def test_same_identity_in_one_project_is_rejected(self):
        self._mention(self.project_a1, external_id="tw-abc123")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._mention(self.project_a1, external_id="tw-abc123")

    def test_same_identity_in_two_projects_is_allowed(self):
        """Two tenants monitoring the same outlet each get their own row (F-03)."""
        row_a1 = self._mention(self.project_a1, external_id="tw-abc123")
        row_a2 = self._mention(self.project_a2, external_id="tw-abc123")
        row_b1 = self._mention(self.project_b1, external_id="tw-abc123")

        self.assertNotEqual(row_a1.pk, row_a2.pk)
        self.assertNotEqual(row_a1.pk, row_b1.pk)
        self.assertEqual(
            Mention.objects.filter(source_identity="ext:tw-abc123").count(), 3
        )

    def test_different_identity_in_one_project_is_allowed(self):
        self._mention(self.project_a1, external_id="tw-abc123")
        self._mention(self.project_a1, external_id="tw-def456")
        self.assertEqual(
            Mention.objects.filter(project=self.project_a1).count(), 2
        )

    # --- What the identity is derived from --------------------------------------

    def test_identity_without_external_id_is_prefixed_as_derived(self):
        mention = self._mention(self.project_a1, external_id=None)
        self.assertTrue(mention.source_identity.startswith("hash:"), mention.source_identity)

    def test_identity_with_external_id_records_the_provider_value(self):
        mention = self._mention(self.project_a1, external_id="tw-abc123")
        self.assertEqual(mention.source_identity, "ext:tw-abc123")

    def test_backfill_style_identity_matches_ingestion_style_identity(self):
        """The property that makes F-05 safe: both paths compute the same value."""
        posted_at = timezone.now()
        kwargs = dict(
            external_id=None,
            platform_slug=self.platform.slug,
            author_handle="@warga",
            posted_at=posted_at,
            content_snippet="distribusi pangan",
        )
        # "Backfill": computed from values read off an existing row.
        existing = self._mention(
            self.project_a1,
            source_identity=source_identity_for(**kwargs),
            author_handle="@warga",
            content="distribusi pangan",
            posted_at=posted_at,
        )
        # "Ingestion": computed from the same values at write time.
        recomputed = source_identity_for(
            external_id=existing.external_id,
            platform_slug=existing.platform.slug,
            author_handle=existing.author_handle,
            posted_at=existing.posted_at,
            content_snippet=existing.content_snippet,
        )
        self.assertEqual(existing.source_identity, recomputed)
