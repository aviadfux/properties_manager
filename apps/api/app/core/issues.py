"""Issues, their history, professionals and service areas: the workflow rules and the derived picture.

Rules (docs/DATA_MODEL.md, spec §7):
- Statuses run new → under review → awaiting quote → awaiting approval → approved → scheduled →
  in progress → awaiting sign-off → closed; cancelled from any open status.
- Work may move forward, skip steps or go back (a rejection returns the request for revision), but only
  someone who may approve (the Managing Director) can move it from before approval to approved or later,
  or close it with a cost without approval: every expense is approved.
- Closing needs a resolution and the actual cost (0 = "no cost"). A closed or cancelled issue can be
  reopened; it goes back to review.
- A professional's coverage is the cities of their regions plus their extra cities. Suggestions for an
  issue rank active professionals by trade, coverage of the property's city, open jobs in that city
  now, then rating.

Works on any objects with the model's attribute names (app/db/models.py), so it needs no database.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from app.core.portfolio import OPEN, URGENCY_RANK, Portfolio

STATUSES = (
    "new",
    "under_review",
    "awaiting_quote",
    "awaiting_approval",
    "approved",
    "scheduled",
    "in_progress",
    "awaiting_signoff",
    "closed",
    "cancelled",
)
BEFORE_APPROVAL = {"new", "under_review", "awaiting_quote", "awaiting_approval"}
APPROVED_OR_LATER = {"approved", "scheduled", "in_progress", "awaiting_signoff"}
DONE = {"closed", "cancelled"}


class WorkflowError(ValueError):
    """A change the rules do not allow; `code` is what the API returns."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def check_transition(current: str, target: str, *, can_approve: bool, resolution: str | None = None, actual_cost_minor: int | None = None) -> None:
    """Raises WorkflowError when the issue may not move from `current` to `target`."""
    if target == current:
        raise WorkflowError("no_change")
    if current in DONE:
        if target != "under_review":
            raise WorkflowError("reopen_to_review")
        return
    if target == "closed":
        if not (resolution and resolution.strip()) or actual_cost_minor is None:
            raise WorkflowError("resolution_and_cost_required")
        if actual_cost_minor > 0 and current in BEFORE_APPROVAL and not can_approve:
            raise WorkflowError("approval_required")
    elif target in APPROVED_OR_LATER and current in BEFORE_APPROVAL and not can_approve:
        raise WorkflowError("approval_required")


def by_urgency_then_age(issues: list[Any]) -> list[Any]:
    return sorted(issues, key=lambda i: (URGENCY_RANK[i.urgency], i.opened_at))


def _matches_status(status: str, wanted: str | None) -> bool:
    if not wanted or wanted == "all":
        return True
    if wanted == "open":
        return OPEN(status)
    if wanted == "closed":
        return not OPEN(status)
    return status == wanted


