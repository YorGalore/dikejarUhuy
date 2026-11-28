# Contributing to PANTAU

This repository is worked on by a three-person capstone team on the **Provenance &
Evidence** scope. This file records the conventions we agreed on, so that "we did TDD"
and "we cross-reviewed" are claims a reader can verify from the repository rather than
take on trust.

The rest of the codebase already has strong habits — see `docs/superpowers/specs/` for
the spec template and `docs/superpowers/plans/` for the plan template. This file covers
the parts that were previously convention-by-imitation: branches, commits, and the pull
request gate.

---

## Branches

Work reaches `master` in two steps: a feature branch merges into `staging`, and `staging`
merges into `master`. `master` never receives directly from a feature branch.

```
branch fitur --PR--> staging --PR rilis--> master
```

`staging` is a real integration branch, not just an environment pointer: it is where work
from different feature branches is combined and proven together before a release. `master`
is the version that gets demonstrated, so it only ever moves forward from a `staging` that
is already green. A workflow, `.github/workflows/branch-flow.yml`, refuses any pull request
into `master` whose source is not `staging`.

The intent is that `master` and `staging` both require one approval and a green CI run,
and that direct pushes are refused. **GitHub-level branch protection is not yet switched
on:** it needs repository admin rights, which no team member currently holds. Until the
repo owner enables it, those rules are enforced by review and by the `branch-flow`
workflow — not by the server refusing a direct push. Tracked in issue #2.

### Naming

Branch names are namespaced by the scope we took, then by the feature they implement.
Every `feat/provenance-*` branch maps to one row of the Fitur & Prioritas table in the
proposal, which is what makes "which branch delivered F-03?" answerable during review.

| Branch | Feature | Owner |
|---|---|---|
| `feat/provenance-identity` | F-01 + F-03 + F-05 — provenance columns, `source_identity` dedup key, legacy backfill | Kevin |
| `feat/provenance-raw-payload` | F-02 — raw payload capture and SHA-256 checksum | Kevin, Hafidz |
| `feat/provenance-evidence-panel` | F-04 — expanded evidence panel on the mention feed | Hafidz |
| `feat/provenance-reporting` | Reporting and export surface for provenance | Hafidz, Kevin |

Supporting branches that are not part of the product scope:

| Branch | Purpose |
|---|---|
| `staging` | Integration branch. Every feature branch merges here first; `master` only receives from here. |
| `chore/ci-pipeline` | CI workflow |
| `chore/repo-hygiene` | Ignore rules, this file, PR template |
| `docs/revisi-proposal` | Proposal revisions and planning documents |

### Why `provenance-identity` covers three features at once

F-01, F-03 and F-05 ship in a single migration and must merge together:

- **One migration.** All three touch `Mention`. Split across three branches they become
  three migrations, and on SQLite each `unique=True` removal forces a full table rebuild
  of a table that is already growing.
- **Atomicity.** Dropping the global unique on `source_url` (F-03) without simultaneously
  fixing the news path in `apps/governance/scraping.py` makes every subsequent news scan
  insert duplicates. There is no safe interval between the two changes.
- **Shared subject.** All three are about the identity of a mention: the metadata that
  records where it came from (F-01), the key that makes it unique within a project
  (F-03), and the marking of legacy rows whose identity cannot be recovered (F-05).

State this reasoning in the pull request description. A reviewer will ask why a
three-feature branch was not split, and the answer should not be improvised.

### Rules

1. **Always branch from an up-to-date `staging`.** Feature work integrates on `staging`;
   branching from `master` starts a branch that is already behind the work it must combine
   with.
   ```bash
   git switch staging
   git pull
   git switch -c feat/provenance-identity
   ```
2. **One branch, one pull request, one concern.** Do not mix a migration with a template
   fix. If a change is not reviewable in fifteen minutes, it is too large.
3. **Lowercase, hyphenated, no underscores, at most about 40 characters.**
4. **Delete the branch after merge.** Two of the three remote branches that existed
   before this work were abandoned rather than merged; leaving dead branches makes the
   branch list useless as a record of what is in flight.
