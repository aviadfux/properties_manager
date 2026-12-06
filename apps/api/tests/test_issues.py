"""Issues, their workflow and history, professionals and service areas. The first part checks the same
rules as the screens' data layer (apps/admin/src/data/api.test.ts) on the same demo data. All data is invented."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.models import Role
from app.db.session import org_transaction, owner_engine
from app.demo.seed import sample


def _audit(entity_id: str) -> list[str]:
    with owner_engine().connect() as conn:
        return [r[0] for r in conn.execute(text("SELECT action FROM audit_events WHERE entity_id = :id ORDER BY at"), {"id": entity_id})]


def _open_issues(**match) -> list[dict]:
    """The sample's open issues matching the given fields — the expected answer, computed independently."""
    return [i for i in sample()["issues"] if i["status"] not in ("closed", "cancelled") and all(i.get(k) == v for k, v in match.items())]


# ---------- professionals (api.test.ts "professionals") ----------


def test_professionals_serve_their_regions_cities_plus_their_extra_cities(demo):
    coverage = demo.get(f"/api/professionals/{demo.id('pr2')}")["professional"]["coverage"]
    assert {"פתח תקווה", "כפר סבא", "תל אביב"} <= set(coverage)
    assert "חולון" not in coverage


def test_finds_professionals_by_a_city_that_is_only_part_of_a_region(demo):
    found = {demo.sid(p["id"]) for p in demo.get("/api/professionals", params={"city": "בני ברק"})}
    assert {"pr1", "pr4", "pr5"} <= found and "pr2" not in found


def test_knows_where_each_professional_is_working_now(demo):
    pr6 = demo.get(f"/api/professionals/{demo.id('pr6')}")["professional"]
    assert sorted(w["city"] for w in pr6["workingNow"]) == ["חולון", "פתח תקווה"]


def test_suggests_the_right_trade_in_the_right_area_first_then_who_is_working_nearby(demo):
    options = demo.get(f"/api/issues/{demo.id('i13')}/professional-options")  # elevator, Petah Tikva
    assert (demo.sid(options[0]["id"]), options[0]["matchesTrade"], options[0]["matchesArea"]) == ("pr4", True, True)
    second = options[1]
    assert (demo.sid(second["id"]), second["matchesTrade"], second["matchesArea"], second["nearbyNow"]) == ("pr6", False, True, 1)


def test_never_offers_or_accepts_inactive_professionals(demo):
    assert all(o["active"] for o in demo.get(f"/api/issues/{demo.id('i1')}/professional-options"))
    r = demo.client.put(f"/api/issues/{demo.id('i1')}/professional", json={"professionalId": demo.id("pr7")})
    assert (r.status_code, r.json()) == (422, {"detail": "professional_inactive"})


def test_records_a_change_of_professional_in_the_issues_history(demo):
    detail = demo.client.put(f"/api/issues/{demo.id('i1')}/professional", json={"professionalId": demo.id("pr1")}).json()
    assert demo.sid(detail["issue"]["professional"]["id"]) == "pr1"
    last = detail["events"][-1]
    assert (last["kind"], demo.sid(last["professionalId"]), last["professionalName"]) == ("professional", "pr1", "אינסטלציה ש.ב.")
    # The same professional again changes nothing and adds no event.
    again = demo.client.put(f"/api/issues/{demo.id('i1')}/professional", json={"professionalId": demo.id("pr1")}).json()
    assert len(again["events"]) == len(detail["events"])
    removed = demo.client.put(f"/api/issues/{demo.id('i1')}/professional", json={"professionalId": None}).json()
    assert removed["issue"]["professional"] is None and removed["events"][-1]["professionalId"] is None


def test_a_professionals_card_has_their_jobs_newest_first_and_the_total_cost(demo):
    card = demo.get(f"/api/professionals/{demo.id('pr1')}")
    jobs = [i for i in sample()["issues"] if i.get("professionalId") == "pr1"]
    assert [demo.sid(i["id"]) for i in card["issues"]] == [i["id"] for i in sorted(jobs, key=lambda i: i["openedAt"], reverse=True)]
    assert card["totalCostMinor"] == sum(i.get("actualCostMinor", 0) for i in jobs)
    assert card["professional"]["totalJobs"] == len(jobs)


def test_cities_and_service_areas(demo):
    cities = demo.get("/api/cities")
    assert cities == sorted(cities) and {"בני ברק", "חולון", "פתח תקווה"} <= set(cities)
    assert {a["name"] for a in demo.get("/api/service-areas")} == {a["name"] for a in sample()["serviceAreas"]}


