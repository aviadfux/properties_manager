# Session 2026-11-25: sign-in screens and first registration

## What was asked

Status check of the project; how PostgreSQL is used (no database user to create by hand: `pm_owner` comes
from Docker, `pm_app` from the migration + `app.cli setup`); then build the sign-in screens, with a first
registration for when the system has no users.

## Decided

- **First registration from the browser**, only while the system has no users and no organizations. It creates
  the organization and its managing director, who then must set up 2FA. Gone for good once anyone exists.
- The API role still cannot create organizations: the only way is the database function
  `create_first_organization()` (SECURITY DEFINER, migration 0002), which locks and re-checks that the system is
  empty, so two people submitting at once cannot both become the first user.
- **On a server** (environment not development/test) it also needs `FIRST_RUN_CODE` from the environment, so
  whoever finds a fresh deployment first cannot take it over. Unset = off; wrong guesses are rate-limited.
- QR code drawn in the page with `uqr` 0.1.3 (MIT, no dependencies), so the 2FA secret never goes to an image
  service. Phones also get an "open in the app" otpauth:// link and the key to type.

## Built

| Part | Where |
|---|---|
| `GET/POST /api/auth/first-run`, `service.first_run()`, setting `first_run_code` | `apps/api/app/auth/`, `app/config.py`, `app/schemas.py` |
| Functions `is_first_run()`, `create_first_organization()` | `apps/api/migrations/versions/20261125_0002_first_run.py` |
| **Fix:** every request's transaction now commits *before* the response is sent (`Depends(get_db, scope="function")`). With FastAPI's default the commit ran after the response: a client could hear "done" for a change not yet saved, and a quick next request missed it (found when 2FA confirm failed right after set-up). | `app/auth/deps.py`, `tests/test_transactions.py` |
| Screens: AuthGate (chooses first registration / sign in / 2FA set-up / the app), sign-in with the code as a second step, first registration, 2FA set-up with QR; name + sign out in the header; he + en | `apps/admin/src/auth/`, `src/components/Layout.tsx`, `src/i18n/` |
| Vite dev proxy `/api` → `127.0.0.1:8000` with `changeOrigin: false` (the API compares Origin with Host) | `apps/admin/vite.config.ts` |
| Tests: a stand-in API for screen tests (signed in by default) | `apps/admin/src/test/api.ts`, `src/auth/auth.test.tsx` |

## Verified

- API: `ruff check`, `ruff format --check`, **pytest 34/34** (11 new: first run once only, concurrent
  registrations → exactly one, setup code + rate limit on a server, the API role cannot insert organizations,
  commit before response on every route); `alembic check` clean. Run on Linux with PostgreSQL 17.
- Admin: `tsc -b`, **vitest 308/308** (9 new), `npm run build`, `npm audit --omit=dev` → 0 vulnerabilities.
- End to end through the Vite proxy against the real API: register → blocked until 2FA → QR secret → confirm →
  customers 200 → second registration 409 → sign out → sign in with a code.
- Screenshots of the screens (Hebrew RTL and English, desktop and phone) looked right.

Not verified: on the user's Windows machine (needs `npm install` for `uqr`, and `app.cli setup` for migration
0002); with a real phone authenticator app.

## Next steps

1. On Windows: `npm install` in `apps/admin`; `app.cli setup` in `apps/api`; run both; register; scan with the phone.
2. Commit and push (also the 127.0.0.1 fix from 2026-11-18); check the CI `api` job.
3. Pages' data from the API instead of the sample data, starting with customers and properties (endpoints exist);
   handle a 401 mid-session by returning to sign-in.
4. Phone layout pass; PWA manifest; staging deployment (set `FIRST_RUN_CODE` there for the first registration).
