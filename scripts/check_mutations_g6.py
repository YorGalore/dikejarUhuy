"""Mutation checks for the Gelombang 6 integration tests.

Each mutation breaks one guarantee the wave claims to protect, runs the specific
tests that are supposed to catch it, and restores the file. A test that stays
green under its own mutation is not protecting anything, and this script is how
that is proven rather than assumed.
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")

MUTATIONS = [
    {
        "name": "correct_sentiment kehilangan scope_to_tenant",
        "path": "apps/analytics/views.py",
        "old": """    mention = get_object_or_404(
        scope_to_tenant(Mention.objects.all(), request), pk=mention_id
    )
    new_value = request.POST.get("sentiment", "")""",
        "new": """    mention = get_object_or_404(Mention.objects.all(), pk=mention_id)
    new_value = request.POST.get("sentiment", "")""",
        "tests": "apps.analytics.tests.test_endpoint_isolation.CrossTenantEndpointTest",
    },
    {
        "name": "correct_sentiment kehilangan require_writer_role",
        "path": "apps/analytics/views.py",
        "old": """@require_page("feed")
@require_writer_role
@require_POST
def correct_sentiment(request, mention_id):""",
        "new": """@require_page("feed")
@require_POST
def correct_sentiment(request, mention_id):""",
        "tests": "apps.analytics.tests.test_endpoint_isolation.RoleMatrixTest.test_viewer_may_read_the_feed_but_may_not_write",
    },
    {
        "name": "ingest_items tidak menulis collected_at",
        "path": "apps/governance/ingestion.py",
        "old": """            # The moment PANTAU fetched this row — not when it was published.
            collected_at=timezone.now(),""",
        "new": """            # MUTASI: waktu koleksi tidak ditulis
            collected_at=None,""",
        "tests": "apps.governance.tests.test_integration_pipeline.HappyPathTest",
    },
    {
        "name": "scraping get_or_create tidak dibatasi proyek",
        "path": "apps/governance/scraping.py",
        "old": """            mention, created = Mention.objects.get_or_create(
                project=project,
                source_identity=identity,""",
        "new": """            mention, created = Mention.objects.get_or_create(
                source_identity=identity,""",
        "tests": (
            "apps.governance.tests.test_integration_pipeline.DedupAcrossProjectsTest "
            "apps.governance.tests.test_integration_pipeline.NewsCollectionPathTest"
        ),
    },
    {
        "name": "payload menyimpan record hasil normalisasi, bukan item provider",
        "path": "apps/governance/apify_crawler.py",
        "old": """        record["_raw"] = item""",
        "new": """        record["_raw"] = dict(record)  # MUTASI: payload jadi record kita sendiri""",
        "tests": "apps.governance.tests.test_integration_pipeline.HappyPathTest.test_the_payload_is_the_providers_item_not_our_normalised_record",
    },
    {
        "name": "backfill memakai waktu sekarang sehingga tidak deterministik",
        "path": "apps/analytics/migrations/0025_mention_provenance_and_project_identity.py",
        "old": """    return "hash:" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]""",
        "new": """    import time as _t
    parts.append(str(_t.time()))  # MUTASI: tidak deterministik
    return "hash:" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]""",
        "tests": "apps.analytics.tests.test_provenance_migration_rehearsal",
    },
    {
        "name": "panel memakai posted_at sebagai waktu koleksi",
        "path": "templates/analytics/_mention_provenance.html",
        "old": """          {% if m.collected_at %}
          <span class="feed-provenance-value">{{ m.collected_at|date:"d M Y H:i" }} WIB</span>""",
        "new": """          {% if m.collected_at or m.posted_at %}
          <span class="feed-provenance-value">{{ m.collected_at|default:m.posted_at|date:"d M Y H:i" }} WIB</span>""",
        "tests": "apps.analytics.tests.test_endpoint_isolation.LegacyRowTest.test_a_legacy_row_does_not_borrow_posted_at_as_its_collection_time",
    },
]


def run(tests):
    result = subprocess.run(
        [PY, "manage.py", "test", tests],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={
            **__import__("os").environ,
            "PYTHONIOENCODING": "utf-8",
            "DJANGO_DEBUG": "1",
        },
    )
    return result.returncode, result.stdout + result.stderr


def main():
    failures = []
    for mutation in MUTATIONS:
        path = ROOT / mutation["path"]
        original = path.read_text(encoding="utf-8")
        if mutation["old"] not in original:
            failures.append((mutation["name"], "TARGET TIDAK DITEMUKAN"))
            print(f"[SKIP] {mutation['name']}: target tidak ditemukan")
            continue

        path.write_text(
            original.replace(mutation["old"], mutation["new"], 1), encoding="utf-8"
        )
        try:
            code, output = run(mutation["tests"])
        finally:
            path.write_text(original, encoding="utf-8")

        caught = code != 0
        verdict = "TERTANGKAP" if caught else "LOLOS (test tidak menjaga apa pun)"
        print(f"[{verdict}] {mutation['name']}")
        if not caught:
            failures.append((mutation["name"], "mutation lolos"))
            for line in output.splitlines():
                if line.startswith(("Ran ", "OK", "FAILED")):
                    print("        ", line)

    print()
    if failures:
        print(f"{len(failures)} mutation TIDAK tertangkap:")
        for name, reason in failures:
            print(f"  - {name}: {reason}")
        return 1
    print(f"Semua {len(MUTATIONS)} mutation tertangkap.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