# ---------- issues on the cards and lists ----------


def test_a_propertys_issues_include_those_of_its_parts(demo):
    issues = demo.get(f"/api/properties/{demo.id('p16')}")["issues"]
    assert sorted(demo.sid(i["propertyId"]) for i in issues) == ["p11", "p12", "p13", "p8"]


def test_issue_counts_on_customers_and_tenants(demo):
    c1 = next(c for c in demo.get("/api/customers") if c["id"] == demo.id("c1"))
    assert c1["openIssues"] == len(_open_issues(customerId="c1"))
    assert c1["urgentIssues"] == len([i for i in _open_issues(customerId="c1") if i["urgency"] in ("emergency", "high")])
    t1 = next(t for t in demo.get("/api/tenants") if t["id"] == demo.id("t1"))
    assert t1["openIssues"] == len(_open_issues(reporter={"type": "tenant", "id": "t1"}))


def test_lists_issues_most_urgent_first_then_oldest(demo):
    rows = demo.get("/api/issues", params={"status": "open"})
    assert len(rows) == len(_open_issues())
    rank = {"emergency": 0, "high": 1, "normal": 2, "low": 3}
    keys = [(rank[r["urgency"]], r["openedAt"]) for r in rows]
    assert keys == sorted(keys)
    assert {r["status"] for r in demo.get("/api/issues", params={"status": "closed"})} <= {"closed", "cancelled"}
    assert [r["number"] for r in demo.get("/api/issues", params={"q": "1042"})] == [1042]
    assert demo.client.get("/api/issues", params={"status": "nonsense"}).status_code == 422


def test_an_issue_card_shows_who_reported_it_and_its_history(demo):
    card = demo.get(f"/api/issues/{demo.id('i2')}")
    assert [e["kind"] for e in card["events"]] == ["status", "note", "status"]  # oldest first
    assert card["events"][0]["actorName"] == "דנה לוי"
    first = demo.get(f"/api/issues/{demo.id('i1')}")["issue"]
    assert (first["reporter"]["type"], demo.sid(first["reporter"]["id"])) == ("tenant", "t1")
    assert first["assignee"]["name"] == "מנהל ראשי"


def test_the_team_is_the_organizations_members(demo):
    names = {u["name"] for u in demo.get("/api/users")}
    assert {"מנהל ראשי", "דנה לוי", "Test User"} <= names


# ---------- the workflow ----------

NEW_ISSUE = {"title": "Dripping tap", "category": "plumbing", "urgency": "normal", "location": "Bathroom"}


def _open(demo, client=None, **fields):
    r = (client or demo.client).post("/api/issues", json={**NEW_ISSUE, "propertyId": demo.id("p12"), **fields})
    assert r.status_code == 201, r.text
    return r.json()["issue"]


def _status(client, issue_id, status, **fields):
    return client.post(f"/api/issues/{issue_id}/status", json={"status": status, **fields})


def test_opening_an_issue_takes_todays_owner_and_the_next_number(demo):
    issue = _open(demo)
    assert issue["number"] == 1045  # after the demo's highest
    assert demo.sid(issue["customerId"]) == "c3"  # p12 belongs to the complex c3 owns
    assert issue["status"] == "new" and issue["reporter"]["name"] == "Test User"
    assert _audit(issue["id"]) == ["issue.create"]


def test_an_issue_stays_with_the_owner_it_was_opened_under(demo):
    issue = _open(demo)
    demo.client.patch(f"/api/ownerships/{demo.id('o13')}", json={"endDate": "2026-11-04"})
    demo.client.post("/api/ownerships", json={"customerId": demo.id("c1"), "propertyId": demo.id("p16"), "startDate": "2026-11-05"})
    assert demo.sid(demo.get(f"/api/issues/{issue['id']}")["issue"]["customerId"]) == "c3"
    assert demo.sid(_open(demo)["customerId"]) == "c1"


def test_an_issue_needs_a_property_with_an_owner_and_a_known_reporter(demo):
    lone = demo.client.post("/api/properties", json={"kind": "apartment", "address": "9 Nowhere St", "city": "Sampletown"}).json()
    r = demo.client.post("/api/issues", json={**NEW_ISSUE, "propertyId": lone["id"]})
    assert r.json() == {"detail": "property_has_no_owner"}
    r = demo.client.post("/api/issues", json={**NEW_ISSUE, "propertyId": demo.id("p12"), "reporter": {"type": "tenant", "id": demo.id("c1")}})
    assert r.json() == {"detail": "unknown_reporter"}
    reported = _open(demo, reporter={"type": "tenant", "id": demo.id("t3")})
    assert reported["reporter"]["type"] == "tenant"


