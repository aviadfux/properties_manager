// What a person does with payment requests: create one, record and verify the money received, and
// issue its Green Invoice document. The API checks roles and rules; these forms only collect the input.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ActionError, Labeled, input, toMinor, todayIso } from "@/components/form";
import { Badge, Empty, EntityLink, Table, Td, type Tone } from "@/components/ui";
import {
  cancelPaymentRequest,
  createPaymentRequest,
  getInvoicing,
  getOrganization,
  issueDocument,
  listCustomers,
  listDocuments,
  recordPayment,
  rejectPayment,
  retryDocument,
  verifyPayment,
  type IssuedDocument,
  type PaymentRecord,
  type PaymentRequestRow,
} from "@/data/api";
import { useI18n } from "@/i18n";
import { primary, secondary } from "@/pages/Forms";

const small = "rounded-full border border-brand-200 px-3 py-1 text-xs font-semibold text-brand-700 hover:bg-brand-50 disabled:opacity-50";

const paymentTone: Record<PaymentRecord["status"], Tone> = { pending: "amber", verified: "green", rejected: "gray" };
const documentTone: Record<IssuedDocument["status"], Tone> = { pending: "amber", issued: "green", failed: "red" };

const addDays = (iso: string, days: number) => new Date(Date.parse(iso) + days * 86_400_000).toISOString().slice(0, 10);

