"""Payment requests, reminders, messages and payments (spec §5): the same answers as the screens on the
sample data (apps/admin/src/data/payments-export.test.ts), then the API's own rules — payments count
once verified, reminders stop when paid, paused or cancelled, the job is idempotent, roles, and the
database refusing to change an amount. All data is invented."""

from datetime import UTC, date, datetime, time, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import clock, messaging
from app.db.models import AuditEvent, Role
from app.db.session import org_transaction, owner_engine
from app.integrations.email import memory_sender
from tests.conftest import CUSTOMER
from tests.screens import expected, without_empty

SCREENS = expected("payments")
TODAY = date(2026, 11, 5)  # the sample's day


@pytest.fixture(autouse=True)
def outbox():
    sender = memory_sender()
    sender.sent.clear()
    sender.fail_with = None
    yield sender
    sender.sent.clear()
    sender.fail_with = None


def _sid(demo, value):
    return demo.sid(value) if value else None


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value)


# ---------- the same answers as the screens ----------


def test_requests_match_the_screens(demo):
    rows = {demo.sid(r["id"]): r for r in demo.get("/api/payment-requests")}
    assert set(rows) == set(SCREENS["rows"])
    for sid, want in SCREENS["rows"].items():
        got = rows[sid]
        assert got["status"] == want["status"], sid
        assert (got["paidMinor"], got["balanceMinor"], got["overdueDays"]) == (want["paidMinor"], want["balanceMinor"], want["overdueDays"]), sid
        assert got["nextReminder"] == want["nextReminder"], sid
        messages = [
            {"ruleId": _sid(demo, m["ruleId"]), "channel": m["channel"], "to": m["to"], "body": m["body"], "status": m["status"], "at": _at(m["at"])}
            for m in got["messages"]
        ]
        assert messages == [{**m, "at": _at(m["at"])} for m in want["messages"]], sid
        ready = None if got["ready"] is None else [m["id"] for m in got["messages"]].index(got["ready"]["id"])
        assert ready == want["ready"], sid


def test_list_order_and_filters_match_the_screens(demo):
    for status, want in SCREENS["order"].items():
        assert [demo.sid(r["id"]) for r in demo.get("/api/payment-requests", {"status": status})] == want, status
    c6 = demo.get("/api/payment-requests", {"customer_id": demo.id("c6")})
    assert [demo.sid(r["id"]) for r in c6] == ["rq6", "rq7"]


def test_reminder_schedule_matches_the_screens(demo):
    rules = demo.get("/api/reminder-rules")
    assert [demo.sid(r["id"]) for r in rules] == SCREENS["rules"]
    assert rules[0]["templateName"] == "דרישת תשלום"


def test_form_records_and_values_match_the_screens(demo):
    records = [{"id": demo.sid(r["id"]), "label": r["label"]} for r in demo.get("/api/forms/records", {"context": "payment_request"})]
    assert sorted(records, key=lambda r: r["id"]) == sorted(SCREENS["records"], key=lambda r: r["id"])
    for sid, by_locale in SCREENS["values"].items():
        for locale, values in by_locale.items():
            got = demo.get("/api/forms/values", {"context": "payment_request", "recordId": demo.id(sid), "locale": locale})
            assert without_empty(got) == values, (sid, locale)


def test_the_daily_job_on_the_next_days_matches_the_screens(demo, monkeypatch):
    got = []
    for n in range(1, 21):
        day = TODAY + timedelta(days=n)
        monkeypatch.setattr(clock, "now", lambda day=day: datetime.combine(day, time(6), UTC))
        with org_transaction(demo.organization_id) as db:
            for m in messaging.run_reminders(db, demo.organization_id, day):
                got.append(
                    {
                        "day": day.isoformat(),
                        "requestId": demo.sid(str(m.payment_request_id)),
                        "ruleId": demo.sid(str(m.rule_id)),
                        "channel": m.channel,
                        "body": m.body,
                    }
                )
        with org_transaction(demo.organization_id) as db:  # a second run the same day adds nothing
            assert messaging.run_reminders(db, demo.organization_id, day) == []
    assert got == SCREENS["job"]


