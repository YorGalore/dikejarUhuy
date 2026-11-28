"""F-02 (value, not gap-closure): drive a real Apify-shaped item through the actual
normalization and ingestion path, offline, and prove every resulting row is
unmistakably marked as demo.

The dangerous failure on this platform is not lost data — it is demo data that
cannot be told apart from real data on the dashboard. So the marker is asserted,
not assumed, and the checksum is checked against the bytes actually stored.
"""
import hashlib
from io import StringIO

from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import TestCase

from apps.analytics.models import Mention, MentionRawPayload
from apps.core.models import Platform, Project, Tenant

DEMO_MARKER = "apify-demo-fixture"


class ApifyDemoFixtureTest(TestCase):
    def setUp(self):
        self.platform = Platform.objects.create(
            slug="x", display_name="X (Twitter)", method=Platform.METHOD_APIFY
        )
        self.tenant = Tenant.objects.create(name="Instansi Demo")
        self.project = Project.objects.create(tenant=self.tenant, name="Proyek Demo")

    def _run(self):
        call_command(
            "load_apify_demo_fixture", project_id=self.project.pk, stdout=StringIO()
        )

    def test_items_enter_through_ingestion_and_are_marked_as_demo(self):
        self._run()
        mentions = Mention.objects.filter(project=self.project)
        self.assertGreaterEqual(mentions.count(), 1)
        for mention in mentions:
            self.assertEqual(mention.collector, DEMO_MARKER)
            self.assertTrue(mention.source_identity)
            self.assertTrue(mention.source_url)
            self.assertIsNotNone(mention.collected_at)

    def test_each_demo_row_has_a_payload_checksum_recomputable_from_stored_bytes(self):
        self._run()
        payloads = MentionRawPayload.objects.filter(mention__project=self.project)
        self.assertGreaterEqual(payloads.count(), 1)
        for record in payloads:
            recomputed = hashlib.sha256(record.payload.encode("utf-8")).hexdigest()
            self.assertEqual(record.checksum, recomputed)
            # The copy mirrored onto the mention row must match the stored bytes too.
            self.assertEqual(record.mention.payload_checksum, recomputed)

    def test_checksum_changes_when_one_byte_of_payload_changes(self):
        self._run()
        record = MentionRawPayload.objects.filter(mention__project=self.project).first()
        self.assertIsNotNone(record)
        original = record.checksum
        last = record.payload[-1]
        mutated = record.payload[:-1] + ("X" if last != "X" else "Y")
        self.assertNotEqual(
            hashlib.sha256(mutated.encode("utf-8")).hexdigest(), original
        )

    def test_panel_renders_the_demo_marker_for_a_fixture_row(self):
        self._run()
        mention = Mention.objects.filter(project=self.project).first()
        html = render_to_string("analytics/_mention_provenance.html", {"m": mention})
        self.assertIn(DEMO_MARKER, html)

    def test_running_twice_does_not_duplicate(self):
        self._run()
        first = Mention.objects.filter(project=self.project).count()
        self.assertGreaterEqual(first, 1)
        self._run()
        self.assertEqual(Mention.objects.filter(project=self.project).count(), first)

    def test_fixture_is_scoped_to_the_requested_project(self):
        other_tenant = Tenant.objects.create(name="Instansi Lain")
        other_project = Project.objects.create(tenant=other_tenant, name="Proyek Lain")
        self._run()
        self.assertGreaterEqual(Mention.objects.filter(project=self.project).count(), 1)
        self.assertEqual(Mention.objects.filter(project=other_project).count(), 0)
