"""Reading PDF files: Hebrew stored in reading order or in display order, scanned and protected files, and the
API. The PDF files are built here with invented text (tests/pdf_maker.py); none is committed."""

import base64

import pytest

from app.core.contracts import extract_agreement
from app.core.documents import DocumentError, read_document, read_document_text
from app.core.pdf import display_to_reading, stored_in_display_order, tidy_hebrew_punctuation
from app.db.models import Role
from tests.pdf_maker import make_pdf
from tests.test_contracts import LEASE_LABELED, SCREENS

LINES = [
    "הסכם שכירות",
    'דמי שכירות: 5,000 ₪ לחודש (כולל מע"מ)',
    "email: noa@example.com",
    "תקופה: 01/01/2027 עד 31/12/2027",
]


@pytest.mark.parametrize(
    ("drawn", "reading"),
    [
        # As the line looks on the page, left to right — written by hand, not by the test's PDF maker.
        ("תוריכש םכסה", "הסכם שכירות"),
        ('(מ"עמ ללוכ) שדוחל ₪ 5,000 :תוריכש ימד', 'דמי שכירות: 5,000 ₪ לחודש (כולל מע"מ)'),
        ("31/12/2027 דע 01/01/2027 :הפוקת", "תקופה: 01/01/2027 עד 31/12/2027"),
        ("052-000-0001 :ןופלט", "טלפון: 052-000-0001"),
        ('noa@example.com :ל"אוד', 'דוא"ל: noa@example.com'),
        ("Sarah Cohen :רכושה", "השוכר: Sarah Cohen"),
        ("Sarah Cohen, ID 324567817 :רכושה", "השוכר: Sarah Cohen, ID 324567817"),
        ('Example Ltd מ"עב (לארשי)', '(ישראל) בע"מ Example Ltd'),  # brackets turn with the Hebrew
        ("email: noa@example.com", "email: noa@example.com"),  # no Hebrew: left as it is
    ],
)
def test_a_line_drawn_left_to_right_is_put_back_in_reading_order(drawn, reading):
    assert display_to_reading(drawn) == reading


@pytest.mark.parametrize(
    ("stored", "typed"),
    [
        ("בבניין ברח' הדקל ,5 חולון", "בבניין ברח' הדקל 5, חולון"),
        ("תקופת השכירות הינה ל12- חודשים בלבד", "תקופת השכירות הינה ל-12 חודשים בלבד"),
        ('.30/11/2027 (להלן: "תקופת השכירות.("', '30/11/2027. (להלן: "תקופת השכירות.("'),
        (".1 המבוא לחוזה זה", "1. המבוא לחוזה זה"),
        ("דמי שכירות: 5,000 ₪ לחודש", "דמי שכירות: 5,000 ₪ לחודש"),  # already right
        ("Herzl ,5 Tel Aviv", "Herzl ,5 Tel Aviv"),  # no Hebrew: left as it is
    ],
)
def test_punctuation_at_the_edge_of_a_number_goes_back_to_its_side(stored, typed):
    assert tidy_hebrew_punctuation(stored) == typed


def test_final_letters_tell_the_order():
    assert stored_in_display_order("הסכם שכירות בין הצדדים") is False
    assert stored_in_display_order("םידדצה ןיב תוריכש םכסה") is True
    assert stored_in_display_order("12345 abc") is None


# The three ways the files seen store a Hebrew line (tests/pdf_maker.py).
STORED = pytest.mark.parametrize(
    "stored",
    [{}, {"visual": True}, {"by_word": True}],
    ids=["reading order", "display order", "word by word"],
)


@STORED
def test_a_hebrew_pdf_reads_the_same_whichever_order_it_stores(stored):
    # Reading order also proves pypdf's own reordering is switched off (app/core/pdf.py): with it on, every
    # Hebrew line of this file comes out backwards.
    text = read_document(make_pdf([LINES, ["עמוד שני: השוכרים"]], **stored), "lease.pdf")
    assert text.split("\n") == [*LINES, "עמוד שני: השוכרים"]


def test_a_scanned_pdf_has_no_text():
    with pytest.raises(DocumentError) as e:
        read_document(make_pdf([[]]), "scan.pdf")
    assert e.value.problem == "empty"


def test_a_password_protected_pdf_says_so():
    with pytest.raises(DocumentError) as e:
        read_document(make_pdf([LINES], encrypt_with="secret-example"), "a.pdf")
    assert e.value.problem == "pdf_protected"
    # Protected only against copying or printing: opens without a password.
    assert read_document(make_pdf([LINES], encrypt_with=""), "a.pdf").split("\n") == LINES


