// Importing a lease: the file is read in the browser, its text is read by our API (never by an outside
// service), and a person checks every value before the tenants, the property (if new) and the lease are
// saved. An import never overwrites existing details (the API fills only empty ones).
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { ActionError, Labeled, input, toMinor } from "@/components/form";
import { Icon } from "@/components/icons";
import { Badge, Card, PageHeader } from "@/components/ui";
import {
  CheckError,
  checkLeaseImport,
  importLease,
  listProperties,
  propertyLabel,
  readContractText,
  readPdfText,
  type FoundValue,
  type LeaseImportInput,
  type LeaseImportResult,
  type LeaseReading,
} from "@/data/api";
import type { Check } from "@/data/checks";
import { DocumentError, readDocumentFile, type FileText } from "@/data/documents";
import { ScanNotice } from "@/components/ScanNotice";
import { PROPERTY_KINDS, type Language, type PartyKind, type PropertyKind } from "@/domain/types";
import { useI18n } from "@/i18n";
import { primary, secondary } from "./Forms";

const text = (f?: FoundValue) => (f === undefined ? "" : String(f.value));

type TenantForm = { kind: PartyKind; name: string; taxId: string; phone: string; email: string; language: Language; link: string };
type PropertyForm = { use: string; kind: PropertyKind; address: string; city: string; unit: string; floor: string; rooms: string; block: string; parcel: string };
type Form = { tenants: TenantForm[]; property: PropertyForm; startDate: string; endDate: string; rent: string };

function fromReading(r: LeaseReading): Form {
  const p = r.properties[0];
  const parts = p?.parts ?? {};
  return {
    tenants: r.tenants.map((t) => ({
      kind: (text(t.kind) || "individual") as PartyKind,
      name: text(t.name),
      taxId: text(t.taxId),
      phone: text(t.phone),
      email: text(t.email),
      language: r.language,
      link: t.matches.length === 1 ? t.matches[0].id : "",
    })),
    property: {
      use: p?.property?.id ?? "",
      kind: "apartment",
      address: String(parts.address ?? ""),
      city: String(parts.city ?? ""),
      unit: String(parts.unit ?? ""),
      floor: parts.floor === undefined ? "" : String(parts.floor),
      rooms: parts.rooms === undefined ? "" : String(parts.rooms),
      block: String(parts.block ?? ""),
      parcel: String(parts.parcel ?? ""),
    },
    startDate: text(r.terms.startDate),
    endDate: text(r.terms.endDate),
    rent: r.terms.monthlyRentMinor ? String(Number(r.terms.monthlyRentMinor.value) / 100) : "",
  };
}

/** A number typed in a form, or nothing when the field is empty or not a number. */
const optNumber = (v: string) => (v.trim() && Number.isFinite(Number(v)) ? Number(v) : undefined);

function toInput(f: Form, reading: LeaseReading, fileName?: string): LeaseImportInput {
  const opt = (v: string) => v.trim() || undefined;
  const landlord = reading.landlord;
  return {
    tenants: f.tenants.map((t) => ({
      tenant: { kind: t.kind, name: t.name.trim(), phone: t.phone.trim(), preferredLanguage: t.language, taxId: opt(t.taxId), email: opt(t.email) },
      existingTenantId: t.link || undefined,
    })),
    property: f.property.use
      ? { id: f.property.use }
      : {
          new: {
            kind: f.property.kind,
            address: f.property.address.trim(),
            city: f.property.city.trim(),
            unit: opt(f.property.unit),
            floor: optNumber(f.property.floor),
            rooms: optNumber(f.property.rooms),
            block: opt(f.property.block),
            parcel: opt(f.property.parcel),
          },
        },
    startDate: opt(f.startDate),
    endDate: opt(f.endDate),
    monthlyRentMinor: toMinor(f.rent),
    landlord: landlord && { name: opt(text(landlord.name)), taxId: opt(text(landlord.taxId)), phone: opt(text(landlord.phone)), email: opt(text(landlord.email)) },
    fileName,
  };
}

