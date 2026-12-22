# Security and Personal Data

The system holds owners' and tenants' personal data: names, ID numbers, phone numbers, addresses, bank details, signed agreements. This file is the set of rules for the code, the team and AI tools. Requirements come from the spec (§8 Privacy and Data Protection, §9 AI Assistance, §9 Reliability and Security); the law is Israel's Privacy Protection Law and its Data Security Regulations (GDPR where relevant).

## 1. Data classification

| Class | Examples | Rules |
|---|---|---|
| **Identifier** | ID / company number (`tax_id`), passport | Encrypted at rest (column-level); masked on screen until revealed (`SensitiveValue`); the reveal is written to the audit log; never in URLs, logs or file names |
| **Financial** | Bank account, IBAN, card numbers | Full card numbers are never stored (spec §9). Bank details only where a payment needs them |
| **Contact** | Name, phone, email, postal address | Shown to users whose role needs them (spec §8); never in logs or error reports |
| **Documents** | Signed agreements, ID copies, payment proofs | Private file storage, time-limited links, scanned on upload; never in the database as text, never in the repository |
| **Free text** | Notes, messages, issue descriptions | May contain any of the above: treated as personal data |
| **Not personal** | Property type, area, amounts, dates, issue categories | — |

Collect only what a feature needs. When a field is not needed any more, delete it according to the retention policy (spec §8).

## 2. AI models

**Personal data is never sent to an AI service.** Not by the system, and not by the people building it.

In the system (when an AI feature is added, spec §9):

