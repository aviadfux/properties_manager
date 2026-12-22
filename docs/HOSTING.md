# The trial server

A server on the internet, so the customer can use the system from any computer or phone, and send problems and suggestions from inside it. It costs nothing to start, and can move to paid plans later without changing the system.

| Part | Service | Free plan |
|---|---|---|
| The system (API, manager app, text recognition) | **Render**, a web service built from the [`Dockerfile`](../Dockerfile), Frankfurt | Sleeps after 15 minutes without visits; the first visit after that takes about a minute. 512 MB of memory |
| The database | **Neon** PostgreSQL, AWS Europe (Frankfurt) | 1 GB; pauses when idle and wakes by itself |
| Address | `https://<name>.onrender.com` | Your own domain can be added later |

Render's own free database is **not** used: it is deleted after 30 days.

**Before the customer's real data goes in**, read [SECURITY.md](SECURITY.md) and the privacy documents (the agreement with the customer and the security procedures, prepared for a lawyer's review). Until then, try it with invented data. Our own daily backups of the hosted database come in a later step; until then the server must not hold the only copy of real data.

## 1. Accounts (once)

1. **Neon** ([neon.com](https://neon.com)): sign up and create a project, **PostgreSQL 17**, region **AWS Europe Central 1 (Frankfurt)**. In the project, *Connect* shows the connection string of the owner role (e.g. `neondb_owner`). Keep the page open; don't paste the string anywhere except the command below.
2. **Render** ([render.com](https://render.com)): sign up with GitHub, and allow it to read the `properties_manager` repository.
3. In both: accept the data processing agreement (DPA), if the dashboard offers it, and turn on two-factor sign-in.

## 2. The server's settings (on this computer)

```powershell
cd apps\api
.venv\Scripts\python.exe -m app.cli hosted-env --support-email <your sign-in email> --keys-from .env.real
```

It asks for Neon's connection string without showing it, and writes `apps\api\.env.hosted`:

- the database connections: the owner, for migrations only, and `pm_app`, for the server, with a new password;
- the encryption keys;
- a setup code for the first registration;
- your email as support.

Git ignores the file. Save a copy in the password manager.

`--keys-from .env.real` uses the same encryption keys as the real data on this computer, so that data can be moved to the server later. Without it, new keys are made, and data from this computer can never be read there.

## 3. Create the service

1. In Render: **New → Blueprint**, choose the repository. It reads [`render.yaml`](../render.yaml): one web service, free plan, Frankfurt.
2. If the name `properties-manager` is taken, change it: it becomes the address.
3. Render asks for the secret values: copy each one from `.env.hosted`.
4. **Apply**. The first build takes about 10 minutes. On every start the server brings the database up to date (`app.cli setup`) and then serves; the owner's connection is not kept by the running server.

## 4. First sign-in

1. Open `https://<name>.onrender.com`. The first-registration screen asks for the setup code (`FIRST_RUN_CODE` in `.env.hosted`): register the customer's company, with yourself as its first user, then set up 2FA.
2. Add the customer's account (a temporary password you give them; they set up 2FA at their first sign-in):
   ```powershell
   $env:PM_ENV_FILE=".env.hosted"; .venv\Scripts\python.exe -m app.cli list-orgs
   $env:PM_ENV_FILE=".env.hosted"; .venv\Scripts\python.exe -m app.cli create-user --org <id> --email <their email> --name "<their name>" --role managing_director
   ```
   Invitations by email replace this when email (Brevo) is connected.
3. **More companies:** on the sign-in screen, *Register a new company* creates a further company with its own manager (the same setup code is needed). Each company starts empty and sees none of the others' data. An email can belong to one company only. Give the setup code only to someone who should be able to open a company here; to stop registrations, remove `FIRST_RUN_CODE` from the server's settings.
4. On a phone: open the address in the browser. Installing it to the home screen comes with the phone pass.

## 5. Feedback and fixes

- Everyone has **Report a problem** in the top bar. It opens a short form sent with the page's address.
- The **Feedback** page lists the items, the conversation on each, and their status. You are support (`SUPPORT_EMAILS`): you see all items, reply, and set the status. The menu shows how many are new.
- Errors are reported by the app itself: server errors and pages that failed to draw. They carry no personal data (SECURITY.md §4). The same error counts up on one item.
- Counts without opening the app: `$env:PM_ENV_FILE=".env.hosted"; .venv\Scripts\python.exe -m app.cli feedback-summary`.
- When you bring an item to Claude, describe it in your own words, without the customer's details.

**Updates:** every push to `main` that passes CI goes live by itself (`autoDeployTrigger: checksPass`). The migrations run at start. A failed start leaves the previous version running. Render's *Events* and *Logs* pages show what happened.

## 6. Day to day

- **Slow first visit:** the free service sleeps after 15 minutes. Paid plans don't.
- **Lost phone (2FA), new password, removing someone:** the same commands as in [RUNBOOK.md](RUNBOOK.md), with `$env:PM_ENV_FILE=".env.hosted"`.
- **Never** paste `.env.hosted`, a connection string or a key into a chat, an issue or an email.

## 7. Moving to paid plans

- Render: change the plan of the same service (about $7 a month, no sleeping).
- Neon: change the plan of the same project, or move the database with `pg_dump` / `pg_restore` and update the two connection strings in Render.

Neither changes the system or its data.
