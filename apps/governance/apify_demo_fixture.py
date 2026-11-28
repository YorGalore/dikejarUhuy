"""Offline Apify demo fixture (issue #9).

Why this exists: the Apify path is exercised at unit and integration level, but has
never produced a real row because the provider token is unavailable. This fixture
drives Apify-shaped items through the *real* normalization and ingestion path —
`extract_platform_content` then `ingest_items` — with only the network boundary
skipped. It is not a shortcut around ingestion, and it does not pretend to be real
data.

It does **not** close the F-02 gap. F-02 is already met by the news path: stored
`MentionRawPayload` rows whose checksum can be recomputed from the bytes we kept.
What this adds is a way to notice an Apify item-shape drift the day a token appears.

The shape below mirrors `APIFY_ITEMS` in `test_integration_pipeline.py`. It is kept
separate from the test module so a test failure cannot silently change the fixture
the demo depends on.
"""

# `collector` value stamped on every row this fixture produces. It must be impossible
# to confuse with a real collector ("apify" / "internal"), and it must be visible in
# the evidence panel so a demo row is never mistaken for a real one.
DEMO_COLLECTOR = "apify-demo-fixture"

# Apify-shaped items, identical in structure to what the provider returns.
DEMO_APIFY_ITEMS = [
    {
        "url": "https://x.com/demo_warga/status/9001",
        "text": (
            "Contoh data demo: distribusi pangan di Kulon Progo berjalan lancar. "
            "Baris ini berasal dari fixture, bukan koleksi sungguhan."
        ),
        "author": {"userName": "demo_warga"},
        "createdAt": "2026-10-20T08:00:00.000Z",
        "likeCount": 12,
        "retweetCount": 3,
        "replyCount": 1,
        "viewCount": 900,
    },
    {
        "url": "https://x.com/demo_warga/status/9002",
        "text": (
            "Contoh data demo: warga menanggapi program pangan desa. "
            "Baris ini berasal dari fixture, bukan koleksi sungguhan."
        ),
        "author": {"userName": "demo_warga"},
        "createdAt": "2026-10-20T09:00:00.000Z",
        "likeCount": 5,
    },
]
