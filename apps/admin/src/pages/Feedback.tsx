// Feedback: what the people using the system sent (problems, suggestions, questions), errors the app
// reported by itself, and the conversation with support on each. Support also sets the status here.
// Who sees what is decided by the server (apps/api app/routers/feedback.py).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { FeedbackForm } from "@/components/FeedbackButton";
import { ActionError, input } from "@/components/form";
import { Badge, Card, Empty, Loaded, PageHeader, Tabs, type Tone } from "@/components/ui";
import { addFeedbackNote, listFeedback, setFeedbackStatus, type FeedbackItem, type FeedbackStatus } from "@/data/api";
import { useI18n } from "@/i18n";

const STATUSES: FeedbackStatus[] = ["new", "in_progress", "done", "wont_do"];
const STATUS_TONE: Record<FeedbackStatus, Tone> = { new: "amber", in_progress: "blue", done: "green", wont_do: "gray" };
const isOpen = (i: FeedbackItem) => i.status === "new" || i.status === "in_progress";
type Tab = "open" | "closed" | "all";

export function Feedback() {
  const { t } = useI18n();
  const query = useQuery({ queryKey: ["feedback"], queryFn: listFeedback });
  const [tab, setTab] = useState<Tab>("open");
  const [sent, setSent] = useState(false);

  return (
    <>
      <PageHeader title={t.feedback.title} intro={t.feedback.intro} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Loaded query={query}>
            {({ items, canManage }) => {
              const shown = items.filter((i) => (tab === "all" ? true : tab === "open" ? isOpen(i) : !isOpen(i)));
              return (
                <>
                  <Tabs
                    label={t.feedback.tabsLabel}
                    active={tab}
                    onChange={setTab}
                    tabs={[
                      { key: "open", label: t.feedback.tabs.open, count: items.filter(isOpen).length },
                      { key: "closed", label: t.feedback.tabs.closed },
                      { key: "all", label: t.feedback.tabs.all },
                    ]}
                  />
                  <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="space-y-4">
                    {shown.length ? shown.map((item) => <Item key={item.id} item={item} canManage={canManage} />) : <Empty>{t.feedback.none}</Empty>}
                  </div>
                </>
              );
            }}
          </Loaded>
        </div>
        <Card title={t.feedback.dialogTitle}>
          {sent && (
            <p role="status" className="mb-3 text-sm">
              {t.feedback.sent}
            </p>
          )}
          <FeedbackForm onDone={() => setSent(true)} />
        </Card>
      </div>
    </>
  );
}

function Item({ item, canManage }: { item: FeedbackItem; canManage: boolean }) {
  const { t, fmt } = useI18n();
  const client = useQueryClient();
  const [reply, setReply] = useState("");
  const done = () => client.invalidateQueries({ queryKey: ["feedback"] });
  const note = useMutation({
    mutationFn: () => addFeedbackNote(item.id, reply.trim()),
    onSuccess: () => {
      setReply("");
      return done();
    },
  });
  const status = useMutation({ mutationFn: (s: FeedbackStatus) => setFeedbackStatus(item.id, s), onSuccess: done });

  return (
    <article className="rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200" aria-labelledby={`fb-${item.id}`}>
      <header className="flex flex-wrap items-center gap-2 text-sm">
        <h2 id={`fb-${item.id}`} className="font-bold text-brand-900">
          #{item.number} · {t.feedback.kinds[item.kind]}
        </h2>
        <Badge color={STATUS_TONE[item.status]}>{t.feedback.statuses[item.status]}</Badge>
        <span className="text-muted">{fmt.dateTime(item.createdAt)}</span>
        {!item.mine && <span className="text-muted">{t.feedback.from(item.reporterName)}</span>}
        {item.page && (
          <span className="text-muted">
            {t.feedback.page}: <span dir="ltr">{item.page}</span>
          </span>
        )}
        {item.occurrences > 1 && <span className="text-muted">{t.feedback.occurrences(item.occurrences)}</span>}
      </header>
      <p className="mt-2 whitespace-pre-wrap break-words text-sm" dir="auto">
        {item.body}
      </p>

      {!!item.notes.length && (
        <ol className="mt-3 space-y-2 border-s-2 border-slate-200 ps-3">
          {item.notes.map((n) => (
            <li key={n.id} className="text-sm">
              <div className="text-xs text-muted">
                {n.fromSupport ? t.feedback.support : n.authorName} · {fmt.dateTime(n.at)}
              </div>
              <p className="whitespace-pre-wrap break-words" dir="auto">
                {n.body}
              </p>
            </li>
          ))}
        </ol>
      )}

      <form
        className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end"
        onSubmit={(e) => {
          e.preventDefault();
          if (reply.trim()) note.mutate();
        }}
      >
        <label className="flex-1">
          <span className="sr-only">{t.feedback.replyLabel}</span>
          <textarea
            rows={2}
            maxLength={4000}
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            placeholder={t.feedback.replyLabel}
            className={input}
          />
        </label>
        <button
          type="submit"
          disabled={note.isPending || !reply.trim()}
          className="rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
        >
          {t.feedback.reply}
        </button>
        {canManage && (
          <label className="text-sm">
            <span className="block text-xs font-semibold text-muted">{t.feedback.status}</span>
            <select
              value={item.status}
              onChange={(e) => status.mutate(e.target.value as FeedbackStatus)}
              disabled={status.isPending}
              className={`${input} w-auto`}
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {t.feedback.statuses[s]}
                </option>
              ))}
            </select>
          </label>
        )}
      </form>
      <ActionError error={note.error ?? status.error} />
    </article>
  );
}
