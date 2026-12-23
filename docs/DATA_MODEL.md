# Data Model

The shared contract between the admin screens (`apps/admin`, TypeScript types) and the backend (`apps/api`, SQLAlchemy models + Pydantic schemas). Requirements: [SPEC.en.md](SPEC.en.md). This file covers the entities needed for Phase 1 and the first admin screens; it grows with each phase.

## Principles

- **One fact, one place.** A relationship is stored once and derived everywhere else. A customer's tenants are derived through their properties' leases, never stored on the customer.
- **History is kept, not overwritten.** Relationships that change over time (ownership, leases) have `start_date` / `end_date`. "Current" means the row whose period contains today.
- **Deleting is for mistakes only.** A customer, property, tenant, lease, ownership or management agreement can be deleted only when nothing refers to it (found from the foreign keys, plus issues reported by a customer or tenant); otherwise the API answers 409 `in_use` with the tables that still use it. Deleting a property or a customer also deletes their ownerships (the other side stays); deleting an agreement also deletes its property list. So a wrong agreement import is undone by deleting the agreement, then the customer and any property it added. Anything with history is ended instead: a customer becomes inactive, a lease or an ownership gets its end date. The audit log keeps every deletion. Erasing personal details on a privacy request is separate and waits for the retention periods (spec §8).
- **Snapshots where history matters.** An issue stores the customer that owned the property when it was opened, so closing or reassigning ownership later does not move old issues to the new owner.
- **Every row belongs to an organization** (`organization_id`), enforced by row-level security (spec §1, §8).
- **Money** is an integer in minor units (`amount_minor`, agorot) plus a currency code. **Dates** are calendar dates; **timestamps** are UTC and displayed in the organization's time zone.
- **IDs** are UUIDs. Records people talk about also get a short human number per organization (e.g., issue `#1042`).

Common fields on every entity: `id`, `organization_id`, `created_at`, `updated_at`. A link between two entities includes the organization (`organization_id` + `id`), so a row can never point to another organization's row.

## Diagram

```
                ┌──────────────┐
                │ Organization │
                └──────┬───────┘
                       │ (every entity)
 ┌──────────┐   ┌──────┴───────┐   ┌──────────┐   ┌──────────┐
 │ Customer │──<│  Ownership   │>──│ Property │──<│  Lease   │>──┐
 └────┬─────┘   │ start / end  │   └────┬─────┘   │start/end │   │
      │         └──────────────┘        │         └──────────┘   │
      │                                 │                   ┌────┴─────┐
      │         ┌──────────────┐        │                   │  Tenant  │
      └────────<│    Issue     │>───────┘                   └──────────┘
                │ reporter ────┼──> Customer | Tenant | User
                │ assignee ────┼──> User
                │ professional ┼──> Professional
                └──────┬───────┘
                       │
                ┌──────┴───────┐
                │ IssueEvent   │  (status changes, notes, attachments)
                └──────────────┘
```

`A ──< B` means one A has many B. Property also has `parent_id → Property` (a unit in a building, a building in a complex). Customer ──< PaymentRequest ──< OutgoingMessage; Customer ──< ManagementAgreement >──< Property; FormTemplate is used by ReminderRule and for generated documents.

## Entities

### Customer
The property owner who contracts with the company for management (spec glossary: "Customer (client)").

| Field | Type | Notes |
|---|---|---|
| `number` | int | Human number per organization |
| `kind` | enum `individual` \| `company` | |
| `name` | str | Full name or company name |
| `tax_id` | str? | ID number / company number. **Identifier**: encrypted at rest, masked on screen ([SECURITY.md](SECURITY.md)). A keyed fingerprint (`tax_id_index`) is stored next to it, to find duplicates without decrypting |
| `phone` | str | E.164 format |
| `email` | str? | |
| `billing_address` | str? | |
| `preferred_language` | enum `he` \| `en` | |
| `preferred_channel` | enum `whatsapp` \| `email` \| `phone` | |
| `status` | enum `active` \| `inactive` | `inactive` after offboarding |
| `notes` | text? | Internal only |

Derived: properties (current ownerships), tenants (active leases on those properties), open issues, agreements.

