// The app reads its data from the API (remote.ts); the sample data layer (api.ts) is only for tests and
// the demo. The screens import "@/data/api" and are type-checked against api.ts, so a function added
// there and forgotten in remote.ts would compile and then be missing in the real app. This test fails
// in that case.
import { describe, expect, it } from "vitest";
import * as sample from "./api";
import * as remote from "./remote";

// Pure helpers that compute from what they are given and never touch the data.
const PURE = new Set(["propertyLabel", "describeFee", "propertyLine", "CheckError"]);

describe("remote data layer", () => {
  it("replaces every data function of the sample layer", () => {
    const missing = Object.entries(sample)
      .filter(([name, value]) => typeof value === "function" && !PURE.has(name))
      .filter(([name, value]) => {
        const mine = (remote as Record<string, unknown>)[name];
        return typeof mine !== "function" || mine === value;
      })
      .map(([name]) => name);
    expect(missing).toEqual([]);
  });

  it("keeps the pure helpers", () => {
    for (const name of PURE) expect((remote as Record<string, unknown>)[name]).toBe((sample as Record<string, unknown>)[name]);
  });
});