@dataclass
class Maintenance:
    """The portfolio plus who works on issues. Fills in the portfolio's issue parts (counts, history)."""

    portfolio: Portfolio
    users: list[Any]  # id, name, email, role, active — the organization's team
    service_areas: list[Any]
    professionals: list[Any]
    events: list[Any]
    # professional id → ids of the service areas they serve
    professional_areas: dict[Any, list[Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.portfolio.issue_row = self.issue_row
        self.user = {u.id: u for u in self.users}
        self.area = {a.id: a for a in self.service_areas}
        self.professional = {p.id: p for p in self.professionals}
        self.issue = {i.id: i for i in self.issues}

    @property
    def issues(self) -> list[Any]:
        return self.portfolio.issues

    def city_of(self, issue: Any) -> str:
        return self.portfolio.property[issue.property_id].city

    # ---------- names ----------

    def actor(self, kind: str, actor_id: Any) -> dict[str, Any]:
        rows = {"customer": self.portfolio.customer, "tenant": self.portfolio.tenant, "user": self.user}[kind]
        row = rows.get(actor_id)
        return {"type": kind, "id": actor_id, "name": row.name if row else "—"}

    # ---------- issues ----------

    def issue_row(self, i: Any) -> dict[str, Any]:
        return {
            "issue": i,
            "property": self.portfolio.property[i.property_id],
            "customer": self.portfolio.customer[i.customer_id],
            "reporter": self.actor(i.reporter_type, i.reporter_id),
            "assignee": self.user.get(i.assignee_id) if i.assignee_id else None,
            "professional": self.professional.get(i.professional_id) if i.professional_id else None,
        }

    def issue_list(
        self,
        status: str | None = None,
        urgency: str | None = None,
        customer_id: Any = None,
        property_id: Any = None,
        q: str | None = None,
    ) -> list[dict[str, Any]]:
        q = (q or "").strip().lower()
        rows = [
            self.issue_row(i)
            for i in by_urgency_then_age(self.issues)
            if _matches_status(i.status, status)
            and (not urgency or i.urgency == urgency)
            and (not customer_id or i.customer_id == customer_id)
            and (not property_id or i.property_id == property_id)
        ]
        if q:
            text = lambda r: f"{r['issue'].number} {r['issue'].title} {r['property'].address} {r['property'].city} {r['customer'].name}"  # noqa: E731
            rows = [r for r in rows if q in text(r).lower()]
        return rows

    def issue_detail(self, issue_id: Any) -> dict[str, Any]:
        i = self.issue[issue_id]
        events = sorted((e for e in self.events if e.issue_id == issue_id), key=lambda e: e.at)
        return {
            "issue": self.issue_row(i),
            "part_of": self.portfolio.ancestors(self.portfolio.property[i.property_id]),
            "events": [
                {
                    "event": e,
                    "actor": self.actor(e.actor_type, e.actor_id),
                    "assignee_name": self.user[e.assignee_id].name if e.assignee_id in self.user else None,
                    "professional_name": self.professional[e.professional_id].name if e.professional_id in self.professional else None,
                }
                for e in events
            ],
        }

    # ---------- professionals ----------

    def areas_of(self, p: Any) -> list[Any]:
        return [self.area[a] for a in self.professional_areas.get(p.id, []) if a in self.area]

    def coverage(self, p: Any) -> set[str]:
        """Every city the professional serves: their regions' cities plus their extra cities."""
        return {c for a in self.areas_of(p) for c in a.cities} | set(p.extra_cities)

    def professional_row(self, p: Any) -> dict[str, Any]:
        jobs = [i for i in self.issues if i.professional_id == p.id]
        open_jobs = [i for i in jobs if OPEN(i.status)]
        by_city = Counter(self.city_of(i) for i in open_jobs)
        return {
            "professional": p,
            "areas": self.areas_of(p),
            "coverage": sorted(self.coverage(p)),
            # Busiest first; ties keep the order the jobs were found in.
            "working_now": [{"city": c, "jobs": n} for c, n in sorted(by_city.items(), key=lambda x: -x[1])],
            "open_jobs": len(open_jobs),
            "total_jobs": len(jobs),
        }

    def professional_list(self, trade: str | None = None, city: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
        q = (q or "").strip().lower()
        rows = [
            p
            for p in self.professionals
            if (not trade or trade in p.trades)
            and (not city or city in self.coverage(p))
            and (not q or q in f"{p.name} {p.contact_name or ''} {p.phone}".lower())
        ]
        return [self.professional_row(p) for p in sorted(rows, key=lambda p: (not p.active, p.number))]

    def cities(self) -> list[str]:
        """Every city on a property or in a service area, for filters and pickers."""
        found = {p.city for p in self.portfolio.properties}
        found |= {c for a in self.service_areas for c in a.cities}
        found |= {c for p in self.professionals for c in p.extra_cities}
        return sorted(found)

    def professional_detail(self, pid: Any) -> dict[str, Any]:
        jobs = sorted((i for i in self.issues if i.professional_id == pid), key=lambda i: i.opened_at, reverse=True)
        return {
            "professional": self.professional_row(self.professional[pid]),
            "issues": [self.issue_row(i) for i in jobs],
            "total_cost_minor": sum(i.actual_cost_minor or 0 for i in jobs),
        }

    def professional_options(self, issue_id: Any) -> list[dict[str, Any]]:
        """Active professionals for an issue, best first."""
        issue = self.issue[issue_id]
        city = self.city_of(issue)
        options = []
        for p in self.professionals:
            if not p.active:
                continue
            options.append(
                {
                    **self.professional_row(p),
                    "matches_trade": issue.category in p.trades,
                    "matches_area": city in self.coverage(p),
                    # Jobs elsewhere in the city; this issue itself does not count.
                    "nearby_now": sum(
                        1 for i in self.issues if i.professional_id == p.id and i.id != issue.id and OPEN(i.status) and self.city_of(i) == city
                    ),
                }
            )
        score = lambda o: 4 * o["matches_trade"] + 2 * o["matches_area"] + (o["nearby_now"] > 0)  # noqa: E731
        return sorted(options, key=lambda o: (-score(o), -(o["professional"].rating or 0)))