def test_sending_by_hand_matches_the_screens(demo, outbox):
    for sid, want in SCREENS["manual"].items():
        r = demo.client.post(f"/api/payment-requests/{demo.id(sid)}/send", json={})
        if "error" in want:
            assert (r.status_code, r.json()["detail"]) == (409, want["error"]), sid
            continue
        assert r.status_code == 201, (sid, r.text)
        m = r.json()
        assert (m["channel"], m["body"]) == (want["channel"], want["body"]), sid
        if m["channel"] == "email":
            # Queued in the request's transaction, sent right after it (the screens show it as sent).
            assert m["status"] == "queued" and m["subject"] == "דרישת תשלום מס׳ 2202 · עוגן ניהול נכסים"
            detail = demo.get(f"/api/payment-requests/{demo.id(sid)}")
            assert next(x for x in detail["messages"] if x["id"] == m["id"])["status"] == want["status"] == "sent"
            assert [e.body for e in outbox.sent] == [want["body"]]
        else:
            assert m["status"] == want["status"] == "ready"
            assert m["whatsappUrl"].startswith(f"https://wa.me/{m['to'].lstrip('+')}?text=")


# ---------- the request's life ----------


def _new_request(demo, **values):
    body = {"customerId": demo.id("c5"), "description": "Management fee – example", "amountMinor": 50000, "dueDate": "2026-11-15", **values}
    r = demo.client.post("/api/payment-requests", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_a_request_by_hand(demo):
    r = _new_request(demo, propertyId=demo.id("p5"))
    assert (r["number"], r["status"], r["issueDate"], r["balanceMinor"]) == (2206, "scheduled", "2026-11-05", 50000)
    assert r["nextReminder"] == {"date": "2026-11-05", "channel": "whatsapp", "templateName": "דרישת תשלום"}
    assert demo.sid(r["property"]["id"]) == "p5"
    bad = [
        ({"amountMinor": 0}, 422),
        ({"amountMinor": 100_000_001}, 422),
        ({"description": " "}, 422),
        ({"issueDate": "2026-11-20"}, 422),  # due before issue
        ({"customerId": demo.id("p1")}, 422),
    ]
    for change, code in bad:
        assert demo.client.post("/api/payment-requests", json={**_body(demo), **change}).status_code == code, change
    assert demo.client.post("/api/payment-requests", json={**_body(demo), "issueDate": "2026-11-20"}).json()["detail"] == "due_before_issue"


def _body(demo):
    return {"customerId": demo.id("c5"), "description": "Management fee – example", "amountMinor": 50000, "dueDate": "2026-11-15"}


def test_the_job_sends_a_new_request_on_its_issue_date(demo, outbox):
    c2 = _new_request(demo, customerId=demo.id("c2"))  # prefers email
    prepared = messaging.run_daily(TODAY, outbox)[demo.organization_id]
    assert prepared == (1, 1, 0)  # only the new request had something due today
    r = demo.get(f"/api/payment-requests/{c2['id']}")
    assert r["status"] == "sent" and r["messages"][0]["status"] == "sent" and r["messages"][0]["channel"] == "email"
    assert outbox.sent[0].to == "merav@example.com" and "2206" in outbox.sent[0].body
    assert messaging.run_daily(TODAY, outbox)[demo.organization_id] == (0, 0, 0)  # idempotent


def test_a_failed_email_is_kept_with_a_code(demo, outbox):
    outbox.fail_with = "email_not_configured"
    c2 = _new_request(demo, customerId=demo.id("c2"))
    assert messaging.run_daily(TODAY, outbox)[demo.organization_id] == (1, 0, 1)
    m = demo.get(f"/api/payment-requests/{c2['id']}")["messages"][0]
    assert (m["status"], m["error"]) == ("failed", "email_not_configured")


def test_pause_resume_and_cancel(demo):
    rq4 = demo.id("rq4")
    assert demo.get(f"/api/payment-requests/{rq4}")["ready"] is not None  # today's WhatsApp reminder, waiting
    r = demo.client.post(f"/api/payment-requests/{rq4}/pause", json={"reason": "Disputed – checking with the contractor", "reviewDate": "2026-11-20"})
    paused = r.json()
    assert (paused["status"], paused["reviewDate"], paused["nextReminder"], paused["ready"]) == ("paused", "2026-11-20", None, None)
    assert paused["messages"][0]["status"] == "withdrawn"  # never sent after the pause
    assert demo.client.post(f"/api/payment-requests/{rq4}/send", json={}).json()["detail"] == "reminders_stopped"
    assert demo.client.post(f"/api/payment-requests/{rq4}/pause", json={"reason": "again"}).status_code == 409

    resumed = demo.client.post(f"/api/payment-requests/{rq4}/resume").json()
    assert resumed["status"] == "sent" and resumed["pausedReason"] is None and resumed["reviewDate"] is None
    assert resumed["nextReminder"]["date"] == "2026-11-08"  # on the due date
    assert demo.client.post(f"/api/payment-requests/{rq4}/resume").json()["detail"] == "not_paused"

    # A paused request with a balance is still overdue: the pause only stops reminders.
    rq1 = demo.id("rq1")
    assert demo.client.post(f"/api/payment-requests/{rq1}/pause", json={"reason": "Disputed"}).json()["overdueDays"] == 2

    cancelled = demo.client.post(f"/api/payment-requests/{rq4}/cancel", json={"reason": "Issued twice"}).json()
    assert (cancelled["status"], cancelled["overdueDays"], cancelled["cancelledReason"]) == ("cancelled", 0, "Issued twice")
    assert demo.client.post(f"/api/payment-requests/{rq4}/cancel", json={"reason": "x"}).status_code == 409
    assert rq4 not in [r["id"] for r in demo.get("/api/payment-requests", {"status": "open"})]
    r = demo.client.post(f"/api/payment-requests/{rq4}/payments", json={"amountMinor": 100, "paidOn": "2026-11-05"})
    assert (r.status_code, r.json()["detail"]) == (409, "request_cancelled")
    # A request with money already received is not cancelled: that needs a correcting entry.
    assert demo.client.post(f"/api/payment-requests/{demo.id('rq2')}/cancel", json={"reason": "x"}).json()["detail"] == "has_payments"


def test_a_payment_counts_once_verified_and_paying_in_full_stops_reminders(demo):
    rq4 = demo.id("rq4")
    r = demo.client.post(f"/api/payment-requests/{rq4}/payments", json={"amountMinor": 200000, "paidOn": "2026-11-04", "note": "Transfer screenshot"})
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["status"], row["paidMinor"], row["pendingMinor"], row["balanceMinor"]) == ("sent", 0, 200000, 200000)
    payment = row["payments"][0]
    assert payment["status"] == "pending"
    # Nothing more can be recorded beyond the balance, counting what waits for verification.
    assert (
        demo.client.post(f"/api/payment-requests/{rq4}/payments", json={"amountMinor": 1, "paidOn": "2026-11-04"}).json()["detail"]
        == "more_than_balance"
    )
    assert demo.client.post(f"/api/payment-requests/{rq4}/payments", json={"amountMinor": 1, "paidOn": "2026-11-06"}).status_code == 422
    pending = demo.get("/api/payments/pending")
    assert [(p["id"], p["requestNumber"]) for p in pending] == [(payment["id"], 2204)]

    verified = demo.client.post(f"/api/payments/{payment['id']}/verify").json()
    assert (verified["status"], verified["balanceMinor"], verified["overdueDays"], verified["nextReminder"]) == ("paid", 0, 0, None)
    assert verified["ready"] is None and verified["messages"][0]["status"] == "withdrawn"
    assert demo.client.post(f"/api/payments/{payment['id']}/verify").json()["detail"] == "already_decided"
    assert demo.get("/api/payments/pending") == []
    with org_transaction(demo.organization_id) as db:
        later = messaging.run_reminders(db, demo.organization_id, TODAY + timedelta(days=5))
        assert later and rq4 not in [str(m.payment_request_id) for m in later]  # no due-date reminder for rq4


