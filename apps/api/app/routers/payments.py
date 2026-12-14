"""Payment requests, payments, the messages sent about them and the reminder schedule (spec §5).

Requests are created by hand for now; the billing engine (Phase 2) will create them from agreements.
A request's amount never changes: a wrong one is cancelled and made again. A payment is recorded by an
employee and counts only once verified. Every financial change goes to the audit log, with field
names and amounts' ids only. Rules: app/core/collections.py; messages and the job: app/messaging.py.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select

from app import clock, invoicing, messaging, views
from app.auth.deps import Ctx, require
from app.core import collections as rules
from app.db.models import (
    Customer,
    FormContext,
    FormTemplate,
    MessageChannel,
    MessageStatus,
    OutgoingMessage,
    Payment,
    PaymentRequest,
    PaymentStatus,
    Property,
    ReminderRule,
    RequestState,
    TemplateKind,
)
from app.numbering import next_number
from app.permissions import Permission
from app.routers.common import apply, changes, get_or_404, record
from app.schemas import (
    CancelIn,
    MessageOut,
    NextReminder,
    PauseIn,
    PaymentIn,
    PaymentOut,
    PaymentRequestIn,
    PaymentRequestRow,
    PaymentToVerify,
    ReadyMessage,
    RejectIn,
    ReminderRuleIn,
    ReminderRuleOut,
    ReminderRuleUpdate,
    SendIn,
)

router = APIRouter(tags=["payments"])

READ = require(Permission.payments_read)
WRITE = require(Permission.payments_write)
VERIFY = require(Permission.payments_verify)


# ---------- reading ----------


def message_out(m: Any) -> MessageOut:
    url = rules.whatsapp_url(m.to, m.body) if m.status == MessageStatus.ready else None
    names = ("id", "payment_request_id", "customer_id", "rule_id", "template_id", "channel", "to", "subject", "body", "status", "error")
    fields = {k: getattr(m, k) for k in names}
    return MessageOut.model_validate({**fields, "at": rules.message_at(m), "whatsapp_url": url})


def _row(coll: messaging.Collections, r: Any, properties: dict[Any, Any]) -> PaymentRequestRow:
    today = clock.today()
    status, balance = coll.status(r), coll.balance(r)
    customer = coll.customers[r.customer_id]
    messages = sorted(coll.messages_of(r), key=rules.message_at, reverse=True)
    nxt = rules.next_reminder(r, status, balance, coll.rules, coll.messages_of(r), today, clock.TIMEZONE)
    fields = {k: getattr(r, k) for k in ("id", "number", "description", "amount_minor", "currency", "issue_date", "due_date")}
    return PaymentRequestRow.model_validate(
        {
            **fields,
            **{k: getattr(r, k) for k in ("paused_reason", "review_date", "cancelled_reason")},
            "customer": views.customer(customer),
            "property": views.prop(properties[r.property_id]) if r.property_id else None,
            "paid_minor": coll.paid(r),
            "pending_minor": coll.pending(r),
            "balance_minor": balance,
            "status": status,
            "overdue_days": rules.overdue_days(status, balance, r.due_date, today),
            "next_reminder": nxt
            and NextReminder(
                date=nxt.date,
                channel=MessageChannel(rules.resolve_channel(customer, nxt.rule.channel)),
                template_name=coll.templates[nxt.rule.template_id].name,
            ),
            "messages": [message_out(m) for m in messages],
            "ready": next((message_out(m) for m in messages if m.status == MessageStatus.ready), None),
            "payments": [PaymentOut.model_validate(p) for p in sorted(coll.payments.get(r.id, []), key=lambda p: p.created_at, reverse=True)],
        }
    )


def _properties(ctx: Ctx) -> dict[Any, Any]:
    return {p.id: p for p in ctx.db.scalars(select(Property))}


def _detail(ctx: Ctx, request_id: uuid.UUID) -> PaymentRequestRow:
    ctx.db.flush()
    coll = messaging.load(ctx.db)
    r = next(x for x in coll.requests if x.id == request_id)
    return _row(coll, r, _properties(ctx))


@router.get("/api/payment-requests")
def list_requests(
    status: Literal["open", "overdue", "all"] = "all",
    customer_id: uuid.UUID | None = None,
    ctx: Ctx = Depends(READ),
) -> list[PaymentRequestRow]:
    """Most overdue first, then by due date. open: a balance and not cancelled; overdue: past due with a balance."""
    coll, props = messaging.load(ctx.db), _properties(ctx)
    rows = [_row(coll, r, props) for r in coll.requests if not customer_id or r.customer_id == customer_id]
    if status == "open":
        rows = [r for r in rows if r.balance_minor > 0 and r.status != "cancelled"]
    elif status == "overdue":
        rows = [r for r in rows if r.overdue_days > 0]
    return sorted(rows, key=lambda r: (-r.overdue_days, r.due_date))


@router.get("/api/payment-requests/{request_id}")
def get_request(request_id: uuid.UUID, ctx: Ctx = Depends(READ)) -> PaymentRequestRow:
    get_or_404(ctx, PaymentRequest, request_id)
    return _detail(ctx, request_id)


# ---------- the request's life ----------


@router.post("/api/payment-requests", status_code=201)
def create_request(body: PaymentRequestIn, ctx: Ctx = Depends(WRITE)) -> PaymentRequestRow:
    get_or_404(ctx, Customer, body.customer_id, "unknown_customer", 422)
    if body.property_id:
        get_or_404(ctx, Property, body.property_id, "unknown_property", 422)
    issue_date = body.issue_date or clock.today()
    if body.due_date < issue_date:
        raise HTTPException(422, "due_before_issue")
    r = PaymentRequest(
        organization_id=ctx.organization_id,
        number=next_number(ctx.db, ctx.organization_id, "payment_request", first=1001),
        customer_id=body.customer_id,
        property_id=body.property_id,
        description=body.description,
        amount_minor=body.amount_minor,
        currency="ILS",  # per organization (organizations.currency) when a second currency exists
        issue_date=issue_date,
        due_date=body.due_date,
        state=RequestState.scheduled,
    )
    ctx.db.add(r)
    ctx.db.flush()
    record(ctx, "payment_request.create", "payment_request", r.id)
    return _detail(ctx, r.id)


def _load_one(ctx: Ctx, request_id: uuid.UUID) -> tuple[messaging.Collections, Any]:
    get_or_404(ctx, PaymentRequest, request_id)
    coll = messaging.load(ctx.db)
    return coll, next(x for x in coll.requests if x.id == request_id)


@router.post("/api/payment-requests/{request_id}/pause")
def pause_request(request_id: uuid.UUID, body: PauseIn, ctx: Ctx = Depends(WRITE)) -> PaymentRequestRow:
    """A dispute: reminders stop until resumed. The debt stays, and still shows as overdue."""
    coll, r = _load_one(ctx, request_id)
    if coll.status(r) not in ("scheduled", "sent", "partially_paid"):
        raise HTTPException(409, "cannot_pause")
    r.state, r.paused_reason, r.review_date = RequestState.paused, body.reason, body.review_date
    messaging.withdraw_ready(coll, r)
    record(ctx, "payment_request.pause", "payment_request", r.id, ["state", "paused_reason", "review_date"])
    return _detail(ctx, r.id)


@router.post("/api/payment-requests/{request_id}/resume")
def resume_request(request_id: uuid.UUID, ctx: Ctx = Depends(WRITE)) -> PaymentRequestRow:
    """Reminders continue with the next one due; those missed while paused are not sent late."""
    coll, r = _load_one(ctx, request_id)
    if r.state != RequestState.paused:
        raise HTTPException(409, "not_paused")
    r.state = RequestState.sent if coll.messages_of(r) else RequestState.scheduled
    r.paused_reason = r.review_date = None
    record(ctx, "payment_request.resume", "payment_request", r.id, ["state"])
    return _detail(ctx, r.id)


@router.post("/api/payment-requests/{request_id}/cancel")
def cancel_request(request_id: uuid.UUID, body: CancelIn, ctx: Ctx = Depends(WRITE)) -> PaymentRequestRow:
    """Only a request with no payments recorded: money already received needs a correcting entry (Phase 2)."""
    coll, r = _load_one(ctx, request_id)
    if r.state == RequestState.cancelled:
        raise HTTPException(409, "already_cancelled")
    if any(p.status != PaymentStatus.rejected for p in coll.payments.get(r.id, [])):
        raise HTTPException(409, "has_payments")
    r.state, r.cancelled_reason, r.paused_reason, r.review_date = RequestState.cancelled, body.reason, None, None
    messaging.withdraw_ready(coll, r)
    record(ctx, "payment_request.cancel", "payment_request", r.id, ["state", "cancelled_reason"])
    return _detail(ctx, r.id)


# ---------- messages ----------


@router.post("/api/payment-requests/{request_id}/send", status_code=201)
def send_now(request_id: uuid.UUID, body: SendIn, background: BackgroundTasks, ctx: Ctx = Depends(WRITE)) -> MessageOut:
    """Sends a message now, outside the schedule: the request itself if never sent, otherwise the matching
    reminder. Email is sent by the system right after this call; WhatsApp is prepared to send by hand."""
    coll, r = _load_one(ctx, request_id)
    status = coll.status(r)
    if rules.stops_reminders(status, coll.balance(r)):
        raise HTTPException(409, "reminders_stopped")
    template_id = body.template_id or rules.manual_template(status, r.due_date, clock.today(), coll.rules)
    template = coll.templates.get(template_id)
    if template is None or template.context != FormContext.payment_request or template.kind != TemplateKind.message:
        raise HTTPException(422, "unknown_template" if body.template_id else "no_template")
    customer = coll.customers[r.customer_id]
    channel = body.channel or rules.resolve_channel(customer, "preferred")
    if channel == MessageChannel.email and not customer.email:
        raise HTTPException(422, "customer_has_no_email")
    values = messaging.forms(ctx.db, ctx.organization_id, coll)
    m = messaging.compose(ctx.db, coll, values, r, template, channel, rule_id=None, created_by=ctx.user.id)
    record(ctx, "message.create", "payment_request", r.id, [str(channel)])
    if m.status == MessageStatus.queued:
        background.add_task(messaging.deliver_now, ctx.organization_id, [m.id])
    return message_out(m)


@router.get("/api/messages/ready")
def ready_messages(ctx: Ctx = Depends(READ)) -> list[ReadyMessage]:
    """WhatsApp messages waiting to be sent by hand, oldest first ("Needs attention")."""
    coll = messaging.load(ctx.db)
    numbers = {r.id: r.number for r in coll.requests}
    rows = sorted((m for ms in coll.messages.values() for m in ms if m.status == MessageStatus.ready), key=lambda m: m.created_at)
    out = []
    for m in rows:
        extra = {"request_number": numbers[m.payment_request_id], "customer": views.customer(coll.customers[m.customer_id])}
        out.append(ReadyMessage.model_validate({**message_out(m).model_dump(), **extra}))
    return out


@router.post("/api/messages/{message_id}/sent")
def mark_sent(message_id: uuid.UUID, ctx: Ctx = Depends(WRITE)) -> MessageOut:
    """The user sent a prepared WhatsApp message from the pre-filled chat."""
    m = get_or_404(ctx, OutgoingMessage, message_id)
    if m.status != MessageStatus.ready:
        raise HTTPException(409, "not_ready")
    m.status, m.sent_at = MessageStatus.sent, clock.now()
    ctx.db.flush()
    record(ctx, "message.sent", "outgoing_message", m.id)
    return message_out(m)


# ---------- payments ----------


@router.post("/api/payment-requests/{request_id}/payments", status_code=201)
def record_payment(request_id: uuid.UUID, body: PaymentIn, ctx: Ctx = Depends(WRITE)) -> PaymentRequestRow:
    """A transfer the customer made, as an employee saw it. It counts once verified."""
    coll, r = _load_one(ctx, request_id)
    problem = rules.payment_problem(coll.status(r), body.amount_minor, coll.balance(r), coll.pending(r), body.paid_on, clock.today())
    if problem:
        raise HTTPException(409 if problem == "request_cancelled" else 422, problem)
    p = Payment(
        organization_id=ctx.organization_id,
        payment_request_id=r.id,
        amount_minor=body.amount_minor,
        paid_on=body.paid_on,
        method=body.method,
        note=body.note,
        recorded_by=ctx.user.id,
        status=PaymentStatus.pending,
    )
    ctx.db.add(p)
    ctx.db.flush()
    record(ctx, "payment.record", "payment", p.id)
    return _detail(ctx, r.id)


@router.get("/api/payments/pending")
def pending_payments(ctx: Ctx = Depends(READ)) -> list[PaymentToVerify]:
    """Recorded payments waiting for verification, oldest first ("Needs attention")."""
    coll = messaging.load(ctx.db)
    by_id = {r.id: r for r in coll.requests}
    rows = sorted((p for ps in coll.payments.values() for p in ps if p.status == PaymentStatus.pending), key=lambda p: p.created_at)
    out = []
    for p in rows:
        r = by_id[p.payment_request_id]
        out.append(
            PaymentToVerify.model_validate(
                {**PaymentOut.model_validate(p).model_dump(), "request_number": r.number, "customer": views.customer(coll.customers[r.customer_id])}
            )
        )
    return out


def _decide(ctx: Ctx, payment_id: uuid.UUID) -> tuple[messaging.Collections, Any, Any]:
    p = get_or_404(ctx, Payment, payment_id)
    if p.status != PaymentStatus.pending:
        raise HTTPException(409, "already_decided")
    coll, r = _load_one(ctx, p.payment_request_id)
    return coll, r, next(x for x in coll.payments[r.id] if x.id == p.id)


@router.post("/api/payments/{payment_id}/verify")
def verify_payment(payment_id: uuid.UUID, background: BackgroundTasks, ctx: Ctx = Depends(VERIFY)) -> PaymentRequestRow:
    """The money is in the account. Paid in full: reminders stop, and a WhatsApp message waiting is withdrawn.
    With Green Invoice connected (and "issue on verify" on), its document is issued after the commit."""
    coll, r, p = _decide(ctx, payment_id)
    if p.amount_minor > coll.balance(r):
        raise HTTPException(409, "more_than_balance")
    p.status, p.decided_by, p.decided_at = PaymentStatus.verified, ctx.user.id, clock.now()
    if coll.balance(r) <= 0:
        messaging.withdraw_ready(coll, r)
    record(ctx, "payment.verify", "payment", p.id)
    if invoicing.is_connected(ctx.db):
        background.add_task(invoicing.issue_quietly, ctx.organization_id, p.id, ctx.user.id)
    return _detail(ctx, r.id)


@router.post("/api/payments/{payment_id}/reject")
def reject_payment(payment_id: uuid.UUID, body: RejectIn, ctx: Ctx = Depends(VERIFY)) -> PaymentRequestRow:
    """Not found in the account, or recorded wrongly: kept, with the reason, and never counted."""
    _, r, p = _decide(ctx, payment_id)
    p.status, p.decided_by, p.decided_at, p.rejected_reason = PaymentStatus.rejected, ctx.user.id, clock.now(), body.reason
    record(ctx, "payment.reject", "payment", p.id)
    return _detail(ctx, r.id)


# ---------- the reminder schedule ----------


def _rule_out(rule: ReminderRule, templates: dict[Any, Any]) -> ReminderRuleOut:
    fields = {k: getattr(rule, k) for k in ("id", "anchor", "offset_days", "channel", "template_id", "active")}
    return ReminderRuleOut.model_validate({**fields, "template_name": templates[rule.template_id].name})


def _templates(ctx: Ctx) -> dict[Any, Any]:
    return {t.id: t for t in ctx.db.scalars(select(FormTemplate))}


def _check_rule_template(templates: dict[Any, Any], template_id: uuid.UUID) -> None:
    t = templates.get(template_id)
    if t is None or t.context != FormContext.payment_request or t.kind != TemplateKind.message:
        raise HTTPException(422, "unknown_template")


@router.get("/api/reminder-rules")
def list_rules(ctx: Ctx = Depends(READ)) -> list[ReminderRuleOut]:
    """In schedule order: the request itself first, then by days from the due date."""
    templates = _templates(ctx)
    rows = sorted(ctx.db.scalars(select(ReminderRule).order_by(ReminderRule.created_at)), key=rules.rule_order)
    return [_rule_out(r, templates) for r in rows]


@router.post("/api/reminder-rules", status_code=201)
def create_rule(body: ReminderRuleIn, ctx: Ctx = Depends(WRITE)) -> ReminderRuleOut:
    templates = _templates(ctx)
    _check_rule_template(templates, body.template_id)
    rule = ReminderRule(organization_id=ctx.organization_id, **body.model_dump())
    ctx.db.add(rule)
    ctx.db.flush()
    record(ctx, "reminder_rule.create", "reminder_rule", rule.id)
    return _rule_out(rule, templates)


@router.patch("/api/reminder-rules/{rule_id}")
def update_rule(rule_id: uuid.UUID, body: ReminderRuleUpdate, ctx: Ctx = Depends(WRITE)) -> ReminderRuleOut:
    """A change applies from the next run of the job; messages already sent stay as they were."""
    rule = get_or_404(ctx, ReminderRule, rule_id)
    data = changes(body)
    for required in data:
        if data[required] is None:
            raise HTTPException(422, f"{required}_required")
    templates = _templates(ctx)
    if "template_id" in data:
        _check_rule_template(templates, data["template_id"])
    changed = apply(rule, data)
    if changed:
        ctx.db.flush()
        record(ctx, "reminder_rule.update", "reminder_rule", rule.id, changed)
    return _rule_out(rule, templates)