Possible duplicates (spec §2): an existing customer with the same `tax_id` (digits only), email (case-insensitive) or phone (last 9 digits) is offered before a new customer is created.

### Property
Anything the company manages: a complex, a building, an apartment, office, shop, parking space or storage room. Properties nest: a unit can be part of a building, a building part of a complex, a parking space part of a building. A unit can also exist without a managed building.

| Field | Type | Notes |
|---|---|---|
| `number` | int | Human number per organization |
| `kind` | enum `complex` \| `building` \| `apartment` \| `office` \| `shop` \| `commercial` \| `parking` \| `storage` \| `other` | `complex` and `building` usually contain others, but any property may |
| `parent_id` | FK Property? | The property this one is part of. No cycles (checked on save) |
| `address` | str | Street and number |
| `city` | str | |
| `unit` | str? | Apartment / unit number |
| `floor` | int? | |
| `area_sqm` | decimal? | |
| `rooms` | decimal? | |
| `block` / `parcel` | str? / str? | Land registry גוש / חלקה. Identify the property in agreements and powers of attorney, and match it on import (units in one building share them; the address decides) |
| `notes` | text? | |

Derived: current customer (ownership), current tenants (active leases), parts (children, recursively), occupancy. A property without parts is `occupied` if it has an active lease, else `vacant`; a property with parts is `occupied` / `partial` / `vacant` from its innermost units. Dashboard occupancy counts units without parts only. A property's issues, leases and history include those of its parts.

Address and city are stored on every property, also on units (they are prefilled from the parent when a unit is created, and may differ — a building with two entrances).

### Ownership
Links a customer to a property over time. Supports co-owners.

| Field | Type | Notes |
|---|---|---|
| `customer_id` | FK Customer | |
| `property_id` | FK Property | |
| `share_percent` | decimal | 100 for a single owner |
| `start_date` | date | |
| `end_date` | date? | Open = current |

Rule: for a property, current shares sum to 100. A property with no ownership rows of its own **inherits** the owners of its nearest ancestor that has them (a building owned as a whole: its units have no rows). A unit sold separately gets its own rows, which take precedence. The **managing customer** of a property is the owner on its active management agreement; until agreements exist (Phase 1), it is the current owner with the largest share.

### Tenant
A person or business occupying a property under a lease. Separate from Customer: a tenant is not a party to the management agreement.

| Field | Type | Notes |
|---|---|---|
| `number` | int | |
| `kind` | enum `individual` \| `company` | |
| `name` | str | |
| `tax_id` | str? | |
| `phone` | str | E.164 |
| `email` | str? | |
| `preferred_language` | enum `he` \| `en` | |
| `notes` | text? | |

Derived: current properties (active leases) and, through them, their landlords (customers).

### Lease
Links a tenant to a property over time.

| Field | Type | Notes |
|---|---|---|
| `property_id` | FK Property | |
| `tenant_id` | FK Tenant | Several tenants per lease = several rows, each with the contract's full rent (billing must count the rows of one contract — same property, dates and rent — once) |
| `start_date` | date | |
| `end_date` | date | |
| `monthly_rent_minor` | int | Used for percentage fees (spec §4) |
| `currency` | str | `ILS` |
| `status` | enum `active` \| `ended` \| `upcoming` | Derived from the dates when read; not stored, so it cannot go stale |

### Issue
A service request about a property (spec §7).

| Field | Type | Notes |
|---|---|---|
| `number` | int | Shown as `#1042` |
| `property_id` | FK Property | **Required** — where the problem is |
| `customer_id` | FK Customer | Snapshot of the managing customer when opened |
| `reporter_type` | enum `customer` \| `tenant` \| `user` | |
| `reporter_id` | UUID | Points to the reporter entity |
| `assignee_id` | FK User? | Employee responsible |
| `professional_id` | FK Professional? | Who does the work. Must be active; suggested by trade = category and service area = property city, but any active professional may be chosen |
| `title` | str | Short summary |
| `description` | text | |
| `category` | enum `plumbing` \| `electrical` \| `hvac` \| `structural` \| `appliances` \| `pests` \| `locks` \| `elevator` \| `cleaning` \| `other` | |
| `location` | str? | Where in the property |
| `urgency` | enum `low` \| `normal` \| `high` \| `emergency` | Verified by an employee (spec §7) |
| `status` | enum (below) | |
| `opened_at` | timestamp | |
| `closed_at` | timestamp? | |
| `resolution` | text? | Required to close |
| `actual_cost_minor` | int? | Required to close, or 0 with "no cost" |

