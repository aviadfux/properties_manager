// Errors sent to support by themselves: only failures of the system, never the page's data. Invented data.
import { beforeEach, describe as group, expect, it, vi } from "vitest";
import { ApiError } from "@/auth/client";
import { CheckError } from "@/data/api";
import { DocumentError } from "@/data/documents";
import { describe, forgetSentForTests, reportError } from "./report";

const sent = vi.hoisted(() => [] as unknown[]);
vi.mock("@/data/api", async (original) => ({
  ...(await original<typeof import("@/data/api")>()),
  sendErrorReport: vi.fn(async (report: unknown) => {
    sent.push(report);
  }),
}));

group("what is sent about an error", () => {
  it("leaves out what the app expects: refusals, signed out, no connection, failed checks, unreadable files", () => {
    for (const status of [0, 401, 403, 404, 409, 422]) expect(describe(new ApiError(status, "x"))).toBeUndefined();
    expect(describe(new CheckError([]))).toBeUndefined();
    expect(describe(new DocumentError("empty"))).toBeUndefined();
  });

  it("says which server failure, without the request", () => {
    expect(describe(new ApiError(500, "server"))).toEqual({ name: "ServerError", message: "500 server" });
  });

  it("keeps the code's words and drops the person's", () => {
    const d = describe(new TypeError("Cannot read 'replace' of undefined for dana@example.com 050-1234567 יוסי כהן"))!;
    expect(d.name).toBe("TypeError");
    expect(d.message).toContain("Cannot read 'replace' of undefined for");
    for (const secret of ["dana@example.com", "050-1234567", "יוסי", "כהן"]) expect(d.message).not.toContain(secret);
    expect(describe(new Error("x".repeat(1000)))!.message).toHaveLength(300);
  });
});

group("sending", () => {
  beforeEach(() => {
    sent.length = 0;
    forgetSentForTests();
  });

  it("sends each error once per page load, with the page", () => {
    reportError(new TypeError("boom"), "/payments");
    reportError(new TypeError("boom"), "/payments");
    reportError(new TypeError("boom"), "/issues");
    reportError(new ApiError(403, "not_allowed"), "/issues");
    expect(sent).toEqual([
      { name: "TypeError", message: "boom", page: "/payments" },
      { name: "TypeError", message: "boom", page: "/issues" },
    ]);
  });

  it("stops after ten, so a loop cannot flood support", () => {
    for (let i = 0; i < 25; i++) reportError(new Error(`failure ${"x".repeat(i)}`), "/");
    expect(sent).toHaveLength(10);
  });
});
