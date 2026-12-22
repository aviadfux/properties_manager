// Calls to the Python API's sign-in endpoints (apps/api/app/auth/router.py).
// The session is an HTTP-only cookie that the browser sends by itself: the page never sees it, and
// nothing about the session is kept in localStorage or the URL.

export type Me = { name: string; email: string; role: string | null; organizationId: string; mfaSetupRequired: boolean };
/** `available`: the system is empty (first registration); `registration`: a further company may be registered. */
export type FirstRunStatus = { available: boolean; registration: boolean; codeRequired: boolean; passwordMinLength: number };
export type FirstRunIn = { organizationName: string; name: string; email: string; password: string; language: "he" | "en"; setupCode?: string };
export type TotpSetup = { secret: string; uri: string };

/** `code` is the API's error code (e.g. "invalid_credentials"), or "network" / "server" / "invalid". */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
  ) {
    super(code);
  }
}

async function call<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    // The API answers with {"detail": "<code>"}; a validation error has a list there instead.
    const code = typeof data?.detail === "string" ? data.detail : res.status >= 500 ? "server" : "invalid";
    throw new ApiError(res.status, code);
  }
  return data as T;
}

/** The signed-in user, or null when nobody is signed in. */
export async function getMe(): Promise<Me | null> {
  try {
    return await call<Me>("/auth/me");
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null;
    throw e;
  }
}

export const getFirstRunStatus = () => call<FirstRunStatus>("/auth/first-run");
export const registerFirst = (body: FirstRunIn) => call<Me>("/auth/first-run", body);
export const registerOrganization = (body: FirstRunIn) => call<Me>("/auth/register", body);
export const signIn = (body: { email: string; password: string; code?: string }) => call<Me>("/auth/login", body);
export const signOut = () => call<void>("/auth/logout", {});
export const startTotpSetup = () => call<TotpSetup>("/auth/totp/setup", {});
export const confirmTotpSetup = (code: string) => call<Me>("/auth/totp/confirm", { code });