function Checks({ checks }: { checks: Check[] }) {
  const { t } = useI18n();
  const words = { ...t.agreements.checks.codes, ...t.leaseImport.checks } as Record<string, string>;
  if (!checks.length) return <p role="status" className="text-sm text-emerald-800">✓ {t.agreements.checks.allGood}</p>;
  return (
    <ul role="status" className="space-y-1.5 text-sm">
      {[...checks]
        .sort((a, b) => Number(b.level === "error") - Number(a.level === "error"))
        .map((c, i) => (
          <li key={i} className="flex flex-wrap items-baseline gap-2">
            <Badge color={c.level === "error" ? "red" : "amber"}>{c.level === "error" ? t.agreements.checks.error : t.agreements.checks.warning}</Badge>
            <span>
              {words[c.code] ?? c.code} {c.detail && <span className="text-slate-600">{c.detail}</span>}
            </span>
          </li>
        ))}
    </ul>
  );
}

function Review({ reading, fileName }: { reading: LeaseReading; fileName?: string }) {
  const { t } = useI18n();
  const properties = useQuery({ queryKey: ["properties"], queryFn: listProperties });
  const [form, setForm] = useState<Form>(() => fromReading(reading));
  const [checks, setChecks] = useState<Check[]>();
  const [saved, setSaved] = useState<LeaseImportResult>();
  const setTenant = (i: number, patch: Partial<TenantForm>) => setForm({ ...form, tenants: form.tenants.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
  const setProperty = (patch: Partial<PropertyForm>) => setForm({ ...form, property: { ...form.property, ...patch } });
  const check = useMutation({ mutationFn: () => checkLeaseImport(toInput(form, reading, fileName)), onSuccess: setChecks });
  const save = useMutation({
    mutationFn: () => importLease(toInput(form, reading, fileName)),
    onSuccess: setSaved,
    onError: (e) => e instanceof CheckError && setChecks(e.checks),
  });

  if (saved)
    return (
      <Card>
        <p role="status" className="font-semibold text-emerald-800">
          ✓ {t.leaseImport.saved(saved.leaseIds.length, saved.created.filter(Boolean).length, saved.propertyCreated)}
        </p>
        <div className="mt-3 flex gap-2">
          <Link className={primary} to={`/properties/${saved.propertyId}`}>
            {t.leaseImport.openProperty}
          </Link>
          <Link className={secondary} to="/tenants">
            {t.nav.tenants}
          </Link>
        </div>
      </Card>
    );

  return (
    <div className="space-y-6">
      {reading.warnings.length > 0 && (
        <p role="status" className="rounded-lg bg-amber-50 px-4 py-2 text-sm text-amber-900">
          {reading.warnings.map((w) => (t.leaseImport.warnings as Record<string, string>)[w] ?? w).join(" · ")}
        </p>
      )}
      <Card title={t.leaseImport.tenants}>
        {form.tenants.length === 0 && <p className="text-sm text-red-700">{t.leaseImport.checks.no_tenants}</p>}
        <div className="space-y-5">
          {form.tenants.map((tn, i) => {
            const matches = reading.tenants[i]?.matches ?? [];
            return (
              <fieldset key={i} className="rounded-xl border border-slate-200 p-4">
                <legend className="px-1 text-sm font-bold text-brand-900">{t.leaseImport.tenant(i + 1)}</legend>
                <div className="grid gap-3 sm:grid-cols-3">
                  <Labeled id={`t${i}-kind`} label={t.leaseImport.kind}>
                    <select id={`t${i}-kind`} className={input} value={tn.kind} onChange={(e) => setTenant(i, { kind: e.target.value as PartyKind })}>
                      <option value="individual">{t.kinds.individual}</option>
                      <option value="company">{t.kinds.company}</option>
                    </select>
                  </Labeled>
                  <Labeled id={`t${i}-name`} label={t.common.name}>
                    <input id={`t${i}-name`} className={input} value={tn.name} onChange={(e) => setTenant(i, { name: e.target.value })} />
                  </Labeled>
                  <Labeled id={`t${i}-tax`} label={t.leaseImport.taxId}>
                    <input id={`t${i}-tax`} className={input} dir="ltr" value={tn.taxId} onChange={(e) => setTenant(i, { taxId: e.target.value })} />
                  </Labeled>
                  <Labeled id={`t${i}-phone`} label={t.common.phone}>
                    <input id={`t${i}-phone`} className={input} dir="ltr" value={tn.phone} onChange={(e) => setTenant(i, { phone: e.target.value })} />
                  </Labeled>
                  <Labeled id={`t${i}-email`} label={t.common.email}>
                    <input id={`t${i}-email`} className={input} dir="ltr" value={tn.email} onChange={(e) => setTenant(i, { email: e.target.value })} />
                  </Labeled>
                  <Labeled id={`t${i}-link`} label={t.leaseImport.existing} hint={matches.length ? t.leaseImport.matchesFound(matches.length) : undefined}>
                    <select id={`t${i}-link`} className={input} value={tn.link} onChange={(e) => setTenant(i, { link: e.target.value })}>
                      <option value="">{t.leaseImport.newTenant}</option>
                      {matches.map((m) => (
                        <option key={m.id} value={m.id}>
                          {t.leaseImport.match(m.name, m.number, m.by)}
                        </option>
                      ))}
                    </select>
                  </Labeled>
                </div>
                <button
                  type="button"
                  className="mt-3 text-xs font-semibold text-red-700 underline"
                  onClick={() => setForm({ ...form, tenants: form.tenants.filter((_, j) => j !== i) })}
                >
                  {t.leaseImport.removeTenant}
                </button>
              </fieldset>
            );
          })}
        </div>
      </Card>

      <Card title={t.leaseImport.property}>
        {reading.properties[0] && <p className="mb-3 text-sm text-muted">{t.leaseImport.readAs(text(reading.properties[0].text))}</p>}
        <Labeled id="lp-use" label={t.leaseImport.whichProperty}>
          <select id="lp-use" className={input} value={form.property.use} onChange={(e) => setProperty({ use: e.target.value })}>
            <option value="">{t.leaseImport.newProperty}</option>
            {(properties.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {propertyLabel(p)}, {p.city}
              </option>
            ))}
          </select>
        </Labeled>
        {!form.property.use && (
          <div className="mt-3 grid gap-3 sm:grid-cols-4">
            <Labeled id="lp-kind" label={t.leaseImport.kind}>
              <select id="lp-kind" className={input} value={form.property.kind} onChange={(e) => setProperty({ kind: e.target.value as PropertyKind })}>
                {PROPERTY_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {t.propertyKinds[k]}
                  </option>
                ))}
              </select>
            </Labeled>
            {(["address", "city", "unit", "floor", "rooms", "block", "parcel"] as const).map((k) => (
              <Labeled key={k} id={`lp-${k}`} label={t.leaseImport.propertyFields[k]}>
                <input id={`lp-${k}`} className={input} value={form.property[k]} onChange={(e) => setProperty({ [k]: e.target.value })} />
              </Labeled>
            ))}
          </div>
        )}
      </Card>

      <Card title={t.leaseImport.terms}>
        <div className="grid gap-3 sm:grid-cols-3">
          <Labeled id="lt-start" label={t.leaseImport.start}>
            <input id="lt-start" type="date" className={input} value={form.startDate} onChange={(e) => setForm({ ...form, startDate: e.target.value })} />
          </Labeled>
          <Labeled id="lt-end" label={t.leaseImport.end}>
            <input id="lt-end" type="date" className={input} value={form.endDate} onChange={(e) => setForm({ ...form, endDate: e.target.value })} />
          </Labeled>
          <Labeled id="lt-rent" label={t.leaseImport.rent} hint={form.tenants.length > 1 ? t.leaseImport.rentShared : undefined}>
            <input id="lt-rent" className={input} inputMode="decimal" dir="ltr" value={form.rent} onChange={(e) => setForm({ ...form, rent: e.target.value })} />
          </Labeled>
        </div>
        {reading.landlord && (
          <p className="mt-3 text-sm text-muted">{t.leaseImport.landlord(text(reading.landlord.name) || "—")}</p>
        )}
      </Card>

      <Card title={t.agreements.checks.title}>
        {checks ? <Checks checks={checks} /> : <p className="text-sm text-muted">{t.leaseImport.checkFirst}</p>}
        <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" className={secondary} disabled={check.isPending} onClick={() => check.mutate()}>
            {t.leaseImport.check}
          </button>
          <button type="button" className={primary} disabled={save.isPending || !form.tenants.length} onClick={() => save.mutate()}>
            {t.leaseImport.save}
          </button>
        </div>
        <ActionError error={check.error ?? (save.error instanceof CheckError ? null : save.error)} />
      </Card>
    </div>
  );
}

