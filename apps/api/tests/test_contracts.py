"""Reading contracts on the server: the same values as the screens' reader on the same texts and Word
files (exported by apps/admin/src/data/contracts-export.test.ts), the rules for files, and leases.
All names, numbers and addresses are invented."""

import base64
import io
import json
import zipfile
from pathlib import Path

import pytest

from app.core.contracts import details_in, detect_kind, extract_agreement, extract_lease, split_address
from app.core.documents import DocumentError, decode_text, read_document, read_docx_text
from tests.doc_maker import make_doc

SCREENS = json.loads(Path(__file__).with_name("screens").joinpath("contracts.json").read_text(encoding="utf-8"))
OWN = SCREENS["own"]


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(w.capitalize() for w in rest)


def as_screens(x: dict) -> dict:
    """The Python result in the screens' shape (camelCase; co-owners are read only here)."""
    return {
        "language": x["language"],
        "customer": {_camel(k): v for k, v in x["customer"].items()},
        "terms": {_camel(k): v for k, v in x["terms"].items()},
        "properties": x["properties"],
        "propertyDetails": x["property_details"],
        "warnings": x["warnings"],
    }


@pytest.mark.parametrize("name", list(SCREENS["extracts"]))
def test_reads_the_same_as_the_screens(name):
    case = SCREENS["extracts"][name]
    assert as_screens(extract_agreement(case["text"], OWN)) == case["extract"]


@pytest.mark.parametrize("name", list(SCREENS["words"]))
def test_word_files_read_the_same_as_the_screens(name):
    case = SCREENS["words"][name]
    data = base64.b64decode(case["base64"])
    assert read_docx_text(data) == case["text"]
    assert read_document(data, "agreement.docx") == case["text"]


def test_text_files_in_older_encodings():
    for case in SCREENS["decoded"].values():
        assert decode_text(base64.b64decode(case["base64"])) == case["text"]
    assert decode_text("﻿שלום".encode()) == "שלום"


# ---------- files ----------


def _zip(entries: dict[str, bytes], method=zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize(
    ("data", "name", "problem"),
    [
        (b"%PDF-1.7 ...", "a.pdf", "unreadable"),  # a damaged PDF (readable ones: test_pdf.py)
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100, "a.doc", "unreadable"),  # an OLE header and nothing else
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100, "a.xls", "unsupported"),
        (make_doc([("הסכם ניהול", False)], encrypted=True), "a.doc", "word_protected"),
        (b"not a word file", "a.doc", "unreadable"),
        (b"\x89PNG\r\n" + bytes(range(256)) * 4, "scan.txt", "unsupported"),
        (b"anything", "a.xlsx", "unsupported"),
        (b"PK\x03\x04 broken", "a.docx", "unreadable"),
        (b"  ___  \n -- ", "a.txt", "empty"),
        (b"x" * (5 * 1024 * 1024 + 1), "a.txt", "too_large"),
    ],
)
def test_files_that_cannot_be_read_say_why(data, name, problem):
    with pytest.raises(DocumentError) as e:
        read_document(data, name)
    assert e.value.problem == problem


def test_reads_an_old_word_file():
    pieces = [
        ("הסכם ניהול\r", False),
        ('בין\r\x13 HYPERLINK "mailto:dana@example.com" \x14דנה כץ\x15 ת.ז. 207654328\r', False),
        ("Phone: 050-765-4321\x07\x07\r", True),  # one byte a character, and a table row
        ("שורה\x0bחדשה\x0cעמוד", False),
    ]
    text = read_document(make_doc(pieces), "agreement.doc")
    assert text == "הסכם ניהול\nבין\nדנה כץ ת.ז. 207654328\nPhone: 050-765-4321\t\t\nשורה\nחדשה\nעמוד"
    # Its content decides, not its name.
    assert read_document(make_doc(pieces), "") == text


def test_a_word_file_that_expands_too_much_is_refused():
    bomb = _zip({"word/document.xml": b"<w:body>" + b"<w:p><w:t>a</w:t></w:p>" * 1_000_000})  # ~23 MB unpacked, tiny packed
    with pytest.raises(DocumentError) as e:
        read_document(bomb, "a.docx")
    assert e.value.problem == "unreadable"


def test_word_text_keeps_only_real_text():
    xml = (
        '<w:document><w:body><w:p><w:pPr><w:outlineLvl w:val="1"/></w:pPr><w:r><w:t>Owner</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>Name:</w:t></w:r><w:r><w:tab/><w:t>A &amp; B</w:t></w:r><w:r><w:delText>gone</w:delText></w:r></w:p>"
        "</w:body></w:document>"
    )
    assert read_docx_text(_zip({"word/document.xml": xml.encode()})) == "## Owner\nName:\tA & B"


