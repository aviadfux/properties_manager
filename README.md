# Property Management System

A management system for property management companies: clients and leads, properties and buildings, agreements, recurring billing, payment requests and documents, maintenance with expense approvals, and a tenant portal. Built as a generic multi-organization product, deployed first for a single company.

## Repository layout

| Path | Contents |
|---|---|
| `docs/SPEC.en.md` | Specification — English (source language) |
| `docs/SPEC.he.md` | Specification — Hebrew (translation of the English) |
| `docs/BUILD_PLAN.md` | Stack, architecture and phased build plan |
| `apps/web/` | Public website (Next.js, static, Hebrew + English) |
| `apps/admin/` | Manager app (React + Vite), on the API's data |
| `apps/api/` | Python API (FastAPI + PostgreSQL): sign-in with 2FA, organizations, customers, properties, tenants and leases, issues and professionals, organization details, form templates, management agreements |
| `docs/DATA_MODEL.md` | Entities and relationships shared by the screens and the backend |
| `docs/SECURITY.md` | Personal data, AI use, and the security rules for the code and the team |
| `.claude/` | Claude Code settings for this repo: the `data-security` skill, and a block on reading real documents |

## Updating the specification

English is the source. Every change goes into both `SPEC.en.md` and `SPEC.he.md`, in the same place, so the two files keep the same headings, tables and numbering.

## Public website (`apps/web`)

Company details (name, phone, service area) are in `apps/web/site.config.ts`; all texts are in `apps/web/content/he.ts` and `apps/web/content/en.ts`.

```bash
cd apps/web
npm install
npm run dev     # http://localhost:3000 (Hebrew), http://localhost:3000/en/ (English)
npm run build   # static site in apps/web/out/
```

## Manager app (`apps/admin`)

Dashboard, to-do list, customers, properties (nested: complex › building › units), tenants, issues, professionals, payment requests with reminders, management agreements (export to print / PDF / Word, import from an existing agreement to create the customer), and form templates. Signing in goes through the Python API (`src/auth/`): first registration while the system is empty, sign-in with password and one-time code, 2FA set-up. The pages' data comes from the API through `src/data/remote.ts` (Vite points `@/data/api` there). The tests, and `npm run dev:sample` for a demo without a server, use the sample data in `src/data/sample.ts` through `src/data/api.ts`; `remote.test.ts` and `remote-parity.test.ts` check that both give the screens the same fields.

The dev server sends `/api` to the API at `127.0.0.1:8000`, so start the API first (below). Signing in needs it; without it the app says it cannot reach the server.

```bash
cd apps/admin
npm install
npm run dev     # http://localhost:5174 — add ?lang=en for English
npm run dev:sample  # the same app on the sample data, no API needed
npm run build   # type-check + static build in apps/admin/dist/
npm test        # all tests once (Vitest)
npm run test:watch  # re-runs the affected tests on every save
npm run redact -- path/to/file.docx  # a copy without personal details, safe to share
```

## Real data on this computer

A separate database, the API serving the built app at http://localhost:8000, daily backups and reminders: step by step in [docs/RUNBOOK.md](docs/RUNBOOK.md).

## The trial server

The same system on the internet for the customer to try (Render + Neon, free to start), with feedback from inside the app: step by step in [docs/HOSTING.md](docs/HOSTING.md).

## API (`apps/api`)

Python (FastAPI, SQLAlchemy, Alembic) on PostgreSQL. The manager app uses it for signing in.

