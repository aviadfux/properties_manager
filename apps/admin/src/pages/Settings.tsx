// Company settings: the details printed on documents, VAT, and the Green Invoice (morning) connection.
// The Managing Director changes them; the API checks the role on every change.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { ActionError, Labeled, input } from "@/components/form";
import { Badge, Card, Fields, Loaded, PageHeader } from "@/components/ui";
import {
  connectInvoicing,
  disconnectInvoicing,
  getInvoicing,
  getOrganization,
  setIssueOnVerify,
  testInvoicing,
  updateOrganization,
  type InvoicingAccount,
  type Organization,
  type VatMode,
} from "@/data/api";
import { useI18n } from "@/i18n";
import { primary, secondary } from "./Forms";

const DETAILS = ["name", "taxId", "representative", "phone", "email", "address", "bankDetails"] as const;

function CompanyForm({ org }: { org: Organization }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const [values, setValues] = useState<Record<(typeof DETAILS)[number], string>>(
    () => Object.fromEntries(DETAILS.map((k) => [k, (org[k] as string | undefined) ?? ""])) as Record<(typeof DETAILS)[number], string>,
  );
  const [vatMode, setVatMode] = useState<VatMode>(org.vatMode ?? "before_vat");
  const [vatRate, setVatRate] = useState(String(org.vatRate ?? 18));
  const save = useMutation({
    mutationFn: () => {
      // Only what changed; a cleared detail is sent as null, which removes it.
      const changed = Object.fromEntries(
        DETAILS.filter((k) => values[k].trim() !== ((org[k] as string | undefined) ?? "")).map((k) => [k, values[k].trim() || null]),
      );
      return updateOrganization({ ...(changed as Partial<Organization>), vatMode, vatRate: Number(vatRate) });
    },
    onSuccess: () => client.invalidateQueries(),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };
  return (
    <form onSubmit={submit} className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2">
        {DETAILS.map((k) => (
          <Labeled key={k} id={`org-${k}`} label={t.settings.fields[k]} hint={k === "phone" ? t.settings.phoneHint : undefined}>
            <input
              id={`org-${k}`}
              className={input}
              required={k === "name"}
              type={k === "email" ? "email" : "text"}
              dir={k === "phone" || k === "email" || k === "taxId" ? "ltr" : undefined}
              value={values[k]}
              onChange={(e) => setValues({ ...values, [k]: e.target.value })}
            />
          </Labeled>
        ))}
      </div>
      <fieldset>
        <legend className="text-sm font-bold text-brand-900">{t.settings.vat}</legend>
        <p className="mb-2 text-xs text-muted">{t.settings.vatHelp}</p>
        <div className="space-y-2">
          {(["before_vat", "including_vat", "exempt"] as const).map((m) => (
            <label key={m} className="flex items-start gap-2 text-sm">
              <input type="radio" name="vat-mode" className="mt-1 accent-brand-700" checked={vatMode === m} onChange={() => setVatMode(m)} />
              <span>
                <span className="font-semibold">{t.settings.vatModes[m]}</span>
                <span className="block text-xs text-muted">{t.settings.vatModeHelp[m]}</span>
              </span>
            </label>
          ))}
        </div>
        {vatMode !== "exempt" && (
          <div className="mt-3 max-w-40">
            <Labeled id="org-vat-rate" label={t.settings.vatRate}>
              <input id="org-vat-rate" className={input} type="number" min="0" max="99.99" step="0.01" required value={vatRate} onChange={(e) => setVatRate(e.target.value)} />
            </Labeled>
          </div>
        )}
      </fieldset>
      <div className="flex items-center gap-3">
        <button type="submit" className={primary} disabled={save.isPending}>
          {save.isPending ? t.settings.saving : t.settings.save}
        </button>
        {save.isSuccess && <span role="status" className="text-sm text-emerald-700">{t.settings.saved}</span>}
      </div>
      <ActionError error={save.error} />
    </form>
  );
}

function ConnectForm() {
  const { t } = useI18n();
  const client = useQueryClient();
  const [environment, setEnvironment] = useState<"sandbox" | "production">("sandbox");
  const [keyId, setKeyId] = useState("");
  const [keySecret, setKeySecret] = useState("");
  const [issueOnVerify, setIssue] = useState(true);
  const connect = useMutation({
    mutationFn: () => connectInvoicing({ environment, keyId: keyId.trim(), keySecret: keySecret.trim(), issueOnVerify }),
    onSuccess: () => {
      setKeySecret(""); // never kept in the page once saved
      client.invalidateQueries();
    },
  });
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        connect.mutate();
      }}
    >
      <p className="text-sm">{t.settings.invoicing.howTo}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Labeled id="gi-env" label={t.settings.invoicing.environment} hint={t.settings.invoicing.environmentHelp}>
          <select id="gi-env" className={input} value={environment} onChange={(e) => setEnvironment(e.target.value as typeof environment)}>
            <option value="sandbox">{t.settings.invoicing.environments.sandbox}</option>
            <option value="production">{t.settings.invoicing.environments.production}</option>
          </select>
        </Labeled>
        <div />
        <Labeled id="gi-key" label={t.settings.invoicing.keyId}>
          <input id="gi-key" className={input} dir="ltr" required autoComplete="off" value={keyId} onChange={(e) => setKeyId(e.target.value)} />
        </Labeled>
        <Labeled id="gi-secret" label={t.settings.invoicing.keySecret}>
          <input id="gi-secret" className={input} dir="ltr" required type="password" autoComplete="new-password" value={keySecret} onChange={(e) => setKeySecret(e.target.value)} />
        </Labeled>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" className="h-4 w-4 accent-brand-700" checked={issueOnVerify} onChange={(e) => setIssue(e.target.checked)} />
        {t.settings.invoicing.issueOnVerify}
      </label>
      <p className="text-xs text-muted">{t.settings.invoicing.keyNote}</p>
      <button type="submit" className={primary} disabled={connect.isPending}>
        {connect.isPending ? t.settings.invoicing.checking : t.settings.invoicing.connect}
      </button>
      <ActionError error={connect.error} />
    </form>
  );
}

