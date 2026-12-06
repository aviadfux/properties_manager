// The API's demo data (apps/api/app/demo/sample.json) is this sample data, exported. The API's tests
// check the same business rules on the same records (p16, c3…), and `app.cli seed-demo` loads it into a
// development database. If this test fails after changing sample.ts, update the export:
//   npx vitest run src/data/demo-export.test.ts --update
import { expect, it, vi } from "vitest";
import { TODAY } from "@/test/utils";

it("the API's demo data matches the sample data", async () => {
  // A fresh copy, dated from the frozen test clock (TODAY), not from when another module first loaded it.
  vi.resetModules();
  const { outgoingMessages: _generated, ...sample } = await import("./sample"); // messages are made by the reminder job
  const exported = { today: TODAY, ...sample };
  await expect(JSON.stringify(exported, null, 2) + "\n").toMatchFileSnapshot("../../../api/app/demo/sample.json");
});
