// What these screens compute for the to-do list, the dashboard and search on the sample data, exported
// for the API's tests (apps/api/tests/test_overview.py). Collections, debts and payments to verify are
// still sample figures here, so they are not exported. If this test fails after changing a rule:
//   npx vitest run src/data/overview-export.test.ts --update
import { expect, it, vi } from "vitest";

const TERMS = ["כהן", "herzl", "הרצל", "052", "1042", "#10", "  ", "חשמל", "zz-nothing", "תל"];

it("exports the screens' answers for the API's tests", async () => {
  vi.resetModules();
  const api = await import("./api");
  const todo = (await api.listTodo())
    .filter((t) => t.kind !== "verify_payment")
    .map((t) => {
      switch (t.kind) {
        case "urgent_issue":
          return { kind: t.kind, priority: t.priority, id: t.issue.id };
        case "approval":
          return { kind: t.kind, priority: t.priority, id: t.issue.id, waitingDays: t.waitingDays };
        case "lease_ending":
          return { kind: t.kind, priority: t.priority, id: t.lease.id };
        case "send_whatsapp":
          return { kind: t.kind, priority: t.priority, requestNumber: t.requestNumber, body: t.message.body };
        default:
          return { kind: (t as { kind: string }).kind };
      }
    });
  const d = await api.getDashboard();
  const dashboard = {
    issues: d.issues,
    leasesEnding: d.leasesEnding!.map((l) => ({ id: l.id, daysLeft: l.daysLeft })),
    occupancy: d.occupancy,
  };
  const search = Object.fromEntries(await Promise.all(TERMS.map(async (q) => [q, await api.search(q)] as const)));
  const exported = { todo, dashboard, search };
  await expect(JSON.stringify(exported, null, 2) + "\n").toMatchFileSnapshot("../../../api/tests/screens/overview.json");
});
