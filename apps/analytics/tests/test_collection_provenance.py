"""Gelombang 4: the report must count collection from `collected_at`, not `is_scraped`.

What bug class this catches
---------------------------
`laporan_summary` used to answer "how many mentions were actually collected?"
with `qs.filter(is_scraped=True)`. That column is a leftover from an earlier
design: nothing maintained it consistently, and for the entire pre-0025 corpus it
is `FALSE`. So the report told every reader that **zero** mentions had ever been
collected, and — because `seeded_count` is derived as `total - collected` — that
all 5.780 rows were fixtures.

The two columns happen to agree on today's database, which is exactly why these
tests cannot rely on the data. Every test below makes them **disagree on
purpose**: it sets `is_scraped` and `collected_at` to opposite values and then
asserts the report follows `collected_at`. A test written against the real corpus
would pass with either implementation, so it would guard nothing.

`collected_at` is the right source because it is written at the moment a row is
actually fetched (`ingestion.py`, `scraping.py`), and because it is the same fact
the evidence panel displays. One number, one source.
"""

from django.test import TestCase
from django.utils import timezone

from apps.analytics import selectors
from apps.analytics.models import Mention
from apps.core.models import Platform, Project, Tenant


class CollectedCountSourceTest(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Pemkab Kulon Progo")
        self.project = Project.objects.create(tenant=self.tenant, name="Monitoring")
        self.platform = Platform.objects.create(
            slug="berita", display_name="Berita", method=Platform.METHOD_INTERNAL
        )

    def _mention(self, **overrides):
        values = {
            "project": self.project,
            "platform": self.platform,
            "author_handle": "@uji",
            "content_snippet": "teks uji",
            "sentiment": Mention.SENTIMENT_NEUTRAL,
            "emotion": Mention.EMOTION_TRUST,
            "posted_at": timezone.now(),
        }
        values.update(overrides)
        return Mention.objects.create(**values)

    def _quality(self):
        return selectors.laporan_summary(self.project)["quality"]

    def test_is_scraped_alone_does_not_count_as_collected(self):
        """A row flagged scraped but with no collection time is not collected.

        This is the historical shape of the whole corpus: `is_scraped` was
        sometimes set, `collected_at` never existed. Counting it as collected is
        what made the report claim provenance it did not have.
        """
        self._mention(is_scraped=True, collected_at=None)

        self.assertEqual(self._quality()["collected_count"], 0)

    def test_collected_at_alone_counts_as_collected(self):
        """A row with a collection time counts, even if `is_scraped` is False.

        The inverse case. If only the first test existed, an implementation that
        returns zero unconditionally would pass it.
        """
        self._mention(is_scraped=False, collected_at=timezone.now())

        self.assertEqual(self._quality()["collected_count"], 1)

    def test_seeded_count_is_derived_from_collected_at(self):
        """`seeded_count` must follow the same source, not a separate rule.

        It is computed as `total - collected`. If `collected` changes source but
        `seeded` does not, the two stop summing to the total and the report
        silently mislabels rows.
        """
        self._mention(is_scraped=True, collected_at=None)
        self._mention(is_scraped=False, collected_at=timezone.now())

        quality = self._quality()
        self.assertEqual(quality["collected_count"], 1)
        self.assertEqual(quality["seeded_count"], 1)

    def test_methodology_note_agrees_with_the_numbers_it_reports(self):
        """The prose and the counters must not disagree.

        The note reads "N sebutan hasil koleksi dan M sebutan fixture/demo". A
        reader treats that sentence as the definition of the numbers above it, so
        it has to be generated from the same values.
        """
        self._mention(is_scraped=True, collected_at=None)
        self._mention(is_scraped=False, collected_at=timezone.now())

        summary = selectors.laporan_summary(self.project)
        note = next(
            n for n in summary["methodology_notes"] if n.startswith("Provenansi korpus")
        )

        self.assertIn("1 sebutan hasil koleksi", note)
        self.assertIn("1 sebutan fixture/demo", note)

    def test_corpus_with_no_collection_says_so_plainly(self):
        """An all-demo corpus must not be described as if it were collected.

        This is today's real state, and the wording is the deliverable: the
        limitation has to be legible to someone reading a PDF export with no
        access to the database.
        """
        self._mention(is_scraped=True, collected_at=None)
        self._mention(is_scraped=True, collected_at=None)

        summary = selectors.laporan_summary(self.project)
        limitations = " ".join(summary["limitations"])

        self.assertEqual(summary["quality"]["collected_count"], 0)
        self.assertIn("fixture/demo", limitations)

    def test_is_scraped_is_not_consulted_anywhere_in_the_summary(self):
        """Flip `is_scraped` on every row; nothing in the summary may move.

        The blunt version of the whole class of bug: if any part of the report
        still reads the column, this catches it even when the specific field it
        feeds has not been identified yet.
        """
        self._mention(collected_at=timezone.now())
        self._mention(collected_at=None)

        before = selectors.laporan_summary(self.project)
        Mention.objects.update(is_scraped=True)
        after = selectors.laporan_summary(self.project)

        self.assertEqual(before["quality"], after["quality"])
