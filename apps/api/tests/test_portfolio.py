"""Customers, properties, owners over time, tenants and leases (with their issues): the same rules as the screens'
data layer (apps/admin/src/data/api.test.ts), checked on the same demo data. All data is invented."""

from sqlalchemy import text

from app.db.models import Role
from app.db.session import owner_engine


def _row(rows, demo, sample_id):
    return next(r for r in rows if r["id"] == demo.id(sample_id))


# ---------- property hierarchy (api.test.ts "property hierarchy") ----------


def test_lists_parts_under_their_parent_in_order_with_their_depth(demo):
    rows = demo.get("/api/properties")
    start = next(i for i, r in enumerate(rows) if r["id"] == demo.id("p16"))
    assert [(demo.sid(r["id"]), r["depth"]) for r in rows[start : start + 7]] == [
        ("p16", 0),
        ("p8", 1),
        ("p11", 1),
        ("p12", 2),
        ("p13", 2),
        ("p14", 2),
        ("p15", 2),
    ]


def test_units_without_owners_of_their_own_have_the_owners_of_the_whole(demo):
    unit = demo.get(f"/api/properties/{demo.id('p12')}")["property"]
    assert [demo.sid(o["customer"]["id"]) for o in unit["owners"]] == ["c3"]
    assert demo.sid(unit["ownersFrom"]["id"]) == "p16"


def test_a_parts_own_owners_come_before_the_inherited_ones(demo):
    part = demo.get(f"/api/properties/{demo.id('p8')}")["property"]
    assert [demo.sid(o["customer"]["id"]) for o in part["owners"]] == ["c3"]
    assert part["ownersFrom"] is None


def test_a_containers_occupancy_comes_from_its_innermost_units(demo):
    building = demo.get(f"/api/properties/{demo.id('p11')}")["property"]
    assert building["occupancy"] == "partial"  # p13 is vacant
    assert building["units"] == {"occupied": 3, "total": 4}
    assert demo.get(f"/api/properties/{demo.id('p16')}")["property"]["units"] == {"occupied": 4, "total": 5}


def test_shows_the_chain_a_property_is_part_of_outermost_first(demo):
    assert [demo.sid(p["id"]) for p in demo.get(f"/api/properties/{demo.id('p12')}")["partOf"]] == ["p16", "p11"]


def test_counts_everything_a_customer_owns_directly_or_as_part_of_a_whole(demo):
    c3 = _row(demo.get("/api/customers"), demo, "c3")
    assert c3["properties"] == 8  # p3, p8, p16 and its building with 4 units
    assert c3["taxIdMasked"].endswith("3453") and "taxId" not in c3


# ---------- history (api.test.ts "history") ----------


def test_a_propertys_history_has_its_ownership_leases_and_issues_newest_first(demo):
    history = demo.get(f"/api/properties/{demo.id('p1')}")["history"]
    assert [e["kind"] for e in history["events"]] == ["issue", "issue", "lease", "issue", "lease", "ownership"]
    dates = [e["date"] for e in history["events"]]
    assert sorted(dates, reverse=True) == dates


def test_history_sums_repair_costs_and_counts_tenants_and_professionals(demo):
    summary = demo.get(f"/api/properties/{demo.id('p1')}")["history"]["summary"]
    assert summary == {"leases": 2, "tenants": 2, "issues": 3, "repairCostMinor": 425_000, "professionals": 1}


def test_a_buildings_history_includes_its_units(demo):
    history = demo.get(f"/api/properties/{demo.id('p11')}")["history"]
    leased = {demo.sid(e["lease"]["property"]["id"]) for e in history["events"] if e["kind"] == "lease"}
    assert leased == {"p12", "p13", "p14", "p15"}


def test_a_customers_history_has_only_leases_during_their_ownership(demo):
    # c2 owned p7 until 2015; its later tenants belong to the next owner's history.
    history = demo.get(f"/api/customers/{demo.id('c2')}")["history"]
    assert sorted(demo.sid(e["property"]["id"]) for e in history["events"] if e["kind"] == "ownership") == ["p2", "p7"]
    assert {demo.sid(e["lease"]["property"]["id"]) for e in history["events"] if e["kind"] == "lease"} == {"p2"}