def test_a_rejected_payment_is_kept_and_never_counted(demo):
    rq2 = demo.id("rq2")  # 620 owed, 200 paid
    row = demo.client.post(f"/api/payment-requests/{rq2}/payments", json={"amountMinor": 42000, "paidOn": "2026-11-05"}).json()
    payment = row["payments"][0]
    assert demo.client.post(f"/api/payments/{payment['id']}/reject", json={"reason": " "}).status_code == 422
    rejected = demo.client.post(f"/api/payments/{payment['id']}/reject", json={"reason": "Not in the account"}).json()
    assert (rejected["status"], rejected["paidMinor"], rejected["pendingMinor"]) == ("partially_paid", 20000, 0)
    assert rejected["payments"][0]["rejectedReason"] == "Not in the account"
    partly = demo.client.post(f"/api/payment-requests/{rq2}/payments", json={"amountMinor": 10000, "paidOn": "2026-11-05"}).json()
    verified = demo.client.post(f"/api/payments/{partly['payments'][0]['id']}/verify").json()
    assert (verified["status"], verified["balanceMinor"]) == ("partially_paid", 32000)


def test_marking_a_whatsapp_message_sent(demo):
    ready = demo.get("/api/messages/ready")
    assert [(m["requestNumber"], m["channel"]) for m in ready] == [(2204, "whatsapp")]
    m = demo.client.post(f"/api/messages/{ready[0]['id']}/sent").json()
    assert m["status"] == "sent" and m["whatsappUrl"] is None
    assert demo.client.post(f"/api/messages/{ready[0]['id']}/sent").json()["detail"] == "not_ready"
    assert demo.get("/api/messages/ready") == []


