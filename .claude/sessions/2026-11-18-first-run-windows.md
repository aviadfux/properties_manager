# Session 2026-11-18: first run of the API (second machine, Windows 11)

## What was asked

Continue the project on a second machine (Windows): clone, set up, and pick up from
`2026-11-15-backend-foundations.md`.

## Done

- Cloned over SSH (new personal key on this machine; remote is plain `git@github.com:...`, no alias).
- Installed `uv` (`python -m pip install --user uv`; on this machine run it as `python -m uv`). Docker Desktop
  was installed but had to be started.
- `apps/admin`: `npm ci` + `npm test` → 299 tests pass.
- `apps/api`: `docker compose up -d`, `uv sync`, `init-env`, `setup` all worked; `alembic check` reports the
  hand-written migration matches the models; `ruff check` passes; **pytest: 23/23 pass** (first run ever against
  a database). Server starts; `/api/health` → ok; `/api/customers` without sign-in → 401.

## Fixed

- Every new database connection took 60 s on Windows: `localhost` tries IPv6 `::1` first, while Docker publishes
  the port on `127.0.0.1` only. Database URLs in `.env.example` and `tests/conftest.py` now use `127.0.0.1`.
  An existing `.env` needs the same change.

## Not done / not verified

- The CI `api` job has not run yet (needs a push).
- Warnings to tidy later: Alembic `path_separator` missing in `alembic.ini`; Starlette suggests `httpx2` for the
  test client.

## Next steps

Unchanged from the 2026-11-15 handoff, starting at step 1's push, then step 2: connect the manager app
(sign-in + 2FA screens, `apps/admin/src/data/api.ts` calling the API through a Vite `/api` proxy).
