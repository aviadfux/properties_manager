"""Registering further organizations from the sign-in screen: each starts empty, sees none of the others,
and on a server needs the setup code. All data here is invented."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings
from app.db.session import owner_engine
from app.main import app
from tests.conftest import CUSTOMER

SECOND = {"organizationName": "Second Example Co", "name": "Ori Example", "email": "Ori@Example.com", "password": "another long sample password"}


def test_a_further_company_starts_empty_and_separate(make_org, make_person, anonymous):
    first = make_person(make_org("First")).sign_in()
    first.post("/api/customers", json=CUSTOMER)
    assert anonymous.get("/api/auth/first-run").json()["registration"] is True

    r = anonymous.post("/api/auth/register", json=SECOND)
    assert r.status_code == 200 and r.json()["role"] == "managing_director" and r.json()["mfaSetupRequired"] is True
    assert r.json()["email"] == "ori@example.com"
    with owner_engine().connect() as conn:
        assert conn.execute(text("SELECT name FROM organizations ORDER BY created_at")).scalars().all() == ["First", "Second Example Co"]
        registered = conn.execute(text("SELECT count(*) FROM audit_events WHERE action = 'auth.register_organization'")).scalar_one()
    assert registered == 1
    # Signed in, but only to set up 2FA: the data screens wait until it is on.
    assert anonymous.get("/api/customers").status_code == 403


def test_an_email_with_an_account_is_refused(make_org, make_person, anonymous):
    person = make_person(make_org())
    r = anonymous.post("/api/auth/register", json={**SECOND, "email": person.email.upper()})
    assert (r.status_code, r.json()) == (409, {"detail": "email_taken"})
    with owner_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM organizations")).scalar_one() == 1


def test_too_short_a_password_is_refused(anonymous):
    assert anonymous.post("/api/auth/register", json={**SECOND, "password": "too short"}).json() == {"detail": "password_too_short"}


@pytest.fixture
def on_a_server(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "staging")
    return settings


def test_on_a_server_it_needs_the_setup_code(make_org, anonymous, on_a_server, monkeypatch):
    make_org()
    assert anonymous.get("/api/auth/first-run").json()["registration"] is False
    assert anonymous.post("/api/auth/register", json=SECOND).json() == {"detail": "first_run_disabled"}

    monkeypatch.setattr(on_a_server, "first_run_code", "sample-setup-code")
    assert anonymous.get("/api/auth/first-run").json()["registration"] is True
    assert anonymous.post("/api/auth/register", json={**SECOND, "setupCode": "wrong"}).json() == {"detail": "invalid_setup_code"}
    assert TestClient(app).post("/api/auth/register", json={**SECOND, "setupCode": "sample-setup-code"}).status_code == 200