function Connected({ account }: { account: InvoicingAccount }) {
  const { t, fmt } = useI18n();
  const client = useQueryClient();
  const refresh = () => client.invalidateQueries();
  const test = useMutation({ mutationFn: testInvoicing, onSuccess: refresh });
  const toggle = useMutation({ mutationFn: setIssueOnVerify, onSuccess: refresh });
  const disconnect = useMutation({ mutationFn: disconnectInvoicing, onSuccess: refresh });
  return (
    <div className="space-y-4">
      <Fields
        items={[
          [t.settings.invoicing.status, <Badge color="green">{t.settings.invoicing.connected}</Badge>],
          [
            t.settings.invoicing.environment,
            <Badge color={account.environment === "production" ? "blue" : "amber"}>{t.settings.invoicing.environments[account.environment ?? "sandbox"]}</Badge>,
          ],
          [t.settings.invoicing.keyId, <span dir="ltr">…{account.keyHint}</span>],
          [t.settings.invoicing.checkedAt, account.checkedAt ? fmt.dateTime(account.checkedAt) : "—"],
        ]}
      />
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          className="h-4 w-4 accent-brand-700"
          checked={account.issueOnVerify}
          disabled={toggle.isPending}
          onChange={(e) => toggle.mutate(e.target.checked)}
        />
        {t.settings.invoicing.issueOnVerify}
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={secondary} disabled={test.isPending} onClick={() => test.mutate()}>
          {test.isPending ? t.settings.invoicing.checking : t.settings.invoicing.test}
        </button>
        <button
          type="button"
          className={secondary}
          disabled={disconnect.isPending}
          onClick={() => window.confirm(t.settings.invoicing.disconnectConfirm) && disconnect.mutate()}
        >
          {t.settings.invoicing.disconnect}
        </button>
      </div>
      {test.isSuccess && <p role="status" className="text-sm text-emerald-700">{t.settings.invoicing.works}</p>}
      <ActionError error={test.error ?? toggle.error ?? disconnect.error} />
      <p className="text-xs text-muted">{t.settings.invoicing.replaceNote}</p>
    </div>
  );
}

export function Settings() {
  const { t } = useI18n();
  const org = useQuery({ queryKey: ["organization"], queryFn: getOrganization });
  const invoicing = useQuery({ queryKey: ["invoicing"], queryFn: getInvoicing });
  return (
    <>
      <PageHeader title={t.settings.title} intro={t.settings.intro} />
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title={t.settings.company}>
          <Loaded query={org}>{(o) => <CompanyForm org={o} />}</Loaded>
        </Card>
        <Card title={t.settings.invoicing.title}>
          <Loaded query={invoicing}>{(a) => (a.connected ? <Connected account={a} /> : <ConnectForm />)}</Loaded>
        </Card>
      </div>
    </>
  );
}