# ---------- customers, tenants and leases ----------


def test_customer_card(demo):
    card = demo.get(f"/api/customers/{demo.id('c2')}")
    assert [demo.sid(p["id"]) for p in card["properties"]] == ["p2"]
    assert [demo.sid(t["tenant"]["id"]) for t in card["tenants"]] == ["t2"]
    assert [(demo.sid(p["property"]["id"]), p["endDate"]) for p in card["pastProperties"]] == [("p7", "2015-11-30")]


def test_tenants_with_their_current_leases(demo):
    t5 = _row(demo.get("/api/tenants"), demo, "t5")
    assert sorted(demo.sid(lease["id"]) for lease in t5["leases"]) == ["l5", "l9"]
    card = demo.get(f"/api/tenants/{demo.id('t3')}")
    assert [demo.sid(lease["id"]) for lease in card["leases"]] == ["l3", "l15"]  # newest first


def test_a_lease_knows_its_days_left_and_the_owner_even_when_inherited(demo):
    leases = demo.get(f"/api/properties/{demo.id('p14')}")["leases"]
    assert demo.sid(leases[0]["customer"]["id"]) == "c3"  # p14 is in the complex c3 owns
    l1 = demo.get(f"/api/properties/{demo.id('p1')}")["leases"][0]
    assert (demo.sid(l1["id"]), l1["daysLeft"], l1["monthlyRentMinor"]) == ("l1", 30, 650_000)


def test_area_and_shares_are_numbers(demo):
    p1 = demo.get(f"/api/properties/{demo.id('p1')}")["property"]
    assert p1["areaSqm"] == 78 and p1["rooms"] == 3.5 and p1["owners"][0]["sharePercent"] == 100


# ---------- changes ----------


def _audit(entity_id: str) -> list[tuple]:
    with owner_engine().connect() as conn:
        return [tuple(r) for r in conn.execute(text("SELECT action, detail FROM audit_events WHERE entity_id = :id ORDER BY at"), {"id": entity_id})]


def test_editing_a_customer_logs_which_fields_changed_not_the_values(demo):
    c1 = demo.id("c1")
    r = demo.client.patch(f"/api/customers/{c1}", json={"notes": "Prefers calls after 18:00", "phone": "+972521234567"})
    assert r.status_code == 200 and r.json()["notes"] == "Prefers calls after 18:00"
    assert _audit(c1) == [("customer.update", {"fields": ["notes"]})]  # the phone was the same
    assert demo.client.patch(f"/api/customers/{c1}", json={"name": None}).json() == {"detail": "name_required"}


def test_the_same_id_number_twice_is_refused(demo):
    r = demo.client.post("/api/customers", json={"kind": "individual", "name": "Copy", "taxId": "034-827-139", "phone": "+972500000002"})
    assert (r.status_code, r.json()) == (409, {"detail": "duplicate_tax_id"})
    r = demo.client.patch(f"/api/customers/{demo.id('c2')}", json={"taxId": "034827139"})
    assert r.status_code == 409
    new = demo.client.post("/api/customers", json={"kind": "individual", "name": "New Owner", "phone": "+972500000003"}).json()
    assert new["number"] == 107  # continues after the demo's numbers


def test_a_property_cannot_be_put_inside_itself(demo):
    complex_ = demo.id("p16")
    for inner in ("p16", "p11", "p12"):
        r = demo.client.patch(f"/api/properties/{complex_}", json={"parentId": demo.id(inner)})
        assert r.json() == {"detail": "parent_cycle"}, inner
    # Moving a unit out of its building to stand on its own is fine.
    assert demo.client.patch(f"/api/properties/{demo.id('p15')}", json={"parentId": None}).json()["parentId"] is None


