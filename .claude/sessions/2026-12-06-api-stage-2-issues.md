# Session 2026-12-03 → 2026-12-06: stage 1 committed, stage 2 (issues and professionals)

## What was asked

1. Status of the project; then commit stage 1 (it had stayed uncommitted: the first attempt failed because
   PowerShell broke the multi-line commit message — use `git commit -F <file>`). Committed as `0df5ae1`.
2. Continue with stage 2 of connecting the pages. Decisions by the user:
   - **Build the full issue workflow in the API now**, not only what the screens use today.
   - **Continue stage 2** before the other Phase 0 items (staging, phone layout, file storage, monitoring).
   - **Push to GitHub** after stage 2 is done.

## Built (stage 2)

| Part | Where |
|---|---|
| Tables `service_areas`, `professionals`, `professional_service_areas`, `issues`, `issue_events`, all with RLS; `issue_events` append-only like the audit log; closing rules as CHECK constraints | `app/db/models.py`, `migrations/versions/20261206_0003_issues.py` |
| Workflow and derived views without I/O: status rules, issue rows / lists / detail, professional coverage, working now, ranked suggestions, cities | `app/core/issues.py` |
| Endpoints: `/api/issues` (list with filters, open, detail, PATCH, `/status`, `/notes`, `PUT /assignee`, `PUT /professional`, `/professional-options`), `/api/professionals` (list, create, detail, PATCH, reveal), `/api/service-areas`, `/api/cities`, `/api/users` | `app/routers/issues.py`, `professionals.py`, `users.py` |
| Permissions: issues.read / write / approve, professionals.read / write, users.read. Approve = Managing Director only; operations may update progress | `app/permissions.py` |
| Stage 1 cards now include issues: counts on customers / tenants / properties, issue lists, issues in history | `app/views.py`, routers |
| Demo seed adds the sample team (as users who cannot sign in), service areas, professionals, issues, events | `app/demo/seed.py` |

Workflow rules (also in docs/DATA_MODEL.md): any open status to any other (forward, skip, back); before-approval →
approved-or-later only with issues.approve; close needs resolution + cost (0 = no cost), and a cost above 0 from before
approval needs issues.approve; cancel from any open status; reopen only to `under_review`. Each change adds an issue event
and an audit entry (field names only). Opening an issue snapshots the managing customer; a property without an owner is refused.

## Verified

API: ruff check + format, **pytest 85/85** (27 new in `tests/test_issues.py`: the screens' professional cases from
api.test.ts, workflow, roles, isolation, append-only history, demo users cannot sign in; plus a new test that the
migrations match the models, replacing the manual `alembic check`). Admin: **vitest 309/309** (no admin changes).
The development database upgraded to 0003 with its existing data.

Not verified: the screens still use sample data (by design until stage 6); a development organization seeded in stage 1
has no issues (seed-demo refuses a second run — seed a fresh organization to see them).

## Notes for the next session

- Windows: `uv` is not on PATH here; it is `%APPDATA%\Python\Python314\Scripts\uv.exe`. Docker Desktop must be running
  (`docker compose up -d` in apps/api) or every test fails with a connection timeout.
- Attachments (`issue_events.kind = attachment`) wait for file storage.
- "Assigned requests only" for operations staff and property managers arrives with assignments (Phase 1).

## Next steps

1. Stage 3: organization settings, form templates, management agreements (port `checks.ts`).
2. Stage 4: payment requests, reminder schedule, outgoing messages, the daily job.
3. Stage 5: dashboard, to-do, search. Stage 6: switch `apps/admin/src/data/api.ts` to the API.
