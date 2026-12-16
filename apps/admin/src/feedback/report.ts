// Errors the app runs into are sent to support by themselves (the Feedback page shows them, apps/api
// app/routers/feedback.py), so a problem is known before anyone reports it.
//
// What is sent: the kind of error, its message after redaction, and the page's address. Never the page's
// data, the request, or a stack trace. The server cleans the message again. Refusals the app expects (not
// allowed, invalid input, signed out) and lost connections are not errors of the system: not sent.
import { ApiError } from "@/auth/client";
import { CheckError, sendErrorReport } from "@/data/api";
import { DocumentError } from "@/data/documents";
import { redact } from "@/security/sensitive";

const MAX_PER_PAGE_LOAD = 10;
const sent = new Set<string>();

export type Described = { name: string; message: string };

/** What would be sent about an error, or undefined when it is not one to send. */
export function describe(error: unknown): Described | undefined {
  if (error instanceof ApiError) {
    if (error.status > 0 && error.status < 500) return undefined;
    if (error.status === 0) return undefined; // no connection: the person's network, not the system
    return { name: "ServerError", message: `${error.status} ${error.code}` };
  }
  if (error instanceof CheckError || error instanceof DocumentError) return undefined; // said on the screen, as expected
  if (error instanceof Error) return { name: error.name || "Error", message: clean(error.message) };
  return { name: "Error", message: clean(String(error)) };
}

/** Redacted, then without Hebrew words: in an error message they are the page's data, not the code's. */
const clean = (message: string) =>
  redact(message)
    .text.replace(/[^\x20-\x7E]+/g, "<text>")
    .slice(0, 300);

/** Sends the error once per page load; never throws, never waits. */
export function reportError(error: unknown, page: string = window.location.pathname): void {
  try {
    const described = describe(error);
    if (!described) return;
    const key = `${described.name}\n${described.message}\n${page}`;
    if (sent.has(key) || sent.size >= MAX_PER_PAGE_LOAD) return;
    sent.add(key);
    sendErrorReport({ ...described, page }).catch(() => undefined);
  } catch {
    // Reporting must never be the thing that breaks the app.
  }
}

/** Errors no screen caught: a failed script, a promise nobody waited for. */
export function listenForUncaughtErrors(): void {
  window.addEventListener("error", (e) => reportError(e.error ?? e.message));
  window.addEventListener("unhandledrejection", (e) => reportError(e.reason));
}

export function forgetSentForTests(): void {
  sent.clear();
}
