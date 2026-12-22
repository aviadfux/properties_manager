"""First-run registration: while the system is empty, the first organization and its manager can be
created from the browser — once, and never again after that. All data here is invented."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings
from app.db.session import owner_engine
from app.main import app

FIRST = {"organizationName": "Example Property Co", "name": "Noa Example", "email": "Noa@Example.com", "password": "a long sample password"}


def _count(table: str) -> int:
    with owner_engine().connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def test_offered_only_while_the_system_is_empty(anonymous, make_org, make_person):
    status = anonymous.get("/api/auth/first-run").json()
    assert status == {"available": True, "registration": True, "codeRequired": False, "passwordMinLength": 12}

    make_person(make_org())
    assert anonymous.get("/api/auth/first-run").json()["available"] is False


def test_an_organization_without_users_also_counts_as_set_up(anonymous, make_org):
    make_org()
    assert anonymous.get("/api/auth/first-run").json()["available"] is False
    assert anonymous.post("/api/auth/first-run", json=FIRST).json() == {"detail": "already_set_up"}


def test_registers_the_first_manager_who_must_then_set_up_2fa(anonymous):
    r = anonymous.post("/api/auth/first-run", json=FIRST)
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["email"] == "noa@example.com" and me["role"] == "managing_director" and me["mfaSetupRequired"] is True
    assert "httponly" in r.headers["set-cookie"].lower()

    # Signed in, but until 2FA is set up the session can do nothing else.
    assert anonymous.get("/api/auth/me").status_code == 200
    assert anonymous.get("/api/customers").json() == {"detail": "mfa_setup_required"}
    assert anonymous.post("/api/auth/totp/setup").status_code == 200

    with owner_engine().connect() as conn:
        assert conn.execute(text("SELECT action FROM audit_events")).scalars().all() == ["auth.first_run"]
    assert anonymous.get("/api/auth/first-run").json()["available"] is False


def test_works_only_once(anonymous):
    assert anonymous.post("/api/auth/first-run", json=FIRST).status_code == 200
    again = TestClient(app).post("/api/auth/first-run", json={**FIRST, "email": "someone.else@example.com"})
    assert (again.status_code, again.json()) == (409, {"detail": "already_set_up"})
    assert _count("users") == 1 and _count("organizations") == 1


def test_two_at_the_same_time_make_only_one(database):
    def register(i: int) -> int:
        return TestClient(app).post("/api/auth/first-run", json={**FIRST, "email": f"person{i}@example.com"}).status_code

    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(register, range(4)))
    assert codes == [200, 409, 409, 409]
    assert _count("users") == 1 and _count("organizations") == 1


def test_password_and_email_are_checked(anonymous):
    assert anonymous.post("/api/auth/first-run", json={**FIRST, "password": "too short"}).json() == {"detail": "password_too_short"}
    assert anonymous.post("/api/auth/first-run", json={**FIRST, "email": "not an email"}).status_code == 422
    assert _count("users") == 0


def test_the_api_role_cannot_create_organizations_any_other_way(database):
    from app.db.session import transaction

    with pytest.raises(Exception, match="permission denied"), transaction() as db:
        db.execute(
            text("INSERT INTO organizations (id, name, default_language, currency, timezone) VALUES (gen_random_uuid(), 'X', 'he', 'ILS', 'UTC')")
        )


@pytest.fixture
def on_a_server(monkeypatch):
    """Outside a developer's computer, registration also needs the setup code from the server's settings."""
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "staging")
    return settings


def test_on_a_server_it_is_off_unless_a_setup_code_is_configured(anonymous, on_a_server):
    assert anonymous.get("/api/auth/first-run").json()["available"] is False
    assert anonymous.post("/api/auth/first-run", json=FIRST).json() == {"detail": "first_run_disabled"}


def test_on_a_server_the_setup_code_is_required(anonymous, on_a_server, monkeypatch):
    monkeypatch.setattr(on_a_server, "first_run_code", "sample-setup-code")
    assert anonymous.get("/api/auth/first-run").json() == {"available": True, "registration": True, "codeRequired": True, "passwordMinLength": 12}
    assert anonymous.post("/api/auth/first-run", json=FIRST).json() == {"detail": "invalid_setup_code"}
    assert anonymous.post("/api/auth/first-run", json={**FIRST, "setupCode": "wrong"}).json() == {"detail": "invalid_setup_code"}
    assert anonymous.post("/api/auth/first-run", json={**FIRST, "setupCode": "sample-setup-code"}).status_code == 200


def test_guessing_the_setup_code_is_rate_limited(anonymous, on_a_server, monkeypatch):
    monkeypatch.setattr(on_a_server, "first_run_code", "sample-setup-code")
    for _ in range(5):
        anonymous.post("/api/auth/first-run", json={**FIRST, "setupCode": "guess"})
    r = anonymous.post("/api/auth/first-run", json={**FIRST, "setupCode": "sample-setup-code"})
    assert (r.status_code, r.json()) == (429, {"detail": "too_many_attempts"})
