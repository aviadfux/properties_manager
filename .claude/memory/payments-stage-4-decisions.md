---
name: payments-stage-4-decisions
description: How payment requests are created, how payments count, and how email is sent (decided for API stage 4)
metadata:
  type: project
---

Decided with the user 2026-12-12, for API stage 4 (payment requests and reminders):

- **Creation:** payment requests are created by hand (Managing Director / finance) for now. Monthly generation from management agreements waits for the Phase 2 billing engine, which still needs the spec decisions on the percentage-fee basis and the partial-month / vacant-unit rule.
- **Payments:** an employee records a payment; it counts only once the Managing Director or finance verifies it. Payments are append-only rows; "paid" / "partially paid" is derived from verified payments. No allocation, credit balances or invoicing until Phases 2–3.
- **Email:** no provider chosen yet. Sending goes through a sender interface: a git-ignored local folder in development, "not configured" (visible failure) on servers; the provider is chosen at deployment.

**Why:** the user chose the recommended option for each question.
**How to apply:** don't build automatic request generation or pick an email provider without asking; keep payments append-only with verification. Related: [[no-whatsapp-integration]], [[security-first]], [[build-team-and-plan]].
