"""Raw payload storage and its mirrored checksum (F-02, §3.5).

No data migration here, and that is deliberate rather than an omission. Every mention
written before `0026` was stored without its source bytes; those bytes are gone, so
there is nothing to backfill. Fabricating a payload from the stored snippet would
produce a checksum that verifies perfectly and proves nothing — the exact failure this
feature exists to prevent.

The honest state for the pre-`0026` corpus is therefore:

    MentionRawPayload rows   : 0
    Mention.payload_checksum : ''   (for all 5.785 rows)

and the evidence panel says "Belum dihitung" for those rows, which is true.

Payloads accumulate from the first collection after this migration. Both ingestion
paths call `analytics.payloads.store_payload`, which writes the row and mirrors the
checksum onto `Mention` in one step.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("analytics", "0025_mention_provenance_and_project_identity"),
    ]

    operations = [
        # The mirror column. `''` rather than NULL: an empty string reads as "no payload
        # captured", and there is no third state to distinguish. NULL would add a
        # second way to spell the same thing and force every reader to handle both.
        migrations.AddField(
            model_name="mention",
            name="payload_checksum",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.CreateModel(
            name="MentionRawPayload",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("payload", models.TextField()),
                ("checksum", models.CharField(max_length=64)),
                ("byte_size", models.PositiveIntegerField(default=0)),
                ("captured_at", models.DateTimeField()),
                (
                    "mention",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="raw_payload",
                        to="analytics.mention",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["captured_at"], name="analytics_m_capture_2f17c1_idx"
                    )
                ],
            },
        ),
    ]