def test_sending_by_email_needs_an_address(demo):
    r = demo.client.post(f"/api/payment-requests/{demo.id('rq5')}/send", json={"channel": "email"})
    assert (r.status_code, r.json()["detail"]) == (422, "customer_has_no_email")
    r = demo.client.post(f"/api/payment-requests/{demo.id('rq5')}/send", json={"templateId": demo.id("ft1")})
    assert (r.status_code, r.json()["detail"]) == (422, "unknown_template")  # a document, not a payment message


def test_editing_the_schedule(demo):
    r2 = demo.id("r2")
    changed = demo.client.patch(f"/api/reminder-rules/{r2}", json={"offsetDays": -5, "active": False}).json()
    assert (changed["offsetDays"], changed["active"]) == (-5, False)
    assert demo.client.patch(f"/api/reminder-rules/{r2}", json={"templateId": demo.id("ft1")}).json()["detail"] == "unknown_template"
    assert demo.client.patch(f"/api/reminder-rules/{r2}", json={"active": None}).status_code == 422
    assert demo.client.patch(f"/api/reminder-rules/{r2}", json={"offsetDays": 500}).status_code == 422
    new = demo.client.post("/api/reminder-rules", json={"anchor": "due_date", "offsetDays": 30, "channel": "email", "templateId": demo.id("mt3")})
    assert new.status_code == 201 and new.json()["templateName"] == "תזכורת על תשלום באיחור"
    assert [demo.sid(r["id"]) if r["id"] != new.json()["id"] else "new" for r in demo.get("/api/reminder-rules")] == [
        "r1",
        "r2",
        "r3",
        "r4",
        "r5",
        "new",
    ]


# ---------- roles, audit, the database's own rules ----------


def test_roles(demo, make_person):
    rq1 = demo.id("rq1")
    for role in (Role.property_manager, Role.operations):
        client = make_person(demo.organization_id, role).sign_in()
        assert client.get("/api/payment-requests").status_code == 403, role
        assert client.get("/api/forms/records", params={"context": "payment_request"}).status_code == 403, role
    accountant = make_person(demo.organization_id, Role.accountant).sign_in()
    assert accountant.get("/api/payment-requests").status_code == 200
    assert accountant.post(f"/api/payment-requests/{rq1}/payments", json={"amountMinor": 100, "paidOn": "2026-11-05"}).status_code == 403
    assert accountant.post(f"/api/payment-requests/{rq1}/send", json={}).status_code == 403
    finance = make_person(demo.organization_id, Role.finance).sign_in()
    row = finance.post(f"/api/payment-requests/{rq1}/payments", json={"amountMinor": 100, "paidOn": "2026-11-05"}).json()
    assert finance.post(f"/api/payments/{row['payments'][0]['id']}/verify").status_code == 200