5. **No `feat/`, `feature/`, `worktree-` drift.** The prefix is `feat/` or `chore/` or
   `docs/`. Three different prefixes for the same concept was one of the problems this
   file exists to fix.

---

## Commits

The existing history is the convention. Read `git log --oneline -30` before your first
commit.

**Style:** imperative mood, sentence case, no prefix, 72 characters or fewer, describing
the *effect* of the change rather than the file it touched.

```
Add provenance columns to Mention
Reject a duplicate mention within a project, not across projects
Record the collection run that produced each mention
Fix news scans re-inserting articles after the unique drop
```

Not:

```
feat: added new fields to models.py
WIP
fixed bug
```

**Conventional Commits is not the house style.** Only four of the ninety-odd existing
commits use a `feat:` or `fix:` prefix. Do not introduce it now; consistency with the
surrounding history is worth more than the prefix.

**The first commit of a feature is the failing test.** Commit it separately, with a
message beginning `Test …`. This is the only durable evidence that the test preceded the
implementation, and without it "we did TDD" is unfalsifiable. There are currently only
two such commits in the entire history; adding more is a cheap and visible improvement.

**Spec and plan commits are paired.** When a change is large enough to warrant design
work, commit the spec and the plan as their own commits, following the existing pattern:

```
Add design spec for provenance identity
Add implementation plan for provenance identity
```

---

## Pull requests

Every pull request body repeats the checklist below. It is not decoration: it is the
definition of done, and a reviewer is expected to reject a pull request whose boxes are
ticked but unproven.

### Checklist

```markdown
## What this changes
<one paragraph>

## Definition of Done
- [ ] Spec exists and is linked (`docs/superpowers/specs/…`)
- [ ] Plan exists with checkbox steps (`docs/superpowers/plans/…`)
- [ ] First commit is a failing test (`Test …`), visible in the PR
- [ ] Unit tests added; count went up (`before N → after M`)
- [ ] Integration test covers the cross-app path
- [ ] **Write views:** tenant-scoped (404 on foreign tenant), `@require_writer_role`,
      `@require_POST`, `@require_page(...)`, `record_audit_entry(...)` called
- [ ] **New migration:** forward test + backward test, two tenants, on Postgres
- [ ] **New data migration:** reverse is real, not `RunPython.noop` (or the noop is
      justified in a comment)
- [ ] Tenant isolation: `assertNotContains` on the page, 404 on a guessed-ID POST,
      and a positive control proving the feature still works for its own tenant
- [ ] `python manage.py test` green locally; CI green
- [ ] `python manage.py makemigrations --check --dry-run` clean
- [ ] `python manage.py check --deploy` clean (with `DJANGO_BEHIND_TLS=1`)
- [ ] Manual browser check done for any template change
- [ ] Weekly logbook updated (`docs/logbook/YYYY-Www.md`)
- [ ] Reviewer is not the author; reviewer left at least one substantive comment
```

### Why the manual browser check is mandatory for template changes

The Django test client does not parse HTML. A multi-line `{# … #}` comment once leaked a
`<form>` into a rendered page and broke every schedule form in real browsers while all
nine view tests passed. Recorded in `docs/gap-analysis-v4.md`. A template change that was
only verified through `self.client.get(...)` has not been verified.

### Review

- **Reviewer is never the author.** With three people the rotation is
  Kevin → Hafidz → Freta → Kevin.
- **A review is substantive or it is not a review.** "LGTM" is not an approval.
- **Cross-tenant endpoints get extra attention.** 404 on a foreign tenant (do not leak
  existence) and 403 on insufficient role are different failures and must not be
  conflated.

---

## Tests