1. The text goes through `redact()` (`apps/admin/src/security/sensitive.ts`; Python port in `apps/api/core`) before it leaves. Names, IDs, phones, emails, addresses, bank and card details become tokens such as `[NAME_1]`; the same value always gets the same token.
2. Only the redacted text is sent. The token → value map stays in the system; `restore()` puts the real values back into the answer.
3. Values the system already knows (the customer's name, address) are passed to `redact()` as `known`, because free text can mention them without a label.
4. Providers: no training on our data, no retention (zero-data-retention terms), a data-processing agreement, data stored in an approved region. Keys in the secret manager, never in code.
5. Every call is logged with its purpose, the user and the token count — never the content.
6. AI output is a suggestion that a person confirms (spec §9). It never approves, verifies or issues anything.
7. A feature that cannot work on redacted text does not use AI.

The agreement import (`apps/admin/src/data/agreements.ts`) reads documents with fixed rules, inside the system, with no AI. Its "Privacy check" panel shows the redacted text — what an AI service would receive if AI-assisted reading is added later.

### Local redaction model (planned with the first AI feature)

The rules in `redact()` reliably catch structured details (IDs, phones, emails, bank and card numbers, anything after a label). They can miss a name or address written in free text without a label ("the tenant Moshe called about Herzl 12"). A **local** entity-recognition model closes that gap. It never replaces the rules.

```
text ─► 1. known values ─► 2. rules (redact) ─► 3. local NER model ─► 4. leak check ─► external AI
         (DB: name,          IDs, phones,         names, places,         known values +
          address, phone)    emails, labels…      organizations          rule patterns again
                                                                              │ any hit → block + log
```

1. **Layers, combined.** Everything any layer flags is hidden: the customer's known details from the database, the rules, and the model's findings. Same value → same token, as today.
2. **A span-tagging model, not a chat model.** A token-classification (NER) model marks exact spans and cannot rewrite or invent text; it runs on an ordinary CPU. Candidates for Hebrew: the DictaBERT models from Dicta (a NER variant); for English, standard NER models. Microsoft Presidio (open source, Python) is a framework for combining recognizers and accepts custom models. A local generative model (via Ollama) is a fallback only: slower, needs more hardware, and its output must be checked against the input (no added or changed text). Candidates are evaluated on our test set before one is chosen.
3. **Where it runs.** In the Python backend (`apps/api/core/redaction`), as a separate worker **without internet access**. Model files are downloaded once, pinned to a version and checked by hash. Nothing about the text is logged.
4. **Fail closed.** If the model is not available or times out, nothing is sent to the external AI — never a fallback to rules alone.
5. **Leak check before sending.** The outgoing text is scanned again for every known detail of the record and for the rule patterns; any hit blocks the call and is written to the audit log (without the value).
6. **Measured, not assumed.** A labeled test set of invented Hebrew and English texts (agreements, issue descriptions, messages, with names and addresses in free text) measures recall per entity type. Target: no missed ID, phone, email or bank detail; names and addresses ≥ 99% recall with the combined layers. Re-measured on every model or rule change (CI).
7. **Local first.** Where the local model can do the task itself (e.g. sorting an issue into a category), nothing is sent outside at all.

**Built so far** (`apps/api/app/redaction/`, tests in `tests/test_redaction.py`, invented texts only):

- `pseudonymize.py`: the layers in order of trust: known values, then rules (IDs after an ID word or with a valid check digit, phones, emails, bank accounts and IBANs, block and parcel, apartment numbers, labeled values, a name right before "ת.ז."), then addresses, then the name model. A later layer never splits an earlier one's span. Typed placeholders (`[PERSON_1]`, `[ADDRESS_1]`, `[ID_1]`…); `restore()` puts the values back and leaves unknown placeholders for the caller to reject. `leaks()` reports kinds only. `for_outside_service()` refuses without the name model (fail closed) and on any leak.
- **Streets named after people:** an address is marked whole before the name model runs: after a street word ("ברחוב", "מרח'", "שדרות"; "דרך" and "כיכר" only before a house number), or a street from the official list followed by a house number and a locality. A model "name" inside an address is dropped; a "name" that is a street right before a house number becomes an address. The contract's own words (הואיל, המשכיר, השוכר, דמי שכירות…) and the company's own name are never hidden; a locality alone is not hidden.
- `places.py`, `places.json`: Israel's localities and their streets from data.gov.il (public data, 1,331 localities, ~63,000 streets), refreshed with `app.cli places-update`; the forms contracts use ("תל אביב", "קריית") are accepted.
- **Not built yet:** the name model itself (the `Recognizer` interface is ready; until a model is installed, nothing can be sent out), the call to an outside service, and the measured test set (§6). Nothing in the system sends text out today.

Known limits: no model reaches 100%; Hebrew NER is weaker than English, especially for names that are also common words (אור, שקד). That is why the layers are combined, the leak check blocks, and a person reviews AI output.

While building (Claude Code, ChatGPT, any assistant): see §6.

## 3. Documents and files

- Read on our own systems only: the manager's browser, and the API (`/api/contracts/read`, `apps/api/app/core/documents.py`). Never sent to an outside service to be read or converted. The API reads the file in memory and keeps neither the file nor its text; the body is refused above 5 MB before it is read whole, Word XML is read with simple patterns (no XML parser, so no entity tricks), and each read is audited as `contract.read` with only the kind.
- Accepted: `.docx`, `.doc` (Word 97–2003), `.pdf` and `.txt` up to 5 MB. The Word reader checks the archive and stops at 20 MB of text (protection against zip bombs). Old `.doc` files are read on our own server only (`app/core/word97.py`, olefile pinned): in memory, only the document's main text through its piece table, with sizes checked; password-protected Word files are refused with a clear message. PDF files are read on our own server only (`app/core/pdf.py`, pypdf, at most 200 pages), sent as the request body without the file name; neither the file nor its text is kept. Password-protected PDFs are refused with a clear message. Scanned pages are read by text recognition on the same computer (`app/ocr.py`, Tesseract, at most 30 pages): each page image goes to it through a pipe, never to disk or an outside service, and its error messages never include its output. Recognized text is marked on the screens for extra checking.
- The text of an imported document is not stored; the original file goes to private storage (`file_id`), behind permission checks and time-limited links.
- Imports never overwrite existing details; the user checks every value before it is saved.

## 4. The application

| Control | Where |
|---|---|
| Content security policy: code, styles, fonts and data only from the app itself | `apps/admin/vite.config.ts` (built app) |
| No referrer: internal addresses are not passed to linked sites (e.g. wa.me) | `apps/admin/index.html` |
| React escapes all text; no `dangerouslySetInnerHTML` | all components |
| Personal data only in memory or in the database — never in `localStorage`, URLs or logs (the app stores only the UI language) | `apps/admin/src/i18n` |
| Money and messages cannot be rewritten: the API's database role may add payments and messages and change only their status columns (column-level grants); never an amount, a date or a message's text, and never delete | `apps/api/migrations` (0005), `app/db/rls.py` |
| Email: the development outbox writes emails (personal data) to `apps/api/var/outbox`, git-ignored, refused outside development; file names carry no address; provider errors are stored as codes, never their text | `apps/api/app/integrations/email.py` |
| Green Invoice (morning), the company's invoicing provider: its API key is checked before it is saved, encrypted at rest, never returned or logged (only its last 4 characters are shown); only the Managing Director sets it. A document sends only what it needs: the customer's name, ID number, email and billing address, and the payment. Errors keep the provider's code and a short message, never the request | `apps/api/app/invoicing.py`, `app/integrations/greeninvoice.py`, `app/routers/invoicing.py` |
| The reminder job connects as the API's role, one organization per transaction (row-level security applies); it learns the organizations from `app_organization_ids()`, which returns ids only; its output is counts | `apps/api/app/messaging.py`, `app/cli.py` |
| Feedback and error reports: stored in the organization's own data (row-level security); what someone wrote is never rewritten (column-level grants, notes append-only). The form asks not to write ID numbers, bank details or passwords. Errors are sent by the app without the page's data: the error's kind, a message redacted in the browser and cleaned again on the server, and the page's address with record ids replaced; never a stack trace or a request | `apps/api/app/routers/feedback.py`, `apps/admin/src/feedback/report.ts` |
| The hosted server (docs/HOSTING.md): one image without secrets (`.dockerignore` keeps out `.env` files and documents), run as a user that cannot change its code; the database owner's connection is used only to migrate at start and is removed from the server process's environment; database and server in the EU; secrets only in the host's environment settings and the password manager; first-run registration, and registering a further company from the sign-in screen, needs the setup code (a new company starts empty and is kept apart by row-level security; the API can create one only through a database function, migration 0008) | `Dockerfile`, `apps/api/scripts/hosted/start.sh`, `render.yaml` |
| Phase 0 (server): 2FA, roles checked on the server for every call, export and file (spec §8), row-level security per organization, audit log, rate-limited login, encryption in transit and at rest, security headers (`frame-ancestors 'none'`, HSTS, `X-Content-Type-Options`) | `apps/api` |

## 5. The code and the repository

The repository is **public**.

- No real data, ever: sample and test data are fictitious (`example.com` emails, invented names and numbers). Real documents stay outside the repository; `.gitignore` excludes `private/`, `*.docx`, `*.pdf`, `*.xlsx` and redacted copies.
- No secrets: `.env` files are ignored; keys live in the secret manager. CI scans the whole history for keys and passwords (gitleaks) on every push.
- Dependencies: exact versions, a lock file, `npm audit` (high and critical) in CI for both apps. Prefer the platform over a new library when the job is small (the Word reader and writer use the browser's built-in decompression instead of a zip library).
- Python libraries: `pip-audit` in CI for the libraries the API runs with. One advisory is skipped, by its ID: CVE-2026-137940, a crash in Pillow's `ImageMath` divide and modulo, which has no fixed release (13.0.0 is the newest, and older versions have it too). The API never uses `ImageMath`, and `tests/test_dependencies.py` fails if it ever does. Remove the skip in `.github/workflows/ci.yml` as soon as Pillow releases a fix.
- Every change runs the security tests (`src/security/sensitive.test.ts`, the agreement import tests).

## 6. Working with AI coding assistants

Claude Code in this repo loads the `data-security` skill (`.claude/skills/data-security/SKILL.md`) and is blocked from reading `private/`, Word, PDF and Excel files and `.env` files (`.claude/settings.json`).

- Never paste or attach a real agreement, ID, bank statement or customer list into an assistant.
- To debug with a real document, make a redacted copy first, read it yourself, and share only the copy:

  ```bash
  cd apps/admin
  npm run redact -- ~/Documents/agreement.docx --known "Owner Name"   # .docx, .txt, and .doc on macOS
  # → ~/Documents/agreement.redacted.txt
  ```

- Better still, reproduce the problem with invented details and add it as a test case.

## 7. Incidents

If personal data may have been exposed (a lost laptop, a key in a commit, a document sent to the wrong place): revoke keys and sessions first, then record what was exposed, to whom and when, and follow the breach-notification procedure (spec §8; the Privacy Protection Authority must be notified of a serious incident). A secret found in git history is rotated, not just deleted.
