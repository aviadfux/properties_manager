"""Customers, properties, ownership over time, tenants and leases: the derived picture.

Rules (docs/DATA_MODEL.md):
- A property may be part of another (unit → building → complex). Only `parent_id` is stored.
- A property without current ownership rows of its own has the owners of the nearest larger property
  that has them (a unit in a building owned as a whole).
- "Current" means the period contains today.
- A container's occupancy comes from its innermost units.

Works on any objects with the model's attribute names (app/db/models.py), so it needs no database.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.clock import TIMEZONE

OPEN = lambda status: status not in ("closed", "cancelled")  # noqa: E731
URGENT = ("emergency", "high")
URGENCY_RANK = {"emergency": 0, "high": 1, "normal": 2, "low": 3}
FAR_FUTURE = date(9999, 12, 31)


def opened_on(issue: Any) -> date:
    """The day an issue was opened, in the organization's time zone."""
    return issue.opened_at.astimezone(TIMEZONE).date()


def _current(row: Any, on: date) -> bool:
    return row.start_date <= on and (row.end_date is None or row.end_date >= on)


@dataclass
class Portfolio:
    customers: list[Any]
    properties: list[Any]
    ownerships: list[Any]
    tenants: list[Any]
    leases: list[Any]
    today: date
    issues: list[Any] = field(default_factory=list)
    # How an issue is shown (property, customer, reporter …); supplied by the issues module.
    issue_row: Any = None

    def __post_init__(self) -> None:
        self.customer = {c.id: c for c in self.customers}
        self.property = {p.id: p for p in self.properties}
        self.tenant = {t.id: t for t in self.tenants}
        self._children: dict[Any, list[Any]] = defaultdict(list)
        for p in sorted(self.properties, key=lambda p: p.number):
            if p.parent_id:
                self._children[p.parent_id].append(p)

    # ---------- hierarchy ----------

    def children(self, pid: Any) -> list[Any]:
        return self._children.get(pid, [])

    def descendants(self, pid: Any) -> list[Any]:
        out: list[Any] = []
        for c in self.children(pid):
            out += [c, *self.descendants(c.id)]
        return out

    def leaves(self, pid: Any) -> list[Any]:
        return [d for d in self.descendants(pid) if not self.children(d.id)]

    def ancestors(self, p: Any) -> list[Any]:
        """Outermost first."""
        chain: list[Any] = []
        while p.parent_id:
            p = self.property[p.parent_id]
            chain.insert(0, p)
        return chain

    def scope(self, pid: Any) -> set[Any]:
        """A property and everything inside it."""
        return {pid, *(d.id for d in self.descendants(pid))}

    def tree_order(self, rows: list[Any]) -> list[tuple[Any, int]]:
        """Parents before their parts, each with its depth within the set."""
        ids = {p.id for p in rows}
        by_number = sorted(rows, key=lambda p: p.number)
        out: list[tuple[Any, int]] = []

        def walk(p: Any, depth: int) -> None:
            out.append((p, depth))
            for c in by_number:
                if c.parent_id == p.id:
                    walk(c, depth + 1)

        for p in by_number:
            if not p.parent_id or p.parent_id not in ids:
                walk(p, 0)
        return out

    # ---------- ownership and occupancy ----------

    def effective_ownerships(self, pid: Any) -> tuple[list[Any], Any | None]:
        """Current ownerships of a property, and the larger property they are inherited from (if any)."""
        own = [o for o in self.ownerships if o.property_id == pid and _current(o, self.today)]
        if own:
            return own, None
        p = self.property[pid]
        if not p.parent_id:
            return [], None
        rows, source = self.effective_ownerships(p.parent_id)
        return rows, source or self.property[p.parent_id]

    def managing_customer(self, pid: Any) -> Any | None:
        """The current owner with the largest share (until management agreements decide it)."""
        rows = sorted(self.effective_ownerships(pid)[0], key=lambda o: -o.share_percent)
        return self.customer[rows[0].customer_id] if rows else None

    def active_leases(self, pid: Any) -> list[Any]:
        return [lease for lease in self.leases if lease.property_id == pid and _current(lease, self.today)]

    def properties_of_customer(self, cid: Any) -> list[Any]:
        """Everything the customer owns now, directly or as part of a larger property they own."""
        return [p for p in self.properties if any(o.customer_id == cid for o in self.effective_ownerships(p.id)[0])]

    # ---------- rows the screens show ----------

    def property_row(self, p: Any, depth: int = 0) -> dict[str, Any]:
        tenants = [self.tenant[lease.tenant_id] for lease in self.active_leases(p.id)]
        owners, source = self.effective_ownerships(p.id)
        leaves = self.leaves(p.id)
        occupied = sum(1 for u in leaves if self.active_leases(u.id))
        if leaves:
            occupancy = "occupied" if occupied == len(leaves) else "partial" if occupied else "vacant"
        else:
            occupancy = "occupied" if tenants else "vacant"
        scope = self.scope(p.id)
        return {
            "property": p,
            "owners": [{"customer": self.customer[o.customer_id], "share_percent": o.share_percent} for o in owners],
            "owners_from": source,
            "tenants": tenants,
            "occupancy": occupancy,
            "units": {"occupied": occupied, "total": len(leaves)} if leaves else None,
            "parts": len(self.children(p.id)),
            "open_issues": sum(1 for i in self.issues if i.property_id in scope and OPEN(i.status)),
            "depth": depth,
        }

    def property_tree(self, rows: list[Any]) -> list[dict[str, Any]]:
        return [self.property_row(p, depth) for p, depth in self.tree_order(rows)]

    def lease_row(self, lease: Any) -> dict[str, Any]:
        return {
            "lease": lease,
            "property": self.property[lease.property_id],
            "tenant": self.tenant[lease.tenant_id],
            "customer": self.managing_customer(lease.property_id),
            "days_left": (lease.end_date - self.today).days,
        }

    def _issue_rows(self, issues: list[Any]) -> list[Any]:
        ordered = sorted(issues, key=lambda i: (URGENCY_RANK[i.urgency], i.opened_at))
        return [self.issue_row(i) for i in ordered] if self.issue_row else []

    # ---------- history ----------

    def history(self, ownerships: list[Any], leases: list[Any], issues: list[Any]) -> dict[str, Any]:
        events: list[dict[str, Any]] = [
            {
                "kind": "ownership",
                "date": o.start_date,
                "end_date": o.end_date,
                "property": self.property[o.property_id],
                "customer": self.customer[o.customer_id],
                "share_percent": o.share_percent,
            }
            for o in ownerships
        ]
        events += [{"kind": "lease", "date": lease.start_date, "end_date": lease.end_date, "lease": self.lease_row(lease)} for lease in leases]
        if self.issue_row:
            events += [{"kind": "issue", "date": opened_on(i), "issue": self.issue_row(i)} for i in issues]
        # Newest first; the sort is stable, so same-day events keep the order above (as in api.ts).
        events.sort(key=lambda e: e["date"], reverse=True)
        return {
            "events": events,
            "summary": {
                "leases": len(leases),
                "tenants": len({lease.tenant_id for lease in leases}),
                "issues": len(issues),
                "repair_cost_minor": sum(i.actual_cost_minor or 0 for i in issues),
                "professionals": len({i.professional_id for i in issues if i.professional_id}),
            },
        }

    def property_history(self, pid: Any) -> dict[str, Any]:
        """Includes the property's parts: a building's history has its units' leases and issues."""
        scope = self.scope(pid)
        return self.history(
            [o for o in self.ownerships if o.property_id == pid],
            [lease for lease in self.leases if lease.property_id in scope],
            [i for i in self.issues if i.property_id in scope],
        )

    def customer_history(self, cid: Any) -> dict[str, Any]:
        """The customer's ownership periods, and the leases and issues during them."""
        owned = [o for o in self.ownerships if o.customer_id == cid]
        leases: list[Any] = []
        for o in owned:
            # Parts without ownership rows of their own belong to the owner of the whole.
            parts = [d for d in self.descendants(o.property_id) if not any(x.property_id == d.id for x in self.ownerships)]
            scope = {o.property_id, *(d.id for d in parts)}
            for lease in self.leases:
                in_period = lease.start_date <= (o.end_date or FAR_FUTURE) and lease.end_date >= o.start_date
                if lease.property_id in scope and in_period and lease not in leases:
                    leases.append(lease)
        return self.history(owned, leases, [i for i in self.issues if i.customer_id == cid])

    # ---------- the views ----------

    def customer_rows(self) -> list[dict[str, Any]]:
        out = []
        for c in self.customers:
            props = self.properties_of_customer(c.id)
            tenant_ids = {lease.tenant_id for p in props for lease in self.active_leases(p.id)}
            open_issues = [i for i in self.issues if i.customer_id == c.id and OPEN(i.status)]
            out.append(
                {
                    "customer": c,
                    "properties": len(props),
                    "tenants": len(tenant_ids),
                    "open_issues": len(open_issues),
                    "urgent_issues": sum(1 for i in open_issues if i.urgency in URGENT),
                }
            )
        return out

    def customer_detail(self, cid: Any) -> dict[str, Any]:
        properties = self.property_tree(self.properties_of_customer(cid))
        tenants = [
            {"tenant": self.tenant[lease.tenant_id], "lease": self.lease_row(lease)}
            for row in properties
            for lease in self.active_leases(row["property"].id)
        ]
        past = [
            {"property": self.property[o.property_id], "end_date": o.end_date}
            for o in self.ownerships
            if o.customer_id == cid and o.end_date and not _current(o, self.today)
        ]
        return {
            "customer": self.customer[cid],
            "properties": properties,
            "tenants": tenants,
            "issues": self._issue_rows([i for i in self.issues if i.customer_id == cid]),
            "past_properties": past,
            "history": self.customer_history(cid),
        }

    def property_list(self) -> list[dict[str, Any]]:
        return self.property_tree(self.properties)

    def property_detail(self, pid: Any) -> dict[str, Any]:
        p = self.property[pid]
        scope = self.scope(pid)
        leases = sorted((lease for lease in self.leases if lease.property_id == pid), key=lambda lease: lease.start_date, reverse=True)
        return {
            "property": self.property_row(p),
            "part_of": self.ancestors(p),
            "parts": self.property_tree(self.descendants(pid)),
            "leases": [self.lease_row(lease) for lease in leases],
            "issues": self._issue_rows([i for i in self.issues if i.property_id in scope]),
            "history": self.property_history(pid),
        }

    def _reported_by(self, i: Any, tid: Any) -> bool:
        return i.reporter_type == "tenant" and i.reporter_id == tid

    def tenant_rows(self) -> list[dict[str, Any]]:
        return [
            {
                "tenant": t,
                "leases": [self.lease_row(lease) for lease in self.leases if lease.tenant_id == t.id and _current(lease, self.today)],
                "open_issues": sum(1 for i in self.issues if self._reported_by(i, t.id) and OPEN(i.status)),
            }
            for t in self.tenants
        ]

    def tenant_detail(self, tid: Any) -> dict[str, Any]:
        leases = sorted((lease for lease in self.leases if lease.tenant_id == tid), key=lambda lease: lease.start_date, reverse=True)
        return {
            "tenant": self.tenant[tid],
            "leases": [self.lease_row(lease) for lease in leases],
            "issues": self._issue_rows([i for i in self.issues if self._reported_by(i, tid)]),
        }
