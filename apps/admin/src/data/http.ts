// Calls to the Python API (apps/api) for the screens' data (src/data/remote.ts).
// The session is the HTTP-only cookie the browser sends by itself; nothing is kept in localStorage.
import { ApiError } from "@/auth/client";

export { ApiError };

type Query = Record<string, string | number | undefined>;

function url(path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined && v !== "") params.set(k, String(v));
  const qs = params.toString();
  return `/api${path}${qs ? `?${qs}` : ""}`;
}

/** The API's error: `code` is its detail ("not_allowed", "reminders_stopped"…); `detail` keeps structured details (checks). */
export class ApiDetailError extends ApiError {
  constructor(
    status: number,
    code: string,
    readonly detail: unknown,
  ) {
    super(status, code);
  }
}

export async function request<T>(method: string, path: string, options: { query?: Query; body?: unknown; raw?: BodyInit; contentType?: string } = {}): Promise<T> {
  let res: Response;
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.raw !== undefined && options.contentType) headers["Content-Type"] = options.contentType;
  try {
    res = await fetch(url(path, options.query), {
      method,
      credentials: "same-origin",
      headers,
      body: options.raw ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
    });
  } catch {
    throw new ApiError(0, "network");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = data?.detail;
    const code = typeof detail === "string" ? detail : typeof detail?.code === "string" ? detail.code : res.status >= 500 ? "server" : "invalid";
    throw new ApiDetailError(res.status, code, detail);
  }
  return data as T;
}

export const get = <T>(path: string, query?: Query) => request<T>("GET", path, { query });
export const post = <T>(path: string, body: unknown = {}, query?: Query) => request<T>("POST", path, { body, query });
export const patch = <T>(path: string, body: unknown) => request<T>("PATCH", path, { body });
export const put = <T>(path: string, body: unknown) => request<T>("PUT", path, { body });

/**
 * The API sends null for an empty value; the screens' types leave it out (undefined). The API also
 * sends an ID number masked, as `taxIdMasked`: it becomes `taxId`, still masked — the full number
 * only through a reveal, which the API logs.
 */
export function clean<T>(value: unknown): T {
  if (Array.isArray(value)) return value.map((v) => clean(v)) as T;
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) {
      if (v === null) continue;
      out[k === "taxIdMasked" ? "taxId" : k] = clean(v);
    }
    return out as T;
  }
  return value as T;
}
