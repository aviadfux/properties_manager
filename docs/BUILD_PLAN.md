# Build Plan — Property Management System

Source of truth for requirements: [`SPEC.en.md`](SPEC.en.md) (Hebrew translation: [`SPEC.he.md`](SPEC.he.md)), v1.6. Entities: [`DATA_MODEL.md`](DATA_MODEL.md).
Section references (§) below point to the spec.

## 1. Guiding decisions

| Decision | Choice |
|---|---|
| Product shape | Generic, multi-organization ready; one organization at launch (§1) |
| Team | The user + Claude, working in this repository |
| Launch scope | §11 launch version: ~10 properties, one internal user, fixed and percentage fees, payment requests, manual transfer verification, invoicing-provider integration |
| Money | Integer minor units (agorot / cents), never floats; currency per organization (§9) |
| Financial records | Append-only: corrections are new entries, never edits or deletes (§5) |
| Isolation | Every table has `organization_id`; enforced in the database with row-level security, not only in code (§1, §8) |
| How it is used | In the browser, on a phone and on a computer: one responsive web app at one address, installable to the phone's home screen (PWA). No app-store apps, and no cloud platform to operate (no Azure, no Kubernetes): one small managed service and a managed PostgreSQL |

## 2. Proposed stack

Python where the business rules live, TypeScript only for the screens. The user works in Python, so billing, approvals, integrations and jobs — the parts that must be right — are in the language they can read and maintain; Next.js is used for what it does best: a fast, accessible, right-to-left web UI.

| Layer | Choice | Why |
|---|---|---|
| Public website | Next.js (App Router) + React + TypeScript, static export | SEO-friendly static pages (§2) |
| Admin app | React + Vite + TypeScript single-page app, React Router, TanStack Query | Talks only to the Python API; no Node server; hosted as static files (§3) |
| UI kit | Tailwind CSS + shadcn/ui, logical CSS properties | Good RTL support; mobile-responsive (§9) |
| i18n | Translation files per language, Hebrew + English from day one | Strings never hard-coded (§9) |
| API | Python: FastAPI + Pydantic | All business logic and permissions server-side (§8) |
| Database | PostgreSQL + SQLAlchemy 2 + Alembic migrations | Relational, transactions, row-level security |
| Auth | In the API: password + TOTP 2FA, invitations, organization roles; secure HTTP-only session cookies | MFA for internal users, invite-only tenant access (§8, §9) |
| Jobs | Procrastinate (task queue inside Postgres) + a separate worker process | Monthly billing runs, reminders, provider sync, WhatsApp, retries — no Redis (§9) |
| Files | S3-compatible storage (e.g., Cloudflare R2) with short-lived signed URLs | Private files, time-limited links (§9) |
| Email | Transactional email provider (e.g., Postmark / Resend) | Payment requests and reminders (§5) |
| Tests | pytest (domain logic, API) + Playwright (end-to-end) + axe (accessibility) | Acceptance scenarios §10 become automated tests |
| Hosting | Website: static hosting (Vercel / Cloudflare Pages). App: web + API + worker on Render / Fly.io / Railway, managed Postgres with daily backups and point-in-time recovery; EU region | Low ops; RPO 24h / RTO 1 business day (§9) |
| Monitoring | Sentry + business alerts from the worker | Technical + business monitoring (§9) |

The API publishes an OpenAPI schema; the web app generates its TypeScript client from it, so the two sides never drift.

## 3. Architecture outline

```
apps/web      Next.js: public website (later also the tenant portal)
apps/admin    React + Vite: manager / employee app — dashboard, to-do, customers, properties, tenants, issues, team inbox
apps/api      FastAPI: REST API, auth, webhooks (invoicing provider, WhatsApp)
apps/api/core Pure domain logic (pricing, charge generation, allocation, approvals) — no I/O, fully unit-tested
apps/api/db   SQLAlchemy models, Alembic migrations, RLS policies, seed data
apps/api/integrations  Invoicing provider client (morning first), WhatsApp, email, storage
apps/worker   Procrastinate tasks: billing run, reminders, provider outbox, reconciliation, WhatsApp conversations (same Python package as the API)
```

