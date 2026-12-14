"""The text of a PDF file, in reading order — on our own server, never sent anywhere to be read.

pypdf gives each page's characters in the order the file stores them. Hebrew is stored in one of two ways:
in reading order (right to left, as typed), or — by many programs that save documents as PDF — in display
order, left to right as drawn, so every Hebrew word comes out backwards while numbers and Latin text read
correctly. Which one a page uses is told by the final letters (ך ם ן ף ץ), which only end a word: if more
words *start* with one, the page is in display order and each Hebrew line is turned around.

pypdf has its own right-to-left handling, which reverses each Hebrew run within a piece of text but keeps
the pieces in stored order; on mixed lines (a number in a Hebrew sentence) that scrambles the line, so it is
switched off here and the whole line is ordered below. `tests/test_pdf.py` fails if that switch stops working.

Scanned pages (an image, almost no text) go to text recognition when the server has it (app/ocr.py, given here
as `recognize`): each image on the page, turned grey and sent as PNG. Its text is already in reading order.
Without it, scanned pages are counted, so the screens can say what was not read.
"""

import io
import re
from collections.abc import Callable
from dataclasses import dataclass

import pypdf._text_extraction as _pypdf_text
from PIL import Image
from pypdf import PdfReader

# pypdf reorders only when this pattern finds a right-to-left character; a pattern that never matches turns
# that off, so the text comes out exactly as stored (pypdf 7.4, pinned).
_pypdf_text.RTL_CHARACTER_PATTERN = re.compile(r"(?!)")

MAX_PAGES = 200
MAX_RECOGNIZED_PAGES = 30  # a few seconds each
MIN_PAGE_TEXT = 20  # fewer characters than this, with an image: a scanned page
MIN_IMAGE_SIDE = 300  # smaller images are logos, stamps or signatures, not a page of text
Image.MAX_IMAGE_PIXELS = 80_000_000  # an A4 page at 600 dpi is ~35 million; larger is refused as a decompression bomb

HEBREW = re.compile(r"[֐-׿]")
_WORD = re.compile(r"[א-ת]{2,}")
FINALS = "ךםןףץ"

# Left-to-right pieces inside a Hebrew line (the Unicode rules, simplified): a piece that starts with a Latin
# letter runs on through spaces, punctuation and numbers to its last letter or digit ("Sarah Cohen, ID 324567817",
# "noa@example.com"); a number keeps the separators inside it (5,000 · 01/01/2027 · 052-000-0001) and a currency
# sign or percent touching it. Spaces between numbers, or between a number and a separate ₪, follow the Hebrew.
_LTR = re.compile(r"[A-Za-z][A-Za-z0-9@.,:/\-+_'&() ]*[A-Za-z0-9]|[A-Za-z]|[₪$€%]?[0-9]+(?:[.,:/\-][0-9]+)*[₪$€%]?")
_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")


def _turn(line: str) -> str:
    """Reverses a line around its left-to-right pieces, which keep their order inside (it undoes itself)."""
    pieces, at = [], 0
    for m in _LTR.finditer(line):
        pieces += [line[at : m.start()][::-1].translate(_MIRROR), m.group(0)]
        at = m.end()
    pieces.append(line[at:][::-1].translate(_MIRROR))
    return "".join(reversed(pieces))


def display_to_reading(line: str) -> str:
    """A Hebrew line stored left to right as drawn, put back in reading order."""
    return _turn(line) if HEBREW.search(line) else line


def stored_in_display_order(text: str) -> bool | None:
    """True if the Hebrew words read backwards, False if they read correctly, None if the text cannot tell."""
    words = _WORD.findall(text)
    backwards = sum(w[0] in FINALS for w in words)
    forwards = sum(w[-1] in FINALS for w in words)
    if backwards == forwards:
        return None
    return backwards > forwards


class OcrFailed(RuntimeError):
    """Text recognition stopped (app/ocr.py)."""


@dataclass(frozen=True)
class PdfText:
    text: str
    recognized_pages: int = 0  # read by text recognition
    unread_pages: int = 0  # scanned, with no text recognition on the server (or past MAX_RECOGNIZED_PAGES)


def _open(data: bytes) -> PdfReader:
    """Raises PermissionError when the file is password protected."""
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        # Files with only an "owner" password (no copying or printing) open with an empty password.
        raise PermissionError("password protected")
    return reader


def page_texts(data: bytes) -> list[str]:
    """Each page's text as stored."""
    return [page.extract_text() or "" for page in _open(data).pages[:MAX_PAGES]]


def _has_text(text: str) -> bool:
    return len(re.sub(r"\s", "", text)) >= MIN_PAGE_TEXT


def page_images(page) -> list[bytes]:
    """The page's images large enough to hold text, as grey PNG files, in the order the page draws them."""
    out = []
    try:
        images = list(page.images)
    except Exception:  # noqa: BLE001 — an image format pypdf cannot decode (e.g. JBIG2): nothing to recognize
        return []
    for found in images:
        try:
            image = found.image
        except Exception:  # noqa: BLE001, S112 — same, for one image
            continue
        if image is None or min(image.size) < MIN_IMAGE_SIDE:
            continue
        if image.mode not in ("1", "L"):
            image = image.convert("L")
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        out.append(buffer.getvalue())
    return out


LRM, RLM = "\u200e", "\u200f"
_MARKED_RTL = re.compile(f"({RLM}[^{LRM}]*{LRM}?)")


def tidy_recognized(text: str) -> str:
    """Tesseract's text in reading order, without its direction marks. On a Hebrew page, a line that ends with
    Latin or a number (דוא"ל: noa@example.com) comes out left to right — the Latin part first, the Hebrew marked
    with RLM … LRM — so its parts are put back in reading order. Lines that start in Hebrew are already right."""
    page_is_hebrew = len(_LETTER_HE.findall(text)) >= len(_LETTER_LATIN.findall(text))
    out = []
    for line in text.splitlines():
        bare = line.strip(f"{LRM}{RLM} ")
        if page_is_hebrew and RLM in line and HEBREW.search(line) and not HEBREW.match(bare):
            parts = [p.strip(f"{LRM}{RLM} ") for p in _MARKED_RTL.split(line)]
            line = " ".join(p for p in reversed(parts) if p)
        out.append(line.replace(LRM, "").replace(RLM, "").strip())
    return "\n".join(out)


_LETTER_HE = re.compile(r"[\u05d0-\u05ea]")
_LETTER_LATIN = re.compile(r"[A-Za-z]")


def read_pdf(data: bytes, recognize: Callable[[bytes], str] | None = None) -> PdfText:
    pages = _open(data).pages[:MAX_PAGES]
    texts = [page.extract_text() or "" for page in pages]
    document = stored_in_display_order("\n".join(t for t in texts if _has_text(t)))
    out, recognized, unread = [], 0, 0
    for page, text in zip(pages, texts, strict=True):
        if not _has_text(text):
            images = page_images(page)
            if images and recognize and recognized < MAX_RECOGNIZED_PAGES:
                out.append("\n".join(tidy_recognized(recognize(image)) for image in images))
                recognized += 1
                continue
            if images:
                unread += 1
            if not text.strip():
                continue
        flip = stored_in_display_order(text)
        if flip is None:
            flip = document
        out.append("\n".join((display_to_reading(line) if flip else line).strip() for line in text.split("\n")))
    return PdfText("\n".join(out), recognized, unread)


def read_pdf_text(data: bytes) -> str:
    return read_pdf(data).text