def test_a_damaged_pdf_is_unreadable():
    for data in (b"%PDF-1.7 ...", make_pdf([LINES])[:300]):
        with pytest.raises(DocumentError) as e:
            read_document(data, "a.pdf")
        assert e.value.problem == "unreadable"


def _lease_pdf(stored: dict) -> bytes:
    return make_pdf([LEASE_LABELED.replace("#", "").replace("\n ", "\n").strip().split("\n")], **stored)


@STORED
def test_reads_a_lease_sent_as_a_pdf(demo, stored):
    r = demo.client.post("/api/contracts/read", params={"fileName": "lease.pdf", "kind": "lease"}, content=_lease_pdf(stored))
    assert r.status_code == 200, r.text
    x = r.json()["lease"]
    assert [t["name"]["value"] for t in x["tenants"]] == ["נועה לוי", "אורי לוי"]
    assert demo.sid(x["properties"][0]["property"]["id"]) == "p9"
    assert x["terms"]["monthlyRentMinor"]["value"] == 550000


def test_the_text_of_a_pdf_for_the_screens(demo, make_person):
    r = demo.client.post("/api/contracts/text", params={"fileName": "a.pdf"}, content=make_pdf([LINES], visual=True))
    assert r.status_code == 200 and r.json() == {"text": "\n".join(LINES), "recognizedPages": 0, "unreadPages": 0}
    r = demo.client.post("/api/contracts/text", params={"fileName": "a.pdf"}, content=make_pdf([LINES], encrypt_with="secret-example"))
    assert r.status_code == 422 and r.json()["detail"] == {"code": "document_unreadable", "problem": "pdf_protected"}
    assert demo.client.post("/api/contracts/text", content=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    manager = make_person(demo.organization_id, Role.property_manager).sign_in()
    assert manager.post("/api/contracts/text", content=make_pdf([LINES])).status_code == 200  # reads leases
    accountant = make_person(demo.organization_id, Role.accountant).sign_in()
    assert accountant.post("/api/contracts/text", content=make_pdf([LINES])).status_code == 403


def test_a_page_pypdf_cannot_read_does_not_lose_the_others(monkeypatch):
    from pypdf import PageObject

    original = PageObject.extract_text
    calls = []

    def flaky(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise KeyError("/Widths")  # as an unusual font can
        return original(self, *args, **kwargs)

    monkeypatch.setattr(PageObject, "extract_text", flaky)
    read = read_document_text(make_pdf([LINES[:1], ["עמוד שני: השוכרים"], LINES[1:2]]), "a.pdf")
    assert read.text.split("\n") == [LINES[0], LINES[1]] and read.unread_pages == 1


def test_the_check_command_never_prints_the_text(tmp_path, capsys):
    from app.cli import cmd_pdf_check

    file = tmp_path / "lease.pdf"
    file.write_bytes(make_pdf([LINES, ["עמוד שני: השוכרים"]], visual=True))
    cmd_pdf_check(type("Args", (), {"file": str(file)})())
    printed = capsys.readouterr().out
    assert "Pages: 2" in printed and "order display" in printed and "Result: read" in printed
    for line in [*LINES, "עמוד שני: השוכרים"]:
        for word in line.split():
            assert len(word) < 3 or word not in printed



def _values(extract: dict) -> tuple:
    """What was read, without the lines it was read from (which may differ in spaces and invisible marks)."""
    def values(section: dict) -> dict:
        return {k: v["value"] for k, v in section.items()}

    return values(extract["customer"]), values(extract["terms"]), extract["properties"]


@STORED
@pytest.mark.parametrize(
    "name", ["israeli_layout", "pdf_layout", "free_text", "co_owners", "owner_first", "ag1_he", "ag2_he", "ag3_he", "ag4_he"]
)
def test_an_agreement_reads_the_same_from_a_pdf_as_from_a_word_file(name, stored, request):
    # The same agreement as a Word file (or the text one gives) and as a PDF saved each way: what is read
    # must not depend on the file's format.
    if name == "ag3_he" and stored.get("visual"):
        # A line drawn left to right as "Rothschild Blvd, Tel Aviv 12" was typed either so or as "12 Rothschild
        # Blvd, Tel Aviv": the drawing cannot tell, and the reader takes the first.
        request.applymarker(pytest.mark.xfail(reason="a number before a Latin address, drawn left to right", strict=True))
    if name in SCREENS["words"]:
        text = read_document(base64.b64decode(SCREENS["words"][name]["base64"]), "agreement.docx")
    else:
        text = SCREENS["extracts"][name]["text"]
    lines = [line for line in text.split("\n") if line.strip()]
    from_pdf = read_document(make_pdf([lines], **stored), "agreement.pdf")
    own = SCREENS["own"]
    assert _values(extract_agreement(from_pdf, own)) == _values(extract_agreement(text, own))
