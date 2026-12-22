// The sign-in screens: first-run registration, sign in, and setting up 2FA. Shown by AuthGate.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from "react";
import { encode } from "uqr";
import { Logo } from "@/components/Logo";
import { useI18n } from "@/i18n";
import { ApiError, confirmTotpSetup, registerFirst, registerOrganization, signIn, startTotpSetup, type FirstRunStatus, type Me } from "./client";
import { ME_KEY, useSignOut } from "./session";

const input =
  "mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-200";
const primary =
  "inline-flex w-full items-center justify-center rounded-full bg-brand-700 px-4 py-2.5 font-semibold text-white hover:bg-brand-800 disabled:opacity-50";
const link = "font-semibold text-brand-700 underline hover:text-brand-900";

/** The message for an error code from the API (or from the screen's own checks). */
function useErrorText() {
  const { t } = useI18n();
  return (error: unknown) => {
    const code = error instanceof ApiError ? error.code : error instanceof Error ? error.message : "invalid";
    return (t.auth.errors as Record<string, string>)[code] ?? t.auth.errors.invalid;
  };
}

/** A centered card with the logo and the language switch: the frame of every sign-in screen. */
export function AuthShell({ title, intro, children }: { title?: string; intro?: ReactNode; children: ReactNode }) {
  const { t, locale, setLocale } = useI18n();
  return (
    <div className="flex min-h-screen flex-col items-center bg-brand-50 px-4 py-8 sm:justify-center">
      <div className="w-full max-w-md">
        <div className="mb-6 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Logo className="h-9 w-9" />
            <span className="font-bold text-brand-900">{t.appName}</span>
          </div>
          <button
            type="button"
            lang={locale === "he" ? "en" : "he"}
            onClick={() => setLocale(locale === "he" ? "en" : "he")}
            className="rounded-md px-2 py-1 text-sm font-semibold text-brand-700 hover:bg-white"
          >
            {t.language}
          </button>
        </div>
        <main className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
          {title && <h1 className="text-xl font-bold text-brand-900">{title}</h1>}
          {intro && <div className="mt-2 text-sm text-muted">{intro}</div>}
          <div className={title ? "mt-6" : ""}>{children}</div>
        </main>
      </div>
    </div>
  );
}

function Field({ label, help, ...props }: { label: string; help?: ReactNode } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-semibold text-ink">
        {label}
      </label>
      <input id={id} className={input} aria-describedby={help ? `${id}-help` : undefined} {...props} />
      {help && (
        <p id={`${id}-help`} className="mt-1 text-xs text-muted">
          {help}
        </p>
      )}
    </div>
  );
}

function ErrorText({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm font-medium text-red-800 ring-1 ring-red-200">
      {children}
    </p>
  );
}

/** A one-time code from the authenticator app: digits only, the phone's number pad, autofill from SMS-style suggestions. */
const codeProps = { inputMode: "numeric", autoComplete: "one-time-code", pattern: "[0-9]{6}", maxLength: 6, required: true, dir: "ltr" } as const;

// ---------- sign in ----------

export function SignIn({ status }: { status?: FirstRunStatus }) {
  const [registering, setRegistering] = useState(false);
  if (registering && status?.registration) return <FirstRun status={status} further onBack={() => setRegistering(false)} />;
  return <SignInForm onRegister={status?.registration ? () => setRegistering(true) : undefined} />;
}

