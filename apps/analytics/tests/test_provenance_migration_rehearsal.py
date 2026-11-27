"""Migration 0025/0026 must survive being reversed on a real two-tenant corpus.

Why this is a test and not a checklist item
-------------------------------------------
"Tested forward and backward" is easy to claim and hard to check, and the claim is
usually made once by hand on a database that then stops existing. A rollback path
that has never run is a rollback path that does not work, and the moment it is
needed is the moment a deployment has already gone wrong.

The rehearsal that produced the numbers in `docs/capstone/plans/2-skema-dan-dedup.md`
was run manually against a copy of `db.sqlite3`. This file is the automated version,
on data it builds itself, so it runs on every suite run rather than once.

What "reversed" is checked against
-----------------------------------
Not "the migration reported OK". The corpus is fingerprinted as the set of
`(project_id, source_identity)` pairs, before and after a full
down-then-up cycle. Reversing drops the column and re-applying recomputes it; if
the two fingerprints differ, the backfill is not deterministic — and a
non-deterministic backfill means the same mention can be given two different
identities on two environments, which is duplicate rows waiting to happen.

Ordering caveat
---------------
`MigrationExecutor` moves the schema for the whole test database, not just for one
test. The test therefore migrates back up in a `finally` block: leaving the schema
at 0024 would break every test that runs afterwards, and the failure would surface
somewhere unrelated and confusing.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

LATEST = [("analytics", "0026_mention_raw_payload")]
BEFORE_PROVENANCE = [("analytics", "0024_escalationassessment")]


def _fingerprint(apps):
    """Hash the corpus's identity as a set of (project, identity) pairs.

    Sorted so the value depends on content, not on row order. `source_identity`
    is included only when present, because before 0025 the column does not exist.
    """
    import hashlib

    Mention = apps.get_model("analytics", "Mention")
    pairs = list(
        Mention.objects.values_list("project_id", "source_identity").order_by("id")
    )
    digest = hashlib.sha256()
    for project_id, identity in pairs:
        digest.update(f"{project_id}|{identity}\n".encode("utf-8"))
    return digest.hexdigest(), len(pairs)


class ProvenanceMigrationRehearsalTest(TransactionTestCase):
    """Scenario 8, on two tenants and three projects."""

    def test_forward_backward_forward_preserves_the_corpus(self):
        executor = MigrationExecutor(connection)

        # --- Forward to 0024: the shape the database had before this feature -----
        executor.migrate(BEFORE_PROVENANCE)
        old_apps = executor.loader.project_state(BEFORE_PROVENANCE).apps
        Tenant = old_apps.get_model("core", "Tenant")
        Project = old_apps.get_model("core", "Project")
        Platform = old_apps.get_model("core", "Platform")
        Mention = old_apps.get_model("analytics", "Mention")

        tenant_a = Tenant.objects.create(name="Instansi A")
        tenant_b = Tenant.objects.create(name="Instansi B")
        project_a1 = Project.objects.create(tenant=tenant_a, name="Proyek A1")
        project_a2 = Project.objects.create(tenant=tenant_a, name="Proyek A2")
        project_b1 = Project.objects.create(tenant=tenant_b, name="Proyek B1")
        platform = Platform.objects.create(slug="berita", display_name="Berita")

        now = timezone.now()
        # Two rows with an external id and four without, so both branches of the
        # identity formula are exercised by the backfill.
        #
        # The two external ids must differ. That is not a test convenience: the
        # pre-0025 schema has `external_id` globally unique, so the same provider id
        # in two tenants could not be stored at all. That impossibility *is* F-03 —
        # the second tenant's row was silently refused — and this fixture reproduces
        # the shape of the historical corpus rather than a shape it could never hold.
        Mention.objects.create(
            project=project_a1, platform=platform, author_handle="@ext_a",
            content_snippet="berita berlabel", external_id="demo-ext-a",
            sentiment="neutral", emotion="trust", posted_at=now,
        )
        Mention.objects.create(
            project=project_b1, platform=platform, author_handle="@ext_b",
            content_snippet="berita berlabel", external_id="demo-ext-b",
            sentiment="neutral", emotion="trust", posted_at=now,
        )
        for index in range(3):
            Mention.objects.create(
                project=project_a1, platform=platform, author_handle=f"@hash_{index}",
                content_snippet=f"isi berbeda {index}", external_id=None,
                sentiment="neutral", emotion="trust", posted_at=now,
            )
        Mention.objects.create(
            project=project_a2, platform=platform, author_handle="@hash_a1",
            content_snippet="isi sama di proyek lain", external_id=None,
            sentiment="neutral", emotion="trust", posted_at=now,
        )

        count_before = Mention.objects.count()
        self.assertEqual(count_before, 6)

        # --- Forward to 0026: the feature lands --------------------------------
        executor = MigrationExecutor(connection)
        executor.migrate(LATEST)
        new_apps = executor.loader.project_state(LATEST).apps
        NewMention = new_apps.get_model("analytics", "Mention")

        fingerprint_up, count_up = _fingerprint(new_apps)
        self.assertEqual(count_up, count_before, "migrasi maju kehilangan baris")

        identities = dict(
            NewMention.objects.values_list("external_id", "source_identity")
        )
        self.assertEqual(identities["demo-ext-a"], "ext:demo-ext-a")
        self.assertEqual(identities["demo-ext-b"], "ext:demo-ext-b")
        self.assertEqual(
            NewMention.objects.filter(source_identity__startswith="hash:").count(), 4
        )
        self.assertEqual(
            NewMention.objects.filter(source_identity__isnull=True).count(), 0
        )
        # The honest gaps, asserted so a later "helpful" backfill cannot fill them.
        self.assertEqual(
            NewMention.objects.filter(collected_at__isnull=False).count(), 0,
            "waktu koleksi dikarang untuk baris lama",
        )
        self.assertEqual(
            NewMention.objects.exclude(collector="").count(), 0,
            "kolektor dikarang untuk baris lama",
        )
        self.assertEqual(
            NewMention.objects.exclude(payload_checksum="").count(), 0,
            "checksum dikarang untuk baris lama",
        )

        try:
            # --- Backward: the rollback path -----------------------------------
            executor = MigrationExecutor(connection)
            executor.migrate(BEFORE_PROVENANCE)
            down_apps = executor.loader.project_state(BEFORE_PROVENANCE).apps
            DownMention = down_apps.get_model("analytics", "Mention")

            self.assertEqual(
                DownMention.objects.count(), count_before, "migrasi mundur kehilangan baris"
            )
            columns = [
                column.name
                for column in connection.introspection.get_table_description(
                    connection.cursor(), "analytics_mention"
                )
            ]
            for removed in ("source_identity", "collected_at", "collector", "payload_checksum"):
                self.assertNotIn(removed, columns, f"kolom {removed} tidak ikut mundur")

            # --- Forward again: the backfill must reproduce itself -------------
            executor = MigrationExecutor(connection)
            executor.migrate(LATEST)
            again_apps = executor.loader.project_state(LATEST).apps
            fingerprint_again, count_again = _fingerprint(again_apps)

            self.assertEqual(count_again, count_before)
            self.assertEqual(
                fingerprint_again,
                fingerprint_up,
                "backfill tidak deterministik: identitas berubah setelah siklus mundur-maju",
            )
        finally:
            # Leave the schema at the latest migration for every test that follows.
            MigrationExecutor(connection).migrate(LATEST)
