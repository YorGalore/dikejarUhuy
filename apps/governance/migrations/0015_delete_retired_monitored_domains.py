"""Delete MonitoredDomain rows for portals retired in issue #6.

A database seeded before www.bisnis.com was retired still holds its row. Because
`run_news_collection` scans every non-inactive domain, that leftover row kept
producing a failed CollectionRun on every cycle even after the portal was removed
from the registry. This migration removes the stale row so an existing database
stops scanning a source that answers 403.

The retired list is a literal, not imported from `demo_kulon_progo.RETIRED_DOMAINS`:
a migration must describe the state at this point in history, and importing live
code would let a later edit silently change what this migration does.
"""

from django.db import migrations

# Portals dropped on purpose because they answer 403 to the crawler (#6). Keep this
# in sync with `RETIRED_DOMAINS` at the moment this migration was written.
RETIRED_DOMAINS = ("www.bisnis.com",)


def delete_retired_domains(apps, schema_editor):
    MonitoredDomain = apps.get_model("governance", "MonitoredDomain")
    MonitoredDomain.objects.filter(domain__in=RETIRED_DOMAINS).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("governance", "0014_scheduledjob_lease"),
    ]

    operations = [
        # Reverse is deliberately a noop: re-creating a retired 403 source on rollback
        # would put back the exact row this migration exists to remove. Migrating back
        # should not resurrect a known-broken source.
        migrations.RunPython(delete_retired_domains, migrations.RunPython.noop),
    ]
