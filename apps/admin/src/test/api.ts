// A stand-in for the Python API's sign-in endpoints in screen tests (the API itself is tested with pytest).
// By default someone is signed in, so the page tests see the app; auth tests change `apiMock.state`
// or add a handler for one endpoint. All data here is invented.
import type { Me } from "@/auth/client";

export const SIGNED_IN: Me = {
  name: "Test Manager",
  email: "manager@example.com",
  role: "managing_director",
  organizationId: "00000000-0000-4000-8000-000000000001",
  mfaSetupRequired: false,
};

type Reply = [status: number, body?: unknown];
type Handler = (body: Record<string, string> | undefined) => Reply;

function initialState() {
  return { me: SIGNED_IN as Me | null, firstRunAvailable: false, registration: false, codeRequired: false };
}

export const apiMock = {
  state: initialState(),
  handlers: new Map<string, Handler>(),
  /** Every call made, as "METHOD /api/path" with its JSON body. */
  calls: [] as { route: string; body?: Record<string, string> }[],

  /** Replaces the answer of one endpoint, e.g. on("POST /api/auth/login", () => [401, { detail: "invalid_credentials" }]). */
  on(route: string, handler: Handler) {
    this.handlers.set(route, handler);
  },

  reset() {
    this.state = initialState();
    this.handlers.clear();
    this.calls = [];
  },

  defaults(route: string): Handler | undefined {
    const s = this.state;
    const table: Record<string, Handler> = {
      "GET /api/auth/me": () => (s.me ? [200, s.me] : [401, { detail: "not_signed_in" }]),
      "GET /api/auth/first-run": () => [200, { available: s.firstRunAvailable, registration: s.registration, codeRequired: s.codeRequired, passwordMinLength: 12 }],
      "POST /api/auth/logout": () => {
        s.me = null;
        return [204];
      },
    };
    return table[route];
  },

  async fetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const url = new URL(String(input), "http://localhost");
    const route = `${init?.method ?? "GET"} ${url.pathname}`;
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    apiMock.calls.push({ route, body });
    const handler = apiMock.handlers.get(route) ?? apiMock.defaults(route);
    if (!handler) return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
    const [status, reply] = handler(body);
    return new Response(status === 204 ? null : JSON.stringify(reply ?? null), { status, headers: { "Content-Type": "application/json" } });
  },
};
