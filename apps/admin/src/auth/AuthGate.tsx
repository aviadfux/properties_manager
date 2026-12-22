// Decides what the app shows: the sign-in screens, or the app itself.
//
//   nobody signed in, system empty  → first-run registration (the first organization and its manager)
//   nobody signed in                → sign in (password, then the one-time code)
//   signed in, 2FA not set up yet   → set up 2FA (nothing else is allowed until then, also by the API)
//   fully signed in                 → the app
//
// The screens stay at the address the user opened, so after signing in they land where they meant to go.
// The real protection is on the server: every API call checks the session; this only chooses the screen.
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useI18n } from "@/i18n";
import { getFirstRunStatus, getMe } from "./client";
import { AuthShell, FirstRun, SignIn, TotpSetup } from "./screens";
import { ME_KEY, SignedInContext } from "./session";

export function AuthGate({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const me = useQuery({ queryKey: ME_KEY, queryFn: getMe, staleTime: Infinity, retry: false, refetchOnWindowFocus: false });
  const firstRun = useQuery({
    queryKey: ["auth", "first-run"],
    queryFn: getFirstRunStatus,
    enabled: me.data === null,
    retry: false,
    refetchOnWindowFocus: false,
  });

  if (me.isPending || (me.data === null && firstRun.isPending)) {
    return (
      <AuthShell>
        <p role="status" className="py-6 text-center text-muted">{t.common.loading}</p>
      </AuthShell>
    );
  }
  if (me.isError) {
    return (
      <AuthShell>
        <p role="alert" className="font-medium text-red-700">{t.auth.errors.network}</p>
        <button type="button" className="mt-4 font-semibold text-brand-700 underline" onClick={() => me.refetch()}>
          {t.auth.retry}
        </button>
      </AuthShell>
    );
  }
  if (me.data === null) {
    return firstRun.data?.available ? <FirstRun status={firstRun.data} /> : <SignIn status={firstRun.data} />;
  }
  if (me.data.mfaSetupRequired) return <TotpSetup me={me.data} />;
  return <SignedInContext.Provider value={me.data}>{children}</SignedInContext.Provider>;
}
