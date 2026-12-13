"""The manager's overview: "Needs attention" (to-do), the dashboard's figures and global search (spec §3).

The same rules as the screens (apps/admin/src/data/api.ts: listTodo, getDashboard, search), checked
against their export in tests/test_overview.py. Collections and debts come from the real payment
requests (the screens still show sample figures for those). Works on any objects with the model's
attribute names, so it needs no database.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from app.core.agreements import property_label
from app.core.issues import Maintenance
from app.core.portfolio import OPEN, _current

LEASE_TODO_DAYS = 60  # a lease ending within this many days needs attention
LEASE_DASHBOARD_DAYS = 90
SEARCH_LIMIT = 12
BUCKETS = (("0-30", 30), ("31-60", 60), ("61-90", 90), ("90+", None))


def newest_first(issues: list[Any]) -> list[Any]:
    return sorted(issues, key=lambda i: (i.opened_at, i.number), reverse=True)


def _days_since(at: datetime, now: datetime) -> int:
    return max(0, round((now - at).total_seconds() / 86_400))


def current_lease_rows(m: Maintenance) -> list[dict[str, Any]]:
    p = m.portfolio
    return [p.lease_row(lease) for lease in p.leases if _current(lease, p.today)]


def todo(m: Maintenance, now: datetime, *, issues: bool, leases: bool, payments: Any | None) -> list[dict[str, Any]]:
    """Everything that needs a decision, most urgent first. Each part only for a role that may read it.

    `payments`: the organization's collections (app/messaging.Collections), or None when the role may
    not read payments. Priorities: 0 emergency, 1 high-urgency new issue, 2 approval, 3 money and
    messages, 4 leases ending and disputes to review.
    """
    items: list[dict[str, Any]] = []
    if issues:
        open_ = [i for i in newest_first(m.issues) if OPEN(i.status)]
        for i in open_:
            if i.urgency == "emergency" or (i.urgency == "high" and i.status in ("new", "under_review")):
                items.append({"kind": "urgent_issue", "priority": 0 if i.urgency == "emergency" else 1, "issue": i})
        for i in open_:
            if i.status == "awaiting_approval":
                # Until approval events exist, waiting time is measured from when the issue was opened.
                items.append({"kind": "approval", "priority": 2, "issue": i, "waiting_days": _days_since(i.opened_at, now)})
    if payments is not None:
        by_id = {r.id: r for r in payments.requests}
        pending = sorted((p for ps in payments.payments.values() for p in ps if p.status == "pending"), key=lambda p: p.created_at)
        for pay in pending:
            r = by_id[pay.payment_request_id]
            items.append({"kind": "verify_payment", "priority": 3, "payment": pay, "request": r, "customer": payments.customers[r.customer_id]})
    if leases:
        for row in sorted(current_lease_rows(m), key=lambda r: r["days_left"]):
            if row["days_left"] <= LEASE_TODO_DAYS:
                items.append({"kind": "lease_ending", "priority": 4, "lease": row})
    if payments is not None:
        ready = sorted((x for ms in payments.messages.values() for x in ms if x.status == "ready"), key=lambda x: x.created_at)
        by_id = {r.id: r for r in payments.requests}
        for msg in ready:
            r = by_id[msg.payment_request_id]
            items.append({"kind": "send_whatsapp", "priority": 3, "message": msg, "customer": payments.customers[msg.customer_id], "request": r})
        today = m.portfolio.today
        for r in payments.requests:
            if r.state == "paused" and r.review_date and r.review_date <= today:
                items.append({"kind": "review_paused", "priority": 4, "request": r, "customer": payments.customers[r.customer_id]})
    return sorted(items, key=lambda x: x["priority"])  # stable: the order within a priority stays


def issue_summary(m: Maintenance, now: datetime) -> dict[str, Any]:
    open_ = [i for i in m.issues if OPEN(i.status)]
    waiting = [i for i in open_ if i.status == "awaiting_approval"]
    statuses = list(dict.fromkeys(i.status for i in open_))  # in order of first appearance
    return {
        "open": len(open_),
        "urgent": sum(1 for i in open_ if i.urgency in ("emergency", "high")),
        "awaiting_approval": len(waiting),
        "oldest_approval_days": max([0, *(int((now - i.opened_at).total_seconds() // 86_400) for i in waiting)]),
        "by_status": [{"status": s, "count": sum(1 for i in open_ if i.status == s)} for s in statuses],
    }


def occupancy(m: Maintenance) -> dict[str, int]:
    """Rentable units only: a building is not a property you lease on its own."""
    p = m.portfolio
    units = [p.property_row(x) for x in p.properties if not p.children(x.id)]
    return {"occupied": sum(1 for u in units if u["occupancy"] == "occupied"), "vacant": sum(1 for u in units if u["occupancy"] == "vacant")}


def leases_ending(m: Maintenance) -> list[dict[str, Any]]:
    rows = [r for r in current_lease_rows(m) if r["days_left"] <= LEASE_DASHBOARD_DAYS]
    return sorted(rows, key=lambda r: r["days_left"])


def collections_summary(payments: Any, today: date, now: datetime) -> dict[str, Any]:
    """This month: what falls due (not cancelled), what is verified and what waits for verification."""
    month = today.replace(day=1)
    due = [r for r in payments.requests if r.state != "cancelled" and (r.due_date.year, r.due_date.month) == (today.year, today.month)]
    return {
        "month": month,
        "due_minor": sum(r.amount_minor for r in due),
        "verified_minor": sum(payments.paid(r) for r in due),
        "unverified_minor": sum(payments.pending(r) for r in due),
        "updated_at": now,
    }


def debt_aging(payments: Any, today: date) -> list[dict[str, Any]]:
    """Open balances past their due date, by days overdue."""
    rows = []
    open_ = [(r, (today - r.due_date).days) for r in payments.requests if r.state != "cancelled" and payments.balance(r) > 0 and r.due_date < today]
    low = 0
    for bucket, high in BUCKETS:
        hits = [r for r, days in open_ if days > low and (high is None or days <= high)]
        rows.append({"bucket": bucket, "amount_minor": sum(payments.balance(r) for r in hits), "customers": len({r.customer_id for r in hits})})
        low = high or low
    return rows


def search(m: Maintenance, term: str, *, allowed: set[str]) -> list[dict[str, Any]]:
    """By name, address, phone and issue number (spec §3), among the kinds this role may read."""
    q = term.strip().lower()
    if not q:
        return []
    digits = re.sub(r"\D", "", q)

    def phone_hit(phone: str) -> bool:
        return len(digits) >= 3 and re.sub(r"^0", "", digits) in re.sub(r"\D", "", phone)

    p = m.portfolio
    out: list[dict[str, Any]] = []
    if "customer" in allowed:
        out += [
            {"kind": "customer", "id": c.id, "label": c.name, "sub": f"#{c.number}"} for c in p.customers if q in c.name.lower() or phone_hit(c.phone)
        ]
    if "property" in allowed:
        out += [
            {"kind": "property", "id": x.id, "label": property_label(x), "sub": x.city} for x in p.properties if q in f"{x.address} {x.city}".lower()
        ]
    if "tenant" in allowed:
        out += [
            {"kind": "tenant", "id": t.id, "label": t.name, "sub": f"#{t.number}"} for t in p.tenants if q in t.name.lower() or phone_hit(t.phone)
        ]
    if "professional" in allowed:
        out += [
            {"kind": "professional", "id": x.id, "label": x.name, "sub": f"#{x.number}"}
            for x in m.professionals
            if q in f"{x.name} {x.contact_name or ''}".lower() or phone_hit(x.phone)
        ]
    if "issue" in allowed:
        number = q.replace("#", "")
        out += [
            {"kind": "issue", "id": i.id, "label": f"#{i.number} {i.title}", "sub": p.property[i.property_id].address}
            for i in sorted(m.issues, key=lambda i: i.number, reverse=True)
            if number in str(i.number) or q in i.title.lower()
        ]
    return out[:SEARCH_LIMIT]
