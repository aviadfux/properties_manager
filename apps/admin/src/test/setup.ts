// Runs before every test file.
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { apiMock } from "./api";
import { TODAY } from "./today";

// Sample data is dated relative to "today", so tests freeze the clock (Date only; timers stay real).
vi.useFakeTimers({ toFake: ["Date"], now: new Date(`${TODAY}T09:00:00Z`) });

// The API's sign-in endpoints are replaced by a stand-in (see api.ts): signed in unless a test says otherwise.
beforeEach(() => {
  apiMock.reset();
  vi.stubGlobal("fetch", apiMock.fetch);
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});
