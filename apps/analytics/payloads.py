"""Storing a mention's raw payload and the checksum that makes it evidence.

What this module is for
-----------------------
`MentionRawPayload` keeps the bytes the provider actually sent. On its own that is just
an archive. What turns it into evidence is the checksum: a value small enough to print
in a panel, that a reader can recompute from the stored bytes and compare.

That only works if the checksum is computed over **what is stored**, not over what was
in memory a moment earlier. The difference matters whenever encoding changes the bytes:
re-serialising JSON, normalising line endings, dropping a BOM. So `store_payload`
writes first, reads the row back, and hashes what came out of the database. It is
slower than hashing the string it already holds, and that is the point — the slower
version is the one that proves something.

Why the payload is encoded rather than stored as a Python object
---------------------------------------------------------------
A `dict` has no stable byte representation: key order, float formatting, and
`str()` versus `repr()` all vary. `encode_payload` fixes one representation so that
capturing the same item twice produces the same checksum. Without that, a re-capture
would look like tampering.
"""

import hashlib
import json

from django.utils import timezone

from .models import MentionRawPayload

__all__ = [
    "CHECKSUM_ALGORITHM",
    "checksum_for",
    "encode_payload",
    "store_payload",
]

# Named so the value stored in the database can be re-verified later by someone who
# did not write this code. If a second algorithm is ever added, old rows stay readable
# because this constant records what produced them.
CHECKSUM_ALGORITHM = "sha256"

# Ceiling on what is accepted for storage. A portal page is ~100 KB and an RSS item
# ~1.5 KB, so this only trips on something pathological — but a runaway response would
# otherwise be written to the database in full.
MAX_PAYLOAD_BYTES = 2_000_000


def encode_payload(payload):
    """Return the exact text that will be stored for `payload`.

    A `dict`/`list` becomes compact, sorted-key JSON so the same item always encodes to
    the same bytes. A `str` or `bytes` is passed through: RSS and XML are already the
    provider's own bytes, and re-encoding them would change what we claim to have kept.
    """
    if isinstance(payload, (dict, list)):
        return json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
    if isinstance(payload, bytes):
        return payload.decode("utf-8", errors="replace")
    return str(payload)


def checksum_for(text):
    """SHA-256 hex digest of `text`, encoded as UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def store_payload(mention, payload):
    """Attach `payload` to `mention`, and mirror the checksum onto the mention row.

    Returns the `MentionRawPayload`. Raises `ValueError` if the encoded payload exceeds
    `MAX_PAYLOAD_BYTES`, rather than silently truncating it: a truncated payload with a
    valid checksum would be the worst possible outcome, because it looks verifiable.
    """
    text = encode_payload(payload)
    byte_size = len(text.encode("utf-8"))
    if not text.strip():
        # An empty payload has a perfectly valid SHA-256 — the digest of the empty
        # string — so a checksum alone would not reveal it. Storing it would give the
        # panel a fingerprint that verifies and proves nothing, which is worse than the
        # honest "Belum dihitung" it would otherwise show.
        raise ValueError("muatan mentah kosong; tidak disimpan")
    if byte_size > MAX_PAYLOAD_BYTES:
        raise ValueError(
            f"muatan mentah {byte_size} byte melebihi batas {MAX_PAYLOAD_BYTES}"
        )

    captured_at = timezone.now()
    record, _ = MentionRawPayload.objects.update_or_create(
        mention=mention,
        defaults={
            "payload": text,
            "byte_size": byte_size,
            "captured_at": captured_at,
            # Placeholder, replaced below with the digest of the value actually stored.
            "checksum": "",
        },
    )

    # Re-read so the digest covers the bytes in the database, not the string in memory.
    # Any encoding difference between Python and the database shows up here as a
    # mismatch rather than as a checksum that quietly verifies the wrong thing.
    stored = MentionRawPayload.objects.values_list("payload", flat=True).get(
        pk=record.pk
    )
    digest = checksum_for(stored)

    MentionRawPayload.objects.filter(pk=record.pk).update(checksum=digest)
    record.checksum = digest

    # Mirrored onto Mention so the feed can render it without joining to the table that
    # holds the large column. The copy is never the source of truth: `record.checksum`
    # is, because only it can be recomputed from stored bytes.
    mention.payload_checksum = digest
    mention.save(update_fields=["payload_checksum"])

    return record