def test_moving_through_the_statuses_is_recorded(demo):
    issue = _open(demo)
    detail = _status(demo.client, issue["id"], "under_review", note="Called the tenant").json()
    last = detail["events"][-1]
    assert (last["kind"], last["fromStatus"], last["toStatus"], last["body"], last["internal"]) == (
        "status",
        "new",
        "under_review",
        "Called the tenant",
        False,
    )
    assert _status(demo.client, issue["id"], "under_review").json() == {"detail": "no_change"}
    # Going back is allowed: a rejected quote returns the request for revision.
    for step in ("awaiting_quote", "awaiting_approval", "awaiting_quote"):
        assert _status(demo.client, issue["id"], step).status_code == 200, step
    assert "issue.status" in _audit(issue["id"])


def test_only_the_managing_director_approves(demo, make_person):
    manager = make_person(demo.organization_id, Role.property_manager).sign_in()
    issue = _open(demo, manager)
    _status(manager, issue["id"], "awaiting_approval")
    for target in ("approved", "scheduled", "in_progress"):
        r = _status(manager, issue["id"], target)
        assert (r.status_code, r.json()) == (403, {"detail": "approval_required"}), target
    r = _status(manager, issue["id"], "closed", resolution="Fixed", actualCostMinor=50_000)
    assert r.json() == {"detail": "approval_required"}  # paying for work nobody approved
    assert _status(demo.client, issue["id"], "approved").status_code == 200  # the Managing Director
    assert _status(manager, issue["id"], "scheduled").status_code == 200  # after approval, the manager carries on


def test_closing_needs_a_resolution_and_the_cost(demo):
    issue = _open(demo)
    assert _status(demo.client, issue["id"], "closed").json() == {"detail": "resolution_and_cost_required"}
    assert _status(demo.client, issue["id"], "closed", resolution="Replaced the washer").json() == {"detail": "resolution_and_cost_required"}
    closed = _status(demo.client, issue["id"], "closed", resolution="Replaced the washer", actualCostMinor=0).json()["issue"]
    assert (closed["status"], closed["actualCostMinor"], closed["resolution"]) == ("closed", 0, "Replaced the washer")
    assert closed["closedAt"] is not None


def test_a_closed_or_cancelled_issue_is_reopened_for_review(demo):
    issue = _open(demo)
    assert _status(demo.client, issue["id"], "cancelled", resolution="Duplicate").json()["issue"]["closedAt"]
    assert _status(demo.client, issue["id"], "scheduled").json() == {"detail": "reopen_to_review"}
    reopened = _status(demo.client, issue["id"], "under_review").json()["issue"]
    assert (reopened["status"], reopened["closedAt"]) == ("under_review", None)


def test_notes_assignment_and_edits(demo, make_org, make_person):
    issue = _open(demo)
    note = demo.client.post(f"/api/issues/{issue['id']}/notes", json={"body": "Tenant home after 16:00"}).json()["events"][-1]
    assert (note["kind"], note["internal"], note["actorName"]) == ("note", True, "Test User")
    assigned = demo.client.put(f"/api/issues/{issue['id']}/assignee", json={"assigneeId": demo.id("u2")}).json()
    assert assigned["issue"]["assignee"]["name"] == "דנה לוי"
    assert (assigned["events"][-1]["kind"], assigned["events"][-1]["assigneeName"]) == ("assignment", "דנה לוי")
    outsider = make_person(make_org("Other"))
    r = demo.client.put(f"/api/issues/{issue['id']}/assignee", json={"assigneeId": str(outsider.id)})
    assert r.json() == {"detail": "unknown_assignee"}
    edited = demo.client.patch(f"/api/issues/{issue['id']}", json={"urgency": "high", "title": None})
    assert edited.json() == {"detail": "title_required"}
    assert demo.client.patch(f"/api/issues/{issue['id']}", json={"urgency": "high"}).json()["issue"]["urgency"] == "high"


def test_issue_history_cannot_be_rewritten(demo):
    with pytest.raises(DBAPIError, match="permission denied"), org_transaction(demo.organization_id) as db:
        db.execute(text("UPDATE issue_events SET body = 'x'"))
    with pytest.raises(DBAPIError, match="permission denied"), org_transaction(demo.organization_id) as db:
        db.execute(text("DELETE FROM issue_events"))


