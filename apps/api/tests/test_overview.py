"""The to-do list, the dashboard and search (spec §3): the same answers as the screens on the sample data
(apps/admin/src/data/overview-export.test.ts), each part only for a role that may read it, and the
collection figures from real payment requests. All data is invented."""

from datetime import UTC, datetime

import pytest

from app import clock
from app.db.models import Role
from tests.screens import expected

SCREENS = expected("overview")


@pytest.fixture
def frozen_now(monkeypatch):
    # The screens' tests run at 09:00 UTC on the sample's day.
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 11, 5, 9, 0, tzinfo=UTC))


def _todo_view(demo, item):
    kind = item["kind"]
    if kind in ("urgent_issue", "approval"):
        out = {"kind": kind, "priority": item["priority"], "id": demo.sid(item["issue"]["id"])}
        if kind == "approval":
            out["waitingDays"] = item["waitingDays"]
        return out
    if kind == "lease_ending":
        return {"kind": kind, "priority": item["priority"], "id": demo.sid(item["lease"]["id"])}
    if kind == "send_whatsapp":
        return {"kind": kind, "priority": item["priority"], "requestNumber": item["requestNumber"], "body": item["message"]["body"]}
    return {"kind": kind}


def test_todo_matches_the_screens(demo, frozen_now):
    items = demo.get("/api/todo")
    assert [_todo_view(demo, i) for i in items if i["kind"] != "verify_payment"] == SCREENS["todo"]


def test_dashboard_matches_the_screens(demo, frozen_now):
    d = demo.get("/api/dashboard")
    issues = {**d["issues"], "byStatus": sorted(d["issues"]["byStatus"], key=lambda s: s["status"])}
    want = SCREENS["dashboard"]
    assert issues == {**want["issues"], "byStatus": sorted(want["issues"]["byStatus"], key=lambda s: s["status"])}
    assert [{"id": demo.sid(lease["id"]), "daysLeft": lease["daysLeft"]} for lease in d["leasesEnding"]] == want["leasesEnding"]
    assert d["occupancy"] == want["occupancy"]


def test_search_matches_the_screens(demo):
    for term, want in SCREENS["search"].items():
        got = [{**r, "id": demo.sid(r["id"])} for r in demo.get("/api/search", {"q": term})]
        key = lambda r: (r["kind"], r["id"])  # noqa: E731
        assert sorted(got, key=key) == sorted(want, key=key), term


def test_collections_and_debts_come_from_the_payment_requests(demo, frozen_now):
    d = demo.get("/api/dashboard")
    # Due in November: rq1, rq2, rq3, rq4 (rq5 is due on the 17th too); rq6 and rq7 were due in October.
    c = d["collections"]
    assert (c["month"], c["dueMinor"], c["verifiedMinor"], c["unverifiedMinor"]) == (
        "2026-11-01",
        120000 + 62000 + 450000 + 200000 + 78000,
        470000,
        0,
    )
    aging = {b["bucket"]: (b["amountMinor"], b["customers"]) for b in d["debtAging"]}
    # rq1 and rq2 two days late; rq7 (paused) 15 days; rq6 30 days.
    assert aging == {"0-30": (120000 + 42000 + 240000 + 95000, 3), "31-60": (0, 0), "61-90": (0, 0), "90+": (0, 0)}

    row = demo.client.post(f"/api/payment-requests/{demo.id('rq1')}/payments", json={"amountMinor": 50000, "paidOn": "2026-11-04"}).json()
    assert demo.get("/api/dashboard")["collections"]["unverifiedMinor"] == 50000
    todo = demo.get("/api/todo")
    verify = [i for i in todo if i["kind"] == "verify_payment"]
    assert [(i["requestNumber"], i["payment"]["id"], i["priority"]) for i in verify] == [(2201, row["payments"][0]["id"], 3)]


def test_a_paused_request_comes_back_on_its_review_date(demo):
    demo.client.post(f"/api/payment-requests/{demo.id('rq1')}/pause", json={"reason": "Disputed", "reviewDate": "2026-11-05"})
    demo.client.post(f"/api/payment-requests/{demo.id('rq2')}/pause", json={"reason": "Disputed", "reviewDate": "2026-11-06"})
    review = [i for i in demo.get("/api/todo") if i["kind"] == "review_paused"]
    assert [(i["requestNumber"], i["reviewDate"]) for i in review] == [(2201, "2026-11-05")]


def test_each_role_sees_only_what_it_may_read(demo, make_person):
    accountant = make_person(demo.organization_id, Role.accountant).sign_in()
    kinds = {i["kind"] for i in accountant.get("/api/todo").json()}
    assert "send_whatsapp" in kinds and "lease_ending" in kinds  # accountants read tenants (READ) and payments
    operations = make_person(demo.organization_id, Role.operations).sign_in()
    d = operations.get("/api/dashboard").json()
    assert d["collections"] is None and d["debtAging"] is None and d["issues"]["open"] == 11
    assert {i["kind"] for i in operations.get("/api/todo").json()} <= {"urgent_issue", "approval", "lease_ending"}
    manager = make_person(demo.organization_id, Role.property_manager).sign_in()
    assert manager.get("/api/dashboard").json()["collections"] is None
    assert manager.get("/api/search", params={"q": "כהן"}).json()[0]["kind"] == "customer"
    assert demo.client.get("/api/search", params={"q": "x" * 101}).status_code == 422


def test_another_organization_sees_none_of_it(demo, make_org, make_person):
    other = make_person(make_org("Other")).sign_in()
    assert other.get("/api/todo").json() == []
    assert other.get("/api/search", params={"q": "כהן"}).json() == []
    d = other.get("/api/dashboard").json()
    assert d["issues"]["open"] == 0 and d["leasesEnding"] == [] and d["collections"]["dueMinor"] == 0
