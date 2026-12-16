// A page that failed while drawing itself: said plainly, and sent to support (src/feedback/report.ts).
import { useEffect } from "react";
import { useRouteError } from "react-router";
import { reportError } from "@/feedback/report";
import { useI18n } from "@/i18n";

export function AppError() {
  const { t } = useI18n();
  const error = useRouteError();
  useEffect(() => reportError(error), [error]);
  return (
    <main className="mx-auto max-w-lg px-6 py-16 text-center">
      <h1 className="text-xl font-bold text-brand-900">{t.feedback.crashTitle}</h1>
      <p className="mt-3 text-sm text-muted">{t.feedback.crashBody}</p>
      <button
        type="button"
        onClick={() => window.location.reload()}
        className="mt-6 rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800"
      >
        {t.feedback.reload}
      </button>
    </main>
  );
}