/** A new payment request. In "before VAT" mode the amount is typed before VAT and the request asks for the total. */
export function NewRequestForm({ onDone }: { onDone: () => void }) {
  const { t, fmt } = useI18n();
  const client = useQueryClient();
  const customers = useQuery({ queryKey: ["customers"], queryFn: listCustomers });
  const org = useQuery({ queryKey: ["organization"], queryFn: getOrganization });
  const [customerId, setCustomerId] = useState("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [issueDate, setIssueDate] = useState(todayIso());
  const [dueDate, setDueDate] = useState(addDays(todayIso(), 14));
  const beforeVat = org.data?.vatMode === "before_vat";
  const rate = org.data?.vatRate ?? 18;
  const typed = toMinor(amount);
  const total = typed && beforeVat ? Math.round(typed * (1 + rate / 100)) : typed;
  const create = useMutation({
    mutationFn: () => createPaymentRequest({ customerId, description: description.trim(), amountMinor: total!, issueDate, dueDate }),
    onSuccess: () => {
      client.invalidateQueries();
      onDone();
    },
  });
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (total) create.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Labeled id="pr-customer" label={t.payments.customer}>
          <select id="pr-customer" className={input} required value={customerId} onChange={(e) => setCustomerId(e.target.value)}>
            <option value="">{t.payments.chooseCustomer}</option>
            {(customers.data ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </Labeled>
        <Labeled id="pr-description" label={t.payments.description}>
          <input id="pr-description" className={input} required maxLength={300} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Labeled>
        <Labeled
          id="pr-amount"
          label={beforeVat ? t.payments.amountBeforeVat : t.payments.amount}
          hint={beforeVat && typed ? t.payments.totalWithVat(fmt.money(total!), rate) : undefined}
        >
          <input id="pr-amount" className={input} required inputMode="decimal" dir="ltr" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </Labeled>
        <div className="grid grid-cols-2 gap-3">
          <Labeled id="pr-issue" label={t.payments.issueDate}>
            <input id="pr-issue" type="date" className={input} required value={issueDate} onChange={(e) => setIssueDate(e.target.value)} />
          </Labeled>
          <Labeled id="pr-due" label={t.payments.due}>
            <input id="pr-due" type="date" className={input} required min={issueDate} value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          </Labeled>
        </div>
      </div>
      <p className="text-xs text-muted">{t.payments.newRequestNote}</p>
      <div className="flex gap-2">
        <button type="submit" className={primary} disabled={create.isPending || !total}>
          {t.payments.createRequest}
        </button>
        <button type="button" className={secondary} onClick={onDone}>
          {t.common.cancel}
        </button>
      </div>
      <ActionError error={create.error} />
    </form>
  );
}

function DocumentCell({ payment, doc, connected }: { payment: PaymentRecord; doc?: IssuedDocument; connected: boolean }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const refresh = () => client.invalidateQueries();
  const issue = useMutation({ mutationFn: () => issueDocument(payment.id), onSuccess: refresh });
  const retry = useMutation({ mutationFn: () => retryDocument(doc!.id), onSuccess: refresh });
  if (payment.status !== "verified") return null;
  if (doc) return <DocumentStatus doc={doc} retry={() => retry.mutate()} retrying={retry.isPending} error={retry.error} />;
  if (!connected) return <span className="text-xs text-muted">{t.payments.documents.notConnected}</span>;
  return (
    <>
      <button type="button" className={small} disabled={issue.isPending} onClick={() => issue.mutate()}>
        {issue.isPending ? t.payments.documents.issuing : t.payments.documents.issue}
      </button>
      <ActionError error={issue.error} />
    </>
  );
}

function DocumentStatus({ doc, retry, retrying, error }: { doc: IssuedDocument; retry: () => void; retrying: boolean; error: unknown }) {
  const { t } = useI18n();
  return (
    <div className="text-xs">
      <Badge color={documentTone[doc.status]}>
        {t.payments.documents.types[doc.documentType === 400 ? "receipt" : "invoiceReceipt"]} · {t.payments.documents.statuses[doc.status]}
      </Badge>
      {doc.environment === "sandbox" && <Badge color="amber">{t.payments.documents.sandbox}</Badge>}
      {doc.number && (
        <div className="mt-1">
          {doc.url ? (
            <a href={doc.url} target="_blank" rel="noopener noreferrer" className="font-semibold text-brand-700 underline">
              #{doc.number}
            </a>
          ) : (
            <span className="font-semibold">#{doc.number}</span>
          )}
        </div>
      )}
      {doc.status !== "issued" && (
        <div className="mt-1 space-y-1">
          {doc.error && <p className="max-w-64 text-red-800">{doc.error}</p>}
          <button type="button" className={small} disabled={retrying} onClick={retry}>
            {retrying ? t.payments.documents.issuing : t.payments.documents.retry}
          </button>
          <ActionError error={error} />
        </div>
      )}
    </div>
  );
}

function PaymentLine({ p, doc, connected }: { p: PaymentRecord; doc?: IssuedDocument; connected: boolean }) {
  const { t, fmt } = useI18n();
  const client = useQueryClient();
  const refresh = () => client.invalidateQueries();
  const verify = useMutation({ mutationFn: () => verifyPayment(p.id), onSuccess: refresh });
  const reject = useMutation({ mutationFn: (reason: string) => rejectPayment(p.id, reason), onSuccess: refresh });
  return (
    <tr>
      <Td className="whitespace-nowrap">{fmt.date(p.paidOn)}</Td>
      <Td className="whitespace-nowrap font-semibold">{fmt.money(p.amountMinor)}</Td>
      <Td>
        {t.payments.methods[p.method]}
        {p.note && <div className="text-xs text-muted">{p.note}</div>}
      </Td>
      <Td>
        <Badge color={paymentTone[p.status]}>{t.payments.paymentStatuses[p.status]}</Badge>
        {p.rejectedReason && <div className="mt-1 text-xs text-muted">{p.rejectedReason}</div>}
      </Td>
      <Td>
        {p.status === "pending" && (
          <div className="flex flex-wrap gap-1.5">
            <button type="button" className={small} disabled={verify.isPending} onClick={() => verify.mutate()}>
              {t.payments.verify}
            </button>
            <button
              type="button"
              className={small}
              disabled={reject.isPending}
              onClick={() => {
                const reason = window.prompt(t.payments.rejectReason);
                if (reason) reject.mutate(reason);
              }}
            >
              {t.payments.reject}
            </button>
          </div>
        )}
        <DocumentCell payment={p} doc={doc} connected={connected} />
        <ActionError error={verify.error ?? reject.error} />
      </Td>
    </tr>
  );
}

function RecordPaymentForm({ r }: { r: PaymentRequestRow }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const [amount, setAmount] = useState(String((r.balanceMinor - (r.payments ?? []).filter((p) => p.status === "pending").reduce((s, p) => s + p.amountMinor, 0)) / 100));
  const [paidOn, setPaidOn] = useState(todayIso());
  const [method, setMethod] = useState<PaymentRecord["method"]>("bank_transfer");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => recordPayment(r.id, { amountMinor: toMinor(amount)!, paidOn, method, note: note.trim() || undefined }),
    onSuccess: () => client.invalidateQueries(),
  });
  return (
    <form
      className="grid items-end gap-3 sm:grid-cols-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (toMinor(amount)) save.mutate();
      }}
    >
      <Labeled id={`pay-amount-${r.id}`} label={t.payments.amountReceived}>
        <input id={`pay-amount-${r.id}`} className={input} required inputMode="decimal" dir="ltr" value={amount} onChange={(e) => setAmount(e.target.value)} />
      </Labeled>
      <Labeled id={`pay-date-${r.id}`} label={t.payments.paidOn}>
        <input id={`pay-date-${r.id}`} type="date" className={input} required max={todayIso()} value={paidOn} onChange={(e) => setPaidOn(e.target.value)} />
      </Labeled>
      <Labeled id={`pay-method-${r.id}`} label={t.payments.method}>
        <select id={`pay-method-${r.id}`} className={input} value={method} onChange={(e) => setMethod(e.target.value as PaymentRecord["method"])}>
          <option value="bank_transfer">{t.payments.methods.bank_transfer}</option>
          <option value="other">{t.payments.methods.other}</option>
        </select>
      </Labeled>
      <Labeled id={`pay-note-${r.id}`} label={t.payments.note}>
        <input id={`pay-note-${r.id}`} className={input} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
      </Labeled>
      <button type="submit" className={primary} disabled={save.isPending || !toMinor(amount)}>
        {t.payments.recordPayment}
      </button>
      <div className="sm:col-span-5">
        <ActionError error={save.error} />
      </div>
    </form>
  );
}

