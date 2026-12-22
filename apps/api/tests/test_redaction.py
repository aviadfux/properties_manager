"""Hiding personal details before a text could leave the server (app/redaction). All names, numbers and
addresses are invented. `model` stands in for the local name model, including its typical mistakes: a street
named after a person taken for a person, a contract word taken for a name."""

import re

import pytest

from app.core.contracts import extract_agreement, extract_lease
from app.redaction.places import places
from app.redaction.pseudonymize import LeakBlocked, RedactionUnavailable, Span, for_outside_service, leaks, redact
from tests.test_contracts import LEASE_BLOCKS, LEASE_LABELED, LEASE_PDF, OWN, SCREENS


def model(tags: dict[str, str]):
    """A name model that tags every occurrence of the given words."""

    def recognize(text: str) -> list[Span]:
        return [Span(m.start(), m.end(), kind) for word, kind in tags.items() for m in re.finditer(re.escape(word), text)]

    return recognize


def test_a_street_named_after_a_person_stays_an_address():
    text = "דנה כץ גרה ברחוב הרצל 12, רמת גן, ובעלת דירה בבן גוריון 5 בחולון."
    r = redact(text, recognizer=model({"דנה כץ": "PERSON", "הרצל": "PERSON", "בן גוריון": "PERSON"}))
    assert r.text == "[PERSON_1] גרה ברחוב [ADDRESS_1], ובעלת דירה ב[ADDRESS_2]."
    assert r.values == {"[PERSON_1]": "דנה כץ", "[ADDRESS_1]": "הרצל 12, רמת גן", "[ADDRESS_2]": "בן גוריון 5 בחולון"}


def test_a_street_without_a_street_word_is_known_from_the_official_list():
    # "הגפן" is a street in Bat Yam; "סעיף 5" and "המבוא 1" are not addresses (no locality follows).
    r = redact("ההודעות יישלחו אל הגפן 3, בת ים.\nראו סעיף 5 והמבוא 1.")
    assert r.text == "ההודעות יישלחו אל [ADDRESS_1].\nראו סעיף 5 והמבוא 1."
    # A labeled address line is hidden whole.
    assert redact("כתובת: אצל המשפחה, בת ים").text == "כתובת: [ADDRESS_1]"


def test_the_contracts_own_words_are_never_hidden_even_when_the_model_tags_them():
    text = 'המשכיר והשוכר מסכימים כי דמי השכירות ישולמו למשכיר (להלן: "המושכר").'
    r = redact(text, recognizer=model({"המשכיר": "PERSON", "והשוכר": "PERSON", "למשכיר": "PERSON", "המושכר": "ORG"}))
    assert r.text == text


def test_everyday_words_are_streets_only_before_a_house_number():
    r = redact("בכל דרך שהיא, והכל בכיכר העיר. המשרד בדרך מנחם בגין 12, תל אביב.")
    assert r.text == "בכל דרך שהיא, והכל בכיכר העיר. המשרד בדרך [ADDRESS_1]."


def test_amounts_and_dates_are_not_house_numbers():
    text = "ברחוב הנביאים 5,000 ₪ עד 16/11/2027"
    assert redact(text).values == {"[ADDRESS_1]": "הנביאים"}


def test_the_company_and_a_city_alone_are_not_hidden():
    text = "עוגן ניהול נכסים, שמשרדיה בחולון, מנהלת את הנכס."
    r = redact(text, recognizer=model({"עוגן ניהול נכסים": "ORG", "בחולון": "LOC"}), allowed=["עוגן ניהול נכסים"])
    assert r.text == text


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("ת.ז. 9999999", "ת.ז. [ID_1]"),  # after an ID word, even when not a valid ID
        ("מספרו 324567817 בלבד", "מספרו [ID_1] בלבד"),  # a valid ID anywhere
        ("ת.ז. 034827139", "ת.ז. [ID_1]"),  # also a landline's shape: an ID after "ת.ז."
        ("טל: 050-765-4321, noa@example.com", "טל: [PHONE_1], [EMAIL_1]"),
        ("חשבון בנק מס' 12-345-678901, IBAN IL62 0108 0000 0009 9999 999", "חשבון בנק מס' [BANK_1], IBAN [BANK_2]"),
        ("הידוע כגוש 6123 חלקה 45", "הידוע כ[REGISTRY_1]"),
        ("דירת מגורים מס' 12 בקומה 3", "דירת מגורים מס' [UNIT_1] בקומה 3"),
        ("הערב: משה לוי, ת.ז. 9999999", "הערב: [PERSON_1], ת.ז. [ID_1]"),  # a name before an ID word
        ("לבין משה לוי ת.ז. 9999999", "לבין [PERSON_1] ת.ז. [ID_1]"),
        ("residing at 12 Rothschild Blvd, Tel Aviv", "residing at [ADDRESS_1]"),
        ("an apartment at Weizmann 31 / 14, Kfar Saba", "an apartment at [ADDRESS_1]"),
    ],
)
def test_details_found_by_rules(text, hidden):
    assert redact(text).text == hidden


