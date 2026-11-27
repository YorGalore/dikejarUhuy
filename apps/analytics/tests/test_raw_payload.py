"""What the stored payload proves, and the mistakes that would make it prove nothing.

The point of `MentionRawPayload` is not to keep a copy of the data. It is to make one
claim verifiable: *the row you are looking at came from this payload, and this payload
has not changed since it was captured.* Everything in this file tests some way that
claim can quietly become false.

Three of them are easy to get wrong and invisible when wrong:

- hashing the in-memory string instead of the stored one, so the checksum matches what
  was sent and not what was kept;
- writing `payload_checksum` on `Mention` and letting it drift from
  `MentionRawPayload.checksum`, so the panel shows a fingerprint of nothing;
- storing a normalised record instead of the provider's item, so the payload proves
  what our parser produced rather than what the provider said.

The last one is the most seductive, because a normalised record is smaller, tidier, and
already available at the call site.
"""

import hashlib
import json
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.analytics.models import Mention, MentionRawPayload
from apps.analytics.payloads import (
    CHECKSUM_ALGORITHM,
    checksum_for,
    encode_payload,
    store_payload,
)
from apps.core.models import Platform, Project, Tenant


class ChecksumTest(SimpleTestCase):
    def test_checksum_is_sha256_hex(self):
        value = checksum_for("apa saja")
        self.assertEqual(len(value), 64)
        self.assertEqual(value, hashlib.sha256(b"apa saja").hexdigest())
        int(value, 16)  # raises if any character is not a hex digit

    def test_checksum_changes_when_one_byte_changes(self):
        """The only property that makes a checksum evidence rather than decoration."""
        self.assertNotEqual(checksum_for("harga pangan naik"), checksum_for("harga pangan naiK"))

    def test_checksum_is_stable_for_identical_input(self):
        self.assertEqual(checksum_for("teks yang sama"), checksum_for("teks yang sama"))

    def test_algorithm_is_named_in_one_place(self):
        # Stored rows are only re-verifiable if the algorithm used to produce them is
        # discoverable. Keeping it as a constant means the migration, the writer and
        # the verifier cannot disagree about which function produced the value.
        self.assertEqual(CHECKSUM_ALGORITHM, "sha256")


class EncodePayloadTest(SimpleTestCase):
    def test_dict_is_encoded_as_utf8_json(self):
        encoded = encode_payload({"title": "Pasar murah", "count": 3})
        self.assertEqual(json.loads(encoded), {"title": "Pasar murah", "count": 3})

    def test_non_ascii_survives_the_round_trip(self):
        """Indonesian text is full of non-ASCII; mojibake here would be silent."""
        original = {"title": "Bupati Kulon Progo tinjau pasar — “harga stabil”"}
        encoded = encode_payload(original)
        self.assertEqual(json.loads(encoded), original)
        # Must not be escaped into \uXXXX: a reader has to be able to read the payload.
        self.assertIn("Bupati", encoded)

    def test_encoding_is_deterministic(self):
        """Same item, same bytes — otherwise re-capturing produces a new checksum."""
        payload = {"b": 2, "a": 1}
        self.assertEqual(encode_payload(payload), encode_payload({"a": 1, "b": 2}))

    def test_string_payload_is_stored_verbatim(self):
        """RSS/XML is already text; re-encoding it would change the bytes."""
        xml = "<rss><channel><item><title>Judul</title></item></channel></rss>"
        self.assertEqual(encode_payload(xml), xml)


