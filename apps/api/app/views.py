"""From the business rules' results (app/core) to what the API returns (app/schemas)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock, schemas
from app.core.portfolio import Portfolio
from app.db.models import Customer, Lease, Ownership, Property, Tenant
from app.security import crypto


def load_portfolio(db: Session) -> Portfolio:
    """The organization's rows (row-level security limits them to the signed-in organization).

    Read whole: an organization manages tens to hundreds of properties, and the derived picture
    (inherited owners, occupancy, history) needs the whole tree.
    """
    return Portfolio(
        customers=list(db.scalars(select(Customer).order_by(Customer.number))),
        properties=list(db.scalars(select(Property).order_by(Property.number))),
        ownerships=list(db.scalars(select(Ownership).order_by(Ownership.start_date, Ownership.created_at))),
        tenants=list(db.scalars(select(Tenant).order_by(Tenant.number))),
        leases=list(db.scalars(select(Lease).order_by(Lease.start_date, Lease.created_at))),
        today=clock.today(),
    )


def _masked(value: str | None) -> str | None:
    return crypto.mask(value) if value else None


def customer(c: Any) -> schemas.CustomerOut:
    return schemas.CustomerOut.model_validate({**_fields(c), "tax_id_masked": _masked(c.tax_id)})


def tenant(t: Any) -> schemas.TenantOut:
    return schemas.TenantOut.model_validate({**_fields(t), "tax_id_masked": _masked(t.tax_id)})


def prop(p: Any) -> schemas.PropertyOut:
    return schemas.PropertyOut.model_validate(p)


def _fields(row: Any) -> dict[str, Any]:
    return {k: v for k, v in vars(row).items() if not k.startswith("_")}


def property_row(r: dict[str, Any]) -> schemas.PropertyRow:
    return schemas.PropertyRow.model_validate(
        {
            **prop(r["property"]).model_dump(),
            "owners": [{"customer": customer(o["customer"]), "share_percent": o["share_percent"]} for o in r["owners"]],
            "owners_from": prop(r["owners_from"]) if r["owners_from"] else None,
            "tenants": [tenant(t) for t in r["tenants"]],
            **{k: r[k] for k in ("occupancy", "units", "parts", "open_issues", "depth")},
        }
    )


def lease_row(r: dict[str, Any]) -> schemas.LeaseRow:
    return schemas.LeaseRow.model_validate(
        {
            **schemas.LeaseOut.model_validate(r["lease"]).model_dump(),
            "property": prop(r["property"]),
            "tenant": tenant(r["tenant"]),
            "customer": customer(r["customer"]) if r["customer"] else None,
            "days_left": r["days_left"],
        }
    )


def history(h: dict[str, Any]) -> schemas.History:
    events: list[Any] = []
    for e in h["events"]:
        if e["kind"] == "ownership":
            events.append({**e, "property": prop(e["property"]), "customer": customer(e["customer"])})
        elif e["kind"] == "lease":
            events.append({**e, "lease": lease_row(e["lease"])})
    return schemas.History.model_validate({"events": events, "summary": h["summary"]})


def customer_row(r: dict[str, Any]) -> schemas.CustomerRow:
    return schemas.CustomerRow.model_validate({**customer(r["customer"]).model_dump(), **{k: v for k, v in r.items() if k != "customer"}})


def customer_detail(d: dict[str, Any]) -> schemas.CustomerDetail:
    return schemas.CustomerDetail(
        customer=customer(d["customer"]),
        properties=[property_row(r) for r in d["properties"]],
        tenants=[schemas.TenantLease(tenant=tenant(t["tenant"]), lease=lease_row(t["lease"])) for t in d["tenants"]],
        issues=d["issues"],
        past_properties=[schemas.PastProperty(property=prop(x["property"]), end_date=x["end_date"]) for x in d["past_properties"]],
        history=history(d["history"]),
    )


def property_detail(d: dict[str, Any]) -> schemas.PropertyDetail:
    return schemas.PropertyDetail(
        property=property_row(d["property"]),
        part_of=[prop(p) for p in d["part_of"]],
        parts=[property_row(r) for r in d["parts"]],
        leases=[lease_row(r) for r in d["leases"]],
        issues=d["issues"],
        history=history(d["history"]),
    )


def tenant_row(r: dict[str, Any]) -> schemas.TenantRow:
    return schemas.TenantRow.model_validate(
        {**tenant(r["tenant"]).model_dump(), "leases": [lease_row(x) for x in r["leases"]], "open_issues": r["open_issues"]}
    )


def tenant_detail(d: dict[str, Any]) -> schemas.TenantDetail:
    return schemas.TenantDetail(tenant=tenant(d["tenant"]), leases=[lease_row(x) for x in d["leases"]], issues=d["issues"])
