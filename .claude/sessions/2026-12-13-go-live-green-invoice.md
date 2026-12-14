# 2026-12-13/14 — Go-live on this computer: screens on the API, real-data setup, Green Invoice

## Asked
Define the next phases together and keep implementing in auto mode, so real data can be connected the next day on the real setup (PostgreSQL); add a Green Invoice (morning) integration: the manager gives the system the API key and issues documents from the app.

## Decided (with the user)
- Real data on this PC first (PostgreSQL in Docker, separate database, own keys and backups); hosted server later.
- Real data enters by importing contracts (agreements and leases), checked before saving. Claude never reads it.
- Green Invoice: an invoice-receipt (320) per verified payment; a receipt (400) for an exempt dealer.
- VAT mode is a company setting the manager chooses (before VAT / including VAT / exempt; default before VAT); to confirm with the accountant.
- Commit locally after each step with tests passing; ask before pushing.

## Built (local commits be8c93f, 26ad325, 24a142e, ef65296, 7d1af9e)
- Stage 6: the app reads from the API (`src/data/remote.ts`, chosen by a Vite alias; sample data only in tests and `npm run dev:sample`; the build contains no sample data). Parity test against recorded API answers.
- Real-data setup: `compose.real.yaml`, `PM_ENV_FILE=.env.real`, the API serves the built app, `app.cli init-real-env | backup | restore-check`, scripts in `scripts/real/`, `docs/RUNBOOK.md`.
- Green Invoice: encrypted key per organization, `app/integrations/greeninvoice.py`, `issued_documents` (status-only, RLS), issue on verify in the background, retry with a search for our reference first (the API has no idempotency key), to-do item for failed documents.
- Screens: Settings (company details, VAT, Green Invoice connect / test / issue-on-verify / disconnect); payments: new request, record, verify / reject, cancel, documents (issue / retry / link); lease import at `/tenants/import`.

## Verified
- API: ruff clean, pytest 224/224. Admin: `tsc -b` clean, vitest 346/346, build OK.
- Backup and restore-check run by hand against the development container.

## Not verified
- Nothing tried against the Green Invoice sandbox (client and document search response shapes to confirm there).
- The real-data setup not run (init-real-env, compose.real, start.ps1); no browser run of the screens against the API with sign-in.

## Next (the user)
1. `init-real-env` (creates `.env.real` with secrets — the user runs it), `scripts/real/start.ps1`, first-run registration.
2. Settings: connect the Green Invoice **sandbox** key, test, verify a test payment and check the document.
3. Import contracts (agreements, then leases), checking every value; `register-tasks.ps1`; `restore-check`.
4. Then: editing what an import created; agreement import read on the server (optional).
