"""Add the six feed portals from #7 to databases that were seeded before it.

`DOMAINS` in the demo fixture only reaches a database that is reseeded. A database
seeded before #7 keeps its old domain list, and `run_news_collection` scans only the
rows that exist — so the six portals added in #7 would never be collected there, and
the issue's criteria ("five new domains active, each with `last_tested_at`") would be
true only on the machine that reseeded.

Scope
-----
Only the project that already monitors `kominfo.kulonprogokab.go.id`. That row exists
only in the Kulon Progo demo project, so the Kemenko project — a different tenant —
is left alone. Getting this wrong would put Kulon Progo OPD portals inside another
tenant's project.

Why literals and not `DOMAINS`
------------------------------
A migration describes the state at this point in history. Importing live code would
let a later edit to `DOMAINS` silently change what this migration does on a fresh
`migrate`.

Status
------
`active`, because each feed was opened and confirmed to answer 200 with valid RSS and
a permissive `robots.txt` on 11 Dec 2026. `last_tested_at` is deliberately left empty:
the first real scan fills it. Writing a timestamp here would claim a collection test
from this database that never happened, and that is exactly the kind of unearned
timestamp this product is built to avoid. A portal that stops answering is demoted to
`needs_review` by `run_scan` on its own.
"""

from django.db import migrations

# (domain, adapter, feed_url) — read from the Kulon Progo/DIY registry at this point.
NEW_PORTALS = (
    (
        "setwan.kulonprogokab.go.id",
        "portal-rss",
        "https://setwan.kulonprogokab.go.id/rss.xml",
    ),
    (
        "dinkes.kulonprogokab.go.id",
        "portal-rss",
        "https://dinkes.kulonprogokab.go.id/rss.xml",
    ),
    (
        "pendidikan.kulonprogokab.go.id",
        "portal-rss",
        "https://pendidikan.kulonprogokab.go.id/rss.xml",
    ),
    (
        "pertanian.kulonprogokab.go.id",
        "portal-rss",
        "https://pertanian.kulonprogokab.go.id/rss.xml",
    ),
    (
        "dishub.kulonprogokab.go.id",
        "portal-rss",
        "https://dishub.kulonprogokab.go.id/rss.xml",
    ),
    (
        "dprd-diy.jogjaprov.go.id",
        "portal-rss",
        "https://dprd-diy.jogjaprov.go.id/feed/",
    ),
)

# A domain that only the Kulon Progo demo project monitors. Used as the marker instead
# of a tenant or project name, which an operator may rename.
KULON_PROGO_MARKER = "kominfo.kulonprogokab.go.id"


def add_new_portals(apps, schema_editor):
    MonitoredDomain = apps.get_model("governance", "MonitoredDomain")
    projects = (
        MonitoredDomain.objects.filter(domain=KULON_PROGO_MARKER)
        .values_list("project_id", flat=True)
        .distinct()
    )
    for project_id in list(projects):
        for domain, adapter, feed_url in NEW_PORTALS:
            # `get_or_create` so a project that already has one of these rows — added by
            # hand from the settings screen before this migration existed — is not
            # duplicated or overwritten.
            MonitoredDomain.objects.get_or_create(
                project_id=project_id,
                domain=domain,
                defaults={
                    "adapter": adapter,
                    "status": "active",
                    "feed_url": feed_url,
                },
            )


def remove_new_portals(apps, schema_editor):
    """Reverse really deletes, and across every project.

    A rollback means the registry no longer knows these six portals, so `crawl()`
    would raise "belum ada adapter khusus" for any row left behind and write a failed
    `CollectionRun` on every cycle — the exact leak #6/#37 closed for www.bisnis.com.
    Leftover rows are therefore the worse outcome, and this reverses properly rather
    than becoming a noop.
    """
    MonitoredDomain = apps.get_model("governance", "MonitoredDomain")
    MonitoredDomain.objects.filter(
        domain__in=[domain for domain, _adapter, _feed in NEW_PORTALS]
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("governance", "0015_delete_retired_monitored_domains"),
    ]

    operations = [
        migrations.RunPython(add_new_portals, remove_new_portals),
    ]
