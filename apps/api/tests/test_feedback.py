"""Feedback from the app: who sees and answers what, errors reported without personal data, and the
settings for the hosted server. All data here is invented."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from starlette.requests import Request

from app.auth.router import client_ip
from app.cli import cmd_feedback_summary, cmd_list_orgs, hosted_settings
from app.config import get_settings
from app.db.models import Role
from app.db.session import org_transaction
from app.routers.feedback import clean_message, page_pattern

PROBLEM = {"kind": "problem", "body": "The payments page does not load", "page": "/payments"}


@pytest.fixture
def support(monkeypatch):
    """Makes a person support (SUPPORT_EMAILS)."""

    def make(person):
        monkeypatch.setattr(get_settings(), "support_emails", f"someone-else@example.com, {person.email.upper()}")
        return person

    return make


def test_sending_and_reading_back(make_org, make_person):
    me = make_person(make_org(), Role.property_manager).sign_in()
    sent = me.post("/api/feedback", json=PROBLEM)
    assert sent.status_code == 201
    row = sent.json()
    assert (row["number"], row["kind"], row["status"], row["mine"], row["occurrences"]) == (1, "problem", "new", True, 1)
    assert row["reporterName"] == "Test User" and row["notes"] == []

    listed = me.get("/api/feedback").json()
    assert listed["canManage"] is False
    assert [i["body"] for i in listed["items"]] == [PROBLEM["body"]]


def test_everyone_sees_their_own_the_managing_director_sees_all(make_org, make_person):
    org = make_org()
    a, b = make_person(org, Role.operations).sign_in(), make_person(org, Role.finance).sign_in()
    item = a.post("/api/feedback", json=PROBLEM).json()
    b.post("/api/feedback", json={"kind": "suggestion", "body": "Sort by date"})

    assert [i["body"] for i in b.get("/api/feedback").json()["items"]] == ["Sort by date"]
    assert b.post(f"/api/feedback/{item['id']}/notes", json={"body": "me too"}).status_code == 404
    assert len(make_person(org).sign_in().get("/api/feedback").json()["items"]) == 2


def test_only_support_sets_the_status_and_a_reply_from_the_sender_reopens(make_org, make_person, support):
    org = make_org()
    sender = make_person(org, Role.property_manager).sign_in()
    helper = support(make_person(org, Role.operations)).sign_in()
    item = sender.post("/api/feedback", json=PROBLEM).json()

    assert sender.patch(f"/api/feedback/{item['id']}", json={"status": "done"}).status_code == 403
    listed = helper.get("/api/feedback").json()
    assert listed["canManage"] is True and len(listed["items"]) == 1  # support sees all, whatever the role

    replied = helper.post(f"/api/feedback/{item['id']}/notes", json={"body": "Fixed, please try again"}).json()
    assert replied["notes"][0]["fromSupport"] is True
    assert helper.patch(f"/api/feedback/{item['id']}", json={"status": "done"}).json()["status"] == "done"

    again = sender.post(f"/api/feedback/{item['id']}/notes", json={"body": "Still slow"}).json()
    assert again["status"] == "new"
    assert [(n["body"], n["fromSupport"]) for n in again["notes"]] == [("Fixed, please try again", True), ("Still slow", False)]


def test_bad_input_is_refused(make_org, make_person):
    me = make_person(make_org()).sign_in()
    assert me.post("/api/feedback", json={**PROBLEM, "kind": "error"}).status_code == 422  # errors come only from the app
    assert me.post("/api/feedback", json={**PROBLEM, "body": ""}).status_code == 422
    assert me.post("/api/feedback", json={**PROBLEM, "page": "/customers?q=Cohen"}).status_code == 422  # no queries


def test_another_organization_never_sees_it(make_org, make_person):
    a, b = make_person(make_org("A")), make_person(make_org("B"))
    item = a.sign_in().post("/api/feedback", json=PROBLEM).json()
    other = b.sign_in()
    assert other.get("/api/feedback").json()["items"] == []
    assert other.post(f"/api/feedback/{item['id']}/notes", json={"body": "x"}).status_code == 404


def test_the_conversation_cannot_be_rewritten(make_org, make_person):
    person = make_person(make_org())
    me = person.sign_in()
    item = me.post("/api/feedback", json=PROBLEM).json()
    me.post(f"/api/feedback/{item['id']}/notes", json={"body": "More detail"})
    for statement in ("UPDATE feedback_notes SET body = 'x'", "DELETE FROM feedback_notes", "UPDATE feedback SET body = 'x'", "DELETE FROM feedback"):
        with pytest.raises(DBAPIError, match="permission denied"), org_transaction(person.organization_id) as db:
            db.execute(text(statement))


def test_errors_are_reported_without_personal_data(make_org, make_person, support):
    org = make_org()
    me = make_person(org).sign_in()
    report = {
        "name": "TypeError",
        "message": "Cannot read 'replace' for dana@example.com, 0501234567, יוסי כהן, 3f2b6c1e-9a0d-4c55-8e21-0a1b2c3d4e5f",
        "page": "/customers/3f2b6c1e-9a0d-4c55-8e21-0a1b2c3d4e5f",
    }
    assert me.post("/api/feedback/errors", json=report).status_code == 204
    assert me.post("/api/feedback/errors", json={**report, "page": "/customers/0a0b6c1e-9a0d-4c55-8e21-0a1b2c3d4e5f"}).status_code == 204

    items = make_person(org).sign_in().get("/api/feedback").json()["items"]
    assert len(items) == 1  # the same error on another customer's page
    error = items[0]
    assert (error["kind"], error["occurrences"], error["page"]) == ("error", 2, "/customers/:id")
    for secret in ("dana", "example.com", "0501234567", "יוסי", "כהן", "3f2b6c1e"):
        assert secret not in error["body"]
    assert error["body"].startswith("TypeError: Cannot read 'replace' for")

    helper = support(make_person(org, Role.operations)).sign_in()
    helper.patch(f"/api/feedback/{error['id']}", json={"status": "done"})
    me.post("/api/feedback/errors", json=report)  # after it was fixed, the same error is a new item
    assert len(helper.get("/api/feedback").json()["items"]) == 2


def test_error_reports_are_capped(make_org, make_person, monkeypatch):
    from app.routers import feedback

    monkeypatch.setattr(feedback, "ERRORS_PER_DAY", 2)
    org = make_org()
    me = make_person(org).sign_in()
    for i in range(4):
        assert me.post("/api/feedback/errors", json={"name": "Error", "message": f"failure {'x' * i}"}).status_code == 204
    assert len(make_person(org).sign_in().get("/api/feedback").json()["items"]) == 2


def test_cleaning_rules():
    assert clean_message("Failed at  row 1234\nfor a@b.co") == "Failed at row <n> for <email>"
    assert clean_message("שגיאה: bad") == "<text>: bad"
    assert clean_message("x" * 500) == "x" * 300
    assert page_pattern("/issues/42/edit") == "/issues/:id/edit"
    assert page_pattern(None) == ""


def test_signed_out_reports_are_refused(anonymous):
    assert anonymous.post("/api/feedback/errors", json={"name": "Error"}).status_code == 401
    assert anonymous.get("/api/feedback").status_code == 401


def test_the_summary_prints_counts_only(make_org, make_person, capsys):
    make_person(make_org("Trial Org")).sign_in().post("/api/feedback", json=PROBLEM)
    cmd_feedback_summary(None)
    printed = capsys.readouterr().out
    assert "Trial Org: problem new: 1" in printed
    assert "payments page" not in printed


def test_listing_the_organizations_for_create_user(make_org, capsys):
    org = make_org("Trial Org")
    cmd_list_orgs(None)
    assert f"{org}  Trial Org" in capsys.readouterr().out


# ---------- the hosted server's settings ----------

KEYS = {"FIELD_ENCRYPTION_KEYS": "k1", "BLIND_INDEX_KEY": "k2"}


def _settings(url: str, support_email: str | None = None) -> dict[str, str]:
    return dict(line.split("=", 1) for line in hosted_settings(url, keys=KEYS, support_email=support_email))


def test_hosted_settings_from_the_owners_connection_string():
    s = _settings("postgresql://owner:invented-pw@ep-cool-name-123-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require", "Me@Example.com")
    assert s["MIGRATION_DATABASE_URL"] == "postgresql+psycopg://owner:invented-pw@ep-cool-name-123.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    app_url = s["DATABASE_URL"]
    assert app_url.startswith("postgresql+psycopg://pm_app:")
    assert app_url.endswith("@ep-cool-name-123.eu-central-1.aws.neon.tech/neondb?sslmode=require")
    assert "invented-pw" not in app_url
    assert (s["ENVIRONMENT"], s["TRUST_FORWARDED_FOR"], s["SUPPORT_EMAILS"], s["EMAIL_BACKEND"]) == ("production", "true", "me@example.com", "none")
    assert s["FIELD_ENCRYPTION_KEYS"] == "k1" and len(s["FIRST_RUN_CODE"]) == 8
    assert "SUPPORT_EMAILS" not in _settings("postgresql://owner:pw@host.example.com/db")
    assert _settings("postgresql://owner:pw@host.example.com/db")["MIGRATION_DATABASE_URL"].endswith("?sslmode=require")


@pytest.mark.parametrize(
    "url", ["", "not a url", "postgresql://pm_app:pw@host.example.com/db", "postgresql://owner@host.example.com/db", "mysql://o:p@h/d"]
)
def test_hosted_settings_refuse_a_wrong_connection_string(url):
    with pytest.raises(ValueError):
        _settings(url)


def _request(forwarded: str | None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "headers": headers, "client": ("10.0.0.1", 1234)})


def test_the_visitors_address_behind_the_hosts_proxy(monkeypatch):
    assert client_ip(_request("203.0.113.7, 10.0.0.1")) == "10.0.0.1"  # not trusted by default
    monkeypatch.setattr(get_settings(), "trust_forwarded_for", True)
    assert client_ip(_request("203.0.113.7, 10.0.0.1")) == "203.0.113.7"
    assert client_ip(_request(None)) == "10.0.0.1"