def test_known_details_are_hidden_wherever_they_appear_and_the_same_value_gets_the_same_placeholder():
    text = 'הסכם עם נוי בר-און. נוי  בר-און תשלם; חתימה: נוי בר־און, ו"נוי בר-און" שוב.'
    r = redact(text, known=[("PERSON", "נוי בר-און")])
    assert r.text.count("[PERSON_1]") == 3 and "[PERSON_2]" not in r.text


def test_restoring_gives_back_the_original_text():
    for case in SCREENS["extracts"].values():
        r = redact(case["text"])
        assert r.restore(r.text) == case["text"]


def test_an_answer_is_restored_and_unknown_placeholders_are_kept_for_the_caller_to_reject():
    r = redact("לבין משה לוי ת.ז. 9999999, מרחוב הרצל 12 ברמת גן")
    answer = '{"tenant": "[PERSON_1]", "address": "[ADDRESS_1]", "guarantor": "[PERSON_9]"}'
    assert r.restore(answer) == '{"tenant": "משה לוי", "address": "הרצל 12 ברמת גן", "guarantor": "[PERSON_9]"}'
    assert r.placeholders_in(answer) == ["[PERSON_1]", "[ADDRESS_1]", "[PERSON_9]"]


@pytest.mark.parametrize("name", list(SCREENS["extracts"]))
def test_no_detail_found_by_the_contract_rules_is_left_in_an_invented_agreement(name):
    text = SCREENS["extracts"][name]["text"]
    found = extract_agreement(text, OWN)["customer"]
    r = redact(text, allowed=[OWN["name"]])
    for key in ("name", "tax_id", "phone", "email"):
        if key in found and len(found[key]["value"]) > 2 and not re.fullmatch(r"[_\-–— .]+", found[key]["value"]):
            assert found[key]["value"] not in r.text.replace("-", ""), key
    assert leaks(r.text, r) == []


@pytest.mark.parametrize("text", [LEASE_LABELED, LEASE_BLOCKS, LEASE_PDF], ids=["labeled", "blocks", "pdf"])
def test_no_tenant_or_landlord_detail_is_left_in_an_invented_lease(text):
    x = extract_lease(text, OWN)
    r = redact(text)
    people = [*x["tenants"], *([x["landlord"]] if x["landlord"] else [])]
    for person in people:
        for key in ("name", "tax_id", "phone", "email", "address"):
            if key in person:
                assert person[key]["value"] not in r.text, key
    assert leaks(r.text, r) == []


def test_a_leak_is_found_by_kind_without_saying_the_value():
    r = redact("לבין משה לוי ת.ז. 9999999")
    assert leaks("השוכר משה לוי, טל' 050-765-4321", r, known=[("EMAIL", "moshe@example.com")]) == ["PERSON", "PHONE"]
    assert leaks("השוכר [PERSON_1]", r) == []


def test_nothing_goes_out_without_the_name_model_or_with_a_leak(monkeypatch):
    with pytest.raises(RedactionUnavailable):
        for_outside_service("לבין משה לוי", recognizer=None)
    r = for_outside_service("לבין משה לוי ת.ז. 9999999", recognizer=model({}))
    assert r.text == "לבין [PERSON_1] ת.ז. [ID_1]"
    # Whatever goes wrong in hiding, the leak check stops it: here hiding is broken on purpose.
    from app.redaction import pseudonymize

    monkeypatch.setattr(pseudonymize, "redact", lambda text, **_: pseudonymize.Redaction(text))
    with pytest.raises(LeakBlocked) as e:
        for_outside_service("השוכר: דנה כץ, ת.ז. 324567817", known=[("PERSON", "דנה כץ")], recognizer=model({}))
    assert e.value.kinds == ["ID", "PERSON"]


def test_localities_are_known_as_contracts_write_them():
    p = places()
    assert p.locality("תל אביב") == p.locality("תל אביב - יפו") == p.locality("תל-אביב")
    assert p.is_locality("קריית אונו") and p.is_locality("רמת גן") and not p.is_locality("הרצל")
    assert p.is_street("הרצל", "רמת גן") and not p.is_street("רמת גן")


def test_the_lists_are_built_from_the_government_records(monkeypatch):
    from app.redaction import places as p

    records = {
        p.LOCALITIES_RESOURCE: [{"שם_ישוב": "בת ים "}, {"שם_ישוב": "תל אביב - יפו"}],
        p.STREETS_RESOURCE: [
            {"שם_ישוב": "בת ים ", "סמל_רחוב": 9000, "שם_רחוב": "בת ים"},  # the locality itself, not a street
            {"שם_ישוב": "בת ים ", "סמל_רחוב": 101, "שם_רחוב": " הגפן"},
            {"שם_ישוב": "תל אביב - יפו", "סמל_רחוב": 102, "שם_רחוב": "שד׳  רוטשילד"},
        ],
    }
    monkeypatch.setattr(p, "_records", lambda resource: records[resource])
    data = p.build()
    assert data["localities"] == ["בת ים", "תל אביב - יפו"]
    assert data["streets"] == {"בת ים": ["הגפן"], "תל אביב - יפו": ["שד' רוטשילד"]}