# ---------- management agreements: what only the server reads ----------


def test_the_company_may_have_no_phone_or_email_and_its_phone_is_known_however_written():
    text = "## The managing company\nName: Example Management\nPhone: +972 3 555 0000\n## The owner\nName: Dana Katz\nPhone: 050-765-4321"
    for own in ({"name": "Example Management", "phone": "", "email": ""}, {"name": "Example Management", "phone": "03-555-0000", "email": ""}):
        x = extract_agreement(text, own)
        assert x["customer"]["name"]["value"] == "Dana Katz"
        if own["phone"]:
            assert x["customer"]["phone"]["value"] == "+972507654321"  # the company's own phone is skipped


def test_co_owners_are_read_with_their_details():
    x = extract_agreement(SCREENS["extracts"]["co_owners"]["text"], OWN)
    assert x["customer"]["name"]["value"] == "אבי פרץ"
    assert [(o["name"]["value"], o["tax_id"]["value"]) for o in x["co_owners"]] == [("רחל פרץ", "207654328")]


@pytest.mark.parametrize("line", list(SCREENS["details"]))
def test_floor_and_rooms_read_as_the_screens_read_them(line):
    assert details_in(line) == SCREENS["details"][line]


@pytest.mark.parametrize("line", list(SCREENS["splits"]))
def test_property_lines_split_as_the_screens_split_them(line):
    assert split_address(line) == SCREENS["splits"][line]


def test_property_lines_split_into_the_parts_of_a_property():
    assert split_address("הרצל 12 / 5, רמת גן (גוש 6123, חלקה 45)") == {
        "block": "6123",
        "parcel": "45",
        "unit": "5",
        "address": "הרצל 12",
        "city": "רמת גן",
    }
    assert split_address("הרצל 12 ברמת גן (גוש 6123, חלקה 45)") == {"block": "6123", "parcel": "45", "address": "הרצל 12", "city": "רמת גן"}
    assert split_address("Herzl 10, apartment 3, Tel Aviv") == {"unit": "3", "address": "Herzl 10", "city": "Tel Aviv"}
    assert split_address("Weizmann 31 / 14, Kfar Saba (block 6550, parcel 12)")["unit"] == "14"


# ---------- leases ----------

LEASE_LABELED = """# הסכם שכירות בלתי מוגנת
## המשכיר
שם: יוסי כהן
ת.ז.: 034827139
## השוכרים
שם: נועה לוי
ת.ז.: 123456782
טלפון: 052-000-0001
דוא"ל: noa@example.com
שם: אורי לוי
ת.ז.: 207654328
טלפון: 052-000-0002
## הנכס
כתובת הנכס: ביאליק 17 / 2, רמת גן (גוש 6124, חלקה 112)
קומה: 1 · חדרים: 3
## תנאים
תקופת השכירות: 01/12/2026 – 30/11/2027
דמי שכירות: 5,500 ₪ לחודש"""

LEASE_BLOCKS = """חוזה שכירות
שנערך ונחתם ביום 20/11/2026
בין
יוסי כהן, ת.ז. 034827139
(להלן: "המשכיר") מצד אחד
לבין
Sarah Cohen, ID 324567817
טל: 054-111-2233
(להלן: "השוכר") מצד שני
הואיל והמשכיר הינו בעל דירה ברחוב הרצל 12 / 5, רמת גן, הידועה כגוש 6123 חלקה 45, בת 3.5 חדרים בקומה 2;
השכירות היא לתקופה של 12 חודשים החל מיום 01/12/2026.
דמי השכירות החודשיים יהיו בסך 6,200 ₪ וישולמו ב-1 לכל חודש."""


def test_reads_a_labeled_lease_with_two_tenants():
    x = extract_lease(LEASE_LABELED, OWN)
    assert [(t["name"]["value"], t["tax_id"]["value"], t["phone"]["value"]) for t in x["tenants"]] == [
        ("נועה לוי", "123456782", "+972520000001"),
        ("אורי לוי", "207654328", "+972520000002"),
    ]
    assert x["tenants"][0]["email"]["value"] == "noa@example.com"
    assert x["landlord"]["name"]["value"] == "יוסי כהן"
    assert {k: v["value"] for k, v in x["terms"].items()} == {"start_date": "2026-12-01", "end_date": "2027-11-30", "monthly_rent_minor": 550000}
    assert [p["value"] for p in x["properties"]] == ["ביאליק 17 / 2, רמת גן (גוש 6124, חלקה 112)"]
    assert {k: v["value"] for k, v in x["property_details"].items()} == {"floor": 1, "rooms": 3}
    assert x["warnings"] == []


