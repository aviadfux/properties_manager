"""Scanned PDF files: pages that are only an image go to text recognition (app/ocr.py). Tesseract is stood in
for, except in the last test, which runs it on an invented scan when it is installed. All text is invented."""

import io
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter

from app import ocr
from app.core import pdf as pdf_module
from app.core.documents import DocumentError, read_document_text
from app.core.pdf import OcrFailed
from app.db.models import Role
from tests.pdf_maker import make_pdf, visual_order

RECOGNIZED = "שם: נועה לוי\nדמי שכירות: 5,500 ₪ לחודש"


def scanned_pdf(pages: int = 1, size: tuple[int, int] = (1240, 1754)) -> bytes:
    """Pages that are each one image (a scan), with no text."""
    images = []
    for i in range(pages):
        image = Image.new("RGB", size, "white")
        ImageDraw.Draw(image).rectangle((100, 100 + 40 * i, 600, 130 + 40 * i), fill="black")
        images.append(image)
    out = io.BytesIO()
    images[0].save(out, "PDF", resolution=150, save_all=True, append_images=images[1:])
    return out.getvalue()


def joined(*files: bytes) -> bytes:
    writer = PdfWriter()
    for data in files:
        writer.append(PdfReader(io.BytesIO(data)))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class FakeOcr:
    def __init__(self, text: str = RECOGNIZED):
        self.text = text
        self.images: list[bytes] = []

    def __call__(self, png: bytes) -> str:
        self.images.append(png)
        return self.text


def test_a_scanned_page_goes_to_text_recognition():
    fake = FakeOcr()
    read = read_document_text(scanned_pdf(), "scan.pdf", fake)
    assert read.text.split("\n") == RECOGNIZED.split("\n")
    assert (read.recognized_pages, read.unread_pages) == (1, 0)
    [png] = fake.images
    assert png.startswith(b"\x89PNG") and Image.open(io.BytesIO(png)).mode == "L"  # grey, as Tesseract reads best


def test_typed_and_scanned_pages_together_keep_their_order():
    fake = FakeOcr()
    data = joined(make_pdf([["הסכם שכירות בין הצדדים"]], visual=True), scanned_pdf(), make_pdf([["חתימות הצדדים לחוזה"]]))
    read = read_document_text(data, "lease.pdf", fake)
    assert read.text.split("\n") == ["הסכם שכירות בין הצדדים", *RECOGNIZED.split("\n"), "חתימות הצדדים לחוזה"]
    assert read.recognized_pages == 1 and len(fake.images) == 1  # typed pages are not recognized


def test_without_text_recognition_a_scan_says_so_and_typed_pages_are_still_read():
    with pytest.raises(DocumentError) as e:
        read_document_text(scanned_pdf(), "scan.pdf", None)
    assert e.value.problem == "scanned"
    read = read_document_text(joined(make_pdf([["הסכם שכירות בין הצדדים"]]), scanned_pdf()), "lease.pdf", None)
    assert read.text == "הסכם שכירות בין הצדדים" and (read.recognized_pages, read.unread_pages) == (0, 1)


def test_small_images_are_not_pages_of_text():
    fake = FakeOcr()
    with pytest.raises(DocumentError) as e:
        read_document_text(scanned_pdf(size=(200, 120)), "logo.pdf", fake)  # a logo or a signature
    assert e.value.problem == "empty" and fake.images == []


def test_recognition_stops_after_the_page_limit(monkeypatch):
    monkeypatch.setattr(pdf_module, "MAX_RECOGNIZED_PAGES", 2)
    fake = FakeOcr()
    read = read_document_text(scanned_pdf(pages=3), "scan.pdf", fake)
    assert (read.recognized_pages, read.unread_pages, len(fake.images)) == (2, 1, 2)


def test_when_recognition_fails_it_says_so():
    def broken(png: bytes) -> str:
        raise OcrFailed("exit code 1")

    with pytest.raises(DocumentError) as e:
        read_document_text(scanned_pdf(), "scan.pdf", broken)
    assert e.value.problem == "ocr_failed"


def test_tesseract_lines_that_end_in_latin_are_put_back_in_reading_order():
    from app.core.pdf import tidy_recognized

    # As Tesseract 5.5 gives them for a Hebrew page (its direction marks included); the page is mostly Hebrew.
    out = "\r\n".join(
        [
            'noa@example.com \u200fדוא"ל:\u200e',
            "052-000-0001 \u200fטלפון:\u200e",
            "Sarah Cohen, ID 324567817 \u200fהשוכר:\u200e",
            "דמי שכירות: 5,500 ₪ לחודש",
            "אתר: \u200ewww.example.com\u200f ועוד טקסט",
            "\u200eemail: noa@example.com",
            "השוכר מתחייב לשמור על הנכס במצב טוב ולהחזירו בתום תקופת השכירות כפי שקיבל אותו",
        ]
    )
    assert tidy_recognized(out).split("\n") == [
        'דוא"ל: noa@example.com',
        "טלפון: 052-000-0001",
        "השוכר: Sarah Cohen, ID 324567817",
        "דמי שכירות: 5,500 ₪ לחודש",
        "אתר: www.example.com ועוד טקסט",
        "email: noa@example.com",
        "השוכר מתחייב לשמור על הנכס במצב טוב ולהחזירו בתום תקופת השכירות כפי שקיבל אותו",
    ]
    # An English page keeps its lines as they are, a Hebrew word inside included.
    assert tidy_recognized("Name: Sarah Cohen\nTenant \u200fנועה\u200e signed") == "Name: Sarah Cohen\nTenant נועה signed"


