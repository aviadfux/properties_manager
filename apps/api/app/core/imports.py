"""Importing from contracts: what the server suggests after reading one, and the checks before saving.

- Reading (app/core/contracts.py) gives values; here each person is matched to existing customers or
  tenants that look like the same person, and each property line to an existing property — or split
  into the parts of a new one (street, unit, city, block, parcel) for a person to check and create.
- A management agreement brings its owners: the first is the agreement's customer, the others co-owners;
  their shares must add up to 100 when ownership is recorded.
- A lease brings its tenants (one lease row per tenant, each with the contract's rent), the property
  and the terms. The landlord is compared with the property's owners.

Works on any objects with the model's attribute names (app/db/models.py), so it needs no database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.agreements import Agreements, find_matches, full_address
from app.core.checks import Check, check_customer
from app.core.contracts import extract_agreement, extract_lease, split_address
from app.core.portfolio import FAR_FUTURE

PERSON_FIELDS = ("name", "tax_id", "phone", "email")


def _values(party: dict[str, Any]) -> dict[str, Any]:
    return {k: v["value"] for k, v in party.items()}


@dataclass
class Imports:
    agreements: Agreements

    @property
    def portfolio(self) -> Any:
        return self.agreements.portfolio

    # ---------- reading ----------

    def _person(self, party: dict[str, Any], people: list[Any]) -> dict[str, Any]:
        v = _values(party)
        return {**party, "matches": find_matches(people, tax_id=v.get("tax_id"), email=v.get("email"), phone=v.get("phone"))}

    def _property(self, found: dict[str, Any], details: dict[str, Any] | None = None) -> dict[str, Any]:
        [match] = self.agreements.match_properties([found["value"]])
        parts = split_address(found["value"])
        for key, value in (details or {}).items():
            parts.setdefault(key, value["value"])
        return {"text": found, "property": match["property"], "parts": parts}

    def read_agreement(self, text: str, own: dict[str, str]) -> dict[str, Any]:
        x = extract_agreement(text, own)
        customers = self.portfolio.customers
        return {
            **x,
            "customer": self._person(x["customer"], customers),
            "co_owners": [self._person(o, customers) for o in x["co_owners"]],
            "properties": [self._property(p, d) for p, d in zip(x["properties"], x["property_details"], strict=True)],
        }

    def read_lease(self, text: str, own: dict[str, str]) -> dict[str, Any]:
        x = extract_lease(text, own)
        return {
            **x,
            "tenants": [self._person(t, self.portfolio.tenants) for t in x["tenants"]],
            "landlord": self._person(x["landlord"], self.portfolio.customers) if x["landlord"] else None,
            "properties": [self._property(p, x["property_details"]) for p in x["properties"]],
        }

    # ---------- checks ----------

    def new_property_checks(self, new_properties: list[Any]) -> list[Check]:
        """A new property whose address is already in the system is probably that property."""
        checks = []
        for p in new_properties:
            line = f"{p.address}{f' / {p.unit}' if p.unit else ''}, {p.city}"
            [match] = self.agreements.match_properties([line])
            if match["property"] and full_address(match["property"]) == line:
                checks.append(Check("new_property_exists", "warning", line))
        return checks

    def co_owner_checks(self, co_owners: list[Any], shares: list[Decimal] | None) -> list[Check]:
        checks: list[Check] = []
        for o in co_owners:
            c = o.customer
            # The same rules as for the owner; `detail` says whose details they are.
            checks += [Check(x.code, x.level, c.name) for x in check_customer(name=c.name, phone=c.phone, email=c.email, tax_id=c.tax_id)]
            if o.existing_customer_id is None and find_matches(self.portfolio.customers, tax_id=c.tax_id, email=c.email, phone=c.phone):
                checks.append(Check("duplicate_customer", "warning", c.name))
        if shares is not None and sum(shares) != 100:
            checks.append(Check("shares_not_100", "error", str(sum(shares))))
        return checks

    def lease_checks(
        self,
        *,
        tenants: list[Any],
        property_id: Any,
        new_property: Any,
        start_date: date | None,
        end_date: date | None,
        monthly_rent_minor: int | None,
        landlord: Any = None,
    ) -> list[Check]:
        p = self.portfolio
        checks: list[Check] = []
        if not tenants:
            checks.append(Check("no_tenants", "error"))
        for t in tenants:
            d = t.tenant
            checks += [Check(x.code, x.level, d.name) for x in check_customer(name=d.name, phone=d.phone, email=d.email, tax_id=d.tax_id)]
            if t.existing_tenant_id is None and find_matches(p.tenants, tax_id=d.tax_id, email=d.email, phone=d.phone):
                checks.append(Check("duplicate_tenant", "warning", d.name))
        if start_date is None:
            checks.append(Check("start_missing", "error"))
        if end_date is None:
            checks.append(Check("end_missing", "error"))
        if start_date and end_date and end_date < start_date:
            checks.append(Check("end_before_start", "error"))
        if monthly_rent_minor is None:
            checks.append(Check("rent_missing", "error"))
        elif monthly_rent_minor < 0 or monthly_rent_minor > 10**11:
            checks.append(Check("rent_out_of_range", "error"))

        if new_property is not None:
            checks += self.new_property_checks([new_property])
        elif property_id is not None:
            if p.children(property_id):
                checks.append(Check("property_has_parts", "warning", full_address(p.property[property_id])))
            if start_date:
                for lease in p.leases:
                    if lease.property_id == property_id and lease.start_date <= (end_date or FAR_FUTURE) and lease.end_date >= start_date:
                        name = p.tenant[lease.tenant_id].name
                        checks.append(Check("property_occupied", "warning", f"{name} ({lease.start_date} – {lease.end_date})"))
            owners = [p.customer[o.customer_id] for o in p.effective_ownerships(property_id)[0]]
            if landlord is not None and owners:
                same = find_matches(owners, tax_id=landlord.tax_id, email=landlord.email, phone=landlord.phone)
                if not same and not any(o.name.strip() == (landlord.name or "").strip() for o in owners):
                    checks.append(Check("landlord_not_owner", "warning", ", ".join(o.name for o in owners)))
        return checks


def equal_shares(count: int) -> list[Decimal]:
    """100% split between `count` owners, to the cent; the first gets what does not divide (33.34, 33.33, 33.33)."""
    base = (Decimal(100) / count).quantize(Decimal("0.01"), rounding="ROUND_DOWN")
    return [Decimal(100) - base * (count - 1), *([base] * (count - 1))]