Key patterns:
- **Organization context**: each request sets `app.organization_id` on the DB session; RLS policies filter every table.
- **Billing idempotency**: unique key `(agreement_id, service_period, charge_type)` — a re-run cannot create a second charge (§4).
- **Outbox for external calls**: document issuance is written to an `integration_outbox` row in the same transaction as the verification, then the worker calls the provider with a stable idempotency key; failures go to an exceptions queue (§5, §9).
- **Versioned prices**: `billing_plan_versions` with `effective_from`; price changes and indexation add a version (§4).
- **Approval as data**: approvals store approver, authority (normal / backup / emergency), amount, scope and quote version; a changed quote invalidates the approval (§7).
- **Audit log**: one append-only `audit_events` table written by a shared helper for every financial, permission and approval action (§8).

## 4. Core data model (first cut)

- Tenancy & users: `organizations`, `organization_settings`, `users`, `memberships(role)`, `approval_delegations`
- CRM: `contacts`, `clients`, `leads`, `lead_activities`, `tasks`
- Property: `buildings`, `units`, `unit_ownerships(from,to)`, `occupancies(from,to)`
- Contracts: `management_agreements`, `billing_plan_versions`, `leases`, `lease_options`, `guarantees`
- Billing: `charges`, `payment_requests`, `payments`, `payment_allocations`, `credit_balances`, `reminder_schedules`
- Documents: `files`, `document_links`, `issued_documents` (provider number + status), `integration_outbox`, `exceptions`
- Maintenance: `vendors`, `vendor_documents(expiry)`, `service_requests`, `quotes`, `approvals`, `work_orders`, `owner_consents`
- Later: `building_ledgers`, `budgets`, `budget_versions`, `cheques`, `bank_statement_lines`, `messages`, `insurance_policies`
- Cross-cutting: `audit_events`, `calendar_items` (view over expiries and deadlines)

## 5. Phases

Each phase ends with a demo and the relevant §10 acceptance scenarios passing as automated tests.

### Phase 0a — Public website (≈1 week)
Next.js static site in `apps/web`, Hebrew (RTL) + English, company details from one settings file, contact by phone, WhatsApp link and a form that opens a pre-filled WhatsApp chat; accessibility statement and privacy policy (§2 "Public Website").
*Exit*: deployed on a preview URL; §10 #21 passes; real content approved.