/** Under a request: the money received, its documents, recording a payment, cancelling. */
export function RequestPanel({ r }: { r: PaymentRequestRow }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const docs = useQuery({ queryKey: ["documents", r.id], queryFn: () => listDocuments({ paymentRequestId: r.id }) });
  const invoicing = useQuery({ queryKey: ["invoicing"], queryFn: getInvoicing });
  const cancel = useMutation({ mutationFn: (reason: string) => cancelPaymentRequest(r.id, reason), onSuccess: () => client.invalidateQueries() });
  const payments = r.payments ?? [];
  const canCancel = r.status !== "cancelled" && r.status !== "paid" && !payments.some((p) => p.status !== "rejected");
  return (
    <div className="space-y-4 rounded-xl bg-slate-50 p-4">
      <h3 className="text-sm font-bold text-brand-900">{t.payments.received}</h3>
      {payments.length ? (
        <Table head={[t.payments.paidOn, t.payments.amount, t.payments.method, t.payments.status, ""]}>
          {payments.map((p) => (
            <PaymentLine key={p.id} p={p} doc={docs.data?.find((d) => d.paymentId === p.id)} connected={!!invoicing.data?.connected} />
          ))}
        </Table>
      ) : (
        <Empty>{t.payments.noPayments}</Empty>
      )}
      {r.status !== "cancelled" && r.balanceMinor > 0 && <RecordPaymentForm r={r} />}
      {canCancel && (
        <div>
          <button
            type="button"
            className={small}
            disabled={cancel.isPending}
            onClick={() => {
              const reason = window.prompt(t.payments.cancelReason);
              if (reason) cancel.mutate(reason);
            }}
          >
            {t.payments.cancelRequest}
          </button>
          <ActionError error={cancel.error} />
        </div>
      )}
    </div>
  );
}

/** Every document issued in Green Invoice, failures first: the place to retry them. */
export function DocumentList() {
  const { t, fmt } = useI18n();
  const client = useQueryClient();
  const docs = useQuery({ queryKey: ["documents", "all"], queryFn: () => listDocuments() });
  const retry = useMutation({ mutationFn: retryDocument, onSuccess: () => client.invalidateQueries() });
  const rows = [...(docs.data ?? [])].sort((a, b) => Number(a.status === "issued") - Number(b.status === "issued") || b.createdAt.localeCompare(a.createdAt));
  if (docs.isSuccess && !rows.length) return <Empty>{t.payments.documents.none}</Empty>;
  return (
    <Table head={[t.payments.documents.date, t.payments.customer, t.payments.number, t.payments.amount, t.payments.documents.document]}>
      {rows.map((d) => (
        <tr key={d.id} className={d.status === "failed" ? "bg-red-50/50" : ""}>
          <Td className="whitespace-nowrap">{fmt.date(d.issuedAt ?? d.createdAt)}</Td>
          <Td>
            <EntityLink to={`/customers/${d.customerId}`}>{d.customerName}</EntityLink>
          </Td>
          <Td className="text-muted">#{d.requestNumber}</Td>
          <Td className="whitespace-nowrap">{fmt.money(d.amountMinor)}</Td>
          <Td>
            <DocumentStatus doc={d} retry={() => retry.mutate(d.id)} retrying={retry.isPending && retry.variables === d.id} error={retry.variables === d.id ? retry.error : null} />
          </Td>
        </tr>
      ))}
    </Table>
  );
}