def test_reads_a_lease_in_party_blocks_with_a_term_in_months():
    x = extract_lease(LEASE_BLOCKS, OWN)
    [tenant] = x["tenants"]
    assert (tenant["name"]["value"], tenant["tax_id"]["value"], tenant["phone"]["value"]) == ("Sarah Cohen", "324567817", "+972541112233")
    assert x["landlord"]["name"]["value"] == "יוסי כהן" and x["landlord"]["tax_id"]["value"] == "034827139"
    assert {k: v["value"] for k, v in x["terms"].items()} == {"start_date": "2026-12-01", "end_date": "2027-11-30", "monthly_rent_minor": 620000}
    assert split_address(x["properties"][0]["value"]) == {"block": "6123", "parcel": "45", "unit": "5", "address": "הרצל 12", "city": "רמת גן"}
    assert {k: v["value"] for k, v in x["property_details"].items()} == {"floor": 2, "rooms": 3.5}


# As a PDF of a Word lease reads: "בין :" with the party on the same line, "(שתיקרא להלן: …)", the property in
# a recital over two lines, the end date on the line after "וכלה ביום". All invented.
LEASE_PDF = """חוזה שכירות בלתי מוגנת
שנערך ונחתם ביום 1 לחודש דצמבר 2026
בין : יוסי כהן ת.ז. 034827139
מרח' ________, חולון
(שתיקרא להלן: "המשכיר("
לבין : Sarah Cohen ת.ז. 324567817
ממועד תחילת השכירות מרחוב הדקל 5, חולון
(פל): 054-111-2233
(שיקראו ביחד ולחוד להלן: "השוכר("
הואיל: והמשכיר הינו הבעלים הבלעדי של דירת מגורים מספר 34 בקומה חמישית בת 2 חדרים,
בבניין ברח' הדקל 5, חולון (להלן: "המושכר,("
והואיל: ועל המושכר לא חלים חוקי הגנת הדייר,
לפיכך הוסכם והותנה בין הצדדים כדלקמן:
4.1 תקופת השכירות הינה ל-12 חודשים בלבד החל מיום 01/12/2026 וכלה ביום
30/11/2027. (להלן: "תקופת השכירות.("
5.1 דמי השכירות הינם בסך של 4,200 ₪ (ארבעת אלפים ומאתיים ש"ח) לכל חודש שכירות."""


def test_reads_a_lease_as_a_pdf_of_a_word_file_reads():
    x = extract_lease(LEASE_PDF, OWN)
    [tenant] = x["tenants"]
    assert (tenant["name"]["value"], tenant["tax_id"]["value"], tenant["phone"]["value"]) == ("Sarah Cohen", "324567817", "+972541112233")
    # The landlord's street is blank: no address, rather than the property's.
    assert {k: v["value"] for k, v in x["landlord"].items()} == {"kind": "individual", "name": "יוסי כהן", "tax_id": "034827139"}
    assert {k: v["value"] for k, v in x["terms"].items()} == {"start_date": "2026-12-01", "end_date": "2027-11-30", "monthly_rent_minor": 420000}
    assert [p["value"] for p in x["properties"]] == ["הדקל 5, חולון, דירה 34"]
    assert split_address(x["properties"][0]["value"]) == {"unit": "34", "address": "הדקל 5", "city": "חולון"}
    assert {k: v["value"] for k, v in x["property_details"].items()} == {"floor": 5, "rooms": 2}
    assert x["warnings"] == []


def test_a_lease_says_what_is_missing():
    x = extract_lease("הסכם שכירות\n## השוכר\nשם: פלוני\nת.ז.: 123456789", OWN)
    assert x["warnings"] == ["invalid_tax_id", "no_contact", "no_property", "no_start", "no_end", "no_rent"]


def test_which_kind_of_contract():
    assert detect_kind(LEASE_LABELED) == "lease" and detect_kind(LEASE_BLOCKS) == "lease"
    for case in SCREENS["extracts"].values():
        assert detect_kind(case["text"]) == "agreement"


def test_an_agreement_reads_each_propertys_floor_and_rooms_from_its_own_sentence():
    two = """הואיל והמזמין הינו הבעלים של דירה מס' 4 בת 3 חדרים בקומה 2 ברחוב הרצל 12, רמת גן;
והואיל והמזמין הינו הבעלים של דירה מס' 9 ברחוב התמר 9, חולון;"""
    x = extract_agreement(two, OWN)
    assert len(x["properties"]) == 2
    assert [{k: v["value"] for k, v in d.items()} for d in x["property_details"]] == [{"floor": 2, "rooms": 3}, {}]
