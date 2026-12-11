"""Organization details, form templates and generated forms: the same text as the screens, ID numbers
only for those who may reveal them, every generation in the audit log. All data is invented."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import formatting as fmt
from app.core.templates import AGREEMENT_REQUIRED, missing_required, render, to_blocks
from app.db.models import AuditEvent, Role
from app.db.session import owner_engine
from tests.screens import expected, without_empty

CONTEXTS = ["lease", "property", "customer", "tenant", "issue", "agreement"]


# ---------- formatting: the browser's own output (Intl, he-IL / en-IL) ----------


@pytest.mark.parametrize(
    ("minor", "he", "en"),
    [
        (40000, "‏400 ‏₪", "₪400"),
        (123456700, "‏1,234,567 ‏₪", "₪1,234,567"),
        (1250, "‏12.50 ‏₪", "₪12.50"),
    ],
)
def test_money_as_the_browser_writes_it(minor, he, en):
    assert fmt.money(minor, "he") == he
    assert fmt.money(minor, "en") == en


def test_dates_as_the_browser_writes_them():
    he = ["בינו׳", "בפבר׳", "במרץ", "באפר׳", "במאי", "ביוני", "ביולי", "באוג׳", "בספט׳", "באוק׳", "בנוב׳", "בדצמ׳"]
    en = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sept", "Oct", "Nov", "Dec"]
    for month in range(1, 13):
        assert fmt.day(date(2026, month, 15), "he") == f"15 {he[month - 1]} 2026"
        assert fmt.day(date(2026, month, 15), "en") == f"15 {en[month - 1]} 2026"
    # A time is a day in Israel: 23:30 UTC on 4 Nov is already 5 Nov there.
    assert fmt.day(datetime(2026, 11, 4, 23, 30, tzinfo=UTC), "en") == "5 Nov 2026"
    assert fmt.numeric_date(date(2026, 3, 1)) == "01/03/2026"
    assert fmt.phone("+972521234567") == "052-123-4567"
    assert fmt.phone("+97236123456") == "03-612-3456"
    assert fmt.number(8.5) == "8.5" and fmt.number(7) == "7"


# ---------- template rules (apps/admin/src/data/templates.test.ts) ----------


def test_render_fills_known_fields_and_reports_the_rest():
    r = render("{{customer.name}} / {{ customer.email }} / {{lease.rent}}", "customer", {"customer.name": "Dana\nExample", "customer.email": ""})
    assert r.text == "Dana Example / — / {{lease.rent}}"  # a line break in a one-line field stays on one line
    assert r.missing == ["customer.email"] and r.unknown == ["lease.rent"]
    assert render("{{agreement.properties}}", "agreement", {"agreement.properties": " - a\n- b "}).text == "- a\n- b"
    assert render("{{customer.name}}", "customer", {"customer.name": "{{today}}"}).text == "{{today}}"  # never expanded again


def test_blocks_and_required_fields():
    assert [b["type"] for b in to_blocks("# T\n## S\n### s\n- b\n[ ] c\n---\ntext\n\n")] == [
        "title",
        "section",
        "subsection",
        "bullet",
        "checkbox",
        "divider",
        "paragraph",
    ]
    body = " ".join(f"{{{{{k}}}}}" for k in AGREEMENT_REQUIRED if k != "agreement.fee")
    assert missing_required(body, AGREEMENT_REQUIRED) == ["agreement.fee"]


# ---------- forms from records: the same as the screens ----------


def test_records_to_generate_from_match_the_screens(demo):
    want = expected()["records"]
    for context in CONTEXTS:
        got = [{"id": demo.sid(r["id"]), "label": r["label"]} for r in demo.get("/api/forms/records", {"context": context})]
        assert got == want[context], context
    assert demo.get("/api/forms/records", {"context": "payment_request"}) == []  # stage 4


def test_values_match_the_screens_in_both_languages(demo):
    want = expected()["values"]
    for context in CONTEXTS:
        for sample_id, by_locale in want[context].items():
            for locale, values in by_locale.items():
                got = demo.get("/api/forms/values", {"context": context, "recordId": demo.id(sample_id), "locale": locale})
                assert without_empty(got) == values, (context, sample_id, locale)


def test_unknown_records_and_payment_requests_are_not_found(demo):
    r = demo.client.get("/api/forms/values", params={"context": "customer", "recordId": demo.id("p1")})
    assert r.status_code == 404
    r = demo.client.get("/api/forms/values", params={"context": "payment_request", "recordId": demo.id("c1")})
    assert r.status_code == 404


def test_id_numbers_only_for_those_who_may_reveal_them_and_every_generation_is_audited(demo, make_person):
    params = {"context": "customer", "recordId": demo.id("c1")}
    assert demo.get("/api/forms/values", params)["customer.taxId"] == "034827139"
    operations = make_person(demo.organization_id, Role.operations).sign_in()
    masked = operations.get("/api/forms/values", params=params).json()
    assert masked["customer.taxId"] == "•••••7139"
    assert masked["company.taxId"] == "515999990"  # the company's own number is printed on every document
    with Session(owner_engine()) as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.action == "form.generate").order_by(AuditEvent.at)).all()
    assert [(e.entity_type, e.detail) for e in events] == [("customer", {"fields": ["ids"]}), ("customer", None)]


def test_generating_a_form_needs_permission_to_read_the_record(demo, make_person):
    accountant = make_person(demo.organization_id, Role.accountant).sign_in()
    assert accountant.get("/api/forms/records", params={"context": "customer"}).status_code == 200
    assert accountant.get("/api/forms/records", params={"context": "agreement"}).status_code == 403


# ---------- templates ----------


def test_templates_list_and_edit(demo):
    templates = demo.get("/api/form-templates")
    assert len(templates) == 7
    agreement = next(t for t in templates if t["importable"])
    assert agreement["missingRequired"] == {}
    r = demo.client.patch(f"/api/form-templates/{agreement['id']}", json={"body": {"he": "# הסכם\n{{customer.name}}"}})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "missing_required_fields"
    assert "agreement.fee" in r.json()["detail"]["fields"]["he"]

    r = demo.client.post(
        "/api/form-templates", json={"name": "Work order", "context": "issue", "kind": "document", "body": {"en": "# {{issue.title}}"}}
    )
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["body"] == {"en": "# {{issue.title}}"} and created["importable"] is False
    r = demo.client.patch(f"/api/form-templates/{created['id']}", json={"name": "Work order (v2)"})
    assert r.json()["name"] == "Work order (v2)"
    r = demo.client.patch(f"/api/form-templates/{created['id']}", json={"importable": True})
    assert r.status_code == 422 and r.json()["detail"] == "importable_agreement_only"


def test_template_needs_text_in_a_language(demo):
    for body in ({}, {"he": "   "}):
        r = demo.client.post("/api/form-templates", json={"name": "x", "context": "customer", "kind": "message", "body": body})
        assert r.status_code == 422


def test_only_the_managing_director_edits_templates(demo, make_person):
    manager = make_person(demo.organization_id, Role.property_manager).sign_in()
    assert manager.get("/api/form-templates").status_code == 200
    r = manager.post("/api/form-templates", json={"name": "x", "context": "customer", "kind": "message", "body": {"he": "שלום"}})
    assert r.status_code == 403


# ---------- organization details ----------


def test_organization_details(demo, make_person):
    org = demo.get("/api/organization")
    assert org["taxId"] == "515999990" and org["bankDetails"].startswith("בנק")
    r = demo.client.patch("/api/organization", json={"representative": "Adv. Example", "phone": "+97235550199", "address": ""})
    assert r.status_code == 200, r.text
    assert r.json()["representative"] == "Adv. Example" and r.json()["address"] is None
    assert demo.get("/api/forms/values", {"context": "customer", "recordId": demo.id("c1")})["company.phone"] == "03-555-0199"

    manager = make_person(demo.organization_id, Role.property_manager).sign_in()
    assert manager.get("/api/organization").status_code == 200
    assert manager.patch("/api/organization", json={"representative": "x"}).status_code == 403


def test_bank_details_are_encrypted_at_rest(demo):
    with owner_engine().connect() as conn:
        stored = conn.execute(text("SELECT bank_details FROM organizations WHERE id = :id"), {"id": demo.organization_id}).scalar()
    assert stored and "678901" not in stored
