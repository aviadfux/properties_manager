"""Management agreements: status, the owners who sign, and everything worth knowing before one is saved.

The same rules as the screens (apps/admin/src/data/api.ts, "management agreements"):
- Status is derived: draft (not signed) → upcoming / active → ended (after the end date).
- Before saving: the shared checks (app/core/checks.py) plus what only the data can tell — the same
  agreement saved twice, a property already under another agreement for the same period, a property
  the system records as someone else's.
- An import offers existing customers that look like the same person (same ID number, email or phone)
  and matches the document's addresses to properties (block and parcel first, then the address).

Reading the document itself (apps/admin/src/data/agreements.ts) happens where it is opened, in the
browser: the API receives only the details a person checked, never the document's text.

Works on any objects with the model's attribute names (app/db/models.py), so it needs no database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.checks import Check, check_customer, check_terms, parse_registry
from app.core.formatting import Locale
from app.core.portfolio import Portfolio

FAR_FUTURE = date(9999, 12, 31)
_ADDRESS_NOISE = re.compile(r"[\s,./\\'\"״׳()-]")
_REGISTRY_NOTE = re.compile(r"\((?:גוש|block)[^)]*\)", re.IGNORECASE)


def property_label(p: Any) -> str:
    return f"{p.address} / {p.unit}" if p.unit else p.address


def full_address(p: Any) -> str:
    return f"{property_label(p)}, {p.city}"


def property_line(p: Any, locale: Locale) -> str:
    """One line per property in a document: the address, and the land registry block and parcel when known."""
    registry = ""
    if p.block and p.parcel:
        registry = f" (גוש {p.block}, חלקה {p.parcel})" if locale == "he" else f" (block {p.block}, parcel {p.parcel})"
    return f"{full_address(p)}{registry}"


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def _address_key(text: str) -> str:
    return _ADDRESS_NOISE.sub("", text).lower()


def _overlaps(a: Any, b: Any) -> bool:
    return a.start_date <= (b.end_date or FAR_FUTURE) and b.start_date <= (a.end_date or FAR_FUTURE)


def find_matches(people: list[Any], *, tax_id: str | None = None, email: str | None = None, phone: str | None = None) -> list[dict[str, Any]]:
    """People (customers or tenants) that look like the same person: same ID digits, email (any case), or
    the last 9 digits of the phone. Strongest first: ID number, then email, then phone."""
    matches = []
    for c in people:
        if tax_id and _digits(c.tax_id) and _digits(c.tax_id) == _digits(tax_id):
            matches.append({"person": c, "by": "taxId"})
        elif email and c.email and c.email.lower() == email.strip().lower():
            matches.append({"person": c, "by": "email"})
        elif phone and len(_digits(phone)) >= 9 and _digits(c.phone)[-9:] == _digits(phone)[-9:]:
            matches.append({"person": c, "by": "phone"})
    rank = {"taxId": 0, "email": 1, "phone": 2}
    return sorted(matches, key=lambda m: rank[m["by"]])


@dataclass
class Terms:
    """An agreement before it is saved. `customer_id` is None for a customer the import is about to create."""

    customer_id: Any
    property_ids: list[Any]
    start_date: date | None
    end_date: date | None
    fee_model: str
    fee_minor: int | None
    fee_percent: Any
    approval_threshold_minor: int | None


@dataclass
class Agreements:
    portfolio: Portfolio
    agreements: list[Any]
    property_ids: dict[Any, list[Any]]  # agreement id → its properties, main property first

    @property
    def today(self) -> date:
        return self.portfolio.today

    def properties_of(self, a: Any) -> list[Any]:
        return list(self.property_ids.get(a.id, []))

    def status(self, a: Any) -> str:
        if not a.signed_at:
            return "draft"
        if a.end_date and a.end_date < self.today:
            return "ended"
        return "upcoming" if a.start_date > self.today else "active"

    def owners(self, a: Any) -> list[Any]:
        """The customer, then the other current owners of the agreement's main property: they all sign."""
        customer = self.portfolio.customer[a.customer_id]
        ids = self.properties_of(a)
        others = [self.portfolio.customer[o.customer_id] for o in self.portfolio.effective_ownerships(ids[0])[0]] if ids else []
        return [customer, *(c for c in others if c.id != customer.id)]

    def row(self, a: Any) -> dict[str, Any]:
        return {
            "agreement": a,
            "property_ids": self.properties_of(a),
            "customer": self.portfolio.customer[a.customer_id],
            "properties": [self.portfolio.property[pid] for pid in self.properties_of(a)],
            "status": self.status(a),
        }

    def rows(self, customer_id: Any = None) -> list[dict[str, Any]]:
        chosen = [a for a in self.agreements if customer_id is None or a.customer_id == customer_id]
        return [self.row(a) for a in sorted(chosen, key=lambda a: a.start_date, reverse=True)]

    # ---------- before saving ----------

    def checks(self, t: Terms, customer: dict[str, Any] | None = None, *, is_new: bool = False) -> list[Check]:
        """The shared rules, then the data: a duplicate, a property under another agreement or owned by someone else."""
        checks = [*(check_customer(**customer) if customer else []), *check_terms(**_term_fields(t))]
        if not t.property_ids:
            checks.append(Check("no_properties", "warning"))
        wanted = sorted(map(str, t.property_ids))
        if any(
            x.customer_id == t.customer_id and x.start_date == t.start_date and sorted(map(str, self.properties_of(x))) == wanted
            for x in self.agreements
        ):
            checks.append(Check("duplicate_agreement", "error"))
        if t.start_date is None:
            return checks
        for pid in dict.fromkeys(t.property_ids):
            p = self.portfolio.property[pid]
            other = next(
                (
                    x
                    for x in self.agreements
                    if pid in self.properties_of(x) and (is_new or x.customer_id != t.customer_id) and self.status(x) != "ended" and _overlaps(x, t)
                ),
                None,
            )
            if other:
                checks.append(Check("property_in_other_agreement", "warning", f"{full_address(p)} (#{other.number})"))
            owners = self.portfolio.effective_ownerships(pid)[0]
            if owners and (is_new or not any(o.customer_id == t.customer_id for o in owners)):
                names = ", ".join(self.portfolio.customer[o.customer_id].name for o in owners)
                checks.append(Check("property_other_owner", "warning", f"{full_address(p)}: {names}"))
        return checks

    def import_checks(self, t: Terms, customer: dict[str, Any], *, is_new: bool, unmatched: list[str]) -> list[Check]:
        checks = self.checks(t, customer, is_new=is_new)
        if is_new and self.customer_matches(tax_id=customer.get("tax_id"), email=customer.get("email"), phone=customer.get("phone")):
            checks.append(Check("duplicate_customer", "warning"))
        checks += [Check("property_unmatched", "warning", text) for text in unmatched]
        return checks

    # ---------- matching what a document says to the records ----------

    def customer_matches(self, *, tax_id: str | None = None, email: str | None = None, phone: str | None = None) -> list[dict[str, Any]]:
        """Existing customers that look like the same person or company (spec §2): ID number, then email, then phone."""
        return find_matches(self.portfolio.customers, tax_id=tax_id, email=email, phone=phone)

    def match_properties(self, addresses: list[str]) -> list[dict[str, Any]]:
        """The property each address in a document refers to, or None.

        The land registry block and parcel identify the property best; the address decides between
        units that share them (apartments in one building).
        """
        properties = self.portfolio.properties
        out = []
        for text in addresses:
            registry = parse_registry(text)
            key = _address_key(_REGISTRY_NOTE.sub("", text).strip())
            on_lot = [p for p in properties if registry and (p.block, p.parcel) == registry]
            if len(on_lot) == 1:
                out.append({"text": text, "property": on_lot[0]})
                continue
            candidates = on_lot or properties
            exact = next((p for p in candidates if _address_key(full_address(p)) == key), None)
            # Otherwise the most specific property whose address (with unit) appears in the text.
            partial = sorted(
                (p for p in candidates if _address_key(property_label(p)) in key and _address_key(p.city) in key),
                key=lambda p: -len(property_label(p)),
            )
            out.append({"text": text, "property": exact or (partial[0] if partial else None)})
        return out

    # ---------- what the document must say ----------

    def record(self, a: Any, locale: Locale | None = None) -> dict[str, Any]:
        """What the agreement's document must state, for checking an export against its record."""
        c = self.portfolio.customer[a.customer_id]
        return {
            "name": c.name,
            "tax_id": c.tax_id,
            "phone": c.phone,
            "email": c.email,
            "billing_address": c.billing_address,
            "start_date": a.start_date,
            "end_date": a.end_date,
            "fee_model": a.fee_model,
            "fee_percent": None if a.fee_model == "fixed" else a.fee_percent,
            "fee_minor": None if a.fee_model == "percent_of_rent" else a.fee_minor,
            "plus_vat": bool(a.plus_vat),
            "billing_frequency": a.billing_frequency or "monthly",
            "approval_threshold_minor": a.approval_threshold_minor,
            "properties": [property_line(self.portfolio.property[pid], locale or a.language) for pid in self.properties_of(a)],
        }


def _term_fields(t: Terms) -> dict[str, Any]:
    return {
        "start_date": t.start_date,
        "end_date": t.end_date,
        "fee_model": t.fee_model,
        "fee_minor": t.fee_minor,
        "fee_percent": t.fee_percent,
        "approval_threshold_minor": t.approval_threshold_minor,
    }
