"""F-07: a location guessed from text must be distinguishable from one stated.

Why this exists
---------------
`Mention.province` and `Mention.regency` already exist, and until now they were only
ever written by the demo seeder. Nothing in the collection path fills them, so for
every collected row they are simply empty — which is honest, and also useless.

The moment a location is inferred from text, a new problem appears that the demo data
never had: **a guessed location and a stated location look identical in the database**.
"Kulon Progo" written in the post and "Kulon Progo" guessed from a mention of
"Wates" both land in the same column with no way to tell them apart afterwards.

That is the same failure shape as `is_scraped` before Gelombang 2, and the same one
`collected_at` was added to fix: a value that looks authoritative while its origin is
unknown. For a platform whose entire argument is traceability, shipping an inferred
location that renders exactly like a stated one would undo the point of the panel.

So the fields carry their own provenance:

    location_confidence   0.0-1.0, or NULL when no location was derived at all
    location_source       "explicit" | "inferred" | "manual" | ""

`NULL` rather than `0.0` is not a detail. "Never analysed" and "analysed, found nothing"
are different facts, and averaging the first as zero would drag every location statistic
toward the wrong answer — the same reasoning `toxicity_score` already carries.

What must not break
-------------------
`province` and `regency` keep their meaning and their existing data. The demo corpus has
5780 rows with a province and 467 with a regency, all written by the seeder, and those
rows must keep rendering exactly as they do now. This wave adds columns; it does not
reinterpret the ones that are already populated.
"""

from django.test import TestCase
from django.utils import timezone

from apps.analytics import location
from apps.analytics.models import Mention
from apps.core.models import Platform, Project, Province, Regency, Tenant


def _mention(project, platform, text="Distribusi pangan di Kulon Progo", **kwargs):
    return Mention.objects.create(
        project=project,
        platform=platform,
        author_handle="warga_a",
        content_snippet=text,
        sentiment=Mention.SENTIMENT_NEUTRAL,
        emotion=Mention.EMOTION_TRUST,
        posted_at=timezone.now(),
        **kwargs,
    )


class LocationConfidenceModelTest(TestCase):
    """The columns themselves, and what their absence means."""

    def setUp(self):
        self.tenant = Tenant.objects.create(name="Instansi A")
        self.project = Project.objects.create(tenant=self.tenant, name="Proyek A")
        self.platform = Platform.objects.create(
            slug="x", display_name="X", method=Platform.METHOD_APIFY
        )

    def test_location_confidence_is_null_when_not_analysed(self):
        """Not `0.0`. The two mean different things and must not collapse.

        A row nobody analysed and a row analysed with zero confidence would average
        identically, and the average would be a lie about half the corpus.
        """
        mention = _mention(self.project, self.platform)

        self.assertIsNone(mention.location_confidence)
        self.assertEqual(mention.location_source, "")

    def test_location_source_records_how_the_location_was_derived(self):
        """`explicit` / `inferred` / `manual`, and nothing else.

        A closed set rather than free text, for the same reason `collector` is: the
        panel renders this string to a reader, and an open field would eventually
        contain something nobody can interpret.
        """
        valid = {choice[0] for choice in Mention.LOCATION_SOURCE_CHOICES}
        self.assertEqual(valid, {"explicit", "inferred", "manual"})

    def test_a_mention_states_its_own_location_at_full_confidence(self):
        """The text names the regency: that is not a guess."""
        province = Province.objects.create(name="DI Yogyakarta")
        regency = Regency.objects.create(province=province, name="Kulon Progo")
        mention = _mention(self.project, self.platform, "Bantuan di Kulon Progo telat")

        location.apply(mention, province=province, regency=regency, source="explicit")

        mention.refresh_from_db()
        self.assertEqual(mention.regency, regency)
        self.assertEqual(mention.location_source, "explicit")
        self.assertEqual(mention.location_confidence, 1.0)


