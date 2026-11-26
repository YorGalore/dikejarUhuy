# F-06 — lease fields on ScheduledJob.
#
# Additive and nullable: no row is rewritten, no data migration is needed, and the
# reverse is a plain column drop. Both columns start empty for every existing job,
# which reads as "nobody holds this" — the correct interpretation, because no
# scheduler has ever written a lease.
#
# `leased_until` is indexed because `due_jobs` filters on it on every scheduler tick.
# Without the index, the lease check turns each tick into a table scan of every
# scheduled job on the platform, once per job in the candidate list.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("governance", "0013_alter_scheduledjob_job_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="scheduledjob",
            name="leased_until",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="scheduledjob",
            name="leased_by",
            field=models.CharField(blank=True, max_length=100),
        ),
    ]