function SignInForm({ onRegister }: { onRegister?: () => void }) {
  const { t } = useI18n();
  const errorText = useErrorText();
  const client = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(false);

  const submit = useMutation({
    mutationFn: () => signIn({ email, password, code: needCode ? code : undefined }),
    onSuccess: (me) => client.setQueryData(ME_KEY, me),
    onError: (e) => {
      // Password accepted, now the code: shown as the next step, not as an error.
      if (e instanceof ApiError && e.code === "code_required") setNeedCode(true);
      if (e instanceof ApiError && e.code === "invalid_code") setCode("");
    },
  });
  const showError = submit.isError && !(submit.error instanceof ApiError && submit.error.code === "code_required");

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    submit.mutate();
  };

  return (
    <AuthShell title={t.auth.signInTitle}>
      <form onSubmit={onSubmit} className="space-y-4">
        <Field
          label={t.auth.email}
          type="email"
          autoComplete="username"
          dir="ltr"
          required
          value={email}
          readOnly={needCode}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Field
          label={t.auth.password}
          type="password"
          autoComplete="current-password"
          required
          value={password}
          readOnly={needCode}
          onChange={(e) => setPassword(e.target.value)}
        />
        {needCode && (
          <Field label={t.auth.code} help={t.auth.codeHelp} autoFocus {...codeProps} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
        )}
        {showError && <ErrorText>{errorText(submit.error)}</ErrorText>}
        <button type="submit" className={primary} disabled={submit.isPending}>
          {submit.isPending ? t.auth.signingIn : t.auth.signIn}
        </button>
        {needCode && (
          <button
            type="button"
            className={`${link} block text-sm`}
            onClick={() => {
              setNeedCode(false);
              setCode("");
              submit.reset();
            }}
          >
            {t.auth.otherAccount}
          </button>
        )}
      </form>
      {onRegister && !needCode && (
        <p className="mt-6 border-t border-slate-200 pt-4 text-sm text-muted">
          {t.auth.newCompanyQuestion}{" "}
          <button type="button" className={link} onClick={onRegister}>
            {t.auth.newCompany}
          </button>
        </p>
      )}
    </AuthShell>
  );
}

// ---------- first run: the first organization and its manager ----------

/** The first registration while the system is empty, or (`further`) a further company from the sign-in screen. */
export function FirstRun({ status, further = false, onBack }: { status: FirstRunStatus; further?: boolean; onBack?: () => void }) {
  const { t, locale } = useI18n();
  const errorText = useErrorText();
  const client = useQueryClient();
  const [form, setForm] = useState({ organizationName: "", name: "", email: "", password: "", confirm: "", setupCode: "" });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = useMutation({
    mutationFn: async () => {
      // Checked here for a quick answer; the API checks again.
      if (form.password.length < status.passwordMinLength) throw new Error("password_too_short");
      if (form.password !== form.confirm) throw new Error("passwords_differ");
      const { confirm: _confirm, setupCode, ...rest } = form;
      const body = { ...rest, language: locale, setupCode: status.codeRequired ? setupCode : undefined };
      return further ? registerOrganization(body) : registerFirst(body);
    },
    onSuccess: (me) => client.setQueryData(ME_KEY, me),
    onError: (e) => {
      // Someone registered in the meantime: go to sign-in.
      if (e instanceof ApiError && e.code === "already_set_up") client.setQueryData(["auth", "first-run"], { ...status, available: false });
    },
  });

  return (
    <AuthShell title={further ? t.auth.newCompanyTitle : t.auth.firstRunTitle} intro={<p>{further ? t.auth.newCompanyIntro : t.auth.firstRunIntro}</p>}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit.mutate();
        }}
        className="space-y-4"
      >
        <Field label={t.auth.organizationName} autoComplete="organization" required maxLength={200} value={form.organizationName} onChange={set("organizationName")} />
        <Field label={t.auth.yourName} autoComplete="name" required maxLength={200} value={form.name} onChange={set("name")} />
        <Field label={t.auth.email} type="email" autoComplete="username" dir="ltr" required maxLength={320} value={form.email} onChange={set("email")} />
        <Field
          label={t.auth.password}
          help={t.auth.passwordHint(status.passwordMinLength)}
          type="password"
          autoComplete="new-password"
          required
          minLength={status.passwordMinLength}
          maxLength={1024}
          value={form.password}
          onChange={set("password")}
        />
        <Field label={t.auth.confirmPassword} type="password" autoComplete="new-password" required maxLength={1024} value={form.confirm} onChange={set("confirm")} />
        {status.codeRequired && (
          <Field label={t.auth.setupCode} help={t.auth.setupCodeHelp} autoComplete="off" dir="ltr" required value={form.setupCode} onChange={set("setupCode")} />
        )}
        {submit.isError && <ErrorText>{errorText(submit.error)}</ErrorText>}
        <button type="submit" className={primary} disabled={submit.isPending}>
          {submit.isPending ? t.auth.registering : t.auth.register}
        </button>
        {onBack && (
          <button type="button" className={`${link} block text-sm`} onClick={onBack}>
            {t.auth.backToSignIn}
          </button>
        )}
      </form>
    </AuthShell>
  );
}

