"""Management agreements: the screens' answers on the sample data, saving with checks, import, signing,
roles and isolation. All data is invented."""

import copy

from app.db.models import Role
from tests.conftest import CUSTOMER
from tests.screens import expected, without_empty

TERMS = {"feeModel": "fixed", "feeMinor": 50000, "language": "he"}


def _ids(demo, value):
    """The screens' inputs use sample ids (c1, p3): the same records in this organization."""
    value = copy.deepcopy(value)
    for key in ("customerId", "existingCustomerId"):
        if key in value:
            value[key] = demo.id(value[key])
    if "propertyIds" in value:
        value["propertyIds"] = [demo.id(p) for p in value["propertyIds"]]
    if "agreement" in value:
        value["agreement"] = _ids(demo, value["agreement"])
    return value


def _checks(rows):
    return [without_empty(c) for c in rows]


# ---------- the same answers as the screens ----------


def test_list_and_statuses_match_the_screens(demo):
    want = expected()
    rows = demo.get("/api/agreements")
    assert [demo.sid(r["id"]) for r in rows] == want["order"]
    assert {demo.sid(r["id"]): r["status"] for r in rows} == want["statuses"]
    ag1 = next(r for r in rows if demo.sid(r["id"]) == "ag1")
    assert [demo.sid(p) for p in ag1["propertyIds"]] == ["p1", "p9"]  # main property first
    assert ag1["feePercent"] == 8.5 and ag1["feeMinor"] == 40000 and ag1["billingFrequency"] == "quarterly"
    assert [demo.sid(r["id"]) for r in demo.get("/api/agreements", {"customer_id": demo.id("c3")})] == ["ag2"]


def test_what_each_document_must_state_matches_the_screens(demo):
    for sample_id, by_locale in expected()["agreementRecords"].items():
        for locale, want in by_locale.items():
            got = demo.get(f"/api/agreements/{demo.id(sample_id)}/record", {"locale": locale})
            assert without_empty(got) == without_empty(want), (sample_id, locale)


def test_checks_for_new_agreements_match_the_screens(demo):
    for name, case in expected()["newAgreements"].items():
        r = demo.client.post("/api/agreements/check", json=_ids(demo, case["input"]))
        assert r.status_code == 200, (name, r.text)
        assert _checks(r.json()) == case["checks"], name


def test_checks_for_imports_match_the_screens(demo):
    for name, case in expected()["imports"].items():
        r = demo.client.post("/api/agreements/import/check", json=_ids(demo, case["input"]))
        assert r.status_code == 200, (name, r.text)
        assert _checks(r.json()) == case["checks"], name


def test_matching_customers_and_properties_matches_the_screens(demo):
    want = expected()
    for case in want["customerMatches"]:
        got = demo.client.post("/api/agreements/customer-matches", json=case["input"]).json()
        assert [{"id": demo.sid(m["customer"]["id"]), "by": m["by"]} for m in got] == case["matches"], case["input"]
    texts = [m["text"] for m in want["propertyMatches"]]
    got = demo.client.post("/api/agreements/property-matches", json={"addresses": texts}).json()
    assert [without_empty({"text": m["text"], "id": demo.sid(m["property"]["id"]) if m["property"] else None}) for m in got] == want[
        "propertyMatches"
    ]


# ---------- creating and signing ----------


def test_create_a_draft_then_sign_it(demo):
    body = {**TERMS, "customerId": demo.id("c5"), "propertyIds": [demo.id("p5")], "startDate": "2026-12-01", "feePercent": 9}
    r = demo.client.post("/api/agreements", json=body)
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["number"] == 3005 and a["status"] == "draft" and a["source"] == "generated"
    assert a["feePercent"] is None  # only the fee of the chosen model is kept
    r = demo.client.post(f"/api/agreements/{a['id']}/sign", json={"on": "2026-11-05"})
    assert r.json()["status"] == "upcoming" and r.json()["signedAt"] == "2026-11-05"
    assert demo.client.post(f"/api/agreements/{a['id']}/sign", json={}).status_code == 409


