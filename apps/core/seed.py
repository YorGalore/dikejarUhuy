from django.contrib.auth import get_user_model

from .models import AnalystProfile, Platform, Province, Regency, Project, Tenant
from .permissions import seed_permission_matrix

DEMO_USERNAME = "dewi.anjani"
DEMO_PASSWORD = "demo12345"

PLATFORMS = [
    ("x", "X (Twitter)", "#0B1F33", Platform.METHOD_APIFY, Platform.CHANNEL_SOCIAL),
    ("instagram", "Instagram", "#DD2A7B", Platform.METHOD_APIFY, Platform.CHANNEL_SOCIAL),
    ("tiktok", "TikTok", "#0B1F33", Platform.METHOD_APIFY, Platform.CHANNEL_SOCIAL),
    ("youtube", "YouTube", "#FF0000", Platform.METHOD_APIFY, Platform.CHANNEL_SOCIAL),
    ("facebook", "Facebook", "#0866FF", Platform.METHOD_APIFY, Platform.CHANNEL_SOCIAL),
    ("berita", "Berita Daring", "#0E7C86", Platform.METHOD_INTERNAL, Platform.CHANNEL_NEWS),
    ("forum", "Forum/Blog", "#7C8A99", Platform.METHOD_INTERNAL, Platform.CHANNEL_OTHER),
]

PROVINCES = [
    ("DKI Jakarta", 9_000_000, ["Jakarta", "DKI"]),
    ("Jawa Barat", 11_000_000, ["Jabar"]),
    ("Jawa Tengah", 8_500_000, ["Jateng"]),
    ("Jawa Timur", 9_800_000, ["Jatim"]),
    ("Banten", 3_200_000, []),
    ("Sumatera Utara", 3_600_000, ["Sumut"]),
    ("Sulawesi Selatan", 2_500_000, ["Sulsel"]),
    ("Kalimantan Timur", 1_900_000, ["Kaltim"]),
    ("Maluku", 420_000, []),
    ("Papua", 690_000, []),
    ("Sulawesi Tengah", 780_000, ["Sulteng"]),
    ("Nusa Tenggara Timur", 810_000, ["NTT"]),
    ("DI Yogyakarta", 2_800_000, ["DIY", "Yogyakarta", "Jogja", "Yogya"]),
]

# Aliases are what people actually type. "KP" for Kulon Progo is a convention the
# tenant knows; no rule in `analytics.location` could derive it, which is why the
# column exists instead of a constant in the matcher.
REGENCIES = {
    "Maluku": {
        "Kota Ambon": ["Ambon"],
        "Maluku Tengah": ["Malteng"],
        "Kota Tual": ["Tual"],
        "Buru": [],
        "Seram Bagian Barat": ["Seram Barat"],
    },
    "Papua": {
        "Kota Jayapura": ["Jayapura Kota"],
        "Jayapura": [],
        "Mimika": [],
        "Nabire": [],
    },
    "DI Yogyakarta": {
        "Kulon Progo": ["KP", "Kulonprogo"],
        "Bantul": [],
        "Gunungkidul": ["Gunung Kidul"],
        "Sleman": [],
        "Kota Yogyakarta": ["Kota Jogja", "Yogyakarta Kota"],
    },
}


def seed_core():
    tenant, _ = Tenant.objects.get_or_create(name="Kemenko PMK")
    project, _ = Project.objects.get_or_create(tenant=tenant, name="Program Pangan Rakyat")

    for slug, display_name, brand_color, method, channel_type in PLATFORMS:
        Platform.objects.update_or_create(
            slug=slug,
            defaults={
                "display_name": display_name,
                "brand_color": brand_color,
                "method": method,
                "channel_type": channel_type,
            },
        )

    for name, population_online, aliases in PROVINCES:
        province, _ = Province.objects.get_or_create(
            name=name, defaults={"population_online": population_online}
        )
        if aliases and not province.aliases:
            province.aliases = aliases
            province.save(update_fields=["aliases"])
        for regency_name, regency_aliases in REGENCIES.get(name, {}).items():
            regency, _ = Regency.objects.get_or_create(
                province=province, name=regency_name
            )
            if regency_aliases and not regency.aliases:
                regency.aliases = regency_aliases
                regency.save(update_fields=["aliases"])

    User = get_user_model()
    demo_user, created = User.objects.get_or_create(
        username=DEMO_USERNAME,
        defaults={"first_name": "Dewi", "last_name": "Anjani", "is_staff": True},
    )
    if created:
        demo_user.set_password(DEMO_PASSWORD)
        demo_user.save()
    AnalystProfile.objects.update_or_create(
        user=demo_user,
        defaults={
            "tenant": tenant,
            "role_label": "Analis Humas",
            # Structured role governs page access (FR-1A). The single demo user is
            # a Platform Super Admin so every screen — including the reserved
            # Dev/Ops runtime settings — is reachable in the demo.
            # Political-monitoring access is NOT granted here: it is a separate,
            # compliance-approved grant recorded in governance (FR-29.1).
            "role": AnalystProfile.ROLE_SUPER_ADMIN,
        },
    )
    seed_permission_matrix()
    return tenant, project