def test_selling_ends_an_ownership_and_the_new_owner_takes_over(demo):
    c3_rows = lambda: _row(demo.get("/api/customers"), demo, "c3")["properties"]  # noqa: E731
    assert c3_rows() == 8
    # The complex is sold to c1 from today: end c3's ownership yesterday, add c1's.
    assert demo.client.patch(f"/api/ownerships/{demo.id('o13')}", json={"endDate": "2026-11-04"}).status_code == 200
    r = demo.client.post("/api/ownerships", json={"customerId": demo.id("c1"), "propertyId": demo.id("p16"), "startDate": "2026-11-05"})
    assert r.status_code == 201, r.text
    assert c3_rows() == 2  # p3 and p8 (owned directly)
    unit = demo.get(f"/api/properties/{demo.id('p12')}")["property"]
    assert [demo.sid(o["customer"]["id"]) for o in unit["owners"]] == ["c1"]
    c3_history = demo.get(f"/api/customers/{demo.id('c3')}")
    assert demo.id("p16") in [p["property"]["id"] for p in c3_history["pastProperties"]]


def test_owners_never_hold_more_than_100_percent_at_once(demo):
    p6 = demo.id("p6")  # c6 and c5, 50% each
    over = demo.client.post("/api/ownerships", json={"customerId": demo.id("c1"), "propertyId": p6, "sharePercent": 10, "startDate": "2026-01-01"})
    assert over.json() == {"detail": "shares_over_100"}
    # Before the current owners bought it, there is room.
    before = {"customerId": demo.id("c1"), "propertyId": p6, "startDate": "2015-01-01", "endDate": "2020-03-31"}
    assert demo.client.post("/api/ownerships", json=before).status_code == 201
    assert demo.client.patch(f"/api/ownerships/{demo.id('o9')}", json={"sharePercent": 60}).json() == {"detail": "shares_over_100"}


def test_a_new_lease_fills_a_vacant_unit(demo):
    tenant = demo.client.post("/api/tenants", json={"kind": "company", "name": "Example Ltd", "phone": "+97230000001", "taxId": "514000006"})
    assert tenant.status_code == 201 and tenant.json()["number"] == 513 and tenant.json()["taxIdMasked"] == "•••••0006"
    lease = {"propertyId": demo.id("p13"), "tenantId": tenant.json()["id"], "startDate": "2026-11-01", "endDate": "2027-10-31"}
    lease["monthlyRentMinor"] = 1_300_000
    assert demo.client.post("/api/leases", json=lease).status_code == 201
    assert demo.get(f"/api/properties/{demo.id('p11')}")["property"]["units"] == {"occupied": 4, "total": 4}
    assert demo.client.post("/api/leases", json={**lease, "endDate": "2026-01-01"}).status_code == 422  # ends before it starts


def test_revealing_a_tenants_id_number_is_logged(demo):
    t3 = demo.id("t3")
    assert demo.client.post(f"/api/tenants/{t3}/reveal-tax-id").json() == {"taxId": "514998871"}
    assert _audit(t3) == [("tenant.reveal_tax_id", None)]


def test_roles(demo, make_person):
    ops = make_person(demo.organization_id, Role.operations).sign_in()
    assert ops.get("/api/tenants").status_code == 200
    assert ops.post("/api/tenants", json={"kind": "individual", "name": "X", "phone": "+972500000004"}).status_code == 403
    assert ops.patch(f"/api/customers/{demo.id('c1')}", json={"notes": "x"}).status_code == 403
    assert ops.post("/api/ownerships", json={"customerId": demo.id("c1"), "propertyId": demo.id("p9"), "startDate": "2026-01-01"}).status_code == 403
    assert ops.patch(f"/api/leases/{demo.id('l1')}", json={"monthlyRentMinor": 1}).status_code == 403


def test_another_organization_sees_none_of_it(demo, make_org, make_person):
    other = make_person(make_org()).sign_in()
    assert other.get("/api/customers").json() == [] and other.get("/api/properties").json() == [] and other.get("/api/tenants").json() == []
    for path in (f"/api/customers/{demo.id('c1')}", f"/api/properties/{demo.id('p1')}", f"/api/tenants/{demo.id('t1')}"):
        assert other.get(path).status_code == 404
    assert other.patch(f"/api/leases/{demo.id('l1')}", json={"monthlyRentMinor": 1}).status_code == 404
    lease = {"propertyId": demo.id("p13"), "tenantId": demo.id("t1"), "startDate": "2026-11-01", "endDate": "2027-10-31", "monthlyRentMinor": 1}
    assert other.post("/api/leases", json=lease).json() == {"detail": "unknown_property"}
