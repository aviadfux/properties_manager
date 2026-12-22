// Small form pieces shared by the settings and payment forms.
import type { ReactNode } from "react";
import { InUseError } from "@/data/helpers";
import { useI18n } from "@/i18n";

export const input =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-200";

export const todayIso = () => new Date().toISOString().slice(0, 10);

export function Labeled({ id, label, hint, children }: { id: string; label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-semibold text-muted">
        {label}
      </label>
      {children}
      {hint && <div className="mt-1 text-xs text-muted">{hint}</div>}
    </div>
  );
}

/** Shekels typed by a person → agorot; empty or not a positive amount → undefined. */
export function toMinor(shekels: string): number | undefined {
  const n = Number(shekels.replace(/[,\s₪]/g, ""));
  return Number.isFinite(n) && n > 0 ? Math.round(n * 100) : undefined;
}

/** A failed action, in words: the API's code (or the sample's message) through the dictionary. */
export function ActionError({ error }: { error: unknown }) {
  const { t } = useI18n();
  if (!error) return null;
  if (error instanceof InUseError) {
    const what = [...new Set(error.usedBy.map((u) => t.deleting.usedBy[u]))].join(", ");
    return (
      <p role="alert" className="mt-2 text-sm font-medium text-red-700">
        {t.deleting.inUse(what)}
      </p>
    );
  }
  const code = error instanceof Error ? error.message : String(error);
  const known = (t.actionErrors as Record<string, unknown>)[code];
  return (
    <p role="alert" className="mt-2 text-sm font-medium text-red-700">
      {typeof known === "string" ? known : t.actionErrors.unknown(code)}
    </p>
  );
}
