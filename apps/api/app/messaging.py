"""Payment requests, payments and the messages about them: reading an organization's picture, composing
a message from its template, the daily reminder job and email delivery. Rules: app/core/collections.py.

Email goes out through an outbox: the message is written as "queued" in the same transaction as the
change that caused it, and delivered after that transaction is committed — by the request that made it
(in the background, after the response) or by the job. A crash in between leaves it queued, never lost.
WhatsApp is not integrated: a WhatsApp message is "ready" until the user sends it by hand.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import audit, clock, views
from app.core import collections as rules
from app.core.forms import Forms
from app.core.templates import render
from app.db.models import (
    Customer,
    FormTemplate,
    MessageChannel,
    MessageStatus,
    Organization,
    OutgoingMessage,
    Payment,
    PaymentRequest,
    ReminderRule,
    RequestState,
)
from app.db.session import org_transaction, transaction
from app.integrations.email import Email, Sender, SendError, get_sender


@dataclass
class Collections:
    """An organization's payment requests with their payments and messages, and the reminder schedule."""

    requests: list[Any]
    rules: list[Any]  # in schedule order
    templates: dict[Any, Any]
    customers: dict[Any, Any]
    payments: dict[Any, list[Any]] = field(default_factory=dict)
    messages: dict[Any, list[Any]] = field(default_factory=dict)

    def paid(self, r: Any) -> int:
        return rules.paid_minor(self.payments.get(r.id, []))

    def pending(self, r: Any) -> int:
        return rules.pending_minor(self.payments.get(r.id, []))

    def balance(self, r: Any) -> int:
        return r.amount_minor - self.paid(r)

    def status(self, r: Any) -> str:
        return rules.status(r, self.paid(r))

    def messages_of(self, r: Any) -> list[Any]:
        return self.messages.setdefault(r.id, [])

    def paid_by_request(self) -> dict[Any, int]:
        return {r.id: self.paid(r) for r in self.requests}


def load(db: Session) -> Collections:
    """Row-level security limits every query to the organization of the transaction."""
    payments: dict[Any, list[Any]] = defaultdict(list)
    for p in db.scalars(select(Payment).order_by(Payment.created_at)):
        payments[p.payment_request_id].append(p)
    messages: dict[Any, list[Any]] = defaultdict(list)
    for m in db.scalars(select(OutgoingMessage).order_by(OutgoingMessage.created_at)):
        messages[m.payment_request_id].append(m)
    schedule = sorted(db.scalars(select(ReminderRule).order_by(ReminderRule.created_at)), key=rules.rule_order)
    return Collections(
        requests=list(db.scalars(select(PaymentRequest).order_by(PaymentRequest.number))),
        rules=schedule,
        templates={t.id: t for t in db.scalars(select(FormTemplate))},
        customers={c.id: c for c in db.scalars(select(Customer))},
        payments=dict(payments),
        messages=dict(messages),
    )


def forms(db: Session, organization_id: uuid.UUID, coll: Collections, *, reveal: bool = False) -> Forms:
    """The values for {{placeholders}}. A message to a customer never carries a full ID number."""
    m = views.load(db, organization_id)
    return Forms(
        maintenance=m,
        agreements=views.load_agreements(db, m),
        organization=db.get(Organization, organization_id),
        reveal=reveal,
        requests=coll.requests,
        paid=coll.paid_by_request(),
    )


def withdraw_ready(coll: Collections, request: Any) -> None:
    """A prepared WhatsApp message that should no longer be sent (paid, paused, cancelled, or replaced)."""
    for m in coll.messages_of(request):
        if m.status == MessageStatus.ready:
            m.status = MessageStatus.withdrawn


