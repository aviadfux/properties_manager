# 2026-12-11 — Importing customers, properties and tenants from contracts

## Asked
Before stage 4: make sure owners, properties and tenants can be imported from contracts.

## Decided (with the user)
- Both kinds: management agreements (owners, properties, agreement) and lease contracts (tenants, property, lease).
- A property not found is offered as a new one (block, parcel, unit, address, city from the text).
- All owners are imported: co-owners with ownership shares (equal unless given, must total 100), checked before saving. Ownership rows only for properties without current owners.
- The reader moved to Python; the browser will send the file to our own API (screens switch in stage 6).
- Several tenants on one lease = one Lease row per tenant, each with the full rent. **Stage 4 billing must count one contract's rows once.**

## Built (uncommitted at the time of writing)
- `apps/api/app/core/labels.py`, `documents.py` (file checks, Word reader with zip-bomb guard, no XML parser), `contracts.py` (agreement and lease extraction, `detect_kind`, `split_address`), `imports.py` (matches, suggestions, co-owner and lease checks).
- `apps/api/app/routers/contracts.py`: `/api/contracts/read`, `/read-text`, `/api/leases/import` and `/check`. `routers/agreements.py`: co-owners, shares, new properties, ownership rows.
- `apps/admin/src/data/contracts-export.test.ts` exports the screens' readings to `apps/api/tests/screens/contracts.json`; `tests/test_contracts.py` (44) and `tests/test_imports.py` (13).
- Docs: DATA_MODEL (import on the server, lease rows), SECURITY (server-side reading), BUILD_PLAN.

## Verified
- API: ruff clean, pytest 170/170. Admin: vitest 311/311, `tsc -b` clean.
- Python reader gives the same results as the screens on 20 texts and 8 Word files.

## Not verified
- No manual run of the new endpoints in a browser or with real contracts (the user plans to test with real data themselves).
- PDF still not supported.

## Next
- Stage 4: payment requests, reminders, outgoing messages, daily job (mind the one-row-per-tenant rent).
- Stage 6: screens use `/api/contracts/read` instead of reading in the browser.
