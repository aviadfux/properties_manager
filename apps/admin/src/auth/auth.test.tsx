// The sign-in screens, against a stand-in API (src/test/api.ts). The rules themselves — rate limits,
// one-time codes, first run only while empty — are enforced and tested in the Python API.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { apiMock, SIGNED_IN } from "@/test/api";
import { renderApp } from "@/test/utils";

const NEW_USER = { ...SIGNED_IN, name: "Noa Example", email: "noa@example.com", mfaSetupRequired: true };
const URI = "otpauth://totp/Property%20Manager:noa%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=Property%20Manager";

const lastBody = (route: string) => apiMock.calls.filter((c) => c.route === route).at(-1)?.body;

describe("sign in", () => {
  it("asks for the password, then the code, then opens the page that was asked for", async () => {
    apiMock.state.me = null;
    apiMock.on("POST /api/auth/login", (body) => {
      if (body?.password !== "a long sample password") return [401, { detail: "invalid_credentials" }];
      if (!body.code) return [401, { detail: "code_required" }];
      if (body.code !== "123456") return [401, { detail: "invalid_code" }];
      return [200, SIGNED_IN];
    });
    const user = userEvent.setup();
    renderApp("/customers");

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Email"), "manager@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The email or password is wrong.");

    await user.clear(screen.getByLabelText("Password"));
    await user.type(screen.getByLabelText("Password"), "a long sample password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    // The code is the next step, not an error.
    const code = await screen.findByLabelText("Code from your authenticator app");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    await user.type(code, "000000");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The code is wrong or was already used.");

    await user.type(screen.getByLabelText("Code from your authenticator app"), "123456");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Customers" })).toBeInTheDocument();
    expect(screen.getByText("Test Manager")).toBeInTheDocument();
    expect(lastBody("POST /api/auth/login")).toEqual({ email: "manager@example.com", password: "a long sample password", code: "123456" });
  });

  it("is in Hebrew, right to left, by default", async () => {
    apiMock.state.me = null;
    renderApp("/", "he");
    expect(await screen.findByRole("heading", { name: "כניסה למערכת" })).toBeInTheDocument();
    expect(document.documentElement.dir).toBe("rtl");
  });

  it("says so when the server cannot be reached, and can try again", async () => {
    const offline = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", offline);
    const user = userEvent.setup();
    renderApp("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the server");

    vi.stubGlobal("fetch", apiMock.fetch);
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
  });
});

describe("sign out", () => {
  it("returns to the sign-in screen", async () => {
    const user = userEvent.setup();
    renderApp("/");
    await user.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(apiMock.calls.map((c) => c.route)).toContain("POST /api/auth/logout");
  });
});

describe("first registration", () => {
  async function fillIn(user: ReturnType<typeof userEvent.setup>, password = "a long sample password", again = password) {
    await user.type(await screen.findByLabelText("Company name"), "Example Property Co");
    await user.type(screen.getByLabelText("Your name"), "Noa Example");
    await user.type(screen.getByLabelText("Email"), "noa@example.com");
    await user.type(screen.getByLabelText("Password"), password);
    await user.type(screen.getByLabelText("Password again"), again);
  }

  it("is offered while the system is empty, then sets up 2FA, then opens the app", async () => {
    apiMock.state.me = null;
    apiMock.state.firstRunAvailable = true;
    apiMock.on("POST /api/auth/first-run", () => [200, NEW_USER]);
    apiMock.on("POST /api/auth/totp/setup", () => [200, { secret: "JBSWY3DPEHPK3PXP", uri: URI }]);
    apiMock.on("POST /api/auth/totp/confirm", (body) =>
      body?.code === "654321" ? [200, { ...NEW_USER, mfaSetupRequired: false }] : [400, { detail: "invalid_code" }],
    );
    const user = userEvent.setup();
    renderApp("/");

    expect(await screen.findByRole("heading", { name: "Welcome – first registration" })).toBeInTheDocument();
    await fillIn(user, "a long sample password", "a different password");
    await user.click(screen.getByRole("button", { name: "Create the account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The two passwords are different.");
    expect(lastBody("POST /api/auth/first-run")).toBeUndefined();

    await user.clear(screen.getByLabelText("Password again"));
    await user.type(screen.getByLabelText("Password again"), "a long sample password");
    await user.click(screen.getByRole("button", { name: "Create the account" }));
    expect(lastBody("POST /api/auth/first-run")).toEqual({
      organizationName: "Example Property Co",
      name: "Noa Example",
      email: "noa@example.com",
      password: "a long sample password",
      language: "en",
    });

    // 2FA: the code field waits until the QR code is shown.
    expect(await screen.findByRole("heading", { name: "Set up two-step sign-in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Code from your authenticator app")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Show the code to scan" }));
    expect(await screen.findByRole("img", { name: /QR code/ })).toBeInTheDocument();
    expect(screen.getByText("JBSW Y3DP EHPK 3PXP")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in the app" })).toHaveAttribute("href", URI);

    await user.type(screen.getByLabelText("Code from your authenticator app"), "111111");
    await user.click(screen.getByRole("button", { name: "Turn on and continue" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The code is wrong or was already used.");
    await user.type(screen.getByLabelText("Code from your authenticator app"), "654321");
    await user.click(screen.getByRole("button", { name: "Turn on and continue" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
  });

  it("asks for the setup code when the server requires one", async () => {
    apiMock.state.me = null;
    apiMock.state.firstRunAvailable = true;
    apiMock.state.codeRequired = true;
    apiMock.on("POST /api/auth/first-run", (body) => (body?.setupCode === "sample-code" ? [200, NEW_USER] : [403, { detail: "invalid_setup_code" }]));
    const user = userEvent.setup();
    renderApp("/");

    await fillIn(user);
    await user.type(screen.getByLabelText("Setup code"), "wrong");
    await user.click(screen.getByRole("button", { name: "Create the account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The setup code is wrong.");

    await user.clear(screen.getByLabelText("Setup code"));
    await user.type(screen.getByLabelText("Setup code"), "sample-code");
    await user.click(screen.getByRole("button", { name: "Create the account" }));
    expect(await screen.findByRole("heading", { name: "Set up two-step sign-in" })).toBeInTheDocument();
  });

  it("moves to sign-in when someone else registered first", async () => {
    apiMock.state.me = null;
    apiMock.state.firstRunAvailable = true;
    apiMock.on("POST /api/auth/first-run", () => [409, { detail: "already_set_up" }]);
    const user = userEvent.setup();
    renderApp("/");

    await fillIn(user);
    await user.click(screen.getByRole("button", { name: "Create the account" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("offers a further company from the sign-in screen, with the setup code", async () => {
    apiMock.state.me = null;
    apiMock.state.registration = true;
    apiMock.state.codeRequired = true;
    apiMock.on("POST /api/auth/register", (body) =>
      body?.email === "taken@example.com" ? [409, { detail: "email_taken" }] : body?.setupCode === "sample-code" ? [200, NEW_USER] : [403, { detail: "invalid_setup_code" }],
    );
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("button", { name: "Register a new company" }));
    expect(await screen.findByRole("heading", { name: "Register a new company" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Back to sign in" }));
    await user.click(await screen.findByRole("button", { name: "Register a new company" }));

    await user.type(await screen.findByLabelText("Company name"), "Second Example Co");
    await user.type(screen.getByLabelText("Your name"), "Ori Example");
    await user.type(screen.getByLabelText("Email"), "taken@example.com");
    await user.type(screen.getByLabelText("Password"), "a long sample password");
    await user.type(screen.getByLabelText("Password again"), "a long sample password");
    await user.type(screen.getByLabelText("Setup code"), "sample-code");
    await user.click(screen.getByRole("button", { name: "Create the account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This email already has an account.");

    await user.clear(screen.getByLabelText("Email"));
    await user.type(screen.getByLabelText("Email"), "ori@example.com");
    await user.click(screen.getByRole("button", { name: "Create the account" }));
    expect(await screen.findByRole("heading", { name: "Set up two-step sign-in" })).toBeInTheDocument();
    expect(lastBody("POST /api/auth/register")).toMatchObject({ organizationName: "Second Example Co", setupCode: "sample-code" });
    expect(lastBody("POST /api/auth/first-run")).toBeUndefined();
  });

  it("is not offered once someone exists", async () => {
    apiMock.state.me = null;
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Company name")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Register a new company" })).not.toBeInTheDocument();
  });
});

describe("a user created from the command line", () => {
  it("sets up 2FA at the first sign-in, and can sign out from there", async () => {
    apiMock.state.me = { ...SIGNED_IN, mfaSetupRequired: true };
    const user = userEvent.setup();
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Set up two-step sign-in" })).toBeInTheDocument();
    expect(screen.getByText("manager@example.com")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "This is not my account – sign out" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument());
  });
});