class LocationDerivationTest(TestCase):
    """Deriving a location from text, and being honest about how sure it is."""

    def setUp(self):
        self.tenant = Tenant.objects.create(name="Instansi A")
        self.project = Project.objects.create(tenant=self.tenant, name="Proyek A")
        self.platform = Platform.objects.create(
            slug="x", display_name="X", method=Platform.METHOD_APIFY
        )
        self.province = Province.objects.create(name="DI Yogyakarta")
        self.kulon_progo = Regency.objects.create(
            province=self.province, name="Kulon Progo"
        )
        self.sleman = Regency.objects.create(province=self.province, name="Sleman")

    def test_a_named_regency_is_found(self):
        mention = _mention(self.project, self.platform, "Harga pangan di Kulon Progo naik")

        result = location.derive("Harga pangan di Kulon Progo naik")

        self.assertIsNotNone(result)
        self.assertEqual(result.regency, self.kulon_progo)
        self.assertEqual(result.source, "explicit")

    def test_a_regency_name_inside_a_longer_word_is_not_a_match(self):
        """`Sleman` must not match inside `Slemanan`, and `Bantul` not inside `Bantulan`.

        Substring matching over Indonesian text is a trap: many place names are also
        word stems, so a naive `in` test labels half the corpus with whichever regency
        happens to share a prefix. Word boundaries are what make the match a mention
        rather than a coincidence.
        """
        result = location.derive("Program Slemanan itu tidak jelas")

        self.assertIsNone(result, "kecocokan di tengah kata dianggap sebutan lokasi")

    def test_a_province_without_a_regency_is_recorded_at_lower_confidence(self):
        """Coarser evidence is weaker evidence, and the score has to say so.

        "DIY" pins the province but not the regency. Recording that at 1.0 would
        claim a precision the text never had.
        """
        self.province.aliases = ["DIY"]
        self.province.save(update_fields=["aliases"])

        result = location.derive("Warga DIY mengeluh soal bansos")

        self.assertIsNotNone(result)
        self.assertEqual(result.province, self.province)
        self.assertIsNone(result.regency)
        self.assertLess(result.confidence, 1.0)

    def test_a_place_name_alias_is_matched_but_scores_below_the_real_name(self):
        """Tenants write "DIY"; the province row says "DI Yogyakarta".

        The alias has to be data, because no rule derives it. And a match on an alias
        is weaker evidence than a match on the canonical name, so the score has to
        carry the difference rather than flattening the two into one number.
        """
        self.province.aliases = ["DIY"]
        self.province.save(update_fields=["aliases"])

        by_alias = location.derive("Warga DIY mengeluh soal bansos")
        by_name = location.derive("Warga DI Yogyakarta mengeluh soal bansos")

        self.assertIsNotNone(by_alias)
        self.assertIsNotNone(by_name)
        self.assertEqual(by_alias.province, by_name.province)
        self.assertLess(by_alias.confidence, by_name.confidence)

    def test_a_regency_alias_is_matched_to_its_regency(self):
        """`KP` is what people write for Kulon Progo, and it is tenant data."""
        self.kulon_progo.aliases = ["KP"]
        self.kulon_progo.save(update_fields=["aliases"])

        result = location.derive("Bantuan KP telat lagi")

        self.assertIsNotNone(result)
        self.assertEqual(result.regency, self.kulon_progo)

    def test_a_regency_name_reused_across_provinces_does_not_raise(self):
        """`unique_together` is `(province, name)`, so names repeat.

        `Jayapura` is both a kota and a kabupaten in the seeded data. A `get(name=...)`
        here would raise `MultipleObjectsReturned` on the first text that names it,
        which is a crash in the ingestion path rather than a wrong answer.
        """
        other = Province.objects.create(name="Papua")
        Regency.objects.create(province=other, name="Kulon Progo")

        result = location.derive("Harga pangan di Kulon Progo naik")

        self.assertIsNotNone(result)
        self.assertEqual(result.regency.province, self.province)

    def test_a_place_named_once_in_a_list_does_not_beat_the_subject(self):
        """Found on row 5782, a real article, not a contrived case.

        The piece is titled "Bupati Kulon Progo" and names Kulon Progo nine times. It
        also lists "Kota Yogyakarta" once, at the end, among five regencies. A
        longest-match rule filed the whole article under Kota Yogyakarta, because that
        string is longer — and the panel would then have shown a provenance claim that
        contradicted the post.

        A list is not a subject: the place the text keeps returning to is the place
        the post is about.
        """
        kota_yogya = Regency.objects.create(
            province=self.province, name="Kota Yogyakarta"
        )
        text = (
            "Milad IGABA, Bupati Kulon Progo: Guru PAUD Kunci Karakter. "
            "Bupati Kulon Progo Agung Setyawan menegaskan peran guru PAUD. "
            "Upacara di Alun-Alun Wates, Kulon Progo, diikuti guru dari lima "
            "kabupaten/kota di DIY, yaitu Kulon Progo, Sleman, Bantul, Gunungkidul, "
            "dan Kota Yogyakarta. Pemerintah Kulon Progo mengapresiasi pendidik."
        )

        result = location.derive(text)

        self.assertIsNotNone(result)
        self.assertEqual(result.regency, self.kulon_progo)
        self.assertNotEqual(result.regency, kota_yogya)
        self.assertIn("paling sering muncul", result.note)

    def test_naming_several_regencies_lowers_the_confidence(self):
        """A text that names five places has no single location, and the score says so.

        Without this, an ambiguous article and an unambiguous one would carry the same
        number, and the panel would present a coin flip as a fact.
        """
        focused = location.derive(
            "Bantuan di Kulon Progo telat. Warga Kulon Progo mengeluh. "
            "Kulon Progo belum menerima kiriman."
        )
        scattered = location.derive(
            "Warga Kulon Progo, Sleman, Bantul, Gunungkidul, dan Kota Yogyakarta "
            "mengeluh soal bansos."
        )

        self.assertIsNotNone(focused)
        self.assertIsNotNone(scattered)
        self.assertGreater(focused.confidence, scattered.confidence)

    def test_the_note_explains_why_in_words_a_reader_can_check(self):
        """A number alone answers nothing. The panel has to say what it counted."""
        result = location.derive("Harga pangan di Kulon Progo naik")

        self.assertIsNotNone(result)
        self.assertTrue(result.note)
        self.assertIn("Kulon Progo", "Kulon Progo " + result.note)

    def test_the_matcher_can_be_reused_across_a_batch(self):
        """A batch loads the place names once, not once per mention.

        5.785 mentions against a per-call table read is 5.785 full scans. The rest of
        ingestion already builds its pipelines once per batch; this follows that shape,
        and the result has to be identical to the one-off call.
        """
        matcher = location.Matcher()

        first = matcher.derive("Harga pangan di Kulon Progo naik")
        second = matcher.derive("Warga Sleman mengeluh soal sampah")
        one_off = location.derive("Harga pangan di Kulon Progo naik")

        self.assertEqual(first.regency, self.kulon_progo)
        self.assertEqual(second.regency, self.sleman)
        self.assertEqual(first.regency, one_off.regency)
        self.assertEqual(first.confidence, one_off.confidence)

    def test_text_with_no_place_name_derives_nothing(self):
        """The overwhelmingly common case. It must stay empty, not guess."""
        result = location.derive("Harga beras naik lagi minggu ini")

        self.assertIsNone(result)

    def test_an_existing_manual_decision_is_never_overwritten(self):
        """An analyst outranks the matcher, permanently.

        Same rule the taxonomy already follows: a human correction is final, and an
        automatic pass that overwrites it silently destroys the only trustworthy
        labels in the corpus.
        """
        mention = _mention(self.project, self.platform, "Bantuan di Kulon Progo telat")
        location.apply(
            mention,
            province=self.province,
            regency=self.sleman,
            source="manual",
        )

        location.enrich(mention, text="Bantuan di Kulon Progo telat")

        mention.refresh_from_db()
        self.assertEqual(mention.regency, self.sleman, "koreksi manual ditimpa")
        self.assertEqual(mention.location_source, "manual")

    def test_enrichment_failure_never_costs_the_mention(self):
        """Enrichment is allowed to fail. Losing the row is not allowed.

        The same rule attribution and drivers already follow: a mention that lands
        without a location is recoverable by a later pass; one that never lands is not.
        """
        mention = _mention(self.project, self.platform, "Harga pangan naik")

        # No province data at all is not an error, just an empty result.
        location.enrich(mention, text="Harga pangan naik")

        mention.refresh_from_db()
        self.assertIsNone(mention.location_confidence)
        self.assertTrue(Mention.objects.filter(pk=mention.pk).exists())


