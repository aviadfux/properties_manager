# Runbook: the real data on this computer

How to run the system with real data on this Windows computer: its own PostgreSQL database in Docker,
apart from the development one, the API serving the manager app at **http://localhost:8000**, a daily
backup and reminder job, and how to restore. Commands run in PowerShell from `apps\api` unless noted.

Real data never goes into the repository (it is public), the development database or a chat with an AI.

## What is where

| What | Where |
| --- | --- |
| Settings, keys, passwords | `apps\api\.env.real` (git-ignored). **Keep a copy in a password manager.** |
| The database | Docker container `pm-real-db-1`, volume `pm-real_pm_real_db`, port 5433 on this computer only |
| Backups | `BACKUP_DIR` in `.env.real` (default `%USERPROFILE%\PropertyManagerBackups`), the newest 30 |
| Daily job log | `apps\api\var\logs\daily.log` (counts and file names only) |

Without the keys in `.env.real` the encrypted fields (ID numbers, 2FA secrets) cannot be read, and a
backup restores without them. Losing `.env.real` and keeping only backups loses those fields.

## One-time setup

1. Docker Desktop is running. In `apps\admin`: `npm ci` then `npm run build`.
2. In `apps\api`, create the settings (new keys and passwords):
   ```powershell
   .venv\Scripts\python.exe -m app.cli init-real-env
   ```
   Optionally `--backup-dir D:\Backups\PropertyManager`. The folder must be outside the repository,
   preferably on a BitLocker-encrypted disk. Copy `.env.real` into your password manager now.
3. Start everything (from the project root, or `scripts\real\start.ps1` from `apps\api`):
   ```powershell
   powershell -ExecutionPolicy Bypass -File apps\api\scripts\real\start.ps1
   ```
   It starts the database, applies the migrations, and serves the app and the API at http://localhost:8000.
4. Open http://localhost:8000. The system is empty, so it offers the first registration: your company,
   your name, email and password, and the **first-run code** (`FIRST_RUN_CODE` in `.env.real`). Then
   set up 2FA with an authenticator app. After that, registration is closed for good.
5. Fill in the organization's details (settings), then import the contracts: management agreements
   (owners, properties, agreement) and leases (tenants, lease). Each import shows its checks before
   saving and never overwrites existing details.
6. Register the daily job (backup, then reminders) in Task Scheduler:
   ```powershell
   powershell -ExecutionPolicy Bypass -File apps\api\scripts\real\register-tasks.ps1
   ```
7. Check that a backup restores (see below), now and after any change to the setup.

Email is off (`EMAIL_BACKEND=none`): reminders are prepared as WhatsApp messages you send from the
Payments page. Demo data cannot be added to this database (`seed-demo` refuses outside development).

## Scanned PDF files (text recognition)

Word files and typed PDF files are read as they are. A **scanned** PDF (pictures of pages) needs text
recognition: **Tesseract**, a free program that runs on this computer — the scans are never sent anywhere.
It reads typed text, not handwriting; the import screens say which pages were recognized, so check those
values against the document.

1. Install Tesseract for Windows (the UB Mannheim build: github.com/UB-Mannheim/tesseract/wiki →
   `tesseract-ocr-w64-setup-5.x.exe`). In **Choose Components** open *Additional language data* and tick
   **Hebrew**. Keep the default folder, `C:\Program Files\Tesseract-OCR`.
   (Already installed without Hebrew: copy `heb.traineddata` from github.com/tesseract-ocr/tessdata_best into
   `C:\Program Files\Tesseract-OCR\tessdata`.)
2. Check it, in `apps\api`:
   ```powershell
   $env:PM_ENV_FILE=".env.real"; .venv\Scripts\python.exe -m app.cli ocr-check
   ```
   It should end with `Ready`. Installed elsewhere: add `OCR_COMMAND=<path to tesseract.exe>` to `.env.real`.
3. Restart the system (Ctrl+C in its window, then `start.ps1` again).

Without Tesseract, a scanned file gets a message saying so, and typed pages of a mixed file are still read.

A PDF that does not read: in `apps\api`, `.venv\Scripts\python.exe -m app.cli pdf-check <file.pdf>` prints what
the reader sees — pages, character and image counts, the program that made it, and where reading fails —
never any of the file's text, so its output can be shared when asking for help.

## Every day

- Start: `apps\api\scripts\real\start.ps1` (the database also starts on its own with Docker Desktop).
- The daily job runs at 07:00, or as soon as the computer is on. Check `var\logs\daily.log` now and then:
  a line starting with `FAILED` needs attention.

## Updating the system

After `git pull`: in `apps\admin` run `npm ci` and `npm run build`; in `apps\api` run `python -m uv sync`
(or `uv sync`). Then start again with `start.ps1`, which applies new migrations. Take a backup first:
```powershell
$env:PM_ENV_FILE=".env.real"; .venv\Scripts\python.exe -m app.cli backup
```

## Backups and restoring

- A backup by hand: the command above. The daily job does the same.
- **Check that a backup restores** without touching the real database. It restores the newest backup
  into a scratch database, counts the tables and records, and then drops it:
  ```powershell
  $env:PM_ENV_FILE=".env.real"; .venv\Scripts\python.exe -m app.cli restore-check
  ```
- **Restoring for real** (the database was lost or damaged). Stop the API first. Then:
  ```powershell
  docker exec pm-real-db-1 dropdb -U pm_owner pm
  docker exec pm-real-db-1 createdb -U pm_owner pm
  Get-Content -AsByteStream <backup file> | docker exec -i pm-real-db-1 pg_restore -U pm_owner -d pm --exit-on-error
  ```
  Windows PowerShell 5.1 has no `-AsByteStream`: use `cmd /c "docker exec -i pm-real-db-1 pg_restore -U pm_owner -d pm --exit-on-error < <backup file>"`.
  Then run `start.ps1`, which applies the migrations and sets the API's database password again.
- Copy backups somewhere off this computer from time to time (an encrypted external disk). A backup on
  the same disk does not survive a disk failure or a stolen laptop.

## If something goes wrong

- **The page says it cannot reach the server:** `start.ps1` is not running, or Docker Desktop is not.
- **Lost phone (2FA):** `$env:PM_ENV_FILE=".env.real"; .venv\Scripts\python.exe -m app.cli reset-2fa <email>`.
- **Forgotten password:** `... -m app.cli set-password <email>`.
- **A key or `.env.real` leaked:** stop, and follow docs/SECURITY.md §7.
