"""Issues (service requests about a property) and their workflow: open, edit, move through the statuses,
notes, the employee responsible and the professional doing the work. Every change is kept in the issue's
history (issue_events, append-only) and the audit log. Rules: app/core/issues.py."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app import clock, views
from app.auth.deps import Ctx, require
from app.core.issues import WorkflowError, check_transition
from app.db.models import (
    ActorType,
    Customer,
    Issue,
    IssueEvent,
    IssueEventKind,
    IssueStatus,
    Membership,
    Professional,
    Property,
    Tenant,
    Urgency,
)
from app.numbering import next_number
from app.permissions import Permission, allowed
from app.routers.common import apply, changes, get_or_404, record
from app.schemas import (
    ActorRefIn,
    AssigneeIn,
    IssueDetail,
    IssueIn,
    IssueRow,
    IssueUpdate,
    NoteIn,
    ProfessionalChoiceIn,
    ProfessionalOption,
    StatusIn,
)

router = APIRouter(prefix="/api/issues", tags=["issues"])

StatusFilter = IssueStatus | str  # also "open", "closed" and "all"


def _detail(ctx: Ctx, issue_id: uuid.UUID) -> IssueDetail:
    m = views.load(ctx.db, ctx.organization_id)
    return views.issue_detail(m.issue_detail(issue_id), m)


def _event(ctx: Ctx, issue: Issue, kind: IssueEventKind, *, internal: bool = True, **values) -> None:
    ctx.db.add(
        IssueEvent(
            organization_id=ctx.organization_id,
            issue_id=issue.id,
            kind=kind,
            actor_type=ActorType.user,
            actor_id=ctx.user.id,
            internal=internal,
            at=clock.now(),
            **values,
        )
    )
    ctx.db.flush()


def _check_member(ctx: Ctx, user_id: uuid.UUID, code: str) -> None:
    """Only an active member of this organization can be assigned or named as reporter."""
    q = select(Membership.id).where(Membership.organization_id == ctx.organization_id, Membership.user_id == user_id, Membership.active)
    if ctx.db.scalar(q) is None:
        raise HTTPException(422, code)


def _check_professional(ctx: Ctx, professional_id: uuid.UUID) -> None:
    pro = get_or_404(ctx, Professional, professional_id, "unknown_professional", 422)
    if not pro.active:
        raise HTTPException(422, "professional_inactive")


@router.get("")
def list_issues(
    status: StatusFilter | None = None,
    urgency: Urgency | None = None,
    customer_id: uuid.UUID | None = None,
    property_id: uuid.UUID | None = None,
    q: str | None = None,
    ctx: Ctx = Depends(require(Permission.issues_read)),
) -> list[IssueRow]:
    if status and status not in ("open", "closed", "all", *IssueStatus):
        raise HTTPException(422, "unknown_status")
    m = views.load(ctx.db, ctx.organization_id)
    return [views.issue_row(r, m) for r in m.issue_list(status, urgency, customer_id, property_id, q)]


@router.post("", status_code=201)
def open_issue(body: IssueIn, ctx: Ctx = Depends(require(Permission.issues_write))) -> IssueDetail:
    get_or_404(ctx, Property, body.property_id, "unknown_property", 422)
    portfolio = views.load_portfolio(ctx.db, ctx.organization_id)
    # A snapshot: if the property is sold later, this issue stays with today's owner.
    owner = portfolio.managing_customer(body.property_id)
    if owner is None:
        raise HTTPException(422, "property_has_no_owner")

    reporter = body.reporter or ActorRefIn(type=ActorType.user, id=ctx.user.id)
    if reporter.type == ActorType.customer:
        get_or_404(ctx, Customer, reporter.id, "unknown_reporter", 422)
    elif reporter.type == ActorType.tenant:
        get_or_404(ctx, Tenant, reporter.id, "unknown_reporter", 422)
    else:
        _check_member(ctx, reporter.id, "unknown_reporter")
    if body.assignee_id:
        _check_member(ctx, body.assignee_id, "unknown_assignee")
    if body.professional_id:
        _check_professional(ctx, body.professional_id)

    issue = Issue(
        organization_id=ctx.organization_id,
        number=next_number(ctx.db, ctx.organization_id, "issue"),
        property_id=body.property_id,
        customer_id=owner.id,
        reporter_type=reporter.type,
        reporter_id=reporter.id,
        assignee_id=body.assignee_id,
        professional_id=body.professional_id,
        title=body.title,
        description=body.description,
        category=body.category,
        location=body.location,
        urgency=body.urgency,
        status=IssueStatus.new,
        opened_at=clock.now(),
    )
    ctx.db.add(issue)
    ctx.db.flush()
    record(ctx, "issue.create", "issue", issue.id)
    return _detail(ctx, issue.id)


@router.get("/{issue_id}")
def get_issue(issue_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.issues_read))) -> IssueDetail:
    get_or_404(ctx, Issue, issue_id)
    return _detail(ctx, issue_id)


@router.patch("/{issue_id}")
def update_issue(issue_id: uuid.UUID, body: IssueUpdate, ctx: Ctx = Depends(require(Permission.issues_write))) -> IssueDetail:
    """Title, description, category, location and urgency. Status, assignee and professional have their own steps."""
    issue = get_or_404(ctx, Issue, issue_id)
    data = changes(body)
    for required in ("title", "description", "category", "urgency"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    changed = apply(issue, data)
    if changed:
        ctx.db.flush()
        record(ctx, "issue.update", "issue", issue.id, changed)
    return _detail(ctx, issue.id)


@router.post("/{issue_id}/status")
def change_status(issue_id: uuid.UUID, body: StatusIn, ctx: Ctx = Depends(require(Permission.issues_write))) -> IssueDetail:
    issue = get_or_404(ctx, Issue, issue_id)
    current = issue.status
    try:
        check_transition(
            current,
            body.status,
            can_approve=allowed(ctx.identity.role, Permission.issues_approve),
            resolution=body.resolution,
            actual_cost_minor=body.actual_cost_minor,
        )
    except WorkflowError as e:
        raise HTTPException(403 if e.code == "approval_required" else 422, e.code) from None

    if body.status in (IssueStatus.closed, IssueStatus.cancelled):
        issue.closed_at = clock.now()
        if body.resolution:
            issue.resolution = body.resolution
        if body.actual_cost_minor is not None:
            issue.actual_cost_minor = body.actual_cost_minor
    else:
        issue.closed_at = None  # reopened
    issue.status = body.status
    ctx.db.flush()
    _event(ctx, issue, IssueEventKind.status, internal=False, from_status=current, to_status=body.status, body=body.note or None)
    record(ctx, "issue.status", "issue", issue.id, ["status"])
    return _detail(ctx, issue.id)


@router.post("/{issue_id}/notes", status_code=201)
def add_note(issue_id: uuid.UUID, body: NoteIn, ctx: Ctx = Depends(require(Permission.issues_write))) -> IssueDetail:
    issue = get_or_404(ctx, Issue, issue_id)
    _event(ctx, issue, IssueEventKind.note, internal=body.internal, body=body.body)
    return _detail(ctx, issue.id)


@router.put("/{issue_id}/assignee")
def set_assignee(issue_id: uuid.UUID, body: AssigneeIn, ctx: Ctx = Depends(require(Permission.issues_write))) -> IssueDetail:
    """The employee responsible. null: nobody."""
    issue = get_or_404(ctx, Issue, issue_id)
    if body.assignee_id:
        _check_member(ctx, body.assignee_id, "unknown_assignee")
    if issue.assignee_id != body.assignee_id:
        issue.assignee_id = body.assignee_id
        ctx.db.flush()
        _event(ctx, issue, IssueEventKind.assignment, assignee_id=body.assignee_id)
        record(ctx, "issue.assign", "issue", issue.id, ["assignee_id"])
    return _detail(ctx, issue.id)


@router.put("/{issue_id}/professional")
def set_professional(issue_id: uuid.UUID, body: ProfessionalChoiceIn, ctx: Ctx = Depends(require(Permission.issues_write))) -> IssueDetail:
    """Who does the work: any active professional (suggestions: /professional-options). null removes them."""
    issue = get_or_404(ctx, Issue, issue_id)
    if body.professional_id:
        _check_professional(ctx, body.professional_id)
    if issue.professional_id != body.professional_id:
        issue.professional_id = body.professional_id
        ctx.db.flush()
        _event(ctx, issue, IssueEventKind.professional, professional_id=body.professional_id)
        record(ctx, "issue.professional", "issue", issue.id, ["professional_id"])
    return _detail(ctx, issue.id)


@router.get("/{issue_id}/professional-options")
def professional_options(issue_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.issues_read))) -> list[ProfessionalOption]:
    """Active professionals for this issue, best first: right trade, serves the city, already working nearby, rating."""
    get_or_404(ctx, Issue, issue_id)
    m = views.load(ctx.db, ctx.organization_id)
    return [ProfessionalOption.model_validate(views.professional_row(r, m)) for r in m.professional_options(issue_id)]
