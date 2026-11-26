"""The admin must not present a legacy flag as if it were a fact about the row.

`is_scraped` was shown in the default `Mention` listing because the model was
registered with no configuration at all. It is `FALSE` for every pre-0025 row and
no report reads it, but sitting in a table of real columns it reads as
"this mention was not collected" — which for 5.780 rows is false.

These tests pin the listing to the provenance fields that are actually
maintained. They are deliberately about the *configuration*, not about rendered
HTML: the risk is that someone re-registers the model plainly and the old column
comes back, and that is visible in `list_display` without a request.
"""

from django.contrib import admin
from django.test import TestCase

from apps.analytics.models import Mention


class MentionAdminProvenanceTest(TestCase):
    def setUp(self):
        self.model_admin = admin.site._registry[Mention]

    def test_listing_shows_provenance_fields(self):
        for field in ("collector", "collected_at"):
            self.assertIn(
                field,
                self.model_admin.list_display,
                msg=f"{field} is maintained and belongs in the listing",
            )

    def test_listing_does_not_show_is_scraped(self):
        """The column is not maintained; showing it invites a false reading."""
        self.assertNotIn("is_scraped", self.model_admin.list_display)

    def test_derived_columns_are_read_only(self):
        """`source_identity` is derived and `payload_checksum` is a copy.

        Editing either by hand would create a row whose identity no longer matches
        its content, or a checksum that no longer matches its payload — the two
        failures this feature exists to detect.
        """
        self.assertIn("source_identity", self.model_admin.readonly_fields)
        self.assertIn("payload_checksum", self.model_admin.readonly_fields)