### Phase 0b — Admin screens with sample data (≈1 week)
`apps/admin`: app shell (sidebar, search, language switch), dashboard with the "Needs attention" strip, To-do page, customers / properties / tenants / issues lists and cards (spec §3). Data comes from a sample-data module behind the same functions the real API client will implement, typed from `docs/DATA_MODEL.md`.
Added after the first review: professionals (trades, service regions, where they work now, optional professional per issue with ranked suggestions), history on property and customer cards, nested properties (complex › building › units), form and message templates with print / PDF, and payment requests with a reminder schedule (WhatsApp as a pre-filled chat, no integration; sample data, email sending in Phase 2). Then: management agreements — created from a customer's details and exported (print / PDF / Word), or imported from an existing agreement to create the customer (read locally, checked by the user); templates for the agreement, a power of attorney and a price quote, modeled on the company's own documents (generic wording; the company's exact text is entered in the app) — and the security baseline in [SECURITY.md](SECURITY.md): masked IDs, redaction before anything could reach an AI service, content security policy, dependency and secret scanning in CI.
*Exit*: the user clicks through all views and approves the screens and the data model.

### Phase 0 — Foundations (≈1–2 weeks)
*Status*: `apps/api` exists — tables for organizations, users, customers, properties, ownerships, tenants and leases; row-level security; sign-in with 2FA, sessions, rate limiting; roles; audit log; encrypted ID numbers; tests and a CI job. Since 2026-11-25 the manager app signs in through the API: first registration while the system is empty (setup code required on a server), sign-in with a one-time code, 2FA set-up with a QR code. **Connecting the pages (decided 2026-11-25: build the API for every page first, then switch the whole app at once):** stage 1 done — customers, properties, ownerships over time (inherited down the property tree), tenants and leases, with add / edit, derived views and history, checked on the screens' sample data exported as the API's demo seed (`app/demo/sample.json`, `app.cli seed-demo`). Stage 2 done (2026-12-06) — the team, professionals and service areas, issues with their full workflow (open, edit, statuses with approval kept for the Managing Director, close with resolution and cost, reopen, notes, assignment, professional with ranked suggestions) and history; issue counts and issue history on the stage 1 cards. Stage 3 done (2026-12-11) — organization details, form templates (with the required fields of the agreement template enforced) and generated form values in both languages, management agreements (create with checks, sign, import with customer and property matching); the API's answers are tested against the screens' own, exported by `src/data/rules-export.test.ts`. Contract import on the server (2026-12-11) — the document reader moved to Python (`app/core/documents.py`, `contracts.py`), checked against the screens' reader (`src/data/contracts-export.test.ts`); management agreements import owners, co-owners with shares, new properties and ownership; lease contracts import tenants, a new property if needed and the lease. The screens switch to it in stage 6. Stage 4 done (2026-12-12) — payment requests created by hand (generation from agreements stays with the Phase 2 billing engine), payments recorded and counted once verified (append-only, the paid status derived), pause with a reason and review date, cancel, the reminder schedule, messages kept word for word (email through an outbox and a sender interface — a local folder in development, the provider chosen at deployment; WhatsApp prepared for one-click sending), and the daily job (`app.cli run-reminders`), all checked against the screens' export (`src/data/payments-export.test.ts`). Next: 5 dashboard, to-do, search; 6 switch `src/data/api.ts` to the API, with add / edit forms. Still open as well: phone layout pass and home-screen install, file storage, error monitoring, the staging deployment, the Python port of the redaction rules.

Repo, CI, environments (local / staging / production), auth with 2FA, organizations and roles, RLS, i18n + RTL shell, audit log, file storage, error monitoring, deployment pipeline. Security baseline from [SECURITY.md](SECURITY.md): encryption of identifiers at rest, security headers, logs without personal data, the Python port of the redaction rules.
*Exit*: a user logs in with 2FA in Hebrew or English; the cross-organization isolation test (§10 #15) passes.

### Go-live on this computer (decided 2026-12-13)

Goal: the company works with its real data on this computer, in the browser, on PostgreSQL, with documents issued through Green Invoice (morning). In this order:

| # | Step | What it gives |
|---|---|---|
| 1 | **Stage 5 — dashboard, to-do, search** (API) | "Needs attention" from real records: urgent issues, approvals, payments to verify, WhatsApp messages to send, paused requests past their review date, leases ending; collections and debts from real payment requests; global search |
| 2 | **Stage 6 — the screens on the API** | `src/data/api.ts` calls the API (the sample implementation stays for tests and the demo); contract import from the server; payment requests: new request, record and verify a payment, pause / cancel, send, mark a WhatsApp message sent; reminder schedule; company settings; editing what an import created |
| 3 | **Green Invoice (morning)** | The Managing Director enters the API key (id and secret) in the settings — stored encrypted, never shown again, sandbox or production; "test connection"; customers matched to Green Invoice clients (created when missing); an **invoice-receipt (320)** for a verified payment — a receipt (400) for an exempt dealer — issued from the app, never twice (outbox with a stable key, a check before any retry); number and link kept on the payment; failures in a visible list |
| 4 | **VAT as a company setting** | Amounts before VAT (VAT added, as "plus VAT" in the agreements), amounts including VAT, or an exempt dealer (no VAT, receipts only); VAT rate in the settings. Set by the Managing Director; confirmed with the accountant |
| 5 | **The real-data setup** | A separate database for real data, empty (demo data refused), with its own keys; first registration from the browser; daily backups (`pg_dump`) to a folder outside the repository and a tested restore; the reminder job and the backup scheduled with Windows Task Scheduler; a step-by-step guide (README) |

Progress (2026-12-14): step 1 done. Step 2: the screens read from the API (`src/data/remote.ts`); new requests, recording, verifying and rejecting payments, cancelling, and the company settings page are done; lease import from the screens (`/tenants/import`) is done; still to do: editing what an import created. Steps 3 and 4: done (Settings page and `/api/invoicing`; documents per verified payment) — not yet tried against the Green Invoice sandbox. Step 5: built (`docs/RUNBOOK.md`); not yet run on the real data.

Real data comes in by importing the company's contracts (management agreements and leases) and checking every value before saving; corrections by editing. Claude never reads the real data: the user runs and checks it.

Not in this step: a hosted server and phone access (next), an email provider (until then email reminders fail visibly — send by WhatsApp), Excel import, the billing engine (Phase 2).

### Trial server for the customer (decided 2026-12-16)

Goal: the customer uses the system from any computer or phone, and sends problems and suggestions from inside it; they are fixed as ongoing work. Free to start, movable to paid plans without changes. Guide: [HOSTING.md](HOSTING.md).

| # | Step | Status |
|---|---|---|
| 1 | **Deployable package**: one Docker image (API, manager app, Tesseract with Hebrew), Render free web service in Frankfurt + Neon free PostgreSQL in the EU, `app.cli hosted-env`, migrations at start, the visitor's address behind the proxy, a CI job that builds and starts the image | Done 2026-12-16; not yet deployed |
| 2 | **Email through Brevo**: invitations, password reset, payment reminders | |
| 3 | **Feedback in the app**: "Report a problem" on every page, the Feedback page (conversation, status set by support), automatic error reports without personal data | Done 2026-12-16 |
| 4 | **Updates**: auto-deploy after CI (set in `render.yaml`), a "What's new" note in the app | Auto-deploy set |
| 5 | **Daily job and backups**: the reminder job on a schedule (GitHub Actions), encrypted backups of the hosted database to the user's computer | |
| 6 | **Phone pass**: layout at phone width, install to the home screen (PWA) | |
| 7 | **Privacy documents**: the agreement with the customer (controller / processor) and the security procedures, for a privacy lawyer's review. Real data goes on the server only after them, and after step 5 | |

### Phase 1 — Operational core (≈2–3 weeks)
Customers, properties (nested, with inherited ownership), ownerships and tenants over time, issues (lifecycle, assignment, professional, history — without quotes and approvals), professionals, property and customer history, form templates and document generation, leads pipeline with conversion, management agreements, leases (with options, guarantees), vendors, documents, tasks, global search, client and property cards, glossary-aligned naming.
*Exit*: the 10 real properties can be entered by hand.

### Phase 2 — Billing engine (≈2–3 weeks)
Billing plans and versions (fixed, percentage with explicit basis, add-on), partial-month and vacancy rules, monthly preview, idempotent charge generation, payment requests and reminders on a schedule (daily worker job, message log): email sent automatically, WhatsApp prepared for one-click sending from a pre-filled chat (no WhatsApp integration), manual payment entry with proof, verification, allocation, partial payments and credit balances, reminders, collections dashboard.
*Exit*: §10 scenarios #1, #2, #7 pass; one month is billed in staging.

### Phase 3 — Invoicing-provider integration (≈1–2 weeks)
Sandbox account, client matching, "Verify receipt and issue document", outbox + retries + exceptions queue, linking documents issued directly in the provider, daily reconciliation.
*Exit*: §10 #3, #4 pass against the sandbox.

### Phase 4 — Maintenance and approvals (≈2 weeks)
Quotes, approval card, re-approval on change, vendor document expiry blocking, owner-consent thresholds, emergency path and backup approver (configured but dormant while there is one user).
*Exit*: §10 #5, #11, #12, #14 pass.

### Phase 5 — Import, hardening and pilot (≈1–2 weeks)
Opening-data import with dry run and duplicate detection, backup restore drill, permission tests, performance check, privacy documents (database definition, retention), pilot criteria of §11.
*Exit*: §10 #6, #9, #10 pass; pilot go-live.

### After launch (each priced, specified and tested separately)
1. Tenant portal (requests, documents, payment requests, proof upload)
2. Bank statement import and accountant export + read-only accountant role
3. Cheques; then card payments and standing orders via a chosen provider
4. Indexation, late fees, payment plans
5. Employees and roles in production use; separation of duties for receipt verification
6. Buildings module: ledgers, HOA budgets, allocation rules, building dashboard (before the first building)
7. Leasing pipeline, lease lifecycle checklists (inspections, utility transfers)
8. Communication hub (templates, SMS, consent) and the WhatsApp intake bot (§8): service requests, new inquiries, request status, handoff to the team inbox. A good candidate to move earlier, right after the tenant portal or instead of it, since tenants use WhatsApp more readily than a portal
9. AI assistance (request triage, invoice / proof extraction, reply drafts, reading agreements the rules do not recognize) — only through the redaction layer — rules + known values + a local NER model on a worker without internet access, a leak check before every call, failing closed — and with a no-training, no-retention provider ([SECURITY.md](SECURITY.md) §2)

Estimates assume part-time work by the user with Claude writing most of the code; they are for sequencing, not commitments.

## 6. Before writing code

- [ ] Confirm the stack above (or name preferences)
- [ ] Hosting budget and region; domain name
- [ ] morning account: plan level with API access, sandbox credentials
- [ ] Email sending domain
- [ ] Sample (anonymized) data for the 10 properties and their agreements
- [ ] Decisions from spec §10 "Decisions Still Required" that block Phase 2: percentage-fee basis, partial-month and vacancy policy
- [ ] `git init` and a private GitHub repository
