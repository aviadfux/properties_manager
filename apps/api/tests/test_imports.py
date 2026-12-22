"""Importing owners, properties and tenants from contracts, through the API: read, check, save.
All names, numbers and addresses are invented."""

import base64

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditEvent, Role
from app.db.session import owner_engine
from tests.test_contracts import LEASE_BLOCKS, LEASE_LABELED, SCREENS

TERMS = {"feeModel": "fixed", "feeMinor": 50000, "language": "he", "startDate": "2027-01-01"}
OWNER = {"kind": "individual", "name": "Noa Example", "phone": "052-000-0001", "taxId": "123456782"}
CO_OWNER = {"kind": "individual", "name": "Uri Example", "phone": "052-000-0002"}
NEW_PROPERTY = {"kind": "apartment", "address": "Sample St 99", "city": "Sampletown", "unit": "1"}


# ---------- reading ----------


def test_reads_an_agreement_and_matches_what_is_already_in_the_system(demo):
    r = demo.client.post("/api/contracts/read-text", json={"text": SCREENS["extracts"]["israeli_layout"]["text"]})
    assert r.status_code == 200, r.text
    reading = r.json()
    assert reading["kind"] == "agreement"
    a = reading["agreement"]
    assert a["customer"]["name"]["value"] == "דנה כץ" and a["customer"]["matches"] == []
    assert a["terms"]["feeModel"]["value"] == "percent_with_minimum" and a["terms"]["startDate"]["how"] == "pattern"
    [prop] = a["properties"]
    assert demo.sid(prop["property"]["id"]) == "p1"  # by block and parcel
    assert prop["parts"] == {"block": "6123", "parcel": "45", "unit": "5", "address": "הרצל 12", "city": "רמת גן"}


def test_reads_a_word_file_sent_as_the_body(demo):
    data = base64.b64decode(SCREENS["words"]["ag1_he"]["base64"])
    r = demo.client.post("/api/contracts/read", params={"fileName": "agreement.docx"}, content=data)
    assert r.status_code == 200, r.text
    a = r.json()["agreement"]
    assert [(demo.sid(m["id"]), m["by"]) for m in a["customer"]["matches"]] == [("c1", "taxId")]
    assert [demo.sid(p["property"]["id"]) for p in a["properties"]] == ["p1", "p9"]


def test_a_file_that_cannot_be_read_says_why(demo):
    r = demo.client.post("/api/contracts/read", params={"fileName": "scan.pdf"}, content=b"%PDF-1.7")
    assert r.status_code == 422 and r.json()["detail"] == {"code": "document_unreadable", "problem": "unreadable"}
    r = demo.client.post("/api/contracts/read", params={"fileName": "big.txt"}, content=b"x" * (5 * 1024 * 1024 + 1))
    assert r.status_code == 413


def test_reads_a_lease_with_its_tenants_landlord_and_property(demo):
    lease = demo.client.post("/api/contracts/read-text", json={"text": LEASE_LABELED}).json()
    assert lease["kind"] == "lease"
    x = lease["lease"]
    assert [t["name"]["value"] for t in x["tenants"]] == ["נועה לוי", "אורי לוי"]
    assert [(demo.sid(m["id"]), m["by"]) for m in x["landlord"]["matches"]] == [("c1", "taxId")]
    assert demo.sid(x["properties"][0]["property"]["id"]) == "p9"
    assert x["terms"]["monthlyRentMinor"]["value"] == 550000
    blocks = demo.client.post("/api/contracts/read-text", json={"text": LEASE_BLOCKS}).json()["lease"]
    assert blocks["properties"][0]["parts"]["rooms"] == 3.5


def test_who_may_read_which_contract_and_the_audit_log(demo, make_person):
    agreement = {"text": SCREENS["extracts"]["free_text"]["text"]}
    manager = make_person(demo.organization_id, Role.property_manager).sign_in()
    assert manager.post("/api/contracts/read-text", json={"text": LEASE_LABELED}).status_code == 200
    assert manager.post("/api/contracts/read-text", json=agreement).status_code == 403  # agreements are the Managing Director's
    accountant = make_person(demo.organization_id, Role.accountant).sign_in()
    assert accountant.post("/api/contracts/read-text", json={"text": LEASE_LABELED}).status_code == 403
    with Session(owner_engine()) as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.action == "contract.read")).all()
    assert [e.detail for e in events] == [{"kind": "lease"}]  # which kind, never what it says


# ---------- importing an agreement: owners, new properties, ownership ----------


def test_import_creates_owners_a_new_property_and_who_owns_what(demo):
    body = {
        "customer": OWNER,
        "coOwners": [{"customer": CO_OWNER}],
        "agreement": {**TERMS, "properties": [{"new": NEW_PROPERTY}, {"id": demo.id("p5")}]},
        "ownershipStart": "2026-01-01",  # owners already now (today is the sample's day, 2026-11-05)
    }
    r = demo.client.post("/api/agreements/import", json=body)
    assert r.status_code == 201, r.text
    result = r.json()
    [new_id] = result["createdPropertyIds"]
    assert len(result["coOwnerIds"]) == 1 and result["ownershipsCreated"] == 2
    assert result["propertiesWithOwners"] == [demo.id("p5")]  # already owned: left as it was
    agreement = demo.get(f"/api/agreements/{result['agreementId']}")
    assert agreement["propertyIds"] == [new_id, demo.id("p5")]  # the document's order
    owners = demo.get(f"/api/properties/{new_id}")["property"]["owners"]
    assert sorted((o["customer"]["name"], o["sharePercent"]) for o in owners) == [("Noa Example", 50.0), ("Uri Example", 50.0)]


