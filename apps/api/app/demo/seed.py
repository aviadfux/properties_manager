"""Demo data: the screens' sample data (sample.json, exported from apps/admin/src/data/sample.ts) loaded
into an organization. For a development database and for the tests, never for real customers.

    uv run python -m app.cli seed-demo --org <organization id>

Dates are moved so the data looks current: a lease that ends "in 30 days" in the sample still does.
All names, numbers and addresses in it are invented.

The sample's team members are added as users who cannot sign in (no password): they appear as
assignees and in issue histories. Their emails get the organization's id, since emails are unique.

Messages about payment requests are not in the sample: `seed_messages` replays the reminder job for
every past day, as the screens do when they start (api.ts, backfillSampleMessages).
"""

import json
import re
import uuid
from datetime import UTC, date, datetime, time, timedelta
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
    MessageStatus,
    Organization,
    Ownership,
    Payment,
    PaymentRequest,
    PaymentStatus,
    Professional,
    ProfessionalServiceArea,
    Property,
    ReminderRule,
    RequestState,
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
    _seed_payment_requests(db, organization_id, data, shift)

    # New records continue the numbering after the sample's.
    numbered = (
        ("customer", "customers"),
        ("property", "properties"),
        ("tenant", "tenants"),
        ("professional", "professionals"),
        ("issue", "issues"),
        ("agreement", "agreements"),
        ("payment_request", "paymentRequests"),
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


# The sample's status, as stored: paid and partially paid come from the verified payments added below.
_STATES = {"partially_paid": "sent", "paid": "sent"}


def _seed_payment_requests(db: Session, organization_id: uuid.UUID, data: dict[str, Any], shift: timedelta) -> None:
    """The reminder schedule and payment requests. Money paid is a verified payment, made on the due date."""
    created = (clock.now() + timedelta(microseconds=n) for n in count())  # the sample's order
    for rule in data["reminderRules"]:
        db.add(ReminderRule(**_row(rule, organization_id, shift, refs=("template_id",)), created_at=next(created)))
    manager = next(u["id"] for u in data["users"] if u["role"] == "managing_director")
    for r in data["paymentRequests"]:
        row = _row({k: v for k, v in r.items() if k not in ("paidMinor", "status")}, organization_id, shift, refs=("customer_id", "property_id"))
        db.add(PaymentRequest(**row, state=_STATES.get(r["status"], r["status"])))
        db.flush()
        if r["paidMinor"]:
            due = row["due_date"]
            db.add(
                Payment(
                    organization_id=organization_id,
                    payment_request_id=row["id"],
                    amount_minor=r["paidMinor"],
                    paid_on=due,
                    method="bank_transfer",
                    recorded_by=demo_id(organization_id, manager),
                    status=PaymentStatus.verified,
                    decided_by=demo_id(organization_id, manager),
                    decided_at=datetime.combine(due, time(8), UTC),
                )
            )
    db.flush()


def seed_messages(organization_id: uuid.UUID, today: date) -> None:
    """Replays the reminder job for every day up to today, as if the worker had been running all along.

    Runs as the API's role, after seed_demo was committed (the loaders rely on row-level security).
    Paid and paused requests were open until just after their due date, so they got reminders until
    then. Past WhatsApp messages count as sent by hand on the day, past emails as delivered; today's
    are ready / sent, as in the screens.
    """
    from app import messaging
    from app.core import collections as rules
    from app.db.session import org_transaction

    with org_transaction(organization_id) as db:
        coll = messaging.load(db)
        values = messaging.forms(db, organization_id, coll)
        # Requests paid in full or paused were open until their due date; part payments were already in.
        closed = [r for r in coll.requests if r.state == RequestState.paused or coll.balance(r) <= 0]
        final = {r.id: (r.state, r.paused_reason, coll.payments.pop(r.id, [])) for r in closed}
        for r in closed:
            r.state, r.paused_reason = RequestState.sent, None
        day = min((r.issue_date for r in coll.requests), default=today)
        while day <= today:
            for r in coll.requests:
                if day > r.due_date and r.id in final:
                    r.state, r.paused_reason, coll.payments[r.id] = final.pop(r.id)
            values.paid = coll.paid_by_request()
            at = datetime.combine(day, time(6), UTC)
            for r in coll.requests:
                due = rules.due_for_job(r, coll.status(r), coll.balance(r), coll.rules, coll.messages_of(r), day, clock.TIMEZONE)
                if due is None:
                    continue
                channel = rules.resolve_channel(coll.customers[r.customer_id], due.rule.channel)
                whatsapp = channel == "whatsapp"
                if day < today:
                    status = MessageStatus.sent if whatsapp else MessageStatus.delivered
                else:
                    status = MessageStatus.ready if whatsapp else MessageStatus.sent
                template = coll.templates[due.rule.template_id]
                messaging.compose(db, coll, values, r, template, channel, rule_id=due.rule.id, created_by=None, status=status, at=at)
            day += timedelta(days=1)
        for r in closed:  # due after today: back to how the sample has them
            if r.id in final:
                r.state, r.paused_reason, coll.payments[r.id] = final.pop(r.id)
