"""The text of a PDF file, in reading order — on our own server, never sent anywhere to be read.

pypdf gives each page's characters in the order the file stores them. Hebrew is stored in one of two ways:
in reading order (right to left, as typed), or — by many programs that save documents as PDF — in display
order, left to right as drawn, so every Hebrew word comes out backwards while numbers and Latin text read
correctly. Which one a page uses is told by the final letters (ך ם ן ף ץ), which only end a word: if more
words *start* with one, the page is in display order and each Hebrew line is turned around.

pypdf has its own right-to-left handling, which reverses each Hebrew run within a piece of text but keeps
the pieces in stored order; on mixed lines (a number in a Hebrew sentence) that scrambles the line, so it is
switched off here and the whole line is ordered below. `tests/test_pdf.py` fails if that switch stops working.

Scanned documents (images only) have no text: they get "empty", and the person types or pastes the details.
"""

import io
import re

import pypdf._text_extraction as _pypdf_text
from pypdf import PdfReader

# pypdf reorders only when this pattern finds a right-to-left character; a pattern that never matches turns
# that off, so the text comes out exactly as stored (pypdf 7.4, pinned).
_pypdf_text.RTL_CHARACTER_PATTERN = re.compile(r"(?!)")

MAX_PAGES = 200

HEBREW = re.compile(r"[֐-׿]")
_WORD = re.compile(r"[א-ת]{2,}")
FINALS = "ךםןףץ"

# Left-to-right pieces inside a Hebrew line: Latin words and numbers, joined by the separators that stay
# inside them (5,000 · 01/01/2027 · 050-1234567 · name@example.com), and Latin words by spaces; a currency
# sign or percent touching a number belongs to it. A space between a number and ₪ does not: ₪ then follows
# the Hebrew direction.
_LTR = re.compile(r"[₪$€%]?[A-Za-z0-9]+(?:(?:[.,:/\-+@_]|(?<=[A-Za-z]) +(?=[A-Za-z]))[A-Za-z0-9]+)*[₪$€%]?")
_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")


def display_to_reading(line: str) -> str:
    """A Hebrew line stored left to right as drawn, put back in reading order."""
    if not HEBREW.search(line):
        return line
    turned = line[::-1].translate(_MIRROR)
    return _LTR.sub(lambda m: m.group(0)[::-1], turned)


def stored_in_display_order(text: str) -> bool | None:
    """True if the Hebrew words read backwards, False if they read correctly, None if the text cannot tell."""
    words = _WORD.findall(text)
    backwards = sum(w[0] in FINALS for w in words)
    forwards = sum(w[-1] in FINALS for w in words)
    if backwards == forwards:
        return None
    return backwards > forwards


def page_texts(data: bytes) -> list[str]:
    """Each page's text as stored. Raises PermissionError when the file is password protected."""
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        # Files with only an "owner" password (no copying or printing) open with an empty password.
        raise PermissionError("password protected")
    return [page.extract_text() or "" for page in reader.pages[:MAX_PAGES]]


def read_pdf_text(data: bytes) -> str:
    pages = page_texts(data)
    document = stored_in_display_order("\n".join(pages))
    out = []
    for page in pages:
        flip = stored_in_display_order(page)
        if flip is None:
            flip = document
        lines = [display_to_reading(line) if flip else line for line in page.split("\n")]
        out.append("\n".join(line.strip() for line in lines))
    return "\n".join(out)
