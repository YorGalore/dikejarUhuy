"""The cleanup migration for #6 must actually delete the retired portal row, and
only that row.

A data migration is easy to get wrong in a way tests never notice: it can delete
nothing (wrong filter) or delete too much (missing the domain filter). This pins
both directions — the retired domain is gone, a live one survives.
"""
import importlib

from django.apps import apps as django_apps
from django.test import TestCase

from apps.core.models import Project, Tenant
from apps.governance.models import MonitoredDomain


def _cleanup():
    module = importlib.import_module(
        "apps.governance.migrations.0015_delete_retired_monitored_domains"
    )
    return module.delete_retired_domains


class RetiredDomainCleanupMigrationTest(TestCase):
    def setUp(self):
        tenant = Tenant.objects.create(name="Instansi Uji")
        self.project = Project.objects.create(tenant=tenant, name="Proyek Uji")

    def test_the_retired_domain_row_is_deleted(self):
        MonitoredDomain.objects.create(
            project=self.project,
            domain="www.bisnis.com",
            adapter="portal-listing",
            status=MonitoredDomain.STATUS_NEEDS_REVIEW,
            feed_url="https://www.bisnis.com/",
        )

        _cleanup()(django_apps, None)

        self.assertFalse(
            MonitoredDomain.objects.filter(domain="www.bisnis.com").exists()
        )

    def test_a_live_domain_row_survives(self):
        MonitoredDomain.objects.create(
            project=self.project,
            domain="espos.id",
            adapter="portal-listing",
            status=MonitoredDomain.STATUS_ACTIVE,
            feed_url="https://espos.id/",
        )

        _cleanup()(django_apps, None)

        self.assertTrue(MonitoredDomain.objects.filter(domain="espos.id").exists())