def compose(
    db: Session,
    coll: Collections,
    values: Forms,
    request: Any,
    template: Any,
    channel: str,
    *,
    rule_id: uuid.UUID | None,
    created_by: uuid.UUID | None,
    status: MessageStatus | None = None,
    at: datetime | None = None,
) -> OutgoingMessage:
    """The message as it goes out, kept word for word. Email: queued (sent after commit); WhatsApp: ready."""
    customer = coll.customers[request.customer_id]
    language = rules.message_language(template.body, str(customer.preferred_language))
    body = render(template.body.get(language, ""), "payment_request", values.values("payment_request", request.id, language)).text
    email = channel == MessageChannel.email
    status = status or (MessageStatus.queued if email else MessageStatus.ready)
    if status == MessageStatus.ready:
        withdraw_ready(coll, request)  # one message waiting at a time: the newest
    at = at or clock.now()
    message = OutgoingMessage(
        id=uuid.uuid4(),
        organization_id=request.organization_id,
        payment_request_id=request.id,
        customer_id=customer.id,
        rule_id=rule_id,
        template_id=template.id,
        channel=MessageChannel(channel),
        to=customer.email if email else customer.phone,
        subject=rules.subject(request.number, values.organization.name, language) if email else None,
        body=body,
        status=status,
        created_by=created_by,
        created_at=at,
        sent_at=at if status in (MessageStatus.sent, MessageStatus.delivered) else None,
        attempts=0,
    )
    db.add(message)
    coll.messages_of(request).append(message)
    if request.state == RequestState.scheduled:
        request.state = RequestState.sent
    db.flush()
    return message


def run_reminders(db: Session, organization_id: uuid.UUID, on: date) -> list[OutgoingMessage]:
    """The daily job for one organization: for each open request, the latest reminder whose day has come.

    Idempotent: a rule is used once per request (also a unique constraint), and two runs at the same
    moment wait for each other (a lock per organization).
    """
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('reminders:' || :org))"), {"org": str(organization_id)})
    coll = load(db)
    values = forms(db, organization_id, coll)
    made = []
    for r in coll.requests:
        due = rules.due_for_job(r, coll.status(r), coll.balance(r), coll.rules, coll.messages_of(r), on, clock.TIMEZONE)
        if due is None:
            continue
        channel = rules.resolve_channel(coll.customers[r.customer_id], due.rule.channel)
        made.append(compose(db, coll, values, r, coll.templates[due.rule.template_id], channel, rule_id=due.rule.id, created_by=None))
    if made:
        audit.record(db, organization_id=organization_id, actor_user_id=None, action="reminders.run", detail={"messages": len(made)})
    return made


def deliver(db: Session, organization_id: uuid.UUID, sender: Sender, message_ids: list[uuid.UUID] | None = None) -> tuple[int, int]:
    """Sends queued emails; returns (sent, failed). A failure is kept on the message as a code."""
    q = select(OutgoingMessage).where(OutgoingMessage.status == MessageStatus.queued, OutgoingMessage.channel == MessageChannel.email)
    if message_ids is not None:
        q = q.where(OutgoingMessage.id.in_(message_ids))
    org = db.get(Organization, organization_id)
    sent = failed = 0
    for m in db.scalars(q.order_by(OutgoingMessage.created_at).with_for_update(skip_locked=True)):
        m.attempts += 1
        try:
            sender.send(Email(message_id=m.id, to=m.to, subject=m.subject or "", body=m.body, from_name=org.name))
        except SendError as e:
            m.status, m.error = MessageStatus.failed, e.code
            failed += 1
        else:
            m.status, m.sent_at, m.error = MessageStatus.sent, clock.now(), None
            sent += 1
    db.flush()
    return sent, failed


def deliver_now(organization_id: uuid.UUID, message_ids: list[uuid.UUID]) -> None:
    """After a request's transaction is committed: send the emails it queued."""
    with org_transaction(organization_id) as db:
        deliver(db, organization_id, get_sender(), message_ids)


def organization_ids() -> list[uuid.UUID]:
    """Every organization, for the job: ids only (a database function; see migration 0005)."""
    with transaction() as db:
        return list(db.scalars(text("SELECT app_organization_ids()")))


def run_daily(on: date | None = None, sender: Sender | None = None) -> dict[uuid.UUID, tuple[int, int, int]]:
    """The worker's daily task: prepare the reminders of every organization, then send the emails.

    Each organization in its own transactions, as the API's role: row-level security applies.
    Returns, per organization, (messages prepared, emails sent, emails failed).
    """
    on = on or clock.today()
    sender = sender or get_sender()
    out = {}
    for org_id in organization_ids():
        with org_transaction(org_id) as db:
            prepared = len(run_reminders(db, org_id, on))
        with org_transaction(org_id) as db:
            sent, failed = deliver(db, org_id, sender)
        out[org_id] = (prepared, sent, failed)
    return out
