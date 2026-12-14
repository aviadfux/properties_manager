"""Green Invoice: connecting with an API key, and one document per verified payment, never two.

A fake Green Invoice answers in place of the real one (the shapes of morning's OpenAPI file, 2026-12-13).
All data is invented.
"""

import json
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import invoicing
from app.core import invoicing as rules
from app.db.models import Role
from app.db.session import owner_engine
from app.integrations import greeninvoice as gi


class FakeGreenInvoice:
    def __init__(self):
        self.calls: list[tuple[str, str, Any]] = []
        self.keys = {("key-1234", "secret-1")}
        self.clients: list[dict[str, Any]] = []
        self.documents: list[dict[str, Any]] = []
        self.fail_next: str | None = None  # "unreachable", "refuse", "lost" (created, but the answer is lost)

    def created(self) -> list[dict[str, Any]]:
        return [body for method, path, body in self.calls if method == "POST" and path == "/documents"]

    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
        data = json.loads(body) if body else None
        path = url.split("/api/v1", 1)[-1] if "/api/v1" in url else url.split(".dev", 1)[-1].split(".co", 1)[-1]
        self.calls.append((method, path, data))
        if path == "/idp/v1/oauth/token":
            if (data["client_id"], data["client_secret"]) not in self.keys:
                return 401, json.dumps({"error": "invalid_client", "error_description": "bad"}).encode()
            return 200, json.dumps({"accessToken": f"t-{data['client_id']}", "tokenType": "Bearer", "expiresAt": 4102444800}).encode()
        if headers.get("Authorization", "")[7:] not in {f"t-{k}" for k, _ in self.keys}:
            return 401, b'{"errorCode": 401, "errorMessage": "no"}'
        if path == "/documents/search":
            found = [d for d in self.documents if (data.get("description") or "") in d["description"]]
            return 200, json.dumps({"total": len(found), "items": found}).encode()
        if path == "/clients/search":
            return 200, json.dumps({"total": len(self.clients), "items": [c for c in self.clients if c["name"] == data["name"]]}).encode()
        if path == "/documents":
            mode, self.fail_next = self.fail_next, None
            if mode == "unreachable":
                raise gi.GreenInvoiceError("unreachable", "TimeoutError")
            if mode == "refuse":
                return 400, json.dumps({"errorCode": 2422, "errorMessage": "sums differ"}).encode()
            n = 50001 + len(self.documents)
            client_id = data["client"].get("id") or f"gi-client-{n}"
            doc = {"id": f"doc-{n}", "number": n, "description": data["description"], "url": {"origin": f"https://example.com/d/{n}"}}
            self.documents.append(doc)
            if mode == "lost":
                raise gi.GreenInvoiceError("unreachable", "TimeoutError")
            return 201, json.dumps({**doc, "type": data["type"], "signed": True, "lang": data["lang"], "client": {"id": client_id}}).encode()
        return 404, b'{"errorCode": 404}'


@pytest.fixture
def fake(monkeypatch):
    provider = FakeGreenInvoice()
    gi._tokens.clear()
    monkeypatch.setattr(invoicing, "make_client", lambda env, key_id, secret: gi.GreenInvoice(env, key_id, secret, transport=provider))
    return provider