# ---------- Tesseract ----------


def test_tesseract_is_run_with_fixed_arguments_and_its_output_never_in_errors(monkeypatch):
    calls = []

    def run(args, data=None, timeout=30):
        calls.append((args, data))
        code = 0 if len(calls) == 1 else 1
        return subprocess.CompletedProcess(args, code, stdout="שם: נועה".encode(), stderr=b"the page's text")

    monkeypatch.setattr(ocr, "_run", run)
    recognize = ocr.recognize_with("tesseract", "heb+eng")
    assert recognize(b"png") == "שם: נועה"
    assert calls[0] == (["tesseract", "stdin", "stdout", "-l", "heb+eng", "--psm", "3"], b"png")
    with pytest.raises(OcrFailed) as e:
        recognize(b"png")
    assert "text" not in str(e.value)


def test_status_says_what_is_missing(monkeypatch):
    ocr._status.cache_clear()
    monkeypatch.setattr(ocr, "find_command", lambda configured: None)
    assert not ocr._status(None, "heb+eng").ready
    ocr._status.cache_clear()
    monkeypatch.setattr(ocr, "find_command", lambda configured: "tesseract")
    listing = {"--version": b"tesseract 5.5.0\n", "--list-langs": b"List of available languages (2):\neng\nosd\n"}
    monkeypatch.setattr(ocr, "_run", lambda args, data=None, timeout=30: subprocess.CompletedProcess(args, 0, listing[args[1]], b""))
    st = ocr._status(None, "heb+eng")
    assert (st.ready, st.version, st.missing) == (False, "tesseract 5.5.0", ("heb",))
    ocr._status.cache_clear()


# ---------- the API ----------


def test_the_api_reads_a_scanned_lease(demo, make_person, monkeypatch):
    fake = FakeOcr("הסכם שכירות\nהשוכרים\nשם: נועה לוי\nת.ז.: 123456782\nדמי שכירות: 5,500 ₪ לחודש")
    monkeypatch.setattr(ocr, "recognizer", lambda: fake)
    r = demo.client.post("/api/contracts/read", params={"kind": "lease"}, content=scanned_pdf())
    assert r.status_code == 200, r.text
    assert r.json()["recognizedPages"] == 1 and r.json()["lease"]["terms"]["monthlyRentMinor"]["value"] == 550000
    r = demo.client.post("/api/contracts/text", content=scanned_pdf())
    assert r.json() == {"text": fake.text, "recognizedPages": 1, "unreadPages": 0}

    fake.images.clear()
    accountant = make_person(demo.organization_id, Role.accountant).sign_in()
    assert accountant.post("/api/contracts/read", params={"kind": "lease"}, content=scanned_pdf()).status_code == 403
    assert accountant.post("/api/contracts/text", content=scanned_pdf()).status_code == 403
    assert fake.images == []  # refused before any work on the file

    monkeypatch.setattr(ocr, "recognizer", lambda: None)
    r = demo.client.post("/api/contracts/text", content=scanned_pdf())
    assert r.status_code == 422 and r.json()["detail"] == {"code": "document_unreadable", "problem": "scanned"}


# ---------- the real thing, when installed ----------


def _hebrew_font() -> Path | None:
    for path in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(path).is_file():
            return Path(path)
    return None


@pytest.mark.skipif(not ocr.status().ready or _hebrew_font() is None, reason="Tesseract with Hebrew is not installed here")
def test_tesseract_reads_an_invented_hebrew_scan():
    font = ImageFont.truetype(str(_hebrew_font()), 44, layout_engine=ImageFont.Layout.BASIC)
    lines = ["הסכם שכירות", "שם השוכר: נועה לוי", "דמי שכירות: 5,500 ₪ לחודש", 'דוא"ל: noa@example.com', "טלפון: 052-000-0001"]
    image = Image.new("L", (2480, 1200), "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        # The basic layout draws characters left to right as given: give it the line as it looks on the page.
        draw.text((2380, 100 + 90 * i), visual_order(line), font=font, fill="black", anchor="ra")
    out = io.BytesIO()
    image.save(out, "PDF", resolution=300)
    text = read_document_text(out.getvalue(), "scan.pdf", ocr.recognizer()).text
    print(text, file=sys.stderr)
    for words in ("הסכם שכירות", "נועה לוי", "5,500", 'דוא"ל: noa@example.com', "טלפון: 052-000-0001"):
        assert words in text