def test_an_agreement_that_fails_its_checks_is_refused_with_the_reasons(demo):
    duplicate = expected()["newAgreements"]["duplicate"]["input"]
    r = demo.client.post("/api/agreements", json=_ids(demo, duplicate))
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "checks_failed"
    assert [c["code"] for c in r.json()["detail"]["checks"]] == ["duplicate_agreement"]
    r = demo.client.post("/api/agreements", json={**TERMS, "customerId": demo.id("c1"), "propertyIds": [demo.id("c2")], "startDate": "2027-01-01"})
    assert r.status_code == 422 and r.json()["detail"] == "unknown_property"


# ---------- import ----------


def test_import_creates_the_owner_with_normalized_details(demo):
    case = expected()["imports"]["new_owner"]["input"]
    body = _ids(demo, case)
    body["customer"]["email"] = " Noa@Example.com "
    body["agreement"]["fileName"] = "agreement.docx"
    r = demo.client.post("/api/agreements/import", json=body)
    assert r.status_code == 201, r.text
    result = r.json()
    assert result["created"] is True and result["filled"] == []
    customer = demo.get(f"/api/customers/{result['customerId']}")["customer"]
    assert customer["phone"] == "+972520000001" and customer["email"] == "noa@example.com"
    assert customer["preferredChannel"] == "email" and customer["taxIdMasked"] == "•••••6782"
    agreement = demo.get(f"/api/agreements/{result['agreementId']}")
    assert agreement["source"] == "imported" and agreement["fileName"] == "agreement.docx" and agreement["status"] == "draft"


def test_import_into_an_existing_customer_only_fills_empty_details(demo):
    body = {
        "customer": {
            "kind": "individual",
            "name": "רונית שפירא",
            "phone": "+972524567890",
            "email": "ronit@example.com",
            "billingAddress": "Changed 1",
        },
        "existingCustomerId": demo.id("c5"),
        "agreement": {**TERMS, "propertyIds": [demo.id("p5")], "startDate": "2027-01-01"},
    }
    r = demo.client.post("/api/agreements/import", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["created"] is False and r.json()["filled"] == ["email", "billingAddress"]
    body["existingCustomerId"] = demo.id("c1")
    body["agreement"]["startDate"] = "2027-02-01"
    r = demo.client.post("/api/agreements/import", json=body)
    assert r.json()["filled"] == []
    assert demo.get(f"/api/customers/{demo.id('c1')}")["customer"]["email"] == "yossi@example.com"  # never overwritten


def test_import_refuses_an_id_number_another_customer_has(demo):
    body = _ids(demo, expected()["imports"]["same_id_as_c1"]["input"])
    assert demo.client.post("/api/agreements/import", json=body).status_code == 409  # same ID = same person (stage 1 rule)


# ---------- roles and isolation ----------


def test_roles(demo, make_person):
    for role, can_read in ((Role.property_manager, True), (Role.finance, True), (Role.operations, False), (Role.accountant, False)):
        client = make_person(demo.organization_id, role).sign_in()
        assert (client.get("/api/agreements").status_code == 200) is can_read, role
        body = {**TERMS, "customerId": demo.id("c5"), "propertyIds": [], "startDate": "2027-01-01"}
        assert client.post("/api/agreements", json=body).status_code == 403, role
    manager = make_person(demo.organization_id, Role.property_manager).sign_in()
    record = manager.get(f"/api/agreements/{demo.id('ag1')}/record").json()
    assert record["taxId"] == "034827139"  # property managers may reveal ID numbers
    finance = make_person(demo.organization_id, Role.finance).sign_in()
    assert finance.post(f"/api/agreements/{demo.id('ag4')}/sign", json={}).status_code == 403


def test_another_organization_sees_nothing_and_cannot_point_at_our_records(demo, make_org, make_person):
    other = make_person(make_org("Other")).sign_in()
    assert other.get("/api/agreements").json() == []
    assert other.get(f"/api/agreements/{demo.id('ag1')}").status_code == 404
    customer = other.post("/api/customers", json=CUSTOMER).json()
    r = other.post("/api/agreements", json={**TERMS, "customerId": customer["id"], "propertyIds": [demo.id("p1")], "startDate": "2027-01-01"})
    assert r.status_code == 422 and r.json()["detail"] == "unknown_property"
    r = other.post("/api/agreements", json={**TERMS, "customerId": demo.id("c1"), "propertyIds": [], "startDate": "2027-01-01"})
    assert r.status_code == 422 and r.json()["detail"] == "unknown_customer"
    assert other.get("/api/form-templates").json() == []