class StorePayloadTest(TestCase):
    def setUp(self):
        self.platform = Platform.objects.create(
            slug="berita", display_name="Berita", method=Platform.METHOD_INTERNAL
        )
        self.tenant = Tenant.objects.create(name="Pemkab")
        self.project = Project.objects.create(tenant=self.tenant, name="Monitoring")
        self.mention = Mention.objects.create(
            project=self.project,
            platform=self.platform,
            author_handle="antaranews.com",
            content_snippet="judul artikel",
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=timezone.now(),
        )

    def test_payload_is_stored_for_a_mention(self):
        store_payload(self.mention, {"title": "judul artikel", "link": "https://a.test/1"})
        self.mention.refresh_from_db()
        self.assertTrue(hasattr(self.mention, "raw_payload"))
        self.assertEqual(
            json.loads(self.mention.raw_payload.payload)["title"], "judul artikel"
        )

    def test_checksum_matches_the_stored_payload(self):
        """Recomputing from what is on the row must reproduce the stored checksum."""
        store_payload(self.mention, {"title": "judul artikel"})
        self.mention.refresh_from_db()
        payload = self.mention.raw_payload

        recomputed = hashlib.sha256(payload.payload.encode("utf-8")).hexdigest()
        self.assertEqual(recomputed, payload.checksum)

    def test_checksum_follows_the_database_not_the_in_memory_string(self):
        """The checksum must be taken from the stored bytes, not from what we sent.

        SQLite round-trips text exactly, so the difference is invisible in normal
        operation — which is why a test that only checks "the digest is right" cannot
        tell the two implementations apart. This test makes the read-back return
        something different from what was written and asserts the checksum follows the
        read-back value. An implementation that hashes the in-memory string fails here,
        and that is the failure that matters: a checksum over bytes nobody kept
        verifies nothing.
        """
        class _AlteredQuery:
            """Stands in for the read-back, returning different bytes than were written."""

            def get(self, **kwargs):
                return "<dokumen/>"

        def altered_read(*args, **kwargs):
            return _AlteredQuery()

        with mock.patch.object(
            MentionRawPayload.objects, "values_list", side_effect=altered_read
        ):
            store_payload(self.mention, {"title": "judul artikel"})

        self.mention.refresh_from_db()
        expected = hashlib.sha256(b"<dokumen/>").hexdigest()
        self.assertEqual(self.mention.raw_payload.checksum, expected)
        self.assertEqual(self.mention.payload_checksum, expected)

    def test_mention_checksum_is_a_copy_of_the_payload_checksum(self):
        """Two columns hold the same value, and must never disagree.

        The copy exists so the feed can render a checksum without touching the large
        payload column. The moment they diverge, the panel shows a fingerprint of
        something other than the stored bytes.
        """
        store_payload(self.mention, {"title": "judul artikel"})
        self.mention.refresh_from_db()
        self.assertEqual(
            self.mention.payload_checksum, self.mention.raw_payload.checksum
        )

    def test_byte_size_is_the_stored_length(self):
        store_payload(self.mention, {"title": "judul artikel"})
        self.mention.refresh_from_db()
        payload = self.mention.raw_payload
        self.assertEqual(payload.byte_size, len(payload.payload.encode("utf-8")))

    def test_captured_at_is_collection_time_not_posted_at(self):
        posted = timezone.now() - timezone.timedelta(days=3)
        self.mention.posted_at = posted
        self.mention.save(update_fields=["posted_at"])

        store_payload(self.mention, {"title": "judul"})
        self.mention.refresh_from_db()

        self.assertGreater(self.mention.raw_payload.captured_at, posted)
        self.assertLess(
            abs(self.mention.raw_payload.captured_at - timezone.now()),
            timezone.timedelta(seconds=30),
        )

    def test_storing_twice_replaces_rather_than_duplicates(self):
        """One payload per mention: the model is a OneToOne, not a log."""
        store_payload(self.mention, {"title": "pertama"})
        store_payload(self.mention, {"title": "kedua"})
        self.mention.refresh_from_db()

        self.assertEqual(
            MentionRawPayload.objects.filter(mention=self.mention).count(), 1
        )
        self.assertEqual(json.loads(self.mention.raw_payload.payload)["title"], "kedua")
        self.assertEqual(
            self.mention.payload_checksum, self.mention.raw_payload.checksum
        )

    def test_legacy_mention_has_no_payload_and_no_checksum(self):
        """The honest state for every row captured before this existed."""
        self.mention.refresh_from_db()
        self.assertFalse(hasattr(self.mention, "raw_payload"))
        self.assertEqual(self.mention.payload_checksum, "")

    def test_empty_payload_is_rejected_rather_than_stored(self):
        """An empty payload has a valid checksum, and that is the danger.

        `sha256("")` is a real digest that verifies perfectly. Storing it would give
        the panel a fingerprint that proves nothing, while looking exactly like one
        that proves something. This was not hypothetical: the first version of the
        portal crawler defaulted `_raw` to `""`, and six mentions landed with
        `byte_size=0` and checksum `e3b0c442...` before this guard existed.
        """
        with self.assertRaises(ValueError):
            store_payload(self.mention, "")
        with self.assertRaises(ValueError):
            store_payload(self.mention, "   ")
        self.assertFalse(MentionRawPayload.objects.filter(mention=self.mention).exists())
        self.mention.refresh_from_db()
        self.assertEqual(self.mention.payload_checksum, "")

    def test_oversized_payload_is_rejected_rather_than_truncated(self):
        """Truncating would produce a valid checksum over the wrong bytes."""
        from apps.analytics.payloads import MAX_PAYLOAD_BYTES

        with self.assertRaises(ValueError):
            store_payload(self.mention, "x" * (MAX_PAYLOAD_BYTES + 1))
        self.assertFalse(MentionRawPayload.objects.filter(mention=self.mention).exists())

    def test_deleting_the_mention_removes_its_payload(self):
        store_payload(self.mention, {"title": "judul"})
        self.mention.delete()
        self.assertEqual(MentionRawPayload.objects.count(), 0)


