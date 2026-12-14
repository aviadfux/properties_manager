"""The manager's overview: "Needs attention", the dashboard and global search (spec §3).

Every part is filtered by what the signed-in role may read: an accountant sees money, not issues; an
operations employee sees issues, not money. Rules: app/core/overview.py.
"""

from typing import Any

from fastapi import APIRouter, Depends, Query

from app import clock, messaging, views
from app.auth.deps import Ctx, current_ctx
from app.core import overview
from app.permissions import Permission, allowed
from app.routers.invoicing import list_documents
from app.routers.payments import message_out
from app.schemas import DashboardOut, PaymentOut, SearchResult, TodoItem

router = APIRouter(tags=["overview"])

SEARCH_KINDS = {
    "customer": Permission.customers_read,
    "property": Permission.properties_read,
    "tenant": Permission.tenants_read,
    "professional": Permission.professionals_read,
    "issue": Permission.issues_read,
}


def _can(ctx: Ctx, permission: Permission) -> bool:
    return allowed(ctx.identity.role, permission)


def _todo_item(item: dict[str, Any], m: Any) -> TodoItem:
    kind = item["kind"]
    out: dict[str, Any] = {"kind": kind, "priority": item["priority"]}
    if "issue" in item:
        out["issue"] = views.issue_row(m.issue_row(item["issue"]), m)
        out["waiting_days"] = item.get("waiting_days")
    if "lease" in item:
        out["lease"] = views.lease_row(item["lease"])
    if "payment" in item:
        out["payment"] = PaymentOut.model_validate(item["payment"])
    if "message" in item:
        out["message"] = message_out(item["message"])
    if "customer" in item:
        out["customer"] = views.customer(item["customer"])
    if "request" in item:
        r = item["request"]
        out.update(request_id=r.id, request_number=r.number)
        if kind == "review_paused":
            out["review_date"] = r.review_date
    return TodoItem.model_validate(out)


@router.get("/api/todo")
def todo(ctx: Ctx = Depends(current_ctx)) -> list[TodoItem]:
    """Everything that needs a decision, most urgent first."""
    m = views.load(ctx.db, ctx.organization_id)
    payments = messaging.load(ctx.db) if _can(ctx, Permission.payments_read) else None
    items = overview.todo(
        m,
        clock.now(),
        issues=_can(ctx, Permission.issues_read),
        leases=_can(ctx, Permission.tenants_read),
        payments=payments,
    )
    out = [_todo_item(i, m) for i in items]
    if payments is not None:
        # Green Invoice documents that failed: money was received and the customer has no document yet.
        failed = list_documents(status="failed", payment_request_id=None, ctx=ctx)
        out += [
            TodoItem(kind="document_failed", priority=2, document=d, request_id=d.payment_request_id, request_number=d.request_number) for d in failed
        ]
    return sorted(out, key=lambda t: t.priority)  # stable: the order within a priority stays


@router.get("/api/dashboard")
def dashboard(ctx: Ctx = Depends(current_ctx)) -> DashboardOut:
    m = views.load(ctx.db, ctx.organization_id)
    now = clock.now()
    payments = messaging.load(ctx.db) if _can(ctx, Permission.payments_read) else None
    return DashboardOut.model_validate(
        {
            "collections": payments and overview.collections_summary(payments, clock.today(), now),
            "debt_aging": payments and overview.debt_aging(payments, clock.today()),
            "issues": overview.issue_summary(m, now) if _can(ctx, Permission.issues_read) else None,
            "leases_ending": [views.lease_row(r) for r in overview.leases_ending(m)] if _can(ctx, Permission.tenants_read) else None,
            "occupancy": overview.occupancy(m) if _can(ctx, Permission.properties_read) else None,
        }
    )


@router.get("/api/search")
def search(q: str = Query(max_length=100), ctx: Ctx = Depends(current_ctx)) -> list[SearchResult]:
    """By name, address, phone and issue number; only kinds of records the role may read."""
    m = views.load(ctx.db, ctx.organization_id)
    kinds = {k for k, p in SEARCH_KINDS.items() if _can(ctx, p)}
    return [SearchResult.model_validate(r) for r in overview.search(m, q, allowed=kinds)]
