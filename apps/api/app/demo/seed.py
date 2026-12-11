"""Demo data: the screens' sample data (sample.json, exported from apps/admin/src/data/sample.ts) loaded
into an organization. For a development database and for the tests, never for real customers.

    uv run python -m app.cli seed-demo --org <organization id>

Dates are moved so the data looks current: a lease that ends "in 30 days" in the sample still does.
All names, numbers and addresses in it are invented.

The sample's team members are added as users who cannot sign in (no password): they appear as
assignees and in issue histories. Their emails get the organization's id, since emails are unique.
"""

import json
import re
import uuid
from datetime import date, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import clock
from app.db.models import (
    AgreementProperty,
    Counter,
    Customer,
    FormTemplate,
    Issue,
    IssueEvent,
    Lease,
    ManagementAgreement,
    Membership,
    Organization,
    Ownership,
    Professional,
    ProfessionalServiceArea,
    Property,
    ServiceArea,
    Tenant,
    User,
)
from app.security import crypto

SAMPLE = Path(__file__).with_name("sample.json")
_NAMESPACE = uuid.UUID("6f1c2a52-3b8e-4c56-9d4a-0e9b8f3a7c21")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T")
UNUSABLE_HASH = "!"  # noqa: S105 — not a valid hash, so no password ever matches: these users cannot sign in


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def demo_id(organization_id: uuid.UUID, sample_id: str) -> uuid.UUID:
    """The database id of a sample record ("p16") in this organization; the same every time."""
    return uuid.uuid5(_NAMESPACE, f"{organization_id}:{sample_id}")


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _row(record: dict[str, Any], organization_id: uuid.UUID, shift: timedelta, refs: tuple[str, ...] = ()) -> dict[str, Any]:
    out: dict[str, Any] = {"organization_id": organization_id}
    for key, value in record.items():
        column = _snake(key)
        if column == "id" or column in refs:
            value = demo_id(organization_id, value)
        elif isinstance(value, dict) and {"type", "id"} <= value.keys():  # {"type": "tenant", "id": "t1"}
            out[f"{column}_type"], value = value["type"], demo_id(organization_id, value["id"])
            column = f"{column}_id"
        elif isinstance(value, str) and _DATE.match(value):
            value = date.fromisoformat(value) + shift
        elif isinstance(value, str) and _DATETIME.match(value):
            value = datetime.fromisoformat(value) + shift
        out[column] = value
    return out


def seed_demo(db: Session, organization_id: uuid.UUID, today: date) -> None:
    """Adds the sample customers, properties, owners, tenants and leases to the organization.

    `db` connects as the table owner (command line, tests). Refuses an organization that already has customers.
    """
    if db.scalar(select(Customer.id).where(Customer.organization_id == organization_id).limit(1)):
        raise ValueError("This organization already has data; demo data goes into an empty organization.")
    data = sample()
    shift = today - date.fromisoformat(data["today"])

    for c in data["customers"]:
        row = _row(c, organization_id, shift)
        row["tax_id"], row["tax_id_index"] = crypto.tax_id_fields(row.get("tax_id"))
        db.add(Customer(**row))
    db.flush()
    for p in data["properties"]:
        db.add(Property(**_row(p, organization_id, shift, refs=("parent_id",))))
    db.flush()
    for t in data["tenants"]:
        row = _row(t, organization_id, shift)
        row["tax_id"], row["tax_id_index"] = crypto.tax_id_fields(row.get("tax_id"))
        db.add(Tenant(**row))
    db.flush()
    # Created one after the other, in the sample's order: rows that start on the same day keep that order.
    created = (clock.now() + timedelta(microseconds=n) for n in count())
    for o in data["ownerships"]:
        db.add(Ownership(**_row(o, organization_id, shift, refs=("customer_id", "property_id")), created_at=next(created)))
    for lease in data["leases"]:
        db.add(Lease(**_row(lease, organization_id, shift, refs=("property_id", "tenant_id")), created_at=next(created)))
    _seed_maintenance(db, organization_id, data, shift)
    _seed_agreements(db, organization_id, data, shift)

    # New records continue the numbering after the sample's.
    numbered = (
        ("customer", "customers"),
        ("property", "properties"),
        ("tenant", "tenants"),
        ("professional", "professionals"),
        ("issue", "issues"),
        ("agreement", "agreements"),
    )
    for name, rows in ((name, data[key]) for name, key in numbered):
        top = max(r["number"] for r in rows)
        db.execute(
            insert(Counter)
            .values(organization_id=organization_id, name=name, value=top)
            .on_conflict_do_update(index_elements=["organization_id", "name"], set_={"value": top})
        )
    db.flush()


def _seed_maintenance(db: Session, organization_id: uuid.UUID, data: dict[str, Any], shift: timedelta) -> None:
    """The team, service areas, professionals, issues and their history."""
    for u in data["users"]:
        local, domain = u["email"].split("@")
        user_id = demo_id(organization_id, u["id"])
        db.add(User(id=user_id, email=f"{local}+{organization_id.hex[:8]}@{domain}", name=u["name"], password_hash=UNUSABLE_HASH, active=u["active"]))
        db.flush()
        db.add(Membership(organization_id=organization_id, user_id=user_id, role=u["role"], active=u["active"]))
    for a in data["serviceAreas"]:
        db.add(ServiceArea(**_row(a, organization_id, shift)))
    db.flush()
    for p in data["professionals"]:
        row = _row(p, organization_id, shift)
        area_ids = row.pop("service_area_ids")
        row["tax_id"], row["tax_id_index"] = crypto.tax_id_fields(row.get("tax_id"))
        db.add(Professional(**row))
        db.flush()
        for area_id in area_ids:
            link = {"professional_id": row["id"], "service_area_id": demo_id(organization_id, area_id)}
            db.add(ProfessionalServiceArea(organization_id=organization_id, **link))
    db.flush()
    for i in data["issues"]:
        db.add(Issue(**_row(i, organization_id, shift, refs=("property_id", "customer_id", "assignee_id", "professional_id"))))
    db.flush()
    for e in data["issueEvents"]:
        db.add(IssueEvent(**_row(e, organization_id, shift, refs=("issue_id", "professional_id", "assignee_id"))))
    db.flush()


def _seed_agreements(db: Session, organization_id: uuid.UUID, data: dict[str, Any], shift: timedelta) -> None:
    """The company's details (only those still empty), form templates and management agreements."""
    org = db.get(Organization, organization_id)
    for key, value in data["organization"].items():
        column = _snake(key)
        if column != "name" and not getattr(org, column):
            setattr(org, column, value)
    for t in data["formTemplates"]:
        row = _row({k: v for k, v in t.items() if k not in ("body", "updatedAt")}, organization_id, shift)
        row.setdefault("importable", False)
        db.add(FormTemplate(**row, body=t["body"]))
    for a in data["agreements"]:
        row = _row({k: v for k, v in a.items() if k != "propertyIds"}, organization_id, shift, refs=("customer_id",))
        row.setdefault("plus_vat", False)
        row.setdefault("billing_frequency", "monthly")  # the screens read an empty one as monthly
        db.add(ManagementAgreement(**row))
        db.flush()
        for position, pid in enumerate(a["propertyIds"]):
            link = {"agreement_id": row["id"], "property_id": demo_id(organization_id, pid), "position": position}
            db.add(AgreementProperty(organization_id=organization_id, **link))
    db.flush()