export function LeaseImport() {
  const { t } = useI18n();
  const [pasted, setPasted] = useState("");
  const [source, setSource] = useState<{ reading: LeaseReading; fileName?: string; file?: FileText; at: number }>();
  const read = useMutation({
    mutationFn: async ({ body, fileName, file }: { body: string; fileName?: string; file?: FileText }) => ({
      reading: await readContractText(body, "lease"),
      fileName,
      file,
    }),
    onSuccess: ({ reading, fileName, file }) => setSource(reading.lease ? { reading: reading.lease, fileName, file, at: Date.now() } : undefined),
  });
  const [fileProblem, setFileProblem] = useState<string>();
  const [opening, setOpening] = useState(false);
  const [failure, setFailure] = useState<unknown>();

  async function onFile(file: File | undefined) {
    if (!file) return;
    setFileProblem(undefined);
    setFailure(undefined);
    setOpening(true);
    try {
      const opened = await readDocumentFile(file, readPdfText);
      read.mutate({ body: opened.text, fileName: file.name, file: opened });
    } catch (e) {
      // Only a problem with the file says so; anything else (the server, the network) shows its own message.
      if (e instanceof DocumentError) setFileProblem(t.agreements.problems[e.problem]);
      else setFailure(e);
    } finally {
      setOpening(false);
    }
  }

  return (
    <>
      <PageHeader title={t.leaseImport.title} intro={t.leaseImport.intro} />
      <div className="space-y-6">
        <Card title={t.agreements.step1}>
          <p className="mb-4 flex items-start gap-2 rounded-lg bg-brand-50 px-4 py-2 text-sm text-brand-900">
            <Icon name="shield" className="mt-0.5 h-4 w-4 shrink-0" />
            {t.leaseImport.privacy}
          </p>
          <div className="grid gap-4 lg:grid-cols-2">
            <Labeled id="li-file" label={t.leaseImport.chooseFile} hint={t.agreements.fileHelp}>
              <input
                id="li-file"
                type="file"
                accept=".docx,.doc,.pdf,.txt,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword,application/pdf,text/plain"
                className="block w-full text-sm file:me-3 file:rounded-full file:border-0 file:bg-brand-700 file:px-4 file:py-2 file:font-semibold file:text-white"
                onChange={(e) => onFile(e.target.files?.[0])}
              />
            </Labeled>
            <div>
              <Labeled id="li-text" label={t.leaseImport.orPaste}>
                <textarea id="li-text" rows={5} className={input} value={pasted} onChange={(e) => setPasted(e.target.value)} />
              </Labeled>
              <button type="button" className={`${secondary} mt-2`} disabled={!pasted.trim() || read.isPending} onClick={() => read.mutate({ body: pasted })}>
                {t.agreements.read}
              </button>
            </div>
          </div>
          {(opening || read.isPending) && <p role="status" className="mt-3 text-sm text-muted">{t.agreements.reading}</p>}
          {source?.file && <ScanNotice file={source.file} />}
          {fileProblem && <p role="alert" className="mt-3 text-sm text-red-700">{fileProblem}</p>}
          <ActionError error={read.error ?? failure} />
          {read.isSuccess && !read.data.reading.lease && <p role="alert" className="mt-3 text-sm text-red-700">{t.leaseImport.notALease}</p>}
        </Card>
        {source && <Review key={source.at} reading={source.reading} fileName={source.fileName} />}
      </div>
    </>
  );
}