```bash
# Whole suite — about 200 seconds, not a pre-commit action
python manage.py test

# One app
python manage.py test apps.governance

# One file
python manage.py test apps.governance.tests.test_ingestion

# One class, or one test
python manage.py test apps.analytics.tests.test_evidence_conformance.ConformanceTest
python manage.py test apps.governance.tests.test_ingestion.IngestItemsTest.test_x -v 2

# Keep the test database between runs while iterating
python manage.py test apps.governance --keepdb
```

There is no pytest and no test configuration file. Django's own runner is the only
runner; adding a second one would split the suite.

### Running against Postgres

The suite defaults to SQLite, which is fine for iterating on view and model logic. It is
**not** fine for anything touching a migration that adds or drops a constraint: SQLite
ignores many `ALTER TABLE` differences silently, so such a migration can pass locally and
fail in production.

```bash
docker compose -f docker-compose.test.yml up -d

# 5433, not 5432: a developer machine often already has a Postgres on 5432.
DATABASE_URL=postgres://pantau:test-only-not-a-secret@127.0.0.1:5433/pantau \
  python manage.py test

docker compose -f docker-compose.test.yml down -v
```

`docker-compose.test.yml` is separate from `docker-compose.yml` on purpose. The
production compose file has no port mapping on its `db` service — the database is
reachable only from inside the compose network, which is the correct default. Do not add
a port mapping to it; use the test file.

The test database uses `tmpfs`, so `down -v` genuinely discards it. A schema that
survives across branches is how a failure becomes impossible to reproduce.

### Conventions worth copying

- Open a non-trivial test module with a paragraph explaining **what bug class it
  catches**, not what the code does. See `apps/analytics/tests/test_evidence_conformance.py`.
- Build a realistic corpus in `setUp`, not a minimal one.
- Name tests as full sentences stating the invariant:
  `test_contributing_count_matches_the_evidence_it_links_to`, not `test_get_1`.
- Include an anti-vacuity guard so a suite that walks nothing cannot pass silently.
- Patch named seams with `mock.patch.object(module, "name", ...)`, never
  `mock.patch("dotted.string.path")`.
- Every isolation test gets a **positive twin**, so a "fix" that simply breaks the
  feature cannot pass.

---

## Migrations

- `python manage.py makemigrations --check --dry-run` must be clean before you push.
- **Data migrations get a real reverse function**, or a comment justifying `noop`. Six
  existing `RunPython` migrations in this repository all reverse to `noop`, which means
  data rollback has never actually been exercised. Do not add a seventh without deciding
  deliberately.
- **Test the migration in both directions**, with at least two tenants and two projects,
  using the historical model registry (`apps.get_model`) rather than the live model. Copy
  the harness from `apps/governance/tests/test_actor_reference_migration.py`.
- **Run migration tests against Postgres, not SQLite.** SQLite silently ignores many
  `ALTER TABLE` differences and will hide bugs that only appear in production.
- Combine operations that rewrite the same table into one migration. On SQLite every
  `unique=True` removal rebuilds the table.

---

## Environment

- Copy `.env.example` to `.env` and fill `DJANGO_SECRET_KEY`. Never commit a filled `.env`.
- `db.sqlite3` is local development only. A fresh clone has no database; run
  `python manage.py migrate` then `python manage.py seed_demo_data` before manual checks.
- `media/` is ignored. Nothing writes there today, but the provenance work adds raw
  payload capture, and a committed payload is a privacy incident rather than a revert.
  Do not remove those ignore rules.
- Line endings: `.gitattributes` pins `*.sh`, `Dockerfile`, `docker-compose.yml` and
  `.dockerignore` to LF. With Windows `core.autocrlf=true`, a CRLF shebang on
  `entrypoint.sh` fails with "no such file or directory" naming a file that exists. Do
  not change those rules.

---

## Weekly logbook

One file per week at `docs/logbook/YYYY-Www.md`, committed. Five bullets:

1. What shipped, with commit SHAs
2. Test count, before → after
3. What broke, and how it was fixed
4. What is blocked, and on what
5. What is intended next week

The logbook is a deliverable, not a diary. Write it on Friday; do not reconstruct it at
the end of the semester.
