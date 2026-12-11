"""From the business rules' results (app/core) to what the API returns (app/schemas)."""

import uuid
from collections import defaultdict
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock, schemas
from app.core.agreements import Agreements
from app.core.checks import Check
from app.core.issues import Maintenance
from app.core.portfolio import Portfolio
from app.db.models import (
    AgreementProperty,
    Customer,
    Issue,
    IssueEvent,
    Lease,
    ManagementAgreement,
    Membership,
    Ownership,
    Professional,
    ProfessionalServiceArea,
    Property,
    ServiceArea,
    Tenant,
    User,
)
from app.security import crypto


def team(db: Session, organization_id: uuid.UUID) -> list[SimpleNamespace]:
    """The organization's members, active or not (past members still appear in issue histories)."""
    rows = db.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        # Explicit: row-level security also lets a user see their own memberships in other organizations.
        .where(Membership.organization_id == organization_id)
        .order_by(User.name)
    )
    return [SimpleNamespace(id=u.id, name=u.name, email=u.email, role=m.role, active=u.active and m.active) for u, m in rows]


def load(db: Session, organization_id: uuid.UUID) -> Maintenance:
    """The organization's rows (row-level security limits them to the signed-in organization).

    Read whole: an organization manages tens to hundreds of properties, and the derived picture
    (inherited owners, occupancy, history, professionals' work) needs all of it.
    """
    portfolio = Portfolio(
        customers=list(db.scalars(select(Customer).order_by(Customer.number))),
        properties=list(db.scalars(select(Property).order_by(Property.number))),
        ownerships=list(db.scalars(select(Ownership).order_by(Ownership.start_date, Ownership.created_at))),
        tenants=list(db.scalars(select(Tenant).order_by(Tenant.number))),
        leases=list(db.scalars(select(Lease).order_by(Lease.start_date, Lease.created_at))),
        today=clock.today(),
        issues=list(db.scalars(select(Issue).order_by(Issue.opened_at, Issue.number))),
    )
    areas: dict[Any, list[Any]] = defaultdict(list)
    for link in db.scalars(select(ProfessionalServiceArea).order_by(ProfessionalServiceArea.created_at, ProfessionalServiceArea.id)):
        areas[link.professional_id].append(link.service_area_id)
    return Maintenance(
        portfolio=portfolio,
        users=team(db, organization_id),
        service_areas=list(db.scalars(select(ServiceArea).order_by(ServiceArea.name))),
        professionals=list(db.scalars(select(Professional).order_by(Professional.number))),
        events=list(db.scalars(select(IssueEvent).order_by(IssueEvent.at, IssueEvent.created_at))),
        professional_areas=dict(areas),
    )


def load_portfolio(db: Session, organization_id: uuid.UUID) -> Portfolio:
    return load(db, organization_id).portfolio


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


def user(u: Any) -> schemas.UserOut:
    return schemas.UserOut.model_validate(u)


def service_area(a: Any) -> schemas.ServiceAreaOut:
    return schemas.ServiceAreaOut.model_validate(a)


def professional(p: Any, area_ids: list[Any]) -> schemas.ProfessionalOut:
    return schemas.ProfessionalOut.model_validate({**_fields(p), "tax_id_masked": _masked(p.tax_id), "service_area_ids": area_ids})


def issue_row(r: dict[str, Any], m: Maintenance) -> schemas.IssueRow:
    pro = r["professional"]
    return schemas.IssueRow.model_validate(
        {
            **_fields(r["issue"]),
            "reporter": r["reporter"],
            "property": prop(r["property"]),
            "customer": customer(r["customer"]),
            "assignee": user(r["assignee"]) if r["assignee"] else None,
            "professional": professional(pro, m.professional_areas.get(pro.id, [])) if pro else None,
        }
    )


def issue_detail(d: dict[str, Any], m: Maintenance) -> schemas.IssueDetail:
    events = [
        schemas.IssueEventOut.model_validate(
            {
                **_fields(e["event"]),
                "actor": {"type": e["event"].actor_type, "id": e["event"].actor_id},
                "actor_name": e["actor"]["name"],
                "assignee_name": e["assignee_name"],
                "professional_name": e["professional_name"],
            }
        )
        for e in d["events"]
    ]
    return schemas.IssueDetail(issue=issue_row(d["issue"], m), part_of=[prop(p) for p in d["part_of"]], events=events)


