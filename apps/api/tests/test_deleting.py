"""Deleting records made by mistake: only what nothing refers to; the audit log keeps that it happened."""

from sqlalchemy import text

from app.db.models import Role
from app.db.session import owner_engine
from tests.conftest import CUSTOMER, PROPERTY

TENANT = {"kind": "individual", "name": "Tal Example", "phone": "+972500000002"}


def _actions(entity_id: str) -> list[str]:
    with owner_engine().connect() as conn:
        return [r.action for r in conn.execute(text("SELECT action FROM audit_events WHERE entity_id = :id ORDER BY at"), {"id": entity_id})]


def _setup(client):
    customer = client.post("/api/customers", json=CUSTOMER).json()
    prop = client.post("/api/properties", json=PROPERTY).json()
    tenant = client.post("/api/tenants", json=TENANT).json()
    ownership = client.post("/api/ownerships", json={"customerId": customer["id"], "propertyId": prop["id"], "startDate": "2026-01-01"}).json()
    lease = {"propertyId": prop["id"], "tenantId": tenant["id"], "startDate": "2026-01-01", "endDate": "2026-12-31", "monthlyRentMinor": 400_000}
    lease = client.post("/api/leases", json=lease).json()
    return customer, prop, tenant, ownership, lease


def test_a_wrong_import_is_removed_lease_first(make_org, make_person):
    client = make_person(make_org()).sign_in()
    customer, prop, tenant, ownership, lease = _setup(client)

    # Still in use: refused, and the answer says by what.
    refused = client.delete(f"/api/tenants/{tenant['id']}")
    assert refused.status_code == 409 and refused.json() == {"detail": {"code": "in_use", "used_by": ["leases"]}}
    assert client.delete(f"/api/properties/{prop['id']}").json()["detail"]["used_by"] == ["leases"]

    assert client.delete(f"/api/leases/{lease['id']}").status_code == 204
    assert client.delete(f"/api/tenants/{tenant['id']}").status_code == 204
    # The property takes its ownerships with it; then the customer is free.
    assert client.delete(f"/api/properties/{prop['id']}").status_code == 204
    assert client.delete(f"/api/customers/{customer['id']}").status_code == 204

    assert client.get("/api/customers").json() == [] and client.get("/api/properties").json() == []
    assert client.get("/api/tenants").json() == []
    assert client.get(f"/api/customers/{customer['id']}").status_code == 404
    assert _actions(tenant["id"]) == ["tenant.create", "tenant.delete"]
    assert _actions(ownership["id"]) == ["ownership.create", "ownership.delete"]
    assert _actions(customer["id"]) == ["customer.create", "customer.delete"]


def test_an_ownership_alone_can_be_removed(make_org, make_person):
    client = make_person(make_org()).sign_in()
    customer, _, _, ownership, _ = _setup(client)
    assert client.delete(f"/api/ownerships/{ownership['id']}").status_code == 204
    assert client.delete(f"/api/customers/{customer['id']}").status_code == 204


def test_a_customer_takes_their_ownerships_and_the_property_stays(make_org, make_person):
    client = make_person(make_org()).sign_in()
    customer, prop, _, ownership, _ = _setup(client)
    assert client.delete(f"/api/customers/{customer['id']}").status_code == 204
    assert client.get(f"/api/properties/{prop['id']}").json()["property"]["owners"] == []
    assert _actions(ownership["id"]) == ["ownership.create", "ownership.delete"]


def test_a_building_with_units_stays(make_org, make_person):
    client = make_person(make_org()).sign_in()
    building = client.post("/api/properties", json={**PROPERTY, "kind": "building", "unit": None}).json()
    client.post("/api/properties", json={**PROPERTY, "parentId": building["id"]})
    assert client.delete(f"/api/properties/{building['id']}").json()["detail"]["used_by"] == ["properties"]


def test_history_keeps_demo_records(demo):
    # A customer with agreements, issues and payment requests is made inactive, not deleted.
    used = demo.client.delete(f"/api/customers/{demo.id('c1')}").json()["detail"]["used_by"]
    assert {"issues", "management_agreements", "payment_requests"} <= set(used) and "ownerships" not in used
    assert demo.client.get(f"/api/customers/{demo.id('c1')}").status_code == 200


def test_a_tenant_who_reported_an_issue_stays(demo):
    t9 = demo.id("t9")  # reported issues; their leases are removed first
    for lease in demo.get(f"/api/tenants/{t9}")["leases"]:
        assert demo.client.delete(f"/api/leases/{lease['id']}").status_code == 204
    assert demo.client.delete(f"/api/tenants/{t9}").json()["detail"]["used_by"] == ["issues"]


def test_roles_and_organizations(make_org, make_person):
    org = make_org()
    customer, prop, tenant, ownership, lease = _setup(make_person(org).sign_in())
    for role in (Role.operations, Role.finance, Role.accountant):
        client = make_person(org, role).sign_in()
        records = {"customers": customer, "properties": prop, "tenants": tenant, "leases": lease, "ownerships": ownership}
        for kind, row in records.items():
            assert client.delete(f"/api/{kind}/{row['id']}").status_code == 403
    # Another organization's record is not found, not deleted.
    other = make_person(make_org()).sign_in()
    assert other.delete(f"/api/leases/{lease['id']}").status_code == 404
    assert other.delete(f"/api/customers/{customer['id']}").status_code == 404


AGREEMENT = {"startDate": "2026-01-01", "feeModel": "fixed", "feeMinor": 50_000, "plusVat": True, "billingFrequency": "monthly", "language": "he"}


def test_an_agreement_made_by_mistake_is_removed_and_frees_its_customer(make_org, make_person):
    client = make_person(make_org()).sign_in()
    customer, prop, *_ = _setup(client)
    made = client.post("/api/agreements", json={**AGREEMENT, "customerId": customer["id"], "propertyIds": [prop["id"]]})
    assert made.status_code == 201, made.text
    agreement = made.json()

    # The agreement keeps the customer and the property.
    assert "management_agreements" in client.delete(f"/api/customers/{customer['id']}").json()["detail"]["used_by"]
    assert "agreement_properties" in client.delete(f"/api/properties/{prop['id']}").json()["detail"]["used_by"]

    assert client.delete(f"/api/agreements/{agreement['id']}").status_code == 204
    assert client.get(f"/api/agreements/{agreement['id']}").status_code == 404
    assert client.get("/api/agreements").json() == []
    assert client.get(f"/api/properties/{prop['id']}").status_code == 200  # the property stays
    assert _actions(agreement["id"])[-1] == "agreement.delete"
    assert client.delete(f"/api/customers/{customer['id']}").status_code == 204


def test_only_the_managing_director_deletes_agreements(demo, make_org, make_person):
    agreement = demo.get("/api/agreements")[0]
    for role in (Role.operations, Role.finance, Role.accountant):
        assert make_person(demo.organization_id, role).sign_in().delete(f"/api/agreements/{agreement['id']}").status_code == 403
    assert make_person(make_org()).sign_in().delete(f"/api/agreements/{agreement['id']}").status_code == 404
    assert demo.client.delete(f"/api/agreements/{agreement['id']}").status_code == 204