Statuses (spec §7): `new` → `under_review` → `awaiting_quote` → `awaiting_approval` → `approved` → `scheduled` → `in_progress` → `awaiting_signoff` → `closed`; `cancelled` from any open status. Open = not `closed` / `cancelled`.

Workflow rules (`apps/api/app/core/issues.py`):
- Work may move forward, skip steps or go back between open statuses (a rejection returns the request for revision).
- Only someone who may approve (the Managing Director) can move an issue from before approval (`new` … `awaiting_approval`) to `approved` or later, or close it with a cost above 0 without approval: every expense is approved (spec §7–8). Phase 4 replaces this with the approval record (approver, authority, amount, quote version).
- `closed` needs `resolution` and `actual_cost_minor` (0 = no cost) and sets `closed_at`; `cancelled` also sets `closed_at`. A closed or cancelled issue can be reopened, only to `under_review`; `closed_at` is cleared.
- The reporter is a customer or tenant of the organization, or a member of its team; the assignee is an active member; the professional is active.
- Every status change, note, assignment and professional change adds an `IssueEvent`.

### IssueEvent
Append-only history of an issue: status changes, notes, attachments, assignment changes. The API's database role may add and read, never change or delete.

| Field | Type | Notes |
|---|---|---|
| `issue_id` | FK Issue | |
| `kind` | enum `status` \| `note` \| `attachment` \| `assignment` \| `professional` | |
| `professional_id` | FK Professional? | For `professional` events; empty = removed |
| `assignee_id` | FK User? | For `assignment` events; empty = unassigned |
| `actor_type` / `actor_id` | | Who did it |
| `from_status` / `to_status` | enum? | For `status` events |
| `body` | text? | Note text |
| `internal` | bool | Internal notes are never shown to tenants (spec §7). Status changes are not internal |
| `at` | timestamp | |