def professional_row(r: dict[str, Any], m: Maintenance) -> dict[str, Any]:
    p = r["professional"]
    return {
        **professional(p, m.professional_areas.get(p.id, [])).model_dump(),
        "areas": [service_area(a) for a in r["areas"]],
        **{k: v for k, v in r.items() if k not in ("professional", "areas")},
    }


def professional_detail(d: dict[str, Any], m: Maintenance) -> schemas.ProfessionalDetail:
    return schemas.ProfessionalDetail(
        professional=schemas.ProfessionalRow.model_validate(professional_row(d["professional"], m)),
        issues=[issue_row(r, m) for r in d["issues"]],
        total_cost_minor=d["total_cost_minor"],
    )


def history(h: dict[str, Any], m: Maintenance | None = None) -> schemas.History:
    events: list[Any] = []
    for e in h["events"]:
        if e["kind"] == "ownership":
            events.append({**e, "property": prop(e["property"]), "customer": customer(e["customer"])})
        elif e["kind"] == "lease":
            events.append({**e, "lease": lease_row(e["lease"])})
        elif e["kind"] == "issue" and m:
            events.append({**e, "issue": issue_row(e["issue"], m)})
    return schemas.History.model_validate({"events": events, "summary": h["summary"]})


def customer_row(r: dict[str, Any]) -> schemas.CustomerRow:
    return schemas.CustomerRow.model_validate({**customer(r["customer"]).model_dump(), **{k: v for k, v in r.items() if k != "customer"}})


def customer_detail(d: dict[str, Any], m: Maintenance) -> schemas.CustomerDetail:
    return schemas.CustomerDetail(
        customer=customer(d["customer"]),
        properties=[property_row(r) for r in d["properties"]],
        tenants=[schemas.TenantLease(tenant=tenant(t["tenant"]), lease=lease_row(t["lease"])) for t in d["tenants"]],
        issues=[issue_row(r, m) for r in d["issues"]],
        past_properties=[schemas.PastProperty(property=prop(x["property"]), end_date=x["end_date"]) for x in d["past_properties"]],
        history=history(d["history"], m),
    )


def property_detail(d: dict[str, Any], m: Maintenance) -> schemas.PropertyDetail:
    return schemas.PropertyDetail(
        property=property_row(d["property"]),
        part_of=[prop(p) for p in d["part_of"]],
        parts=[property_row(r) for r in d["parts"]],
        leases=[lease_row(r) for r in d["leases"]],
        issues=[issue_row(r, m) for r in d["issues"]],
        history=history(d["history"], m),
    )


def tenant_row(r: dict[str, Any]) -> schemas.TenantRow:
    return schemas.TenantRow.model_validate(
        {**tenant(r["tenant"]).model_dump(), "leases": [lease_row(x) for x in r["leases"]], "open_issues": r["open_issues"]}
    )


def tenant_detail(d: dict[str, Any], m: Maintenance) -> schemas.TenantDetail:
    return schemas.TenantDetail(tenant=tenant(d["tenant"]), leases=[lease_row(x) for x in d["leases"]], issues=[issue_row(r, m) for r in d["issues"]])


# ---------- organization, templates, agreements ----------


def load_agreements(db: Session, m: Maintenance) -> Agreements:
    """The agreements and the properties each covers, main property first, on top of the loaded portfolio."""
    ids: dict[Any, list[Any]] = defaultdict(list)
    for link in db.scalars(select(AgreementProperty).order_by(AgreementProperty.agreement_id, AgreementProperty.position)):
        ids[link.agreement_id].append(link.property_id)
    agreements = list(db.scalars(select(ManagementAgreement).order_by(ManagementAgreement.number)))
    return Agreements(portfolio=m.portfolio, agreements=agreements, property_ids=dict(ids))


def organization(o: Any) -> schemas.OrganizationOut:
    return schemas.OrganizationOut.model_validate(o)


def check(c: Check) -> schemas.CheckOut:
    return schemas.CheckOut(code=c.code, level=c.level, detail=c.detail)


def agreement(a: Any, property_ids: list[Any]) -> schemas.AgreementOut:
    return schemas.AgreementOut.model_validate({**_fields(a), "property_ids": property_ids})


def agreement_row(r: dict[str, Any]) -> schemas.AgreementRow:
    return schemas.AgreementRow.model_validate(
        {
            **agreement(r["agreement"], r["property_ids"]).model_dump(),
            "customer": customer(r["customer"]),
            "properties": [prop(p) for p in r["properties"]],
            "status": r["status"],
        }
    )
