"""Payment requests and their reminders: the rules, without I/O (spec §5 "Collections and Reminders").

The same answers as the screens (apps/admin/src/data/api.ts: runReminderJob, toPaymentRequestRow,
sendPaymentReminder), checked against their export in tests/test_payments.py.

- A request's status is derived: cancelled and paused as stored; otherwise paid / partially paid from
  the *verified* payments; otherwise scheduled or sent. A recorded payment that is not verified yet
  does not count (spec §5: a screenshot of a transfer is not proof that money arrived).
- Reminders stop when the request is paid, paused or cancelled. Sending never changes the debt.
- When several reminders are due at once (the job did not run, a rule was just enabled), only the
  latest is sent, so a customer never gets "due in 3 days" after the due date. A rule dated before the
  request was issued, or before the last message sent, never applies.

Works on any objects with the model's attribute names (app/db/models.py), so it needs no database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

STOPPED = ("paid", "cancelled", "paused")
TEMPLATE_LANGUAGE_FALLBACK = "he"
SUBJECT = {"he": "דרישת תשלום מס׳ {number} · {company}", "en": "Payment request no. {number} · {company}"}


def paid_minor(payments: list[Any]) -> int:
    return sum(p.amount_minor for p in payments if p.status == "verified")


def pending_minor(payments: list[Any]) -> int:
    return sum(p.amount_minor for p in payments if p.status == "pending")


def status(request: Any, paid: int) -> str:
    if request.state in ("cancelled", "paused"):
        return str(request.state)
    if paid >= request.amount_minor:
        return "paid"
    if paid > 0:
        return "partially_paid"
    return str(request.state)  # scheduled or sent


def stops_reminders(status_: str, balance: int) -> bool:
    return status_ in STOPPED or balance <= 0


def rule_date(request: Any, rule: Any) -> date:
    anchor = request.issue_date if rule.anchor == "issue_date" else request.due_date
    return anchor + timedelta(days=rule.offset_days)


def rule_order(rule: Any) -> int:
    """The schedule's order on screen: the request itself first, then by days from the due date."""
    return (-1000 if rule.anchor == "issue_date" else 0) + rule.offset_days


def resolve_channel(customer: Any, wanted: str) -> str:
    """The rule's channel, or the customer's preferred one (a phone call means WhatsApp); WhatsApp when there is no email."""
    channel = ("email" if customer.preferred_channel == "email" else "whatsapp") if wanted == "preferred" else str(wanted)
    return "whatsapp" if channel == "email" and not customer.email else channel


def message_at(message: Any) -> datetime:
    """When a message went out, or was prepared if it has not."""
    return message.sent_at or message.created_at


@dataclass
class Due:
    rule: Any
    date: date


def pending_reminders(request: Any, rules: list[Any], messages: list[Any], tz: ZoneInfo) -> list[Due]:
    """Rules not yet used for this request, in date order. `rules` in schedule order; `messages` are the request's."""
    used = {m.rule_id for m in messages if m.rule_id}
    last = max((message_at(m).astimezone(tz).date() for m in messages), default=None)
    out = [Due(rule, rule_date(request, rule)) for rule in rules if rule.active and rule.id not in used]
    out = [d for d in out if d.date >= request.issue_date and (last is None or d.date > last)]
    return sorted(out, key=lambda d: d.date)  # stable: rules on the same day keep the schedule's order


def due_for_job(request: Any, status_: str, balance: int, rules: list[Any], messages: list[Any], on: date, tz: ZoneInfo) -> Due | None:
    """What the daily job sends for this request on `on`: the latest rule whose day has come, or nothing."""
    if stops_reminders(status_, balance) or request.issue_date > on:
        return None
    due = [d for d in pending_reminders(request, rules, messages, tz) if d.date <= on]
    return due[-1] if due else None


def next_reminder(request: Any, status_: str, balance: int, rules: list[Any], messages: list[Any], today: date, tz: ZoneInfo) -> Due | None:
    if stops_reminders(status_, balance):
        return None
    return next((d for d in pending_reminders(request, rules, messages, tz) if d.date >= today), None)


def overdue_days(status_: str, balance: int, due_date: date, today: date) -> int:
    """0 when not overdue. A paused request with a balance is still overdue: the pause only stops reminders."""
    if balance <= 0 or status_ == "cancelled":
        return 0
    return max(0, (today - due_date).days)


def manual_template(status_: str, due_date: date, today: date, rules: list[Any]) -> Any | None:
    """The template for a message sent by hand: the request itself if it was never sent; otherwise the
    reminder before the due date, or the overdue reminder after it. From the schedule's own rules."""
    by_day = sorted(rules, key=rule_order)
    if status_ == "scheduled":
        pick = [r for r in by_day if r.anchor == "issue_date"]
    elif due_date < today:
        pick = [r for r in by_day if r.anchor == "due_date" and r.offset_days > 0]
    else:
        pick = [r for r in reversed(by_day) if r.anchor == "due_date" and r.offset_days <= 0]
    chosen = next((r for r in pick if r.active), None) or next(iter(pick), None)
    return chosen.template_id if chosen else None


def message_language(template_body: dict[str, str], preferred: str) -> str:
    """The customer's language when the template has it; otherwise Hebrew, or the language it has."""
    for language in (preferred, TEMPLATE_LANGUAGE_FALLBACK, *template_body):
        if template_body.get(language):
            return language
    return preferred


def subject(number: int, company: str, language: str) -> str:
    return SUBJECT.get(language, SUBJECT["he"]).format(number=number, company=company)


def whatsapp_url(phone: str, text: str) -> str:
    """A chat with the text already filled in; the user presses send (no WhatsApp integration)."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    return f"https://wa.me/{digits}?text={quote(text, safe="!~*'()")}"  # as encodeURIComponent


def payment_problem(request_status: str, amount: int, balance: int, pending: int, paid_on: date, today: date) -> str | None:
    """Why a payment cannot be recorded against this request, or None. No credit balances yet (Phase 2)."""
    if request_status == "cancelled":
        return "request_cancelled"
    if paid_on > today:
        return "paid_on_in_future"
    if amount > balance - pending:
        return "more_than_balance"
    return None
