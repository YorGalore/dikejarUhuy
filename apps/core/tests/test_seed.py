from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.models import AnalystProfile, Platform, Province, Regency
from apps.core.seed import seed_core


class SeedCoreTest(TestCase):
    def test_seed_core_creates_reference_data(self):
        tenant, project = seed_core()
        self.assertEqual(tenant.name, "Kemenko PMK")
        self.assertEqual(project.tenant, tenant)
        self.assertEqual(Platform.objects.count(), 7)
        self.assertGreaterEqual(Province.objects.count(), 10)
        self.assertTrue(Regency.objects.filter(province__name="Maluku").exists())
        demo_user = get_user_model().objects.get(username="dewi.anjani")
        profile = AnalystProfile.objects.get(user=demo_user)
        # Political monitoring is a separate, compliance-approved grant recorded in
        # governance (FR-29.1) — seeding core alone must not confer it.
        self.assertFalse(profile.has_political_monitoring_permission)

    def test_seed_core_is_idempotent(self):
        seed_core()
        seed_core()
        self.assertEqual(Platform.objects.count(), 7)

    def test_seed_core_carries_the_aliases_people_actually_type(self):
        """`DIY` is not derivable from `DI Yogyakarta`, so the seeder has to carry it.

        Without this, location derivation misses the province the whole demo corpus is
        about, because no post ever spells out "DI Yogyakarta".
        """
        seed_core()

        yogyakarta = Province.objects.get(name="DI Yogyakarta")
        self.assertIn("DIY", yogyakarta.aliases)
        self.assertIn("Jogja", yogyakarta.aliases)

        kulon_progo = Regency.objects.get(name="Kulon Progo")
        self.assertIn("KP", kulon_progo.aliases)

    def test_seed_core_does_not_overwrite_aliases_an_admin_edited(self):
        """Aliases are tenant data. Re-running the seeder must not undo an edit.

        Same rule the rest of the seed follows: it fills gaps, it does not restate
        what somebody deliberately changed.
        """
        seed_core()
        province = Province.objects.get(name="DI Yogyakarta")
        province.aliases = ["DIY", "Jogjakarta"]
        province.save(update_fields=["aliases"])

        seed_core()

        province.refresh_from_db()
        self.assertEqual(province.aliases, ["DIY", "Jogjakarta"])
