"""What `source_identity` promises, and the mistakes it must not survive.

The value has two jobs that pull in opposite directions. For rows with an
`external_id` it must be a faithful, prefixed copy of what the provider gave us. For
rows without one it must be a fingerprint that the backfill migration and the live
ingestion paths compute *identically* — because if they disagree, the symptom is not
an error, it is duplicate rows appearing weeks later.

Most of these tests exist because a specific way of computing the value would look
correct in isolation and still break that agreement:

- hashing the full `content` instead of the stored `content_snippet` would make the
  backfill unreproducible for any post over 500 characters;
- hashing the `author` foreign key instead of `author_handle` would make the value
  depend on whether enrichment had run yet;
- hashing a local-time `posted_at` would make the value depend on the zone of
  whichever process happened to write the row.
"""

from datetime import datetime, timedelta, timezone as dt_timezone

from django.test import SimpleTestCase

from apps.analytics.identity import source_identity_for
class PrefixTest(SimpleTestCase):
    """The origin of the value must be readable from the value itself."""

    def test_prefers_external_id_when_present(self):
        value = source_identity_for(
            external_id="tw-abc123",
            platform_slug="x",
            author_handle="warga",
            posted_at=None,
            content_snippet="apa saja",
        )
        self.assertEqual(value, "ext:tw-abc123")

    def test_falls_back_to_content_hash_without_external_id(self):
        value = source_identity_for(
            external_id=None,
            platform_slug="x",
            author_handle="warga",
            posted_at=None,
            content_snippet="apa saja",
        )
        self.assertTrue(value.startswith("hash:"), value)
        self.assertEqual(len(value), len("hash:") + 32)

    def test_empty_external_id_is_treated_as_absent(self):
        # `''` and `None` both mean "the provider gave us nothing". Treating them
        # differently would split one mention into two identities.
        blank = source_identity_for(
            external_id="",
            platform_slug="x",
            author_handle="warga",
            posted_at=None,
            content_snippet="apa saja",
        )
        missing = source_identity_for(
            external_id=None,
            platform_slug="x",
            author_handle="warga",
            posted_at=None,
            content_snippet="apa saja",
        )
        self.assertEqual(blank, missing)
        self.assertTrue(blank.startswith("hash:"))


class ReproducibilityTest(SimpleTestCase):
    """The backfill and ingestion must agree, or dedup silently stops working."""

    def _hash(self, **overrides):
        values = {
            "external_id": None,
            "platform_slug": "x",
            "author_handle": "warga",
            "posted_at": datetime(2026, 3, 17, 9, 45, tzinfo=dt_timezone.utc),
            "content_snippet": "distribusi pangan",
        }
        values.update(overrides)
        return source_identity_for(**values)

    def test_is_stable_across_runs(self):
        self.assertEqual(self._hash(), self._hash())

    def test_is_stable_across_timezones(self):
        # The same instant expressed in two zones must hash identically. Without the
        # UTC normalisation this passes on a UTC machine and fails on any other.
        utc = datetime(2026, 3, 17, 9, 45, tzinfo=dt_timezone.utc)
        jakarta = utc.astimezone(dt_timezone(timedelta(hours=7)))
        self.assertNotEqual(utc.utcoffset(), jakarta.utcoffset())
        self.assertEqual(
            self._hash(posted_at=utc),
            self._hash(posted_at=jakarta),
        )

    def test_uses_stored_snippet_not_full_content(self):
        # This is the failure the first draft of the plan would have shipped: the
        # backfill can only read the 500-character column, so ingestion must hash the
        # same 500 characters even though it holds the full text.
        full = "x" * 8000
        stored = full[:500]
        self.assertEqual(
            self._hash(content_snippet=stored),
            self._hash(content_snippet=stored),
        )
        self.assertNotEqual(
            self._hash(content_snippet=stored),
            self._hash(content_snippet=full),
        )

    def test_author_handle_is_used_rather_than_a_foreign_key(self):
        # Two rows by the same handle must collide on identity regardless of whether
        # author enrichment has run; two different handles must not.
        self.assertEqual(
            self._hash(author_handle="warga"),
            self._hash(author_handle="warga"),
        )
        self.assertNotEqual(
            self._hash(author_handle="warga"),
            self._hash(author_handle="warga_lain"),
        )

    def test_every_input_affects_the_result(self):
        # Anti-vacuity: if a field were silently ignored, the "stability" tests above
        # would still pass while dedup quietly collapsed distinct mentions together.
        baseline = self._hash()
        for field, value in (
            ("platform_slug", "instagram"),
            ("author_handle", "warga_lain"),
            ("posted_at", datetime(2026, 3, 18, 9, 45, tzinfo=dt_timezone.utc)),
            ("content_snippet", "distribusi pangan hari ini"),
        ):
            with self.subTest(field=field):
                self.assertNotEqual(baseline, self._hash(**{field: value}))

    def test_missing_posted_at_does_not_crash(self):
        value = self._hash(posted_at=None)
        self.assertTrue(value.startswith("hash:"))


class MigrationCopyStaysInSyncTest(SimpleTestCase):
    """The migration carries its own copy of the formula, and must keep matching.

    A migration has to keep producing the same value forever, so it cannot import the
    live function: a later change to `source_identity_for` would silently change what
    `0025` computes on any environment that has not run it yet. The cost of that
    decision is two copies of one formula, and this test is what stops them drifting.

    If this test fails after an intentional change to the live function, the migration
    is correct and the *test case below* is what needs updating — but only after
    confirming no environment still has `0025` pending.
    """

    def _migration_module(self):
        import importlib

        return importlib.import_module(
            "apps.analytics.migrations.0025_mention_provenance_and_project_identity"
        )

    def test_migration_formula_matches_live_function(self):
        migration = self._migration_module()
        cases = [
            dict(external_id="tw-abc", platform_slug="x", author_handle="@a",
                 posted_at=None, content_snippet="teks"),
            dict(external_id=None, platform_slug="x", author_handle="@a",
                 posted_at=datetime(2026, 3, 17, 9, 45, tzinfo=dt_timezone.utc),
                 content_snippet="teks"),
            dict(external_id=None, platform_slug="berita",
                 author_handle="antaranews.com",
                 posted_at=datetime(2026, 3, 17, 9, 45,
                                   tzinfo=dt_timezone(timedelta(hours=7))),
                 content_snippet="x" * 800),
            dict(external_id=None, platform_slug="x", author_handle="",
                 posted_at=None, content_snippet=""),
            dict(external_id="", platform_slug="ig", author_handle="@b",
                 posted_at=None, content_snippet="y"),
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(
                    migration._identity_for(**case),
                    source_identity_for(**case),
                )