def test_shares_must_add_up_to_100(demo):
    body = {
        "customer": OWNER,
        "ownerSharePercent": 60,
        "coOwners": [{"customer": CO_OWNER, "sharePercent": 30}],
        "agreement": {**TERMS, "properties": [{"new": NEW_PROPERTY}]},
    }
    r = demo.client.post("/api/agreements/import", json=body)
    assert r.status_code == 422
    assert [c["code"] for c in r.json()["detail"]["checks"] if c["level"] == "error"] == ["shares_not_100"]
    body["coOwners"][0]["sharePercent"] = None
    checks = demo.client.post("/api/agreements/import/check", json=body).json()
    assert "share_missing" in [c["code"] for c in checks]
    body["recordOwnership"] = False  # no ownership: shares do not matter
    assert demo.client.post("/api/agreements/import", json=body).status_code == 201


def test_a_new_property_that_is_already_in_the_system_is_flagged(demo):
    p1 = demo.get(f"/api/properties/{demo.id('p1')}")["property"]
    same = {"kind": "apartment", "address": p1["address"], "city": p1["city"], "unit": p1["unit"]}
    checks = demo.client.post("/api/agreements/import/check", json={"customer": OWNER, "agreement": {**TERMS, "properties": [{"new": same}]}}).json()
    assert "new_property_exists" in [c["code"] for c in checks]


# ---------- importing a lease ----------


def _lease(demo, **changes):
    body = {
        "tenants": [
            {"tenant": {"kind": "individual", "name": "נועה לוי", "phone": "052-000-0001", "taxId": "123456782", "email": "Noa@Example.com"}},
            {"tenant": {"kind": "individual", "name": "אורי לוי", "phone": "052-000-0002"}},
        ],
        "property": {"new": NEW_PROPERTY},
        "startDate": "2026-12-01",
        "endDate": "2027-11-30",
        "monthlyRentMinor": 550000,
    }
    return {**body, **changes}


def test_import_a_lease_with_two_tenants_and_a_new_property(demo):
    r = demo.client.post("/api/leases/import", json=_lease(demo, startDate="2026-11-01"))  # running today
    assert r.status_code == 201, r.text
    result = r.json()
    assert result["propertyCreated"] is True and result["created"] == [True, True] and len(result["leaseIds"]) == 2
    tenant = demo.get(f"/api/tenants/{result['tenantIds'][0]}")
    assert tenant["tenant"]["phone"] == "+972520000001" and tenant["tenant"]["email"] == "noa@example.com"
    assert [lease["monthlyRentMinor"] for lease in tenant["leases"]] == [550000]
    assert demo.get(f"/api/properties/{result['propertyId']}")["property"]["occupancy"] == "occupied"


def test_lease_checks_warn_about_the_property_and_the_landlord(demo):
    lease = demo.get("/api/properties", None)
    occupied = next(p for p in lease if p["occupancy"] == "occupied" and not p["parts"])
    body = _lease(demo, property={"id": occupied["id"]}, landlord={"name": "Someone Else", "taxId": "000000018"})
    codes = [c["code"] for c in demo.client.post("/api/leases/import/check", json=body).json()]
    assert "property_occupied" in codes and "landlord_not_owner" in codes
    building = next(p for p in lease if p["parts"])
    codes = [c["code"] for c in demo.client.post("/api/leases/import/check", json=_lease(demo, property={"id": building["id"]})).json()]
    assert "property_has_parts" in codes


def test_a_lease_that_fails_its_checks_is_refused(demo):
    r = demo.client.post("/api/leases/import", json=_lease(demo, tenants=[], endDate="2026-11-01", monthlyRentMinor=None))
    assert r.status_code == 422
    assert [c["code"] for c in r.json()["detail"]["checks"]] == ["no_tenants", "end_before_start", "rent_missing"]


def test_a_lease_for_an_existing_tenant_only_fills_empty_details(demo):
    t = demo.get("/api/tenants")[0]
    body = _lease(
        demo,
        tenants=[{"tenant": {"kind": "individual", "name": t["name"], "phone": t["phone"], "email": "new@example.com"}, "existingTenantId": t["id"]}],
    )
    r = demo.client.post("/api/leases/import", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["created"] == [False]
    assert r.json()["filled"] == ([["email"]] if not t["email"] else [[]])


def test_lease_import_roles_and_isolation(demo, make_person, make_org):
    operations = make_person(demo.organization_id, Role.operations).sign_in()
    assert operations.post("/api/leases/import", json=_lease(demo)).status_code == 403
    other = make_person(make_org("Other")).sign_in()
    r = other.post("/api/leases/import", json=_lease(demo, property={"id": demo.id("p1")}))
    assert r.status_code == 422 and r.json()["detail"] == "unknown_property"