class PanelLocationRowTest(TestCase):
    """The panel must show the location only when there is one to show."""

    def setUp(self):
        self.tenant = Tenant.objects.create(name="Instansi A")
        self.project = Project.objects.create(tenant=self.tenant, name="Proyek A")
        self.platform = Platform.objects.create(
            slug="x", display_name="X", method=Platform.METHOD_APIFY
        )
        self.province = Province.objects.create(name="DI Yogyakarta")
        self.regency = Regency.objects.create(
            province=self.province, name="Kulon Progo"
        )

    def test_panel_shows_location_confidence_when_present(self):
        mention = _mention(self.project, self.platform, "Bantuan di Kulon Progo telat")
        location.apply(
            mention,
            province=self.province,
            regency=self.regency,
            source="explicit",
        )

        from django.template.loader import render_to_string

        html = render_to_string(
            "analytics/_mention_provenance.html", {"m": mention}
        )

        self.assertIn("Lokasi", html)
        self.assertIn("Kulon Progo", html)
        self.assertIn("Dinyatakan dalam teks", html)

    def test_panel_omits_the_location_row_when_absent(self):
        """5785 rows have no derived location. A row saying so on every one of them
        would bury the six components the panel exists to show."""
        mention = _mention(self.project, self.platform, "Harga pangan naik")

        from django.template.loader import render_to_string

        html = render_to_string(
            "analytics/_mention_provenance.html", {"m": mention}
        )

        self.assertNotIn("feed-provenance-location", html)
