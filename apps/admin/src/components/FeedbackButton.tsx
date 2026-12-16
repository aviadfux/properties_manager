// "Report a problem" in the top bar: a short form on top of whatever page is open, sent with that page's
// address so support sees where it happened. The answer appears on the Feedback page.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { ActionError, Labeled, input } from "@/components/form";
import { sendFeedback, type FeedbackKind } from "@/data/api";
import { useI18n } from "@/i18n";
import { Icon } from "./icons";

type Kind = Exclude<FeedbackKind, "error">;
const KINDS: Kind[] = ["problem", "suggestion", "question"];

export function FeedbackForm({ page, onDone, onCancel }: { page?: string; onDone: () => void; onCancel?: () => void }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const [kind, setKind] = useState<Kind>("problem");
  const [body, setBody] = useState("");
  const send = useMutation({
    mutationFn: () => sendFeedback({ kind, body: body.trim(), page }),
    onSuccess: () => {
      setBody("");
      onDone();
      return client.invalidateQueries({ queryKey: ["feedback"] });
    },
  });

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (body.trim()) send.mutate();
      }}
    >
      <fieldset>
        <legend className="text-xs font-semibold text-muted">{t.feedback.kindLabel}</legend>
        <div className="mt-1 flex flex-wrap gap-2">
          {KINDS.map((k) => (
            <label
              key={k}
              className={`cursor-pointer rounded-full px-3 py-1.5 text-sm font-semibold ring-1 ${
                kind === k ? "bg-brand-700 text-white ring-brand-700" : "bg-white text-brand-800 ring-slate-300 hover:bg-brand-50"
              }`}
            >
              <input type="radio" name="feedback-kind" value={k} checked={kind === k} onChange={() => setKind(k)} className="sr-only" />
              {t.feedback.kinds[k]}
            </label>
          ))}
        </div>
      </fieldset>
      <Labeled id="feedback-body" label={t.feedback.bodyLabel} hint={t.feedback.bodyHint}>
        <textarea id="feedback-body" required rows={5} maxLength={4000} value={body} onChange={(e) => setBody(e.target.value)} className={input} />
      </Labeled>
      <ActionError error={send.error} />
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={send.isPending || !body.trim()}
          className="rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
        >
          {send.isPending ? t.feedback.sending : t.feedback.send}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className="rounded-lg px-4 py-2 text-sm font-semibold text-brand-700 hover:bg-brand-50">
            {t.feedback.cancel}
          </button>
        )}
      </div>
    </form>
  );
}

export function FeedbackButton() {
  const { t } = useI18n();
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (open) heading.current?.focus();
  }, [open, sent]);

  useEffect(() => {
    if (!open) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setSent(false);
          setOpen(true);
        }}
        aria-label={t.feedback.button}
        className="flex items-center gap-1.5 rounded-md px-2 py-1 text-sm font-semibold text-brand-700 hover:bg-brand-50"
      >
        <Icon name="chat" className="h-5 w-5" />
        <span className="hidden sm:inline">{t.feedback.button}</span>
      </button>
      {open && (
        <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center" role="dialog" aria-modal="true" aria-labelledby="feedback-title">
          <button type="button" className="absolute inset-0 bg-black/40" aria-label={t.feedback.cancel} onClick={() => setOpen(false)} />
          <div className="relative w-full max-w-lg rounded-t-2xl bg-white p-5 shadow-xl sm:rounded-2xl">
            <h2 id="feedback-title" ref={heading} tabIndex={-1} className="mb-4 text-lg font-bold text-brand-900 focus:outline-none">
              {t.feedback.dialogTitle}
            </h2>
            {sent ? (
              <div className="space-y-4">
                <p role="status" className="text-sm">
                  {t.feedback.sent}
                </p>
                <div className="flex gap-2">
                  <Link
                    to="/feedback"
                    onClick={() => setOpen(false)}
                    className="rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800"
                  >
                    {t.feedback.title}
                  </Link>
                  <button type="button" onClick={() => setOpen(false)} className="rounded-lg px-4 py-2 text-sm font-semibold text-brand-700 hover:bg-brand-50">
                    {t.nav.close}
                  </button>
                </div>
              </div>
            ) : (
              <FeedbackForm page={location.pathname} onDone={() => setSent(true)} onCancel={() => setOpen(false)} />
            )}
          </div>
        </div>
      )}
    </>
  );
}