# ---------- professionals and service areas: changes ----------

PROFESSIONAL = {"kind": "company", "name": "Example Electric", "phone": "+972500000020", "trades": ["electrical", "electrical"], "taxId": "514000006"}


def test_adding_and_editing_a_professional(demo):
    areas = {a["name"]: a["id"] for a in demo.get("/api/service-areas")}
    first_area = sorted(areas)[0]
    r = demo.client.post("/api/professionals", json={**PROFESSIONAL, "serviceAreaIds": [areas[first_area]], "extraCities": ["Sampletown"]})
    assert r.status_code == 201, r.text
    pro = r.json()
    assert pro["number"] == 308 and pro["trades"] == ["electrical"] and pro["taxIdMasked"] == "•••••0006"
    assert demo.client.post(f"/api/professionals/{pro['id']}/reveal-tax-id").json() == {"taxId": "514000006"}

    row = next(p for p in demo.get("/api/professionals", params={"trade": "electrical"}) if p["id"] == pro["id"])
    assert "Sampletown" in row["coverage"] and [a["name"] for a in row["areas"]] == [first_area]
    changed = demo.client.patch(f"/api/professionals/{pro['id']}", json={"serviceAreaIds": [], "rating": 4}).json()
    assert changed["serviceAreaIds"] == [] and changed["rating"] == 4
    assert _audit(pro["id"]) == ["professional.create", "professional.reveal_tax_id", "professional.update"]
    bad = demo.client.patch(f"/api/professionals/{pro['id']}", json={"serviceAreaIds": [demo.id("p1")]})
    assert bad.json() == {"detail": "unknown_service_area"}
    assert demo.client.post("/api/professionals", json={**PROFESSIONAL, "trades": ["gardening"]}).status_code == 422


def test_changing_a_regions_cities_changes_who_covers_them(demo):
    area = demo.id(sample()["professionals"][0]["serviceAreaIds"][0])  # pr1's region
    assert demo.client.patch(f"/api/service-areas/{area}", json={"cities": ["Sampletown"]}).status_code == 200
    assert demo.get(f"/api/professionals/{demo.id('pr1')}")["professional"]["coverage"] == ["Sampletown"]
    taken = demo.get("/api/service-areas")[0]["name"]
    assert demo.client.post("/api/service-areas", json={"name": taken}).status_code == 409


# ---------- who may do what ----------


def test_roles(demo, make_person):
    accountant = make_person(demo.organization_id, Role.accountant).sign_in()
    assert accountant.get("/api/issues").status_code == 200 and accountant.get("/api/professionals").status_code == 200
    assert accountant.post("/api/issues", json={**NEW_ISSUE, "propertyId": demo.id("p12")}).status_code == 403
    ops = make_person(demo.organization_id, Role.operations).sign_in()
    assert _status(ops, demo.id("i1"), "under_review").status_code == 200  # progress updates
    assert _status(ops, demo.id("i2"), "approved").json() == {"detail": "approval_required"}
    assert ops.post("/api/professionals", json=PROFESSIONAL).status_code == 403
    assert ops.post("/api/service-areas", json={"name": "New"}).status_code == 403


def test_another_organization_sees_none_of_it(demo, make_org, make_person):
    other = make_person(make_org()).sign_in()
    assert other.get("/api/issues").json() == [] and other.get("/api/professionals").json() == [] and other.get("/api/service-areas").json() == []
    assert [u["name"] for u in other.get("/api/users").json()] == ["Test User"]
    assert other.get(f"/api/issues/{demo.id('i1')}").status_code == 404
    assert other.get(f"/api/professionals/{demo.id('pr1')}").status_code == 404
    assert other.post(f"/api/issues/{demo.id('i1')}/notes", json={"body": "x"}).status_code == 404
    assert other.post("/api/issues", json={**NEW_ISSUE, "propertyId": demo.id("p12")}).json() == {"detail": "unknown_property"}
    # Their own issue cannot name this organization's professional.
    assert other.post("/api/professionals", json={**PROFESSIONAL, "serviceAreaIds": [demo.id("a1")]}).json() == {"detail": "unknown_service_area"}


def test_the_demo_team_cannot_sign_in(demo, anonymous):
    email = f"manager+{demo.organization_id.hex[:8]}@example.com"
    for password in ("", "!", "correct horse battery staple"):
        assert anonymous.post("/api/auth/login", json={"email": email, "password": password}).status_code == 401
