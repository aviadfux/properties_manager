# 2026-12-14 → 12-16: PDF and scanned files, then the trial server and in-app feedback

## Asked
- Run the real-data setup (done by the user; `.env.real` saved in the password manager).
- Read PDF files, also scanned ones, in contract and lease import.
- Fix a PDF import error the user hit; fix the failed CI audit; push.
- Next phase: give the system to the customer to try, and get problems back from them to fix as ongoing work.

## Decided
- Scanned PDFs: Tesseract on the server (Hebrew + English), never an outside service.
- Trial: the customer uses **real data**, but only after the privacy documents and our own backups of the hosted database. Hosting is **free to start**: Render (Docker, Frankfurt) + Neon PostgreSQL (EU), on the host's free address. Email through **Brevo**. Feedback in the app, not GitHub issues, because the repository is public. Plan and order: `.claude/memory/trial-hosting-plan.md`, docs/BUILD_PLAN.md "Trial server".

## Built
- **PDF reading** (`app/core/pdf.py`, pypdf 7.4.0): Hebrew lines in reading order, whichever order the file stores them in. One bad page doesn't lose the file. `app.cli pdf-check FILE` prints counts only. **OCR** (`app/ocr.py`, Pillow 13.0.0): Tesseract runs through pipes, nothing is written to disk, at most 30 pages. Lines that Tesseract writes left-to-right are put back in order. `app.cli ocr-check` reports whether it is ready.
- Fixes: contract reading failed when the company had no email or phone; a server failure is no longer called a "damaged file"; React Router 8.5.4 (two advisories).
- **Deployable package:**
  - `Dockerfile` (the manager app built inside; Python 3.14 with Tesseract and Hebrew; runs as a non-root user) and `.dockerignore`.
  - `apps/api/scripts/hosted/start.sh`: migrates, then starts the server without the owner's connection string.
  - `render.yaml` (free, Frankfurt, deploys only after CI passes; secrets entered in the dashboard).
  - `app.cli hosted-env`: writes `.env.hosted` from Neon's owner connection string, with a new `pm_app` password, keys (optionally from `.env.real`) and a setup code. `app.cli list-orgs`.
  - `TRUST_FORWARDED_FOR`: behind Render's proxy, sign-in limits count the visitor's address, so everyone no longer shares the proxy's.
  - A CI job builds the image, checks Tesseract has Hebrew, starts it against a throwaway database, and checks the server process doesn't hold the owner's connection.
  - Guide: docs/HOSTING.md.
- **Feedback:**
  - Migration 0007: `feedback` (only the status and count change) and `feedback_notes` (append-only), both with row-level security.
  - `/api/feedback`: support (`SUPPORT_EMAILS`) and the Managing Director see all items; others see their own. Only support sets the status, and a reply from the sender reopens a closed item.
  - `/api/feedback/errors`: messages cleaned, the same error counted on one item, at most 100 a day.
  - `app.cli feedback-summary` prints counts only.
  - Screens: "Report a problem" in the top bar (sends the page's address), the Feedback page, a crash page.
  - `src/feedback/report.ts` sends failures of the system only (server errors, crashes), after redaction, without Hebrew words.
  - The "Sample data" label now shows only in the demo and the tests.

## Verified
- API: ruff and format clean; pytest all passing (including the real Tesseract test on this PC).
- Admin: tsc clean; vitest 358 passing; production build OK.
- The image was built on this PC and started against a scratch database:
  - migrations ran and `/api/health` answered;
  - the app is served at `/customers`;
  - Tesseract 5.5.0 has eng and heb;
  - `ocr-check` reports ready;
  - the owner's connection is not in the server process.

  This PC's HTTPS filter (Netspark) breaks npm and uv inside Docker. The local build used a copy of the Dockerfile that trusts the filter's certificate. The repository's Dockerfile doesn't need that.
- Not verified:
  - Render and Neon themselves (no accounts yet);
  - whether `autoDeployTrigger: checksPass` is accepted by Render's blueprint;
  - which address Render puts first in `X-Forwarded-For` (Render staff said the first is the client; check the sign-in audit after deploying);
  - the new CI job on GitHub (runs on the next push).

## Next
1. The user creates the Neon and Render accounts and follows docs/HOSTING.md. Check the first deploy, and whether the blueprint accepts `autoDeployTrigger`.
2. Brevo email: invitations and password reset (replacing `create-user` for the customer), payment reminders.
3. The daily job via GitHub Actions, and encrypted backups of the hosted database to the user's PC.
4. Phone pass and PWA; "What's new".
5. Privacy documents for the lawyer; then real data.
- Still open from before: editing what an import created; trying Green Invoice in its sandbox.
