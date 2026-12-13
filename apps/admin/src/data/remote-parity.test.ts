// Does the app, reading from the API, get what the screens read? The API's real answers for the demo
// organization (recorded by apps/api/tests/test_api_responses.py, with sample ids) are served in place
// of the API; every field the sample data layer gives a screen must also come from remote.ts, with the
// same kind of value. If this fails after an API change, record the answers again (see that test).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import recorded from "../../../api/tests/screens/api_responses.json";
import * as sample from "./api";
import * as remote from "./remote";

const answers = recorded as Record<string, unknown>;

function key(url: string): string {
  const u = new URL(url, "http://localhost");
  const query = [...u.searchParams.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => `${k}=${v}`);
  const path = u.pathname.replace(/^\/api/, "");
  return query.length ? `${path}?${query.join("&")}` : path;
}

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const k = key(url);
      if ((init?.method ?? "GET") !== "GET" || !(k in answers)) throw new Error(`not recorded: ${init?.method} ${k}`);
      return new Response(JSON.stringify(answers[k]), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

/** Every defined value's path ("[].customer.name") and its kind; list items are merged. */
function fields(value: unknown, path = "", out = new Map<string, Set<string>>()): Map<string, Set<string>> {
  if (value === undefined) return out;
  const kind = Array.isArray(value) ? "array" : value === null ? "null" : typeof value;
  if (path) out.set(path, (out.get(path) ?? new Set()).add(kind));
  if (Array.isArray(value)) for (const v of value) fields(v, `${path}[]`, out);
  else if (value && typeof value === "object") for (const [k, v] of Object.entries(value)) fields(v, path ? `${path}.${k}` : k, out);
  return out;
}

/** What the sample gives that remote.ts does not, or gives as another kind of value. */
function gaps(fromSample: unknown, fromRemote: unknown): string[] {
  const want = fields(fromSample);
  const got = fields(fromRemote);
  const out: string[] = [];
  for (const [path, kinds] of want) {
    const have = got.get(path);
    if (!have) out.push(`${path}: missing`);
    else for (const k of kinds) if (!have.has(k)) out.push(`${path}: ${k} in the sample, ${[...have].join("/")} from the API`);
  }
  return out;
}

type Call = [name: string, run: (layer: typeof sample) => Promise<unknown>];

const CALLS: Call[] = [
  ["listCustomers", (l) => l.listCustomers()],
  ["getCustomer", (l) => l.getCustomer("c1")],
  ["listProperties", (l) => l.listProperties()],
  ["getProperty", (l) => l.getProperty("p16")],
  ["listTenants", (l) => l.listTenants()],
  ["getTenant", (l) => l.getTenant("t1")],
  ["listIssues", (l) => l.listIssues()],
  ["getIssue", (l) => l.getIssue("i1")],
  ["professionalOptions", (l) => l.professionalOptions("i1")],
  ["listProfessionals", (l) => l.listProfessionals()],
  ["getProfessional", (l) => l.getProfessional("pr1")],
  ["listCities", (l) => l.listCities()],
  ["listServiceAreas", (l) => l.listServiceAreas()],
  ["listFormTemplates", (l) => l.listFormTemplates()],
  ["getFormTemplate", (l) => l.getFormTemplate("ft1")],
  ["listFormRecords", (l) => l.listFormRecords("customer")],
  ["getFormValues", (l) => l.getFormValues("customer", "c1", "he")],
  ["getOrganization", (l) => l.getOrganization()],
  ["listAgreements", (l) => l.listAgreements()],
  ["getAgreement", (l) => l.getAgreement("ag1")],
  ["getAgreementRecord", (l) => l.getAgreementRecord("ag1", "he")],
  ["listPaymentRequests", (l) => l.listPaymentRequests()],
  ["listReminderRules", (l) => l.listReminderRules()],
  ["listTodo", (l) => l.listTodo()],
  ["getDashboard", (l) => l.getDashboard()],
  ["search", (l) => l.search("כהן")],
];

// Fields the sample has and the API does not send on purpose, with the reason.
const EXPECTED_GAPS: Record<string, string[]> = {};

describe("remote.ts on the API's recorded answers", () => {
  it.each(CALLS)("%s gives the screens every field the sample gives", async (name, run) => {
    const fromRemote = await run(remote as unknown as typeof sample);
    const fromSample = await run(sample);
    expect(gaps(fromSample, fromRemote).filter((g) => !(EXPECTED_GAPS[name] ?? []).includes(g))).toEqual([]);
  });
});