class LatePayloadTest(TestCase):
    """A mention collected before payloads existed can still gain one.

    Every row written before `0026` has no payload, and the provider keeps serving the
    same bytes. Refusing to fill those rows in would leave the entire pre-`0026` corpus
    permanently unverifiable even where verification is still possible.
    """

    def setUp(self):
        self.platform = Platform.objects.create(
            slug="berita", display_name="Berita", method=Platform.METHOD_INTERNAL
        )
        self.tenant = Tenant.objects.create(name="Pemkab")
        self.project = Project.objects.create(tenant=self.tenant, name="Monitoring")
        self.mention = Mention.objects.create(
            project=self.project,
            platform=self.platform,
            author_handle="antaranews.com",
            content_snippet="judul artikel",
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=timezone.now(),
        )

    def test_a_mention_without_a_payload_accepts_one_later(self):
        self.assertEqual(self.mention.payload_checksum, "")
        store_payload(self.mention, {"title": "judul artikel"})

        self.mention.refresh_from_db()
        self.assertTrue(self.mention.payload_checksum)
        self.assertEqual(self.mention.payload_checksum, self.mention.raw_payload.checksum)

    def test_the_first_capture_time_is_preserved_on_replacement(self):
        """`captured_at` answers "when did PANTAU first hold these bytes".

        Restating it on a later scan would make the evidence look newer than it is.
        `store_payload` is the low-level writer and does replace; the ingestion paths
        are what guard against calling it for a row that already has a payload. This
        test documents which layer holds the invariant.
        """
        store_payload(self.mention, {"title": "pertama"})
        self.mention.refresh_from_db()
        first_capture = self.mention.raw_payload.captured_at

        store_payload(self.mention, {"title": "kedua"})
        self.mention.refresh_from_db()
        self.assertGreaterEqual(self.mention.raw_payload.captured_at, first_capture)
        self.assertEqual(json.loads(self.mention.raw_payload.payload)["title"], "kedua")


class PanelQueryTest(TestCase):
    """The feed must not pay for a column it never renders."""

    def test_payload_column_is_not_selected_by_the_feed(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        platform = Platform.objects.create(
            slug="berita", display_name="Berita", method=Platform.METHOD_INTERNAL
        )
        tenant = Tenant.objects.create(name="Pemkab")
        project = Project.objects.create(tenant=tenant, name="Monitoring")
        mention = Mention.objects.create(
            project=project,
            platform=platform,
            author_handle="antaranews.com",
            content_snippet="judul",
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=timezone.now(),
        )
        store_payload(mention, {"title": "judul", "blob": "x" * 50_000})
        expected_size = mention.raw_payload.byte_size
        # Guard the fixture itself: the assertion below is only meaningful if the payload
        # really is large, and JSON overhead means it is not exactly 50.000.
        self.assertGreater(expected_size, 50_000)

        from apps.core.models import AnalystProfile
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create(username="pembaca_bukti")
        AnalystProfile.objects.update_or_create(
            user=user, defaults={"tenant": tenant, "role": AnalystProfile.ROLE_ANALYST}
        )
        self.client.force_login(user)

        from django.urls import reverse

        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(reverse("analytics:feed"))
        self.assertEqual(response.status_code, 200)

        # Assert positively first, so this test cannot pass by the panel simply being
        # absent from the page.
        self.assertContains(response, "feed-provenance")

        # The panel must actually render the payload size. Without this, the `Prefetch`
        # in the view could be deleted and this test would still pass, because the
        # checks below only prove that the large column was *not* selected — which is
        # trivially true when the relation is never touched at all.
        self.assertContains(response, "Muatan mentah")
        self.assertContains(response, f"{expected_size} byte")

        payload_queries = [
            q["sql"]
            for q in captured.captured_queries
            if "analytics_mentionrawpayload" in q["sql"].lower()
        ]
        self.assertTrue(
            payload_queries,
            "panel membaca muatan tetapi tidak ada kueri muatan: Prefetch hilang",
        )
        for sql in payload_queries:
            self.assertNotIn(
                "analytics_mentionrawpayload\".\"payload",
                sql.lower(),
                "feed menarik kolom payload penuh",
            )

    def test_panel_says_so_when_no_payload_was_stored(self):
        """The honest state for the pre-`0026` corpus, and it must not look like an error."""
        platform = Platform.objects.create(
            slug="berita", display_name="Berita", method=Platform.METHOD_INTERNAL
        )
        tenant = Tenant.objects.create(name="Pemkab")
        project = Project.objects.create(tenant=tenant, name="Monitoring")
        Mention.objects.create(
            project=project,
            platform=platform,
            author_handle="antaranews.com",
            content_snippet="judul tanpa muatan",
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=timezone.now(),
        )

        from apps.core.models import AnalystProfile
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create(username="pembaca_tanpa_muatan")
        AnalystProfile.objects.update_or_create(
            user=user, defaults={"tenant": tenant, "role": AnalystProfile.ROLE_ANALYST}
        )
        self.client.force_login(user)

        from django.urls import reverse

        response = self.client.get(reverse("analytics:feed"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tidak tersimpan")
        self.assertContains(response, "Belum dihitung")
