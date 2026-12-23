# 2026-12-21: the customer's first feedback on contract import

## Asked
- Show the customer's message and fix it. It was not in Gmail; the user passed on the points and two sample PDFs (a lease, a management agreement).
- The customer's points: accept `.doc`; in the management agreement the owner's address belongs under the owner's name and ID (when it is there at all), and the property is in the first "הואיל"; in the lease, the property is also in the first "הואיל". Questions: how are texts read (a language model?), and how is a tenant linked to an owner?

## Found
- The sample files were said to be without personal data, but pages 8–10 of the lease (guarantee, promissory note) still hold real-looking names and ID numbers, and the agreement's header shows the management company's logo. Nothing from them went into the repository: all test texts are invented, in the same layout. The user was told.
- Reading is fixed rules (no language model): agreements in the browser (`agreements.ts`) and the same rules on the server (`contracts.py`), kept identical by `contracts-export.test.ts` → `tests/screens/contracts.json`; leases on the server only.
- With the sample layouts: the agreement took the property's address as the owner's (the owner's street was blank), and split "הנמל ,5 אשקלון" with "5 אשקלון" as the city. The lease found no tenant, landlord or property, and no end date.

## Built
- `pdf.py`: `tidy_hebrew_punctuation`: a comma, dash or dot at the edge of a number in a Hebrew line goes back where it was typed (",5" → "5,", "ל12-" → "ל-12", ".16/11/2027" → "16/11/2027.").
- Contract rules (both readers): "בין : name" on one line; "(שתיקרא להלן: …)" designations; a party's address only from its own block, empty when its street is blank; the property from the recitals read as one sentence over several lines, with the apartment number ("דירה מס' 12"); "וכלה ביום" / "עד ליום" end dates.
- Leases only: an end date on the line after "וכלה ביום"; "הינה ל-12 חודשים"; floors in words ("קומה חמישית").
- `.doc` (Word 97–2003): `app/core/word97.py` (olefile 0.47, pinned) reads the main text through the piece table, in memory; the screens send `.doc` files to the server as they do PDFs. Problem codes: `legacy_word` became `word_protected` (password-protected Word files only), `pdf` became `needs_server` (the demo has no server). `tests/doc_maker.py` builds test `.doc` files.
- Docs: SECURITY.md (accepted files), DATA_MODEL.md (reading rules).

## Verified
- API: ruff clean; pytest 288 passed. Admin: tsc clean; vitest 361 passed.
- A `.doc` saved by Word on this PC from invented text reads back exactly, and the agreement reader gets the name and no owner address from it.
- Not verified: the customer's actual PDF files through our PDF reader. The punctuation fix is based on how their text looked, not on running these files, because real documents are not read here. The user should upload both samples in the app and check the reading.
- pip-audit reports advisories in `filelock` 4.2.10, which comes only from the dev tool pip-audit (it was there before this change).

## Next
1. The user tries both sample files (and a `.doc`) in the app, and sends back what is still wrong.
2. Feedback notification: today feedback is seen only on the app's Feedback page. Proposed: an email to support for each new item (no message text in it), once a provider (Brevo) is set up.
3. Answer the customer: no language model; tenants are linked to owners through the property.

# 2026-12-22: hiding personal details before AI-assisted reading

## Decided
- The user's plan: a local model hides the personal details, an outside model reads the hidden text, and the details are put back on our server. This is SECURITY.md's existing design. The user's concern: the local model taking street names (named after people) for names. The answer: hiding is reversible, so over-hiding loses nothing; whole addresses are marked before the name model runs, using the official lists of localities and streets.

## Built
- `apps/api/app/redaction/pseudonymize.py`: the layers (known values → rules → addresses → name model), typed placeholders, `restore`, `leaks` (kinds only), `for_outside_service` (no model → nothing sent; any leak → blocked).
- `places.py` + `places.json` (data.gov.il: 1,331 localities, 62,727 streets; `app.cli places-update`).
- `tests/test_redaction.py` (49 tests): streets named after people, contract words, "דרך" as an everyday word, amounts and dates, rules, known values, restoring, every invented agreement and lease in the tests, the leak check, the list builder.
- SECURITY.md: "Built so far".

## Verified
- API: ruff clean; pytest 337 passed.
- Not built or verified: a real name model, the outside call, and a measured test set.

## Next (needs the user)
1. Choose the name model and where it runs: DictaBERT-NER needs PyTorch or ONNX and about 1 GB of memory, more than Render's free plan gives.
2. Choose the outside provider (zero-retention terms, data-processing agreement) and get the lawyer's approval. The call itself goes behind a setting that is off by default.
3. The measured test set of about 30 invented contracts.

# 2026-12-22 (later): deleting records

## Asked
- Can the user delete owners, tenants and properties? There was no way to. Then: add it, commit, open a pull request, merge to main.
- Costs of the paid options were answered in the conversation: Render Standard about $25/month (the name model needs about 1 GB); Neon and Brevo free plans are enough for now; Claude about 3–10¢ per contract.

## Built
- API: `DELETE` for customers, properties, tenants, leases and ownerships (`routers/common.py`: `used_by`, `delete_unused`). Refused with 409 `in_use` plus the tables still using the record; issues reported by a customer or tenant count. A property takes its ownerships with it. Same permissions as editing; every deletion is in the audit log.
- Admin: a Delete button (asks to confirm) on the customer, property and tenant pages and on every lease row; the refusal says what still uses the record. The sample layer (`api.ts`) follows the same rules.
- Tests: `tests/test_deleting.py`; `api.test.ts` "deleting records made by mistake"; `app.test.tsx` "deleting".

## Verified
- API: ruff clean; pytest 343 passed. Admin: tsc clean; vitest 364 passed.

## Next
- Removing an ownership from the screens (the API has it; the property page does not show ownership ids yet).
- Erasing personal details on a privacy request, once the retention periods are decided.

# 2026-12-22 (later): password, and more companies

## Asked
- The user forgot their password. `app.cli set-password` said "No such user": the live system's only account has a different email (one starting with "l") than the user's local account. Next step is theirs: reset that email if it is theirs, or add their own user to the company (`create-user`).
- The user wants to register more companies, and accepts registration from the sign-in screen.

## Built
- Migration 0008: `create_organization(...)`, SECURITY DEFINER like the first-run function: a new organization and its managing director; an email that already has an account is refused (`email_taken`).
- `POST /api/auth/register`, same setup code and rate limit as the first registration; `GET /api/auth/first-run` gains `registration`.
- Sign-in screen: "Register a new company" opens the registration form (back link to sign-in). Hebrew and English.
- Also: CI skips Pillow advisory CVE-2026-137940 (no fix exists, ImageMath never used; `tests/test_dependencies.py`). PR #1 merged; the live server checked (health, new delete route, new screens).

## Verified
- API: ruff clean; pytest 348 passed. Admin: tsc clean; vitest 365 passed.
- Not verified: registering on the live server; it needs `FIRST_RUN_CODE` set in Render's settings.

## Next
- One user in several companies (switching companies) is not supported: one email, one company.
- "Forgot password?" by email, once Brevo is connected.

## PDF saved from Word read like its Word file (2026-12-23)

- Asked: a PDF of a management agreement took the company as the owner and missed the property; the PDF and DOCX of the same file behaved differently.
- Cause: Word's "Save as PDF" stores a Hebrew line's words in reading order but each word drawn backwards. The reader turned the whole line, which put the words in reverse order.
- Built: `app/core/pdf.py` tells the two kinds of PDF apart by where each piece is drawn (pypdf visitor positions, decided per document), and turns each piece on its own for Word's kind. It also joins split abbreviations (`בע" מ`) and collapses double spaces. The fee is now read from its whole clause, not one line (`contracts.py` and `agreements.ts`, parity fixture regenerated).
- Tests: `tests/pdf_maker.py` can write Word's kind (`by_word=True`). The PDF tests run in all three orders, and a new test checks that each sample agreement reads the same from a PDF as from its Word file. One known limit is marked xfail: "12 Rothschild Blvd" in a left-to-right-drawn PDF.
- Verified: an invented agreement made in Word and saved as both .docx and .pdf gives identical results. Full suites pass: API 376 passed + 1 xfail, admin 365.
- Then the user made example files with invented people (files_examples/, not committed: an agreement and a lease, each as .docx and Google Docs .pdf) and allowed reading them. They showed more:
  - Google Docs PDFs keep punctuation with its word and store brackets mirrored. The reader now turns each piece pypdf reports as drawn (`drawn_pieces`, `pieces_to_reading`) and decides the brackets per document (`brackets_mirrored`).
  - Word files lose automatic clause numbers, so "פיקוח וביקורת על מצב הנכס והשוכרים." looked like a property heading: a line ending with "." ";" "," is no longer a heading (both copies).
  - Lease: the party block names the tenant unless labels name two or more; the end date reads a line with the next one, in order; a name drops the ID after it (both copies).
  - All four files now import the same details; the IDs in them fail the check digit (warning, as intended).
- Added: `apps/api/tests/files/lease-example.docx/.pdf` (the PDF's title property, which held a real name, removed), a narrow `.gitignore` exception and a line in the data-security skill, and `tests/test_example_files.py`.
- The agreement example was added after the user allowed it (the company address kept as is): `agreement-example.docx/.pdf` with the logo removed from both, and the PDF's file properties removed.
- Not done: guarantors (the app has none yet: new table, screen and import).
- Verified: API 378 passed + 1 xfail, admin 365, ruff and tsc clean.

## The agreement import adds properties not in the system (2026-12-23)

- Asked: why importing an owner from an agreement did not import the property.
- Cause: the agreement import screen linked only properties already in the system. Others were only listed as "not in the system" and sent as a note, although the server's import could already create them (`agreement.properties` with `new`, and ownership).
- Built:
  - The screen offers each such address as a new property of the customer, ticked by default, its parts read by the new `splitAddress` (browser copy of `split_address`; the parity fixture now carries `splits`, checked by the API tests).
  - The demo data layer creates properties and ownership as the server does, and warns `new_property_exists` like it.
  - Texts in both languages; SPEC en/he updated.
- Verified: API 398 passed + 1 xfail, admin 366, tsc and ruff clean.

## Deleting agreements; a customer takes their ownerships (2026-12-23)

- Asked: let the user remove owners, agreements, properties and tenants.
- Customers, properties, tenants and leases already had delete (PR #1); agreements did not.
- Built:
  - `DELETE /api/agreements/{id}` (Managing Director only), which removes the agreement's property list with it.
  - A Delete button on the agreement page.
  - Deleting a customer now also deletes their ownerships, as a property's delete already did; the properties stay.
  - `delete_unused(..., along=...)` in `app/routers/common.py` carries this; property delete uses it too.
  - The "still in use" message now says to delete those records first if they were also mistakes.
- So a wrong import is undone by deleting: the agreement, then the customer, then the added property.
- Verified: API and admin tests (new tests in `tests/test_deleting.py`, `api.test.ts`, `app.test.tsx`).
