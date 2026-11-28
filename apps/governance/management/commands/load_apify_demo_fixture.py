"""Load the Apify demo fixture through the real ingestion path (issue #9).

Usage:
    python manage.py load_apify_demo_fixture [--project-id ID]

Only the network boundary is skipped. Each Apify-shaped item goes through
`apify_crawler.extract_platform_content` (the same normalization a real collection
uses) and then `ingestion.ingest_items` (the same writer). The resulting rows carry
`collector='apify-demo-fixture'`, so they are visibly demo data in the evidence panel
and can never be mistaken for a real collection.
"""
from django.core.management.base import BaseCommand

from apps.analytics.models import Mention
from apps.core.models import Platform, Project
from apps.governance import apify_crawler, ingestion
from apps.governance.apify_demo_fixture import DEMO_APIFY_ITEMS, DEMO_COLLECTOR

DEMO_PLATFORM_SLUG = "x"


class Command(BaseCommand):
    help = "Load the Apify demo fixture through the real ingestion path, clearly marked as demo."

    def add_arguments(self, parser):
        parser.add_argument("--project-id", type=int, default=None)

    def handle(self, *args, **options):
        project = (
            Project.objects.filter(id=options["project_id"]).first()
            if options["project_id"]
            else Project.objects.first()
        )
        if project is None:
            self.stderr.write("Tidak ada proyek. Jalankan seed_demo_data dulu.")
            return

        platform, _ = Platform.objects.get_or_create(
            slug=DEMO_PLATFORM_SLUG,
            defaults={
                "display_name": "X (Twitter)",
                "method": Platform.METHOD_APIFY,
            },
        )

        # Normalize exactly as a real collection would, minus the network call.
        normalized = []
        for item in DEMO_APIFY_ITEMS:
            record = apify_crawler.extract_platform_content(platform.slug, item)
            if record is None:
                continue
            record["platform"] = platform
            record["matched_keyword"] = "pangan"
            # The provider's own item rides along as the raw payload (F-02), exactly
            # as `apify_crawler.collect` does after a real fetch.
            record["_raw"] = item
            normalized.append(record)

        summary = ingestion.ingest_items(project, platform, normalized)

        # `ingest_items` stamps `collector = platform.method` ("apify"). Relabel the
        # rows this fixture produced so they are unmistakably demo data. Scoping by
        # project + the exact source URLs just ingested keeps real rows untouched.
        urls = [r["url"] for r in normalized]
        marked = Mention.objects.filter(
            project=project, source_url__in=urls
        ).update(collector=DEMO_COLLECTOR)

        self.stdout.write(
            self.style.SUCCESS(
                f"Fixture demo dimuat ke proyek '{project.name}': "
                f"{summary.get('created', 0)} baru, "
                f"{summary.get('duplicates', 0)} duplikat, "
                f"{marked} baris ditandai '{DEMO_COLLECTOR}'."
            )
        )
