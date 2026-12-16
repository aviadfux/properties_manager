"""Feedback from the people using the system: problems, suggestions and questions sent from any page, the
conversation on each with support, and errors the app reports by itself.

Who sees what:
- support (SUPPORT_EMAILS, members of the organization) and the Managing Director: all the organization's items;
- everyone else: what they sent.
Only support sets the status. A reply from the sender reopens an item that was closed.

Error reports carry the error's kind, a cleaned message and the page, never the data on the page. The same
error on the same page, while still open, counts up on one item instead of adding another.
"""

import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select

from app.auth.deps import Ctx, current_ctx
from app.config import get_settings
from app.db.models import Feedback, FeedbackKind, FeedbackNote, FeedbackStatus, Role, User
from app.numbering import next_number
from app.routers.common import get_or_404, record
from app.schemas import ErrorReportIn, FeedbackIn, FeedbackList, FeedbackNoteIn, FeedbackNoteOut, FeedbackRow, FeedbackStatusIn

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

CLOSED = (FeedbackStatus.done, FeedbackStatus.wont_do)
ERRORS_PER_DAY = 100  # an app stuck in a loop cannot fill the table


def is_support(ctx: Ctx) -> bool:
    return ctx.user.email.lower() in get_settings().support


def _sees_all(ctx: Ctx) -> bool:
    return is_support(ctx) or ctx.identity.role == Role.managing_director


def _visible(ctx: Ctx, item: Feedback) -> bool:
    return _sees_all(ctx) or item.reporter_id == ctx.user.id


def _rows(ctx: Ctx, items: list[Feedback]) -> list[FeedbackRow]:
    ids = [i.id for i in items]
    notes = ctx.db.scalars(select(FeedbackNote).where(FeedbackNote.feedback_id.in_(ids)).order_by(FeedbackNote.at, FeedbackNote.created_at)).all()
    people = {i.reporter_id for i in items} | {n.author_id for n in notes}
    names = dict(ctx.db.execute(select(User.id, User.name).where(User.id.in_(people))).all()) if people else {}
    by_item: dict[uuid.UUID, list[FeedbackNoteOut]] = {}
    for n in notes:
        by_item.setdefault(n.feedback_id, []).append(
            FeedbackNoteOut(id=n.id, body=n.body, author_name=names.get(n.author_id, ""), from_support=n.from_support, at=n.at)
        )
    return [
        FeedbackRow(
            id=i.id,
            number=i.number,
            kind=i.kind,
            status=i.status,
            body=i.body,
            page=i.page,
            occurrences=i.occurrences,
            reporter_name=names.get(i.reporter_id, ""),
            mine=i.reporter_id == ctx.user.id,
            created_at=i.created_at,
            updated_at=i.updated_at,
            notes=by_item.get(i.id, []),
        )
        for i in items
    ]


def _find(ctx: Ctx, feedback_id: uuid.UUID) -> Feedback:
    item = get_or_404(ctx, Feedback, feedback_id)
    if not _visible(ctx, item):
        raise HTTPException(404, "not_found")  # someone else's item is "not found", like another organization's
    return item


@router.get("")
def list_feedback(ctx: Ctx = Depends(current_ctx)) -> FeedbackList:
    query = select(Feedback).order_by(Feedback.updated_at.desc(), Feedback.number.desc())
    if not _sees_all(ctx):
        query = query.where(Feedback.reporter_id == ctx.user.id)
    return FeedbackList(can_manage=is_support(ctx), items=_rows(ctx, list(ctx.db.scalars(query))))


@router.post("", status_code=201)
def send_feedback(body: FeedbackIn, ctx: Ctx = Depends(current_ctx)) -> FeedbackRow:
    item = Feedback(
        organization_id=ctx.organization_id,
        number=next_number(ctx.db, ctx.organization_id, "feedback"),
        kind=FeedbackKind(body.kind),
        body=body.body,
        page=body.page,
        reporter_id=ctx.user.id,
    )
    ctx.db.add(item)
    ctx.db.flush()
    ctx.db.refresh(item)
    return _rows(ctx, [item])[0]


@router.post("/{feedback_id}/notes", status_code=201)
def add_note(feedback_id: uuid.UUID, body: FeedbackNoteIn, ctx: Ctx = Depends(current_ctx)) -> FeedbackRow:
    item = _find(ctx, feedback_id)
    support = is_support(ctx)
    ctx.db.add(FeedbackNote(organization_id=ctx.organization_id, feedback_id=item.id, author_id=ctx.user.id, from_support=support, body=body.body))
    if not support and item.status in CLOSED:
        item.status = FeedbackStatus.new  # the sender says it is not solved yet
    item.updated_at = func.now()
    ctx.db.flush()
    ctx.db.refresh(item)
    return _rows(ctx, [item])[0]


@router.patch("/{feedback_id}")
def set_status(feedback_id: uuid.UUID, body: FeedbackStatusIn, ctx: Ctx = Depends(current_ctx)) -> FeedbackRow:
    if not is_support(ctx):
        raise HTTPException(403, "not_allowed")
    item = _find(ctx, feedback_id)
    if item.status != body.status:
        item.status = body.status
        item.updated_at = func.now()
        record(ctx, "feedback.status", "feedback", item.id, ["status"])
    ctx.db.flush()
    ctx.db.refresh(item)
    return _rows(ctx, [item])[0]


# ---------- errors the app reports by itself ----------

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+")
_DIGITS = re.compile(r"\d{3,}")
_NOT_LATIN = re.compile(r"[^\x20-\x7E]+")  # Hebrew text in an error message is the page's data, not the code's


def clean_message(text: str) -> str:
    """A second line of defence after the app's own redaction: no emails, numbers, ids or Hebrew words."""
    text = " ".join(text.split())
    text = _UUID.sub("<id>", text)
    text = _EMAIL.sub("<email>", text)
    text = _DIGITS.sub("<n>", text)
    text = _NOT_LATIN.sub("<text>", text)
    return text[:300]


def page_pattern(page: str | None) -> str:
    """/customers/3f2…/edit → /customers/:id/edit, so the same error on two records is one item."""
    if not page:
        return ""
    return "/".join(":id" if _UUID.fullmatch(p) or p.isdigit() else p for p in page.split("/"))


@router.post("/errors", status_code=204)
def report_error(body: ErrorReportIn, ctx: Ctx = Depends(current_ctx)) -> Response:
    name = clean_message(body.name)[:80] or "Error"
    message = clean_message(body.message)
    page = page_pattern(body.page) or None
    fingerprint = hashlib.sha256(f"{name}\n{message}\n{page}".encode()).hexdigest()

    open_item = ctx.db.scalar(
        select(Feedback).where(Feedback.fingerprint == fingerprint, Feedback.status.not_in(CLOSED)).order_by(Feedback.number.desc()).limit(1)
    )
    if open_item:
        open_item.occurrences += 1
        open_item.updated_at = func.now()
        return Response(status_code=204)

    since = datetime.now(UTC) - timedelta(days=1)
    today = select(func.count()).select_from(Feedback).where(Feedback.kind == FeedbackKind.error, Feedback.created_at >= since)
    if ctx.db.scalar(today) >= ERRORS_PER_DAY:
        return Response(status_code=204)
    ctx.db.add(
        Feedback(
            organization_id=ctx.organization_id,
            number=next_number(ctx.db, ctx.organization_id, "feedback"),
            kind=FeedbackKind.error,
            body=f"{name}: {message}" if message else name,
            page=page,
            reporter_id=ctx.user.id,
            fingerprint=fingerprint,
        )
    )
    return Response(status_code=204)
