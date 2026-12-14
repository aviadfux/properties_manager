---
name: go-live-local-plan
description: Go-live decisions of 2026-12-13 - real data on this PC, contract import, Green Invoice invoice-receipt, VAT mode as a setting
metadata:
  type: project
---

Decided with the user 2026-12-13 (plan in docs/BUILD_PLAN.md, "Go-live on this computer"):

- Real data runs **on this PC first**: PostgreSQL in Docker, a separate database for real data with its own keys and backups. Hosted server later.
- Real data enters by **importing contracts** (agreements and leases), checked before saving. Claude never reads it.
- **Green Invoice (morning) integration**: the Managing Director enters the API key in the app (encrypted, write-only); documents are issued from the app: an **invoice-receipt (320) per verified payment** (receipt 400 for an exempt dealer).
- **VAT**: the user did not know; it is a company setting the manager chooses (before VAT / including VAT / exempt), default before VAT as in the agreements; to confirm with the accountant.
- Order: stage 5, stage 6 (screens on the API), Green Invoice, real-data setup. The user wants Claude to keep implementing in auto mode.

**Why:** the user wants to start working with real data the next day.
Status 2026-12-14: all built and committed locally (see `.claude/sessions/2026-12-13-go-live-green-invoice.md`); sandbox and real setup not yet run.

**How to apply:** prioritize what blocks real use; commit locally after each step with tests passing; ask before pushing. Related: [[payments-stage-4-decisions]], [[security-first]], [[github-remote]].