def connect(demo, **extra):
    body = {"environment": "sandbox", "keyId": "key-1234", "keySecret": "secret-1", **extra}
    r = demo.client.put("/api/invoicing", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def verified_payment(demo, amount=100000, request="rq4") -> str:
    row = demo.client.post(f"/api/payment-requests/{demo.id(request)}/payments", json={"amountMinor": amount, "paidOn": "2026-11-04"}).json()
    payment = next(p for p in row["payments"] if p["status"] == "pending")
    r = demo.client.post(f"/api/payments/{payment['id']}/verify")
    assert r.status_code == 200, r.text
    return payment["id"]


def documents(demo, **params):
    return demo.get("/api/documents", params)


# ---------- the connection ----------


def test_a_wrong_key_is_not_saved(demo, fake):
    r = demo.client.put("/api/invoicing", json={"environment": "sandbox", "keyId": "key-9999", "keySecret": "nope"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invoicing_not_authorized"
    assert demo.get("/api/invoicing")["connected"] is False


def test_the_key_is_checked_stored_encrypted_and_never_shown(demo, fake):
    out = connect(demo)
    assert out["connected"] and out["environment"] == "sandbox" and out["keyHint"] == "1234"
    assert "secret" not in json.dumps(demo.get("/api/invoicing")).lower()
    with Session(owner_engine()) as db:
        key_id, secret = db.execute(text("SELECT key_id, key_secret FROM invoicing_accounts")).one()
    assert "key-1234" not in key_id and "secret-1" not in secret
    assert demo.client.post("/api/invoicing/test").status_code == 200
    assert demo.client.patch("/api/invoicing", json={"issueOnVerify": False}).json()["issueOnVerify"] is False
    assert demo.client.delete("/api/invoicing").status_code == 204
    assert demo.get("/api/invoicing")["connected"] is False


def test_only_the_managing_director_connects(demo, fake, make_person):
    finance = make_person(demo.organization_id, Role.finance).sign_in()
    r = finance.put("/api/invoicing", json={"environment": "sandbox", "keyId": "key-1234", "keySecret": "secret-1"})
    assert r.status_code == 403
    assert finance.get("/api/invoicing").status_code == 200  # may see whether it is connected


# ---------- issuing ----------


def test_a_verified_payment_gets_an_invoice_receipt(demo, fake):
    connect(demo)
    payment_id = verified_payment(demo)
    [doc] = documents(demo)
    assert doc["status"] == "issued" and doc["paymentId"] == payment_id and doc["number"] == "50001"
    assert doc["documentType"] == 320 and doc["url"] == "https://example.com/d/50001" and doc["requestNumber"] == 2204
    [body] = fake.created()
    assert body["type"] == 320 and body["lang"] == "en" and body["currency"] == "ILS" and body["vatType"] == 0
    assert body["income"] == [{"description": body["income"][0]["description"], "quantity": 1, "price": 1000.0, "currency": "ILS", "vatType": 1}]
    assert body["payment"] == [{"date": "2026-11-04", "type": 4, "price": 1000.0, "currency": "ILS"}]
    assert body["client"]["add"] is True and body["client"]["name"] == "David Miller"
    assert set(body["client"]) <= {"name", "add", "taxId", "emails", "address"}  # what the document needs, no more
    reference = body["description"].rsplit("(", 1)[1].rstrip(")")
    assert reference.startswith("PM-")
    # Green Invoice's client id is kept: the next document uses it.
    assert demo.get(f"/api/payment-requests/{demo.id('rq4')}")["customer"]["id"]
    verified_payment(demo, amount=50000)
    assert fake.created()[1]["client"] == {"id": "gi-client-50001"}


def test_never_two_documents_for_one_payment(demo, fake):
    connect(demo)
    payment_id = verified_payment(demo)
    again = demo.client.post(f"/api/payments/{payment_id}/document")
    assert again.status_code == 200 and again.json()["number"] == "50001"
    assert len(fake.created()) == 1 and len(documents(demo)) == 1


def test_issued_by_hand_when_not_on_verify(demo, fake):
    connect(demo, issueOnVerify=False)
    payment_id = verified_payment(demo)
    assert documents(demo) == [] and fake.created() == []
    r = demo.client.post(f"/api/payments/{payment_id}/document")
    assert r.status_code == 200 and r.json()["status"] == "issued"


def test_an_exempt_dealer_issues_a_receipt(demo, fake):
    demo.client.patch("/api/organization", json={"vatMode": "exempt"})
    connect(demo)
    verified_payment(demo)
    [body] = fake.created()
    assert body["type"] == 400 and body["income"][0]["vatType"] == 2
    assert documents(demo)[0]["documentType"] == 400


def test_not_connected_or_not_verified_is_refused(demo, fake):
    payment_id = verified_payment(demo)
    assert demo.client.post(f"/api/payments/{payment_id}/document").json()["detail"] == "not_connected"
    connect(demo)
    row = demo.client.post(f"/api/payment-requests/{demo.id('rq4')}/payments", json={"amountMinor": 100, "paidOn": "2026-11-04"}).json()
    pending = next(p for p in row["payments"] if p["status"] == "pending")
    assert demo.client.post(f"/api/payments/{pending['id']}/document").json()["detail"] == "payment_not_verified"


def test_a_lost_answer_is_found_before_retrying_not_issued_again(demo, fake):
    connect(demo)
    fake.fail_next = "lost"  # Green Invoice created it, but the answer never came back
    verified_payment(demo)
    [doc] = documents(demo, status="failed")
    assert "unknown" in doc["error"] and doc["attempts"] == 1
    retried = demo.client.post(f"/api/documents/{doc['id']}/retry").json()
    assert retried["status"] == "issued" and retried["number"] == "50001" and retried["attempts"] == 2
    assert len(fake.documents) == 1  # found, not created twice


def test_a_refused_document_is_listed_and_retried(demo, fake):
    connect(demo)
    fake.fail_next = "refuse"
    verified_payment(demo)
    [doc] = documents(demo, status="failed")
    assert doc["error"].startswith("refused: 2422")
    [item] = [t for t in demo.get("/api/todo") if t["kind"] == "document_failed"]
    assert item["document"]["id"] == doc["id"] and item["requestNumber"] == 2204
    retried = demo.client.post(f"/api/documents/{doc['id']}/retry").json()
    assert retried["status"] == "issued" and len(fake.documents) == 1
    assert not any(t["kind"] == "document_failed" for t in demo.get("/api/todo"))


def test_unreachable_is_failed_and_safe_to_retry(demo, fake):
    connect(demo)
    fake.fail_next = "unreachable"
    verified_payment(demo)
    [doc] = documents(demo, status="failed")
    assert doc["error"].startswith("unreachable")
    assert demo.client.post(f"/api/documents/{doc['id']}/retry").json()["status"] == "issued"
    assert len(fake.documents) == 1


def test_several_clients_with_the_name_wait_for_a_person(demo, fake):
    fake.clients = [{"id": "gi-a", "name": "David Miller"}, {"id": "gi-b", "name": "David Miller"}]
    connect(demo)
    verified_payment(demo)
    [doc] = documents(demo, status="failed")
    assert doc["error"].startswith("client_ambiguous") and fake.created() == []
    assert demo.client.put(f"/api/customers/{doc['customerId']}/invoicing-client", json={"clientId": "gi-b"}).status_code == 204
    assert demo.client.post(f"/api/documents/{doc['id']}/retry").json()["status"] == "issued"
    assert fake.created()[0]["client"] == {"id": "gi-b"}


def test_documents_are_kept_apart_by_organization(demo, fake, make_org, make_person):
    connect(demo)
    verified_payment(demo)
    other = make_person(make_org("Other")).sign_in()
    assert other.get("/api/documents").json() == []
    assert other.get("/api/invoicing").json()["connected"] is False


# ---------- the rules ----------


def test_picking_the_client():
    same = [{"id": "1", "name": "Dana Levi", "taxId": "000000018"}, {"id": "2", "name": "Dana  Levi"}]
    assert rules.pick_client([], name="Dana Levi", tax_id=None) is None
    assert rules.pick_client(same[:1], name="dana levi", tax_id=None) == "1"
    assert rules.pick_client(same, name="Dana Levi", tax_id="000-000-018") == "1"
    with pytest.raises(rules.AmbiguousClient):
        rules.pick_client(same, name="Dana Levi", tax_id=None)
    # Same name, another ID number: another person, so a new client.
    assert rules.pick_client(same[:1], name="Dana Levi", tax_id="000000026") is None


def test_vat_modes_and_the_organization_setting(demo):
    assert rules.document_type("before_vat") == rules.document_type("including_vat") == 320
    assert rules.document_type("exempt") == 400
    org = demo.get("/api/organization")
    assert org["vatMode"] == "before_vat" and org["vatRate"] == 18.0
    out = demo.client.patch("/api/organization", json={"vatMode": "including_vat", "vatRate": 17}).json()
    assert out["vatMode"] == "including_vat" and out["vatRate"] == 17.0
    assert demo.client.patch("/api/organization", json={"vatMode": None}).status_code == 422
    assert demo.client.patch("/api/organization", json={"vatRate": 100}).status_code == 422


def test_the_settings_page_clears_a_detail_with_null(demo):
    # The page sends only what changed, and null for a detail that was cleared.
    out = demo.client.patch("/api/organization", json={"phone": None, "email": None, "vatMode": "before_vat", "vatRate": 18})
    assert out.status_code == 200, out.text
    assert out.json().get("phone") is None and out.json().get("email") is None
    assert demo.client.patch("/api/organization", json={"phone": ""}).status_code == 422  # why the page sends null
