// What these screens compute for agreements and forms on the sample data, exported for the API's tests
// (apps/api/tests/test_agreements.py, test_forms.py): the API must give the same answers on the same
// records. If this test fails after changing a rule, update the export and make the API agree:
//   npx vitest run src/data/rules-export.test.ts --update
import { expect, it, vi } from "vitest";
import type { FormContext, Language } from "@/domain/types";
import type { ImportAgreementInput } from "./api";

const CONTEXTS: FormContext[] = ["lease", "property", "customer", "tenant", "issue", "agreement"];
const LOCALES: Language[] = ["he", "en"];

const terms = { feeModel: "fixed" as const, feeMinor: 50000, plusVat: false, billingFrequency: "monthly" as const, language: "he" as const };

// Inputs for the checks; ids are the sample's.
const NEW_AGREEMENTS = {
  ok: { ...terms, customerId: "c1", propertyIds: ["p1"], startDate: "2027-01-01" },
  duplicate: { ...terms, customerId: "c1", propertyIds: ["p9", "p1"], startDate: "2023-03-01" },
  someone_elses_property: { ...terms, customerId: "c2", propertyIds: ["p3"], startDate: "2026-12-01" },
  no_properties: { ...terms, customerId: "c2", propertyIds: [], startDate: "2026-12-01" },
  end_before_start: { ...terms, customerId: "c2", propertyIds: ["p2"], startDate: "2026-12-01", endDate: "2026-11-30" },
  percent_zero: { ...terms, customerId: "c2", propertyIds: ["p2"], startDate: "2026-12-01", feeModel: "percent_of_rent" as const, feePercent: 0 },
  percent_unusual: { ...terms, customerId: "c2", propertyIds: ["p2"], startDate: "2026-12-01", feeModel: "percent_with_minimum" as const, feePercent: 35 },
  minimum_missing: { ...terms, customerId: "c2", propertyIds: ["p2"], startDate: "2026-12-01", feeModel: "percent_with_minimum" as const, feePercent: 8, feeMinor: undefined },
  fee_too_high: { ...terms, customerId: "c2", propertyIds: ["p2"], startDate: "2026-12-01", feeMinor: 100_000_001 },
  threshold_negative: { ...terms, customerId: "c2", propertyIds: ["p2"], startDate: "2026-12-01", approvalThresholdMinor: -1 },
};

const owner = { kind: "individual" as const, name: "Noa Example", phone: "052-000-0001", preferredLanguage: "he" as const };
const IMPORTS: Record<string, ImportAgreementInput> = {
  new_owner: { customer: { ...owner, taxId: "123456782", email: "noa@example.com" }, agreement: { ...terms, propertyIds: ["p5"], startDate: "2027-01-01" } },
  same_id_as_c1: { customer: { ...owner, taxId: "034827139" }, agreement: { ...terms, propertyIds: ["p5"], startDate: "2027-01-01" } },
  bad_details: { customer: { ...owner, name: " ", phone: "12345", email: "noa@", taxId: "123456789" }, agreement: { ...terms, propertyIds: [], startDate: "2027-01-01" } },
  passport: { customer: { ...owner, taxId: "AB1234567" }, agreement: { ...terms, propertyIds: ["p5"], startDate: "2027-01-01" }, unmatchedAddresses: ["1 Nowhere St, Sampletown"] },
  into_c1: { customer: { ...owner, name: "יוסי כהן" }, existingCustomerId: "c1", agreement: { ...terms, propertyIds: ["p1"], startDate: "2027-01-01" } },
};

const MATCH_CUSTOMERS = [{ taxId: "034827139" }, { email: "MERAV@example.com" }, { phone: "+972-52-123-4567" }, { phone: "1234" }, { taxId: "999999998", email: "nobody@example.com" }];

it("exports the screens' answers for the API's tests", async () => {
  // A fresh copy of the data, dated from the frozen test clock, as in demo-export.test.ts.
  vi.resetModules();
  const { checkAgreementImport, checkNewAgreement, findCustomerMatches, getAgreementRecord, getFormValues, listAgreements, listFormRecords, matchProperties } =
    await import("./api");
  const agreements = await listAgreements();
  const records = Object.fromEntries(await Promise.all(CONTEXTS.map(async (c) => [c, await listFormRecords(c)] as const)));
  const values: Record<string, Record<string, Record<string, Record<string, string | undefined>>>> = {};
  for (const context of CONTEXTS) {
    values[context] = {};
    for (const { id } of records[context]) {
      values[context][id] = {};
      for (const locale of LOCALES) values[context][id][locale] = await getFormValues(context, id, locale);
    }
  }
  const lines = await Promise.all(agreements.map((a) => getAgreementRecord(a.id)));
  const exported = {
    statuses: Object.fromEntries(agreements.map((a) => [a.id, a.status])),
    order: agreements.map((a) => a.id),
    records,
    values,
    agreementRecords: Object.fromEntries(await Promise.all(agreements.map(async (a) => [a.id, { he: await getAgreementRecord(a.id, "he"), en: await getAgreementRecord(a.id, "en") }]))),
    newAgreements: Object.fromEntries(await Promise.all(Object.entries(NEW_AGREEMENTS).map(async ([k, input]) => [k, { input, checks: await checkNewAgreement(input) }]))),
    imports: Object.fromEntries(await Promise.all(Object.entries(IMPORTS).map(async ([k, input]) => [k, { input, checks: await checkAgreementImport(input) }]))),
    customerMatches: await Promise.all(MATCH_CUSTOMERS.map(async (input) => ({ input, matches: (await findCustomerMatches(input)).map((m) => ({ id: m.customer.id, by: m.by })) }))),
    propertyMatches: await (async () => {
      const texts = [...lines.flatMap((r) => r.properties), "הרצל 10 / 3, תל אביב", "Herzl 10, apartment 3, Tel Aviv", "1 Nowhere St, Sampletown", "בניין בגוש 6110, חלקה 42"];
      return (await matchProperties(texts)).map((m) => ({ text: m.text, id: m.property?.id }));
    })(),
  };
  await expect(JSON.stringify(exported, null, 2) + "\n").toMatchFileSnapshot("../../../api/tests/screens/agreements_and_forms.json");
});
