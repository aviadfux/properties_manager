"""Demo data: the screens' sample data (sample.json, exported from apps/admin/src/data/sample.ts) loaded
into an organization. For a development database and for the tests, never for real customers.

    uv run python -m app.cli seed-demo --org <organization id>

Dates are moved so the data looks current: a lease that ends "in 30 days" in the sample still does.
All names, numbers and addresses in it are invented.
"""

import json
import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Counter, Customer, Lease, Ownership, Property, Tenant
from app.security import crypto

SAMPLE = Path(__file__).with_name("sample.json")
_NAMESPACE = uuid.UUID("6f1c2a52-3b8e-4c56-9d4a-0e9b8f3a7c21")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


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
        elif isinstance(value, str) and _DATE.match(value):
            value = date.fromisoformat(value) + shift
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
    for o in data["ownerships"]:
        db.add(Ownership(**_row(o, organization_id, shift, refs=("customer_id", "property_id"))))
    for lease in data["leases"]:
        db.add(Lease(**_row(lease, organization_id, shift, refs=("property_id", "tenant_id"))))

    # New records continue the numbering after the sample's.
    for name, rows in (("customer", data["customers"]), ("property", data["properties"]), ("tenant", data["tenants"])):
        top = max(r["number"] for r in rows)
        db.execute(
            insert(Counter)
            .values(organization_id=organization_id, name=name, value=top)
            .on_conflict_do_update(index_elements=["organization_id", "name"], set_={"value": top})
        )
    db.flush()