### Professional
A plumber, electrician, contractor or other service provider who does work on issues (the spec's "vendor"). Never logs in.

| Field | Type | Notes |
|---|---|---|
| `number` | int | |
| `kind` | enum `individual` \| `company` | |
| `name` | str | Business or person name |
| `contact_name` | str? | |
| `tax_id` | str? | |
| `phone` | str | E.164 |
| `email` | str? | |
| `trades` | enum[] | Issue categories they handle |
| `service_area_ids` | FK ServiceArea[] | Regions they serve |
| `extra_cities` | str[] | Single cities served outside those regions |
| `rating` | int 1–5? | Internal |
| `active` | bool | Inactive professionals cannot be assigned |
| `notes` | text? | |

Derived: **coverage** (the cities of their regions plus the extra cities), **working now** (cities of their open jobs, busiest first), open jobs, job history and total cost (issues with this `professional_id`).

Suggestions for an issue rank active professionals by: right trade (category), coverage includes the property's city, already working in that city now (open jobs there), then rating. Phase 4 adds documents with expiry (insurance, licences), which block assignment when expired (spec §7).

### ServiceArea
A region the organization works in, made of cities (e.g. Gush Dan = Tel Aviv, Ramat Gan, Givatayim, …). Editing a region's cities changes the coverage of every professional who serves it.

| Field | Type | Notes |
|---|---|---|
| `name` | str | |
| `cities` | str[] | Becomes FK City once cities are a table (with the property's city) |

### History (derived, not stored)
The history on a property or customer card is a view over existing rows, newest first: ownership periods, leases (start–end, rent) and issues (with professional, resolution and actual cost). A property's history includes its parts. A customer's history covers their ownership periods (also past ones), the leases on those properties that overlap the ownership period, and issues whose `customer_id` snapshot is the customer. Summary: number of leases, tenants, issues, total repair cost, professionals used.

### ManagementAgreement
The contract between the company and an owner (spec §2). Created from the customer's details and exported as a document, or imported from an existing document.

| Field | Type | Notes |
|---|---|---|
| `number` | int | Human number per organization |
| `customer_id` | FK → Customer | |
| `property_ids` | FK[] → Property | Through a join table (`agreement_properties`, with `position`: the first is the main property); a complex or building covers its parts |
| `start_date` / `end_date` | date / date? | No end date: until either side ends it |
| `fee_model` | enum `fixed` \| `percent_of_rent` \| `percent_with_minimum` | `percent_with_minimum`: the percentage or the monthly minimum, whichever is higher |
| `fee_minor` / `fee_percent` | int? / decimal? | The amount (fixed fee or monthly minimum) and the percentage the model uses; the other is empty |
| `plus_vat` | bool | The fee is before VAT |
| `billing_frequency` | enum `monthly` \| `quarterly` | When the fee is charged; `monthly` by default |
| `approval_threshold_minor` | int? | Owner consent above this cost (spec §7) |
| `language` | enum `he` \| `en` | |
| `source` | enum `generated` \| `imported` | |
| `file_id` | FK? → File | The imported or signed document, in private file storage (the sample keeps only `file_name`) |
| `signed_at` | date? | Empty = draft |

Status (derived): `draft` (not signed) → `upcoming` / `active` → `ended` (after `end_date`). Billing-plan versions (spec §4) come in Phase 2.

Database rules: `end_date` after `start_date`; only the fee of the chosen model is stored (`fixed` = amount only, `percent_of_rent` = percentage only, `percent_with_minimum` = both); percentage 0–100; amounts not negative. Signing sets `signed_at` once. Numbers start at 3001. Creating, importing and signing are the Managing Director's (pricing, spec §8); property managers and finance may view. In the API (`apps/api/app/core/agreements.py`, `checks.py`) the checks below are enforced on save (422 with the list of checks) and offered before saving (`/check` endpoints).

**Export:** a FormTemplate with context `agreement` renders the agreement (fields `agreement.*` and `customer.*`); dates are numeric (`31/12/2026`). It is printed, saved as PDF, or downloaded as a Word file built in the browser (`apps/admin/src/data/docx.ts`).

**Import** (`apps/admin/src/data/agreements.ts`; the API receives only the checked details, never the document's text, and matches customers and properties in `apps/api/app/core/agreements.py`): the document's text is read where it is opened (`.docx` or `.txt`; PDF later) — never by an outside service. Rules: a heading naming the owner ("## The owner", "הבעלים") marks the owner's section; labeled lines ("Name:", "ת.ז.:", "Phone:") give the values; the company's own name, phone and email are ignored; free text falls back to patterns ("between … and Moshe Levi, ID …") marked "please check". IDs are checked with the Israeli check digit. Property addresses are matched to existing properties. The user checks every value; an import into an existing customer only fills empty fields. The document's text is not stored. An agreement exported by the system always imports back exactly (tested with 150 random agreements per run).

Files are recognized by content, not name (`apps/admin/src/data/documents.ts`): `.docx`, and text in UTF-8, UTF-16 or Windows-1255; PDFs and old `.doc` files go to the server (`apps/api/app/core/pdf.py`, `word97.py`); password-protected files, scans without text, damaged and oversized files each get a specific message. Parsing: Israeli and international phones; day-first dates, including Hebrew and English month names, only real calendar dates; names without titles or "(hereinafter …)"; co-owners, a fee "plus VAT" and reversed dates are flagged. Parties in blocks ("בין / לבין", also "בין : name" on one line, designated by "(להלן: …)" or "(שתיקרא להלן: …)"): a party's address comes only from its own block, and is left empty when its street is blank there, never taken from elsewhere in the text. The property comes from a properties section, a "Property address:" label, or else the recitals ("הואיל …", read as one sentence over several lines): street, city, apartment number ("דירה מס' 12") and block and parcel. Floor and rooms ("קומה חמישית", "בקומה 2", "בת 3.5 חדרים", "Rooms: 3") come from the sentence that names each property, and with a single property from anywhere in the contract outside the company's details; agreements and leases use the same rules (`details_in` / `detailsIn`), and both fill a new property's fields for the person to check. Text from PDF files has punctuation at the edge of numbers put back where it was typed ("הדקל ,5" → "הדקל 5,").

**Checks** (`apps/admin/src/data/checks.ts`, enforced by the data layer, shown before saving): errors block saving — name, phone, email, start and end dates, fee range, a duplicate agreement (same customer, start date and properties); warnings ask for a look — ID check digit or a passport, an unusual fee, a property already under another agreement for the same period, recorded as someone else's, or not found, a possible duplicate customer. **Export check:** every generated agreement document is read back with the import rules and compared with its record, field by field; a Word file is read back before it is saved. Agreement templates must use the fields in `AGREEMENT_REQUIRED`; the editor lists any that are missing.

Documents made from an agreement (FormTemplate context `agreement`; the main property's fields are available too): the **agreement** itself (`importable`: states every detail, checked against the record, imports back), a **power of attorney** (all current owners of the main property sign; appoints the company's representative; property with block and parcel), and a **price quote** (sent before signing, from a draft agreement). The import also reads the usual Israeli layout: parties as "בין … לבין" blocks (the designation "(להלן: …)" says which is the owner), the property in the recitals with its block and parcel, the term starting on signing, and fees such as "8.5% or ₪400, whichever is higher, plus VAT, at the start of each quarter".

**Import from contracts on the server** (`apps/api/app/core/documents.py`, `contracts.py`, `imports.py`; ported from the screens' reader and checked against it with exported test texts and Word files): `POST /api/contracts/read` takes the file itself (`.docx`, `.doc`, `.pdf`, `.txt`, 5 MB) and `/api/contracts/read-text` takes text; `kind` is `agreement` or `lease`. The answer holds the values found, matching customers or tenants, the property (matched, or offered as a new one with block, parcel, unit, address and city) and the checks. Nothing is saved by reading.
- `POST /api/agreements/import` (with `/check`): the owner, **co-owners** (each checked like a customer; shares equal unless given, must add up to 100), **new properties** created in document order, the agreement, and ownership rows — only for properties that have no current owners.
- `POST /api/leases/import` (with `/check`): tenants (existing ones get only their empty details filled), a new property if needed, and one Lease row per tenant. Errors: no tenant, missing or reversed dates, missing or impossible rent. Warnings: a possible duplicate tenant, a property with parts or already let for those dates, a landlord who is not a current owner.
- Permissions: agreements need `agreements_write`; leases need `leases_write` and `tenants_write`, plus `properties_write` for a new property.

### FormTemplate
A template for a printable document (handover protocol, work order…) or for a message (payment request, reminder).

| Field | Type | Notes |
|---|---|---|
| `name` | str | |
| `context` | enum `lease` \| `property` \| `customer` \| `tenant` \| `issue` \| `payment_request` \| `agreement` | The record a form is generated from; decides the available fields |
| `kind` | enum `document` \| `message` | |
| `body` | map language → text | Text with `{{field}}` placeholders; at least one language |
| `importable` | bool | Context `agreement` only: the template is the agreement itself (must use every field in `AGREEMENT_REQUIRED`; the API refuses to save one that does not) |

Generated values print full ID numbers only for roles that may reveal them (masked otherwise), and every generation is written to the audit log (record only, never values). Editing templates is the Managing Director's.

### Organization details
The company's own details, on the organization: `name`, `tax_id` (company number), `representative` (signs documents, appointed in powers of attorney), `phone` (E.164), `email`, `address`, `bank_details` (encrypted at rest), `vat_mode` (`before_vat` \| `including_vat` \| `exempt`; default `before_vat`, as "plus VAT" in the agreements) and `vat_rate` (percent, default 18). Printed as `{{company.*}}`; ignored when reading an owner's details from an agreement. Every member may read them; the Managing Director edits them.

Template rules (`apps/admin/src/data/templates.ts`, ported to `apps/api/app/core/templates.py`; the values per record type in `forms.py`, formatted like the screens in `formatting.py`): placeholders per context are a fixed list; a known field without a value renders as "—" and is reported; an unknown field is left as written and reported. Line markers for documents: `#` title, `##` section, `###` subsection, `-` bullet, `[ ]` checkbox, `---` divider, underscores = blank to fill by hand. Generated documents are rendered in the template's language and direction, and printed, saved as PDF or downloaded as Word. Later: save the generated PDF to the record's documents.

### PaymentRequest, Payment, ReminderRule, OutgoingMessage

In the API since stage 4 (`app/db/models.py`, migration 0005; rules in `app/core/collections.py`, checked against the screens' export `src/data/payments-export.test.ts`). Requests are created by hand for now; the billing engine (Phase 2) will create them from agreements.

**PaymentRequest**: `number` (from 1001; the demo continues the sample's), `customer_id`, `property_id?`, `description`, `amount_minor` (> 0), `currency`, `issue_date` (when it goes out; default today), `due_date` (≥ issue date), `state` (`scheduled` \| `sent` \| `paused` \| `cancelled`), `paused_reason` (required when paused), `review_date?` (when a dispute is looked at again, spec §5), `cancelled_reason?`. The amount never changes: a wrong request is cancelled and made again. A request with payments recorded is not cancelled (a correcting entry, Phase 2).
The **status** shown is derived: `cancelled` and `paused` as stored; otherwise `paid` / `partially_paid` from the verified payments; otherwise `scheduled` or `sent`. Balance = amount − verified payments. Overdue = past `due_date` with a balance, unless cancelled (a paused request is still overdue: the pause only stops reminders).

**Payment**: `payment_request_id`, `amount_minor` (> 0), `paid_on` (not in the future), `method` (`bank_transfer` \| `other`), `note?`, `recorded_by`, `status` (`pending` → `verified` \| `rejected`), `decided_by`, `decided_at`, `rejected_reason` (required when rejected). Recorded by an employee, it counts only once verified (spec §5: a screenshot of a transfer is not proof). Recording more than the balance minus what waits for verification is refused (no credit balances before Phase 2). The API may insert payments and change only the verification columns; never the amount, date or request, and never delete (column-level grant).

**ReminderRule** (per organization): `anchor` (`issue_date` \| `due_date`), `offset_days` (−60…120; −3 = three days before), `channel` (`preferred` \| `whatsapp` \| `email`), `template_id` (a `payment_request` message template), `active`. `issue_date + 0` is the payment request itself. Defaults follow spec §5: the request, −3, 0, +7, +14. Shown in schedule order: the request first, then by days from the due date.

**OutgoingMessage**: `payment_request_id`, `customer_id`, `rule_id?` (empty = sent by hand), `template_id`, `channel`, `to`, `subject?` (email), `body` (the text exactly as sent), `status` (`ready` \| `queued` \| `sent` \| `delivered` \| `failed` \| `withdrawn`), `created_by?` (empty = the job), `sent_at`, `attempts`, `error` (a code, never the provider's text). The API may insert messages and change only the delivery columns; never the text, never delete. `withdrawn`: prepared but never sent — the request was paid, paused or cancelled, or a newer WhatsApp message replaced it.
Message text: the template in the customer's language if it has one, otherwise Hebrew, otherwise the language it has; a message never carries a full ID number.

**WhatsApp is not integrated.** A WhatsApp message is created as `ready`; the user opens a pre-filled chat (`https://wa.me/<number>?text=<message>`) and presses send, and the app records it as `sent`. One message waits per request at a time. Ready messages appear in "Needs attention". Connecting the WhatsApp Business Platform later only changes how a `ready` message leaves.

**Email** goes through an outbox: queued in the same transaction as the change that caused it, sent right after the commit (in the background) or by the job; a failure is kept on the message as a code. The sender is an interface (`app/integrations/email.py`): a local folder in development, a provider on the servers (to choose; until then email fails visibly with `email_not_configured`).

**Sending by hand** (outside the schedule): the request itself if it was never sent, the before-due reminder until the due date, the overdue reminder after it — from the schedule's own templates, or a template chosen. Refused when reminders are stopped.

### InvoicingAccount, IssuedDocument (Green Invoice / morning)

Migration 0006; calls in `app/integrations/greeninvoice.py` (checked against morning's OpenAPI file), rules in `app/core/invoicing.py`, issuing in `app/invoicing.py`.

**InvoicingAccount** (one per organization): `provider` (`greeninvoice`), `environment` (`sandbox` \| `production`), `key_id` and `key_secret` (the API key, encrypted at rest, never returned), `key_hint` (the key id's last 4 characters), `issue_on_verify` (issue right after a payment is verified), `connected_by`, `checked_at`. Saved only after Green Invoice accepts the key. Set by the Managing Director.

**IssuedDocument** (one per payment, unique): `payment_id`, `provider`, `environment`, `document_type` (320 invoice-receipt; 400 receipt for an exempt dealer), `reference` (`PM-…`, unique, written into the document's description), `amount_minor`, `requested_by`, `status` (`pending` \| `issued` \| `failed`), `attempts`, `external_id`, `number`, `url`, `error`, `issued_at`. The API may add rows and change only the outcome columns.
The document is for the money received, which already contains the VAT: the line is "VAT included" in both licensed-dealer modes (in "before VAT" mode the request asked for the amount plus VAT) and "exempt" for an exempt dealer. **Never twice:** the provider has no idempotency key, so the row is saved before the call, each attempt is counted before the call, and any attempt after the first searches Green Invoice for the reference first — a document found is recorded, not issued again. A failure stays in the list ("Needs attention") until a person retries. The customer's Green Invoice client is matched by name (and ID number when both have one), created with the first document when there is none, and its id is kept on the customer (`invoicing_client_id`); several clients with the same name wait for a person to link the right one.

Reminder job (daily, `app.cli run-reminders`; the worker runs it): for each request that is not paid, paused or cancelled, take the active rules not yet used whose date has come and is after the last message; send only the latest of them (so a missed "3 days before" is never sent after the due date, and a reminder missed during a pause is not sent late). Unique `(payment_request_id, rule_id)` and a lock per organization make the job idempotent. Email is queued and then sent; WhatsApp is prepared as `ready`. Channel: the rule's, or the customer's preferred (`phone` → WhatsApp); email without an address falls back to WhatsApp. Sending never changes the debt (spec §5). The job runs as the API's database role, organization by organization, so row-level security applies; `app_organization_ids()` gives it the ids only.

### Feedback, FeedbackNote

Migration 0007; `app/routers/feedback.py`, the Feedback page and the "Report a problem" button on every page.

**Feedback**: `number` (per organization), `kind` (`problem` \| `suggestion` \| `question` \| `error`), `status` (`new` \| `in_progress` \| `done` \| `wont_do`), `body`, `page` (the app's address where it was sent, never a query string), `reporter_id`, `fingerprint` and `occurrences` (errors only). The API may add rows and change only `status`, `occurrences` and `updated_at`: what someone wrote is never rewritten.
**FeedbackNote** (append-only): `feedback_id`, `author_id`, `from_support`, `body`, `at`: the conversation with support.

Support is whoever's sign-in email is in `SUPPORT_EMAILS` and is a member of the organization: they see all its items and set the status. The Managing Director sees all items; everyone else sees what they sent. A reply from the sender reopens a closed item. **Errors** are sent by the app itself (`src/feedback/report.ts`) for failures of the system only (server errors, crashes; not refusals, failed checks or lost connections): the error's kind, its message redacted in the browser and cleaned again on the server (no emails, numbers, ids or Hebrew words), and the page with record ids replaced by `:id`. The same error on the same page, while open, counts up on one item; at most 100 new error items a day per organization.

### User
An employee using the admin app.

| Field | Type | Notes |
|---|---|---|
| `name` | str | |
| `email` | str | Login |
| `role` | enum `managing_director` \| `property_manager` \| `operations` \| `finance` \| `accountant` | Spec §8. Stored on the **membership** (user × organization), so one person can work in several organizations |
| `active` | bool | On the user (locked out everywhere) and on the membership (removed from one organization) |

## Coming in later phases

Agreement billing-plan versions (Phase 2), charges, payments and allocations (Phase 2), quotes, approvals and work orders (Phase 4), professional documents with expiry (Phase 4), building ledgers and HOA budgets (Buildings module), tasks and calendar items. Until then the dashboard figures for collections and debts use sample data.
