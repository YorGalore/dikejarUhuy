## What this changes

<!-- One paragraph. Describe the effect, not the files touched. -->

Closes: <!-- feature ID from the proposal, e.g. F-03 -->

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

## Risk and rollback

<!--
What can this break, and how would we undo it? Required for anything touching
Mention, ingestion, the news path, or a migration that drops a constraint.
-->

## Reviewer notes

<!--
Point the reviewer at the part most likely to be wrong. A PR that says "review
everything" gets a review of nothing.
-->
