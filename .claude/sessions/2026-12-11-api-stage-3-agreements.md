# Session 2026-12-07 → 2026-12-11: running locally, stage 3 (organization details, templates, agreements)

## What was asked

1. Run the system locally to see it work. Started the database, the API (`uvicorn`, port 8000) and the manager app
   (`npm run dev`, port 5174); the API docs at http://localhost:5174/api/docs work through the app's proxy with the
   sign-in cookie. The screens still show sample data (switch in stage 6). The user declined a fresh demo
   organization: **later they want to debug with real data** (see the note below).
2. Continue to the next phase: stage 3 of connecting the pages.

## Decided

- Roles (spec §8): agreements and pricing — create, import, sign — Managing Director only; property managers and
  finance may view; operations and accountant do not see agreements. Templates and organization details are edited
  by the Managing Director; everyone may read them.
- Generated form values print full ID numbers only for roles with `identifiers.reveal` (masked otherwise; the
  company's own number is always printed), and every generation goes to the audit log (`form.generate`, record only).
- The company's bank details are encrypted at rest; the company number is not (printed on every document).
- An importable (agreement) template that misses a required field is refused (422), not only listed.
- A signed agreement cannot be signed again (409). Agreement numbers start at 3001, as in the screens.
- An import that would create a customer with an existing ID number is refused (409), as in stage 1 — the screens
  only warn.
- The document's text stays in the browser: the API receives only the checked details (parsing in
  `apps/admin/src/data/agreements.ts` was not ported; the export check `compareWithRecord` stays in the browser too,
  against `GET /api/agreements/{id}/record`).

## Built

| Part | Where |
|---|---|
| Organization columns (tax_id, representative, phone, email, address, bank_details), `form_templates`, `management_agreements`, `agreement_properties` (with position) — RLS, fee/date CHECK constraints | `app/db/models.py`, `migrations/versions/20261211_0004_agreements.py` |
| Rules without I/O: checks (customer, terms, phone, Israeli ID, registry), agreements (status, owners, save checks, import checks, customer and property matching, record), templates (fields, render, blocks, required), form records and values, formatting identical to the browser's Intl | `app/core/checks.py`, `agreements.py`, `templates.py`, `forms.py`, `formatting.py` |
| Endpoints: `/api/organization` (GET, PATCH); `/api/form-templates` (list, create, get, PATCH); `/api/forms/records`, `/api/forms/values`; `/api/agreements` (list, get, create, `/check`, `/{id}/record`, `/{id}/sign`, `/customer-matches`, `/property-matches`, `/import/check`, `/import`) | `app/routers/organization.py`, `forms.py`, `agreements.py` |
| Permissions settings.write, templates.read/write, agreements.read/write | `app/permissions.py` |
| Demo seed: company details (only empty ones), templates, agreements; rows created in sample order (stable ties) | `app/demo/seed.py` |
| The screens' answers exported for the API tests | `apps/admin/src/data/rules-export.test.ts` → `apps/api/tests/screens/agreements_and_forms.json` |

## Verified

API: ruff check + format, **pytest 113/113** (28 new in `test_forms.py` and `test_agreements.py`: form records and
values for every sample record in Hebrew and English, agreement statuses, records, checks for new agreements and
imports, customer and property matching — all equal to the screens' export; plus roles, masking, audit, isolation,
encryption at rest). Admin: **vitest 310/310**, `tsc -b` clean. Development database migrated to 0004.

Not verified: no manual run of the new endpoints in the browser; payment-request forms (stage 4).

## Note on "debug with real data"

Real customer data and documents must never be read by Claude (data-security skill). When the user debugs with real
data, they run the app and look at it themselves; Claude works from descriptions, error codes and invented
reproductions (`example.com`), never from the records or files.

## Next steps

1. Stage 4: payment requests, reminder rules, outgoing messages, the daily job (uses `core/templates.render` and
   `core/forms` with a payment-request context).
2. Stage 5: dashboard, to-do, search. Stage 6: switch `apps/admin/src/data/api.ts` to the API.
3. When a rule in `api.ts` changes, update the export (`npx vitest run src/data/rules-export.test.ts --update`) and
   make the API agree.
