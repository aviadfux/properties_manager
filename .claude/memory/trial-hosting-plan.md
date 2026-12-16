---
name: trial-hosting-plan
description: Trial phase of 2026-12-16 - hosted server for the customer (Render free + Neon EU), Brevo email, in-app feedback, privacy documents before real data
metadata:
  type: project
---

Decided with the user 2026-12-15/16: the customer gets the system on a hosted server to try it and send problems back, fixed as ongoing work.

- **Hosting:** free to start, movable later: Render free web service (Docker image with Tesseract + Hebrew, Frankfurt) + Neon free PostgreSQL (EU). Not Render's free database (deleted after 30 days). The host's free address (`<name>.onrender.com`), no domain yet. Guide: docs/HOSTING.md.
- **Email:** Brevo (not yet built).
- **Feedback:** in the app, not GitHub issues (the repo is public): "Report a problem" on every page, a Feedback page with conversation and status, automatic error reports without personal data. Support = SUPPORT_EMAILS (the user), a member of the customer's organization.
- **Real data:** the customer will use real data, but only after the privacy documents (agreement with the customer as controller / the user as processor, security procedures) are reviewed by a privacy lawyer, and our own backups of the hosted database exist. Until then: invented data.
- Order agreed: 1 deployable package, 3 feedback (done 2026-12-16), then 2 Brevo, 4 auto-deploy + "What's new", 5 daily job via GitHub Actions + encrypted off-site backups, 6 phone pass + PWA, 7 privacy documents.

**Why:** the user wants the customer to start playing with the system and report problems.

**How to apply:** keep secrets out of the public repo (values only in Render's dashboard, .env.hosted and Bitwarden); feedback items reach Claude only in the user's words. Related: [[go-live-local-plan]], [[security-first]], [[first-run-registration]].
