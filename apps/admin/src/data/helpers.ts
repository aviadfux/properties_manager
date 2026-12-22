// Pure helpers the screens share: they compute from what they are given and never read data, so both
// data layers (api.ts on the sample data, remote.ts on the API) export them unchanged.
import type { ManagementAgreement, Property } from "@/domain/types";
import { dictionaries, formatters, type Locale } from "@/i18n";
import type { Check } from "./checks";

export const propertyLabel = (p: Property) => `${p.address}${p.unit ? ` / ${p.unit}` : ""}`;
export const fullAddress = (p: Property) => `${propertyLabel(p)}, ${p.city}`;

/** The fee as written in the agreement: "8.5% of the rent or ₪400 per month, whichever is higher, plus VAT". */
export function describeFee(a: Pick<ManagementAgreement, "feeModel" | "feeMinor" | "feePercent" | "plusVat">, locale: Locale): string {
  const t = dictionaries[locale].agreements;
  const money = formatters(locale).money;
  const base =
    a.feeModel === "fixed"
      ? t.feeFixed(money(a.feeMinor ?? 0))
      : a.feeModel === "percent_of_rent"
        ? t.feePercent(a.feePercent ?? 0)
        : t.feeHigher(a.feePercent ?? 0, money(a.feeMinor ?? 0));
  return a.plusVat ? `${base}${t.plusVat}` : base;
}

/** One line per property in a document: the address, and the land registry block and parcel when known. */
export function propertyLine(p: Property, locale: Locale): string {
  const registry = p.block && p.parcel ? (locale === "he" ? ` (גוש ${p.block}, חלקה ${p.parcel})` : ` (block ${p.block}, parcel ${p.parcel})`) : "";
  return `${fullAddress(p)}${registry}`;
}

/** Tables that can keep a record from being deleted (the API's names). */
export type UsedBy = "properties" | "ownerships" | "leases" | "issues" | "management_agreements" | "agreement_properties" | "payment_requests" | "outgoing_messages";

/** Raised when a record cannot be deleted because others still refer to it; `usedBy` says which. */
export class InUseError extends Error {
  constructor(readonly usedBy: UsedBy[]) {
    super("in_use");
  }
}

/** Raised when an agreement fails its checks; `checks` says why, so screens can explain it. */
export class CheckError extends Error {
  constructor(readonly checks: Check[]) {
    super(`Cannot be saved: ${checks.filter((c) => c.level === "error").map((c) => c.code).join(", ")}`);
  }
}
