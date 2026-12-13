// What these screens compute for payment requests and reminders on the sample data, exported for the
// API's tests (apps/api/tests/test_payments.py): the API must give the same answers on the same records.
// If this test fails after changing a rule, update the export and make the API agree:
//   npx vitest run src/data/payments-export.test.ts --update
import { expect, it, vi } from "vitest";
import type { Language } from "@/domain/types";
import { TODAY } from "@/test/utils";

const LOCALES: Language[] = ["he", "en"];
const JOB_DAYS = 20; // the daily job, run for the days after today

const addDays = (iso: string, days: number) => new Date(Date.parse(iso) + days * 86_400_000).toISOString().slice(0, 10);

it("exports the screens' answers for the API's tests", async () => {
  // A fresh copy of the data, dated from the frozen test clock: the reminder history is replayed on load.
  vi.resetModules();
  const api = await import("./api");
  const all = await api.listPaymentRequests();
  const ids = async (status: "open" | "overdue" | "all") => (await api.listPaymentRequests({ status })).map((r) => r.id);
  const records = await api.listFormRecords("payment_request");
  const values: Record<string, Record<string, Record<string, string | undefined>>> = {};
  for (const { id } of records) {
    values[id] = {};
    for (const locale of LOCALES) values[id][locale] = await api.getFormValues("payment_request", id, locale);
  }
  const rows = Object.fromEntries(
    all.map((r) => [
      r.id,
      {
        status: r.status,
        paidMinor: r.paidMinor,
        balanceMinor: r.balanceMinor,
        overdueDays: r.overdueDays,
        nextReminder: r.nextReminder ?? null,
        messages: r.messages.map((m) => ({ ruleId: m.ruleId ?? null, channel: m.channel, to: m.to, body: m.body, status: m.status, at: m.at })),
        ready: r.ready ? r.messages.indexOf(r.ready) : null,
      },
    ]),
  );
  const rules = (await api.listReminderRules()).map((r) => r.id);

  // The job on the next days: what each day adds.
  const job: { day: string; requestId: string; ruleId: string | null; channel: string; body: string }[] = [];
  const { outgoingMessages } = await import("./sample");
  for (let n = 1; n <= JOB_DAYS; n++) {
    const day = addDays(TODAY, n);
    const before = outgoingMessages.length;
    api.runReminderJob(day, `${day}T06:00:00.000Z`);
    for (const m of outgoingMessages.slice(before)) job.push({ day, requestId: m.paymentRequestId, ruleId: m.ruleId ?? null, channel: m.channel, body: m.body });
  }

  // Sending by hand, today, on a fresh copy: which message and channel each request gets.
  vi.resetModules();
  const fresh = await import("./api");
  const manual: Record<string, { channel: string; body: string; status: string } | { error: string }> = {};
  for (const r of all) {
    try {
      const m = await fresh.sendPaymentReminder(r.id);
      manual[r.id] = { channel: m.channel, body: m.body, status: m.status };
    } catch {
      manual[r.id] = { error: "reminders_stopped" };
    }
  }

  const exported = {
    order: { all: all.map((r) => r.id), open: await ids("open"), overdue: await ids("overdue") },
    rows,
    rules,
    records,
    values,
    job,
    manual,
  };
  await expect(JSON.stringify(exported, null, 2) + "\n").toMatchFileSnapshot("../../../api/tests/screens/payments.json");
});