Needs [uv](https://docs.astral.sh/uv/) and a local PostgreSQL — the simplest is Docker Desktop:

```bash
cd apps/api
docker compose up -d                      # PostgreSQL on this computer only
uv sync                                   # Python and the libraries, into .venv/
uv run python -m app.cli init-env         # .env with fresh keys (never committed)
uv run python -m app.cli setup            # creates / updates the tables
uv run uvicorn app.main:app --reload      # http://localhost:8000/api/docs
uv run pytest                             # tests, against a separate pm_test database
uv run python -m app.cli run-reminders    # the daily job: prepare reminders, send queued emails
```

Emails in development are not sent: they are written as `.eml` files to `apps/api/var/outbox/` (git-ignored) — open them with any mail program. On a server, email stays off (`email_not_configured` on the message) until a provider is set up. `run-reminders --date 2026-11-20` runs the job as if it were that day (development only).

**The first user:** open the manager app (`npm run dev` in `apps/admin`, http://localhost:5174). While the system is empty it offers a first registration: company name, your name, email and password; then you set up 2FA with an authenticator app on your phone. After that the registration is gone for good — further users are added by the manager (later) or from the command line:

```bash
uv run python -m app.cli create-org "My Company"                 # prints the organization id
uv run python -m app.cli create-user --org <id> --email me@example.com --name "My Name"
```

On a server, first registration also needs `FIRST_RUN_CODE` set in the environment (see `.env.example`); without it, it is off and the command line is the way.

Without Docker: install PostgreSQL 17, create a superuser `pm_owner` and a database `pm_dev`, and set the two URLs in `.env`.

| Path | Contents |
|---|---|
| `app/db/models.py` | The tables ([docs/DATA_MODEL.md](docs/DATA_MODEL.md)) |
| `app/db/rls.py` | Row-level security: the database keeps organizations apart, whatever the code does |
| `app/auth/` | Sign-in: password, one-time code (2FA), session cookie, rate limiting |
| `app/permissions.py` | What each role may do; checked on the server for every call |
| `app/routers/` | The endpoints: customers, properties, tenants, leases, issues, professionals, templates and forms, agreements, contracts, payment requests |
| `app/security/` | Encryption of ID numbers, password hashing |
| `app/messaging.py`, `app/integrations/email.py` | Payment-request messages, the daily reminder job, sending email |
| `app/cli.py` | Administration: set up the database, add an organization or a user, reset a password or 2FA; the reminder job |
| `migrations/` | Database changes, in order (Alembic) |
| `tests/` | `test_isolation.py` (spec §10 #15), `test_auth.py`, `test_customers.py` |

The API connects to the database as `pm_app`, a role that owns nothing and cannot bypass row-level security; migrations and `app.cli` connect as the owner. Adding a table: add the model, write a migration that also calls `rls.enable_rls_sql` and `rls.grants_sql` for it — `test_every_table_with_customer_data_is_protected` fails if that is forgotten.

Security and personal data: read [docs/SECURITY.md](docs/SECURITY.md) before working with real documents or adding an AI feature.

### Tests

Run `npm test` before every commit; CI (`.github/workflows/ci.yml`) runs a dependency audit, typecheck, tests and build on every push and pull request, and scans the history for passwords and keys. The clock is frozen at 2026-11-05 in tests (`src/test/setup.ts`), so results that depend on "today" are repeatable.

| File | Covers |
|---|---|
| `src/data/sample.test.ts` | Sample data obeys the database rules: valid references, no hierarchy cycles, ownership shares sum to 100 |
| `src/data/templates.test.ts` | Template placeholders, line markers, field labels in both languages, no typos in sample templates |
| `src/data/api.test.ts` | Business rules: inherited ownership, occupancy, history, professional coverage and suggestions, form values, the reminder job, agreements (create, import, duplicates, never overwriting) |
| `src/data/agreements.test.ts` | Reading agreements: every exported sample agreement reads back exactly (Hebrew, English, through Word); free-text agreements; Word files |
| `src/data/documents.test.ts` | Opening files: Word, text encodings (UTF-8/16, Windows-1255), old `.doc`, PDF, scans, damaged and oversized files; tracked changes in Word |
| `src/data/checks.test.ts` | Every check that blocks or warns before saving, and the export check noticing any changed field |
| `src/data/roundtrip.test.ts` | 150 random customers and agreements export and import back exactly (Hebrew, English, Word), and redaction hides every detail of each |
| `src/security/sensitive.test.ts` | ID check digit, masking, and redaction: no name, ID, phone, email, address, bank or card detail survives |
| `src/app.test.tsx` | Every page renders (English and Hebrew), and the main actions work: assign a professional, generate a form, send by WhatsApp, search, import an agreement (pasted and Word), create and sign one, masked IDs |

`api.test.ts` describes the behaviour the Python API must reproduce; when the backend arrives, the same cases become its pytest suite.