// ---------- setting up 2FA ----------

/** The otpauth:// address as a QR code, drawn as SVG in the page (no image service, nothing leaves the browser). */
function QrCode({ value, label }: { value: string; label: string }) {
  const { size, path } = useMemo(() => {
    const qr = encode(value, { ecc: "M", border: 2 });
    let d = "";
    qr.data.forEach((row, y) => row.forEach((dark, x) => dark && (d += `M${x} ${y}h1v1h-1z`)));
    return { size: qr.size, path: d };
  }, [value]);
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${size} ${size}`} className="h-52 w-52 bg-white" shapeRendering="crispEdges">
      <path d={path} fill="#000" />
    </svg>
  );
}

export function TotpSetup({ me }: { me: Me }) {
  const { t } = useI18n();
  const errorText = useErrorText();
  const client = useQueryClient();
  const signOut = useSignOut();
  const [code, setCode] = useState("");

  // A new secret is made only when asked: each request replaces the previous one.
  const start = useMutation({ mutationFn: startTotpSetup });
  const confirm = useMutation({
    mutationFn: () => confirmTotpSetup(code),
    onSuccess: (updated) => client.setQueryData(ME_KEY, updated),
    onError: () => setCode(""),
  });
  const key = start.data?.secret.replace(/(.{4})(?=.)/g, "$1 ");

  return (
    <AuthShell title={t.auth.totpTitle} intro={<p>{t.auth.totpIntro}</p>}>
      <p className="mb-4 text-sm">
        {t.auth.signedInAs} <bdi className="font-semibold">{me.email}</bdi>
      </p>
      <ol className="list-decimal space-y-4 ps-5 text-sm">
        <li>{t.auth.totpStep1}</li>
        <li>
          {t.auth.totpStep2}
          {!start.data && (
            <button type="button" className={`${primary} mt-3`} disabled={start.isPending} onClick={() => start.mutate()}>
              {t.auth.totpStart}
            </button>
          )}
          {start.isError && (
            <div className="mt-3">
              <ErrorText>{errorText(start.error)}</ErrorText>
            </div>
          )}
          {start.data && (
            <div className="mt-3 space-y-3">
              <div className="flex justify-center rounded-xl border border-slate-200 p-3">
                <QrCode value={start.data.uri} label={t.auth.totpQrLabel} />
              </div>
              <a href={start.data.uri} className={`${link} block text-center`}>
                {t.auth.totpOpenApp}
              </a>
              <div>
                <p className="text-xs font-semibold text-muted">{t.auth.totpKey}</p>
                <p dir="ltr" className="mt-1 select-all break-all rounded-lg bg-slate-100 px-3 py-2 text-center font-mono text-sm tracking-wide">
                  {key}
                </p>
              </div>
            </div>
          )}
        </li>
        <li>
          {t.auth.totpStep3}
          <form
            className="mt-3 space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              confirm.mutate();
            }}
          >
            <Field label={t.auth.code} {...codeProps} disabled={!start.data} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
            {confirm.isError && <ErrorText>{errorText(confirm.error)}</ErrorText>}
            <button type="submit" className={primary} disabled={!start.data || confirm.isPending}>
              {t.auth.totpConfirm}
            </button>
          </form>
        </li>
      </ol>
      <button type="button" className={`${link} mt-6 block text-sm`} onClick={() => signOut()}>
        {t.auth.notMe}
      </button>
    </AuthShell>
  );
}
