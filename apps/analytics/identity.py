"""Derived identity for a mention, shared by the backfill migration and ingestion.

Why this module exists
----------------------
`Mention.source_identity` answers one question: "is this the same mention we already
have?" Two code paths need the same answer — the `0025` backfill, which computes it
for rows that already exist, and the two ingestion paths, which compute it for rows
arriving now. If each wrote its own formula, they would drift, and the symptom would
not be an error: it would be duplicate rows appearing weeks later, for mentions that
were already in the database under a slightly different identity.

What this value is, and what it is not
--------------------------------------
For rows with an `external_id`, the value is the provider's identifier, prefixed so
the origin is readable from the value itself (`ext:tw-abc123`).

For rows without one, the value is a **derived** fingerprint over the row's own
columns (`hash:9f2c...`). It is fit for deduplication and nothing else. It must never
be presented as "the identity the platform gave us" — the platform never gave us one.
The `ext:` / `hash:` prefix exists so an auditor can tell the two apart without
consulting a lookup table.

Why these four inputs
---------------------
The formula reads **only columns that are stored on the row**, because the backfill
has no access to anything else. Each choice closes one way the two paths could
disagree:

- `author_handle`, not the `author` foreign key: the FK is nullable, and a row whose
  author could not be resolved would hash differently from the same row ingested
  later with the FK set.
- `content_snippet`, not the full `content`: ingestion holds the full text in memory
  (`ingestion.py` truncates to 500 characters when saving), so hashing the full text
  would produce a value the backfill could never reproduce.
- `posted_at` normalised to UTC: `USE_TZ` is on, and an aware datetime serialises
  differently depending on the zone attached to it.
- `platform_slug`, not a `Platform` instance: the migration may run before relation
  caches are usable, and a slug is stable across renames of the display name.
"""

import hashlib
from datetime import timezone as dt_timezone

__all__ = ["source_identity_for"]

# The hash is truncated to 32 hex characters (128 bits). Collision probability is
# negligible at any corpus size this product will see, and it keeps the value inside
# the column's 80-character budget with room for the prefix.
_HASH_LENGTH = 32


def source_identity_for(*, external_id, platform_slug, author_handle,
                        posted_at, content_snippet):
    """Return the stable dedup identity for one mention.

    Callers must pass the values **as stored on the row**, not as they arrived from
    the provider. Passing the pre-truncation content is the one mistake this function
    cannot detect and cannot recover from.
    """
    if external_id:
        return "ext:" + str(external_id)

    if posted_at is not None and posted_at.tzinfo is not None:
        posted_at = posted_at.astimezone(dt_timezone.utc)

    parts = [
        platform_slug or "",
        author_handle or "",
        posted_at.isoformat() if posted_at else "",
        content_snippet or "",
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return "hash:" + digest[:_HASH_LENGTH]
