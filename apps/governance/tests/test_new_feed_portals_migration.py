"""The #7 migration must add the six portals to the right project, once, and be able
to take them back out.

A data migration fails quietly in three ways tests never notice: it adds nothing (a
filter that matches no project), it adds them to the wrong tenant (a filter that is too
wide), or it duplicates rows when `migrate` runs twice. All three are pinned here.
"""
import importlib

from django.apps import apps as django_apps
from django.test import TestCase

from apps.core.models import Project, Tenant
from apps.governance.models import MonitoredDomain

NEW_DOMAINS = (
    "setwan.kulonprogokab.go.id",
    "dinkes.kulonprogokab.go.id",
    "pendidikan.kulonprogokab.go.id",
    "pertanian.kulonprogokab.go.id",
    "dishub.kulonprogokab.go.id",
    "dprd-diy.jogjaprov.go.id",
)


def _migration():
    return importlib.import_module(
        "apps.governance.migrations.0016_add_new_feed_portals"
    )


class AddNewFeedPortalsMigrationTest(TestCase):
    def setUp(self):
        kulon_progo = Tenant.objects.create(name="Kabupaten Kulon Progo")
        self.project = Project.objects.create(
            tenant=kulon_progo, name="Monitoring Media Pemkab Kulon Progo"
        )
        # The marker row a database seeded before #7 already holds.
        MonitoredDomain.objects.create(
            project=self.project,
            domain="kominfo.kulonprogokab.go.id",
            adapter="portal-listing",
            status=MonitoredDomain.STATUS_ACTIVE,
            feed_url="https://kominfo.kulonprogokab.go.id/publikasi/berita",
        )

        kemenko = Tenant.objects.create(name="Kemenko PMK")
        self.other_project = Project.objects.create(
            tenant=kemenko, name="Monitoring Isu Nasional"
        )
        MonitoredDomain.objects.create(
            project=self.other_project,
            domain="www.kompas.com",
            adapter="portal-listing",
            status=MonitoredDomain.STATUS_ACTIVE,
            feed_url="https://www.kompas.com/",
        )

    def test_the_six_portals_are_added_to_the_kulon_progo_project(self):
        _migration().add_new_portals(django_apps, None)

        rows = MonitoredDomain.objects.filter(project=self.project, domain__in=NEW_DOMAINS)
        self.assertEqual(rows.count(), len(NEW_DOMAINS))
        for row in rows:
            self.assertEqual(row.adapter, "portal-rss")
            self.assertTrue(row.feed_url.startswith("https://"))
            self.assertEqual(row.status, MonitoredDomain.STATUS_ACTIVE)

    def test_another_tenant_does_not_receive_kulon_progo_portals(self):
        _migration().add_new_portals(django_apps, None)

        self.assertFalse(
            MonitoredDomain.objects.filter(
                project=self.other_project, domain__in=NEW_DOMAINS
            ).exists()
        )
        # Positive control: the other project's own domain is untouched.
        self.assertTrue(
            MonitoredDomain.objects.filter(
                project=self.other_project, domain="www.kompas.com"
            ).exists()
        )

    def test_running_twice_does_not_duplicate_rows(self):
        migration = _migration()
        migration.add_new_portals(django_apps, None)
        migration.add_new_portals(django_apps, None)

        self.assertEqual(
            MonitoredDomain.objects.filter(
                project=self.project, domain__in=NEW_DOMAINS
            ).count(),
            len(NEW_DOMAINS),
        )

    def test_reverse_removes_the_six_and_nothing_else(self):
        migration = _migration()
        migration.add_new_portals(django_apps, None)

        migration.remove_new_portals(django_apps, None)

        self.assertFalse(
            MonitoredDomain.objects.filter(domain__in=NEW_DOMAINS).exists()
        )
        # The marker row and the other tenant's domain must survive the rollback.
        self.assertTrue(
            MonitoredDomain.objects.filter(
                project=self.project, domain="kominfo.kulonprogokab.go.id"
            ).exists()
        )
        self.assertTrue(
            MonitoredDomain.objects.filter(
                project=self.other_project, domain="www.kompas.com"
            ).exists()
        )
