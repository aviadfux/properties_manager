"""The records a form can be generated from, and the values for its {{placeholders}}, formatted in the
form's language — the same text as the screens (apps/admin/src/data/api.ts: listFormRecords, formValues).

ID numbers are printed in full only for someone who may reveal them; otherwise they are masked, as on screen.
Payment requests also give the text of the messages sent to customers (app/messaging.py).

Works on any objects with the model's attribute names (app/db/models.py), so it needs no database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core import formatting as fmt
from app.core.agreements import Agreements, full_address, property_label, property_line
from app.core.formatting import Locale
from app.core.issues import Maintenance
from app.security.crypto import mask

Values = dict[str, str | None]


class UnknownRecord(LookupError):
    pass


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


@dataclass
class Forms:
    maintenance: Maintenance
    agreements: Agreements
    organization: Any
    reveal: bool = False  # may this person see full ID numbers?
    requests: list[Any] = field(default_factory=list)  # payment requests
    paid: dict[Any, int] = field(default_factory=dict)  # verified payments per request id

    @property
    def portfolio(self) -> Any:
        return self.maintenance.portfolio

    def _id(self, value: str | None) -> str | None:
        return value if self.reveal or not value else mask(value)

    # ---------- the picker ----------

    def records(self, context: str) -> list[dict[str, Any]]:
        p = self.portfolio
        if context == "lease":
            rows = sorted((p.lease_row(lease) for lease in p.leases), key=lambda r: r["lease"].start_date, reverse=True)
            return [{"id": r["lease"].id, "label": self._lease_label(r)} for r in rows]
        if context == "property":
            return [{"id": x.id, "label": f"{'— ' * depth}{property_label(x)}, {x.city}"} for x, depth in p.tree_order(p.properties)]
        if context == "customer":
            return [{"id": c.id, "label": c.name} for c in p.customers]
        if context == "tenant":
            return [{"id": t.id, "label": t.name} for t in p.tenants]
        if context == "issue":
            rows = [{"id": i.id, "label": f"#{i.number} {i.title}"} for i in p.issues]
            return sorted(rows, key=lambda r: r["label"], reverse=True)
        if context == "agreement":
            rows = [{"id": a.id, "label": f"#{a.number} · {p.customer[a.customer_id].name}"} for a in self.agreements.agreements]
            return sorted(rows, key=lambda r: r["label"], reverse=True)
        if context == "payment_request":
            rows = sorted(self.requests, key=lambda r: r.number, reverse=True)
            return [{"id": r.id, "label": f"#{r.number} · {p.customer[r.customer_id].name}"} for r in rows]
        return []

    @staticmethod
    def _lease_label(r: dict[str, Any]) -> str:
        return f"{r['tenant'].name} · {property_label(r['property'])}, {r['property'].city} · {r['lease'].start_date}"

    # ---------- the values ----------

    def _company(self, locale: Locale) -> Values:
        o = self.organization
        return {
            "company.name": o.name,
            "company.taxId": o.tax_id,  # the company's own number: printed on every document
            "company.representative": o.representative,
            "company.phone": fmt.phone(o.phone) if o.phone else None,
            "company.email": o.email,
            "company.address": o.address,
            "company.bankDetails": o.bank_details,
            "today": fmt.day(self.portfolio.today, locale),
        }

    def _property(self, x: Any, locale: Locale) -> Values:
        owner = self.portfolio.managing_customer(x.id)
        return {
            "property.fullAddress": full_address(x),
            "property.address": x.address,
            "property.city": x.city,
            "property.unit": x.unit,
            "property.floor": _text(x.floor),
            "property.kind": fmt.PROPERTY_KINDS[locale][x.kind],
            "property.area": fmt.number(x.area_sqm) if x.area_sqm is not None else None,
            "property.rooms": fmt.number(x.rooms) if x.rooms is not None else None,
            "property.number": str(x.number),
            "property.partOf": " › ".join(property_label(a) for a in self.portfolio.ancestors(x)) or None,
            "property.block": x.block,
            "property.parcel": x.parcel,
            "owner.name": owner.name if owner else None,
            "owner.phone": fmt.phone(owner.phone) if owner else None,
            "owner.email": owner.email if owner else None,
            "owner.taxId": self._id(owner.tax_id) if owner else None,
        }

    def _customer(self, c: Any) -> Values:
        return {
            "customer.name": c.name,
            "customer.number": str(c.number),
            "customer.phone": fmt.phone(c.phone),
            "customer.email": c.email,
            "customer.taxId": self._id(c.tax_id),
            "customer.billingAddress": c.billing_address,
        }

    def _tenant(self, t: Any) -> Values:
        return {"tenant.name": t.name, "tenant.phone": fmt.phone(t.phone), "tenant.email": t.email, "tenant.taxId": self._id(t.tax_id)}

    def values(self, context: str, record_id: Any, locale: Locale) -> Values:
        """Raises UnknownRecord when the record is not one of the organization's."""
        p = self.portfolio
        company = self._company(locale)
        try:
            if context == "agreement":
                return {**company, **self._agreement(record_id, locale)}
            if context == "lease":
                lease = next(x for x in p.leases if x.id == record_id)
                return {
                    **company,
                    **self._property(p.property[lease.property_id], locale),
                    **self._tenant(p.tenant[lease.tenant_id]),
                    "lease.start": fmt.day(lease.start_date, locale),
                    "lease.end": fmt.day(lease.end_date, locale),
                    "lease.rent": fmt.money(lease.monthly_rent_minor, locale),
                }
            if context == "property":
                return {**company, **self._property(p.property[record_id], locale)}
            if context == "customer":
                return {**company, **self._customer(p.customer[record_id])}
            if context == "tenant":
                return {**company, **self._tenant(p.tenant[record_id])}
            if context == "issue":
                return {**company, **self._issue(record_id, locale)}
            if context == "payment_request":
                return {**company, **self._request(record_id, locale)}
        except (KeyError, StopIteration) as e:
            raise UnknownRecord(context) from e
        raise UnknownRecord(context)

    def _request(self, record_id: Any, locale: Locale) -> Values:
        r = next(x for x in self.requests if x.id == record_id)
        paid = self.paid.get(r.id, 0)
        return {
            **self._customer(self.portfolio.customer[r.customer_id]),
            "request.number": str(r.number),
            "request.description": r.description,
            "request.amount": fmt.money(r.amount_minor, locale),
            "request.paid": fmt.money(paid, locale),
            "request.balance": fmt.money(r.amount_minor - paid, locale),
            "request.due": fmt.day(r.due_date, locale),
        }

    def _agreement(self, record_id: Any, locale: Locale) -> Values:
        p = self.portfolio
        a = next(x for x in self.agreements.agreements if x.id == record_id)
        ids = self.agreements.properties_of(a)
        label = fmt.ID_LABEL[locale]
        owners = "\n".join(f"- {c.name}{f', {label} {self._id(c.tax_id)}' if c.tax_id else ''}" for c in self.agreements.owners(a))
        return {
            **self._customer(p.customer[a.customer_id]),
            "agreement.number": str(a.number),
            "agreement.start": fmt.numeric_date(a.start_date),
            "agreement.end": fmt.numeric_date(a.end_date) if a.end_date else fmt.NO_END[locale],
            "agreement.fee": fmt.fee(a.fee_model, a.fee_minor, a.fee_percent, a.plus_vat, locale),
            "agreement.billing": fmt.BILLINGS[locale][a.billing_frequency or "monthly"],
            "agreement.approvalThreshold": None if a.approval_threshold_minor is None else fmt.money(a.approval_threshold_minor, locale),
            # One "- address" line per property: a bulleted list in the document.
            "agreement.properties": "\n".join(f"- {property_line(p.property[pid], locale)}" for pid in ids) or None,
            # The owners who sign: the customer and the other current owners of the main property.
            "agreement.owners": owners,
            # The main (first) property, for documents about one property (a power of attorney, a quote).
            **(self._property(p.property[ids[0]], locale) if ids else {}),
        }

    def _issue(self, record_id: Any, locale: Locale) -> Values:
        i = next(x for x in self.portfolio.issues if x.id == record_id)
        row = self.maintenance.issue_row(i)
        pro = row["professional"]
        return {
            **self._property(row["property"], locale),
            "issue.number": f"#{i.number}",
            "issue.title": i.title,
            "issue.description": i.description,
            "issue.category": fmt.CATEGORIES[locale][i.category],
            "issue.location": i.location,
            "issue.urgency": fmt.URGENCY[locale][i.urgency],
            "issue.opened": fmt.day(i.opened_at, locale),
            "professional.name": pro.name if pro else None,
            "professional.phone": fmt.phone(pro.phone) if pro else None,
        }
