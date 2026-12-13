# 2026-12-12 — API stage 4: payment requests, payments, reminders, messages, daily job

## Asked
Continue to the next phase: stage 4 of connecting the pages.

## Decided (with the user)
- Payment requests are created by hand for now; generation from agreements stays with the Phase 2 billing engine (blocked on the fee-basis and partial-month decisions).
- Payments: recorded by an employee, counted only once verified (Managing Director or finance); append-only.
- Email: sender interface; local folder in development; provider chosen at deployment.
- Also decided here (defaults, tell the user if they disagree): roles — payments.read for Managing Director, finance, accountant (not property managers or operations); write and verify for Managing Director and finance. A pause takes a reason and an optional review date (spec §5). A request with payments cannot be cancelled. A new `withdrawn` message status for prepared WhatsApp messages that must no longer be sent.

## Built (uncommitted at the time of writing, on top of the uncommitted contract-import work of 2026-12-11)
- Tables `reminder_rules`, `payment_requests`, `payments`, `outgoing_messages` with RLS; column-level UPDATE grants so amounts and message text never change (`app/db/rls.py` STATUS_ONLY_TABLES); `app_organization_ids()` for the job. Migration 0005.
- `app/core/collections.py` (rules, no I/O), `app/messaging.py` (load, compose, job, outbox delivery), `app/integrations/email.py`, `app/routers/payments.py`, payment-request form values in `core/forms.py`, permissions, `app.cli run-reminders`, demo seed with a replay of the job like the screens.
- Screens: `src/data/payments-export.test.ts` → `apps/api/tests/screens/payments.json`; one change in `api.ts` (template language fallback, same as the API).
- Docs: DATA_MODEL, SECURITY, README, BUILD_PLAN; memory `payments-stage-4-decisions.md`.

## Verified
- API: ruff clean, pytest 190/190 (20 new in `test_payments.py`: rows, order, schedule, form values, 20 days of the job and manual sends equal to the screens' export; payments, pause/resume/cancel, roles, audit, database grants, job across two organizations, email outbox).
- Admin: vitest 312/312, `tsc -b` clean.

## Not verified
- The development database was not migrated (run `uv run python -m app.cli setup`), and `run-reminders` was not run against it; no manual run in the browser.
- No real email provider; Procrastinate worker not set up (the job is a CLI command for now).

## Next
- Stage 5: dashboard, to-do (`/api/messages/ready`, `/api/payments/pending`, paused requests past their review date), search.
- Stage 6: switch `apps/admin/src/data/api.ts` to the API; the screens need forms for new requests, recording / verifying payments and pause with a review date.
- Before deployment: choose the email provider and add it as a backend; schedule `run-reminders` daily.