def test_financial_changes_are_in_the_audit_log_without_amounts_or_names(demo):
    rq1 = demo.id("rq1")
    row = demo.client.post(
        f"/api/payment-requests/{rq1}/payments", json={"amountMinor": 5000, "paidOn": "2026-11-05", "note": "Dana Example paid"}
    ).json()
    demo.client.post(f"/api/payments/{row['payments'][0]['id']}/verify")
    demo.client.post(f"/api/payment-requests/{rq1}/pause", json={"reason": "Dana Example disputes it"})
    with Session(owner_engine()) as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.organization_id == demo.organization_id).order_by(AuditEvent.at)).all()
    actions = [e.action for e in events]
    assert {"payment.record", "payment.verify", "payment_request.pause"} <= set(actions)
    assert "Dana" not in str([e.detail for e in events]) and "5000" not in str([e.detail for e in events])


def test_the_database_never_lets_an_amount_or_a_message_change(demo):
    row = demo.client.post(f"/api/payment-requests/{demo.id('rq1')}/payments", json={"amountMinor": 5000, "paidOn": "2026-11-05"}).json()
    for statement in (
        "UPDATE payments SET amount_minor = 1",
        "DELETE FROM payments",
        "UPDATE outgoing_messages SET body = 'x'",
        "DELETE FROM outgoing_messages",
    ):
        with pytest.raises(DBAPIError, match="permission denied"), org_transaction(demo.organization_id) as db:
            db.execute(text(statement))
    with org_transaction(demo.organization_id) as db:  # the verification columns may change
        assert db.execute(text("UPDATE payments SET status = 'pending' WHERE id = :id"), {"id": row["payments"][0]["id"]}).rowcount == 1


def test_the_job_visits_every_organization_and_only_its_rows(demo, make_org, make_person, outbox):
    other_org = make_org("Other")
    other = make_person(other_org).sign_in()
    customer = other.post("/api/customers", json={**CUSTOMER, "preferredChannel": "email"}).json()
    other.post(
        "/api/form-templates", json={"name": "Request", "context": "payment_request", "kind": "message", "body": {"en": "Pay {{request.amount}}"}}
    )
    template = other.get("/api/form-templates").json()[0]
    other.post("/api/reminder-rules", json={"anchor": "issue_date", "offsetDays": 0, "channel": "preferred", "templateId": template["id"]})
    other.post("/api/payment-requests", json={"customerId": customer["id"], "description": "Fee", "amountMinor": 1000, "dueDate": "2026-11-10"})
    # The other organization cannot see ours, nor attach a request to our customer.
    assert other.get("/api/payment-requests").json()[0]["customer"]["id"] == customer["id"]
    assert other.get(f"/api/payment-requests/{demo.id('rq1')}").status_code == 404
    assert other.post("/api/payment-requests", json={**_body(demo), "customerId": demo.id("c1")}).json()["detail"] == "unknown_customer"
    assert (
        other.post("/api/reminder-rules", json={"anchor": "due_date", "offsetDays": 1, "channel": "email", "templateId": demo.id("mt1")}).status_code
        == 422
    )

    results = messaging.run_daily(TODAY, outbox)
    assert set(results) >= {demo.organization_id, other_org}
    assert results[other_org] == (1, 1, 0)
    assert [e.body for e in outbox.sent] == ["Pay ₪10"]  # the customer's English; our sample sent nothing new today


def test_the_development_outbox_writes_emails_to_a_folder_named_without_addresses(tmp_path):
    import uuid

    from app.integrations.email import Email, FolderSender

    message_id = uuid.uuid4()
    FolderSender(tmp_path, "no-reply@example.com").send(Email(message_id, "dana@example.com", "Payment request no. 1", "Hello Dana", "Example Co"))
    [written] = list(tmp_path.iterdir())
    assert written.name.endswith(f"{message_id}.eml") and "dana" not in written.name
    content = written.read_text(encoding="utf-8")
    assert "To: dana@example.com" in content and "Hello Dana" in content and "Example Co <no-reply@example.com>" in content
