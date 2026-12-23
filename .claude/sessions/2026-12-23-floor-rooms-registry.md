# 2026-12-23: גוש/חלקה on the property page, floor and rooms from agreements

## Asked
- Show the block and parcel (גוש / חלקה) in a property's details.
- The customer's sample management agreement (files_examples) states the floor and the number of rooms; why are they not imported?

## Found
- The sample was not opened (real document; data-security rules). Diagnosed from the code: floor and rooms were read only for leases (`_property_details` in `contracts.py`); the agreement readers (browser `agreements.ts`, server `extract_agreement`) never read them, and the agreement review form had no floor/rooms fields. The lease form had no rooms field either. Block and parcel were stored but not shown on the property page.
- The invented `tests/files/agreement-example.*` has the same layout; its test had locked in the missing floor/rooms.

## Built
- One rule for both readers: `details_in` (Python) / `detailsIn` (TS); "קומת" accepted as well as "קומה"; rooms followed by a Hebrew letter no longer missed/over-matched (`\b` replaced, since JS `\b` ignores Hebrew).
- Agreements: `property_details` / `propertyDetails`, one entry per property, from the sentence naming it; with a single property also from anywhere outside the company's details.
- Agreement review form: floor and rooms fields, filled from the reading. Lease review form: rooms field. `NewProperty` carries `rooms`.
- Property page: block and parcel in "Property details".
- Parity export (`contracts-export.test.ts` → `tests/screens/contracts.json`) gains `propertyDetails` and a `details` sentence set; Python checks both.

## Verified
- Admin: tsc clean; vitest 367 passed. API: ruff check clean; pytest 410 passed (ruff format reports 2 files, as before this change).
- Not verified: the customer's own sample file. The user should import it in the app and check floor and rooms on the review screen.

## Next
- No property edit form exists yet; block/parcel/floor/rooms can only be set by import or creation.
