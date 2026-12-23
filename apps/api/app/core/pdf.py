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
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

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


def _turn(line: str, mirror: bool = True) -> str:
    """Reverses a line around its left-to-right pieces, which keep their order inside (it undoes itself).
    `mirror`: brackets were stored as drawn, so "(" on the right of a Hebrew phrase was stored as ")"."""
    table = _MIRROR if mirror else {}
    pieces, at = [], 0
    for m in _LTR.finditer(line):
        pieces += [line[at : m.start()][::-1].translate(table), m.group(0)]
        at = m.end()
    pieces.append(line[at:][::-1].translate(table))
    return "".join(reversed(pieces))


def display_to_reading(line: str) -> str:
    """A Hebrew line stored left to right as drawn, put back in reading order."""
    return _turn(line) if HEBREW.search(line) else line


# Some PDFs (Word's and Google Docs' among them) store a Hebrew line the other way: the pieces they draw in
# reading order, but each piece as drawn, so every word's letters, and the punctuation with it, come out
# backwards ("םכסה לוהינ", ".ז.ת 302593422"). Turning the whole line would fix the letters and reverse the
# words; each drawn piece is turned on its own instead. What a piece holds differs: Word draws punctuation as
# pieces of their own, Google Docs with its word; Google Docs also stores brackets as drawn (mirrored), Word
# as typed — `brackets_mirrored` tells which.


@dataclass(frozen=True)
class Drawn:
    pieces: list[str]  # each piece of text the page draws, in the order stored
    left: int = 0  # how often the next Hebrew piece on a line is drawn to the left of the last one
    right: int = 0  # ... and how often to its right


def drawn_pieces(page) -> Drawn:
    """The pieces a page draws, and which way its Hebrew pieces move along a line.

    Where each piece is drawn tells the two kinds of PDF apart: the order of the text alone cannot, as both
    store each word's letters backwards. A file that stores its pieces in reading order draws the next one to
    the left.
    """
    pieces: list[str] = []
    moves = [0, 0]
    last: list[float] = []

    def visit(text, cm, tm, _font, _size) -> None:
        if not text or "\n" in text:
            return
        pieces.append(text)
        if not HEBREW.search(text):
            return
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        if last and abs(last[1] - y) < 1:
            moves[0 if x < last[0] else 1] += 1
        last[:] = [x, y]

    try:
        page.extract_text(visitor_text=visit)
    except Exception:  # noqa: BLE001 — then the text is read as before
        return Drawn([])
    return Drawn(pieces, moves[0], moves[1])


def pieces_to_reading(text: str, pieces: list[str], mirror: bool) -> str:
    """A page's text whose pieces are in reading order but each drawn backwards, put back in reading order.

    Each drawn piece is found in the text in turn (pypdf puts only spaces and line breaks between them) and
    turned around where it stands; lines with no Hebrew are kept as they are.
    """
    out, at = [], 0
    for piece in pieces:
        found = text.find(piece, at)
        if found < 0 or text[at:found].strip():
            continue  # not where expected: left as stored
        out += [text[at:found], _turn(piece, mirror) if piece.strip() else piece]
        at = found + len(piece)
    out.append(text[at:])
    turned = "".join(out).split("\n")
    return "\n".join(new if HEBREW.search(old) else old for old, new in zip(text.split("\n"), turned, strict=True))


def brackets_mirrored(texts: list[str]) -> bool:
    """True if, read without mirroring, more lines open a bracket with ")" than with "(": the file stored them
    as drawn."""
    score = 0
    for line in "\n".join(texts).split("\n"):
        first = re.search(r"[()]", line)
        if first:
            score += 1 if first.group(0) == ")" else -1
    return score > 0


def words_drawn_right_to_left(left: int, right: int) -> bool | None:
    """True for a page (or document) whose Hebrew words are drawn one by one leftwards, None if too few to tell."""
    if left + right < 3:
        return None
    return left > 2 * right


# Word saves a comma, dot or dash at the edge of a number in a Hebrew sentence on the number's wrong side:
# "רחוב הדקל ,5 חולון", "ל12- חודשים", and a line ".30/11/2027" or ".1 המבוא" (the dot ended the
# previous word or the clause number). Each is put back where it was typed.
_COMMA_BEFORE_NUMBER = re.compile(r"(?<=\s),([0-9]+[א-ת]?)(?=\s|$)")
_DASH_AFTER_NUMBER = re.compile(r"(?<=[א-ת])([0-9]+)-(?=\s)")
_DOT_BEFORE_NUMBER = re.compile(r"^\.([0-9][0-9./]*)(?=\s|$)")


# An abbreviation's last letter set apart from it ('בע" מ', 'מע " מ' for בע"מ, מע"מ): a lone Hebrew letter is
# not a word, so the quote mark between belongs to the abbreviation.
_SPLIT_ABBREVIATION = re.compile(r'(?<=[א-ת])\s*["״]\s+(?=[א-ת](?![א-ת]))')
_SPACES = re.compile(r"(?<=\S) {2,}(?=\S)")


def tidy_hebrew_punctuation(line: str) -> str:
    """Moves punctuation at the edge of a number back to its side in a Hebrew line; other lines are kept."""
    if not HEBREW.search(line):
        return line
    line = _COMMA_BEFORE_NUMBER.sub(r"\1,", line)
    line = _DASH_AFTER_NUMBER.sub(r"-\1", line)
    line = _SPLIT_ABBREVIATION.sub('"', line)
    return _SPACES.sub(" ", _DOT_BEFORE_NUMBER.sub(r"\1.", line))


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


def where(error: BaseException) -> str:
    """Where an error was raised — file, line and function, never its message (which can quote the file)."""
    frames = traceback.extract_tb(error.__traceback__)
    if not frames:
        return type(error).__name__
    last = frames[-1]
    return f"{type(error).__name__} in {Path(last.filename).name}:{last.lineno} ({last.name})"


def _page_text(page) -> str | None:
    """The page's text, or None when pypdf cannot read it (an unusual font or a damaged page)."""
    try:
        return page.extract_text() or ""
    except Exception:  # noqa: BLE001 — one bad page should not lose the whole document
        return None


def read_pdf(data: bytes, recognize: Callable[[bytes], str] | None = None) -> PdfText:
    pages = _open(data).pages[:MAX_PAGES]
    found = [_page_text(page) for page in pages]
    if found and all(t is None for t in found) and recognize is None:
        raise ValueError("no page could be read")
    texts = [t or "" for t in found]
    document = stored_in_display_order("\n".join(t for t in texts if _has_text(t)))
    drawn = [drawn_pieces(page) if HEBREW.search(text) else Drawn([]) for page, text in zip(pages, texts, strict=True)]
    by_word = words_drawn_right_to_left(sum(d.left for d in drawn), sum(d.right for d in drawn))
    kept: list[tuple[str, Drawn | None, bool]] = []  # each page's text, its pieces if turned piece by piece, and whether in display order
    out, recognized, unread = [], 0, 0
    for page, text, failed, page_drawn in zip(pages, texts, [t is None for t in found], drawn, strict=True):
        if not _has_text(text):
            images = page_images(page)
            if images and recognize and recognized < MAX_RECOGNIZED_PAGES:
                out.append("\n".join(tidy_recognized(recognize(image)) for image in images))
                recognized += 1
                continue
            if images or failed:
                unread += 1
            if not text.strip():
                continue
        flip = stored_in_display_order(text)
        if flip is None:
            flip = document
        word_by_word = words_drawn_right_to_left(page_drawn.left, page_drawn.right)
        if word_by_word is None:
            word_by_word = by_word
        out.append(len(kept))  # filled in below, once the whole document tells how brackets were stored
        kept.append((text, page_drawn if flip and word_by_word and page_drawn.pieces else None, bool(flip)))
    by_piece = [(t, d) for t, d, _ in kept if d is not None]
    mirror = brackets_mirrored([pieces_to_reading(t, d.pieces, False) for t, d in by_piece]) if by_piece else False
    for i, part in enumerate(out):
        if isinstance(part, int):
            text, page_drawn, flip = kept[part]
            if page_drawn is not None:
                lines = pieces_to_reading(text, page_drawn.pieces, mirror).split("\n")
            else:
                lines = [display_to_reading(line) if flip else line for line in text.split("\n")]
            out[i] = "\n".join(tidy_hebrew_punctuation(line.strip()) for line in lines)
    return PdfText("\n".join(out), recognized, unread)


def read_pdf_text(data: bytes) -> str:
    return read_pdf(data).text


def diagnose(data: bytes) -> list[str]:
    """What the reader sees in a PDF file — counts and where it fails, never any of its text, names or metadata
    other than the program that made it. For `app.cli pdf-check`, run by the user on a file Claude must not read."""
    out = [f"Size: {len(data):,} bytes; starts like a PDF: {data.startswith(b'%PDF')}"]
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001
        return [*out, f"Open: failed — {where(e)}"]
    out.append(f"Encrypted: {reader.is_encrypted}")
    if reader.is_encrypted and not reader.decrypt(""):
        return [*out, "Needs a password to open."]
    try:
        producer = str((reader.metadata or {}).get("/Producer", "") or "")[:60]
        creator = str((reader.metadata or {}).get("/Creator", "") or "")[:60]
    except Exception:  # noqa: BLE001
        producer = creator = "?"
    out.append(f"Made by: {producer or '-'} / {creator or '-'}")
    try:
        pages = reader.pages
        out.append(f"Pages: {len(pages)}")
    except Exception as e:  # noqa: BLE001
        return [*out, f"Pages: failed — {where(e)}"]
    for number, page in enumerate(pages[:MAX_PAGES], start=1):
        try:
            text = page.extract_text() or ""
            words = _WORD.findall(text)
            order = stored_in_display_order(text)
            chars = len(re.sub(r"\s", "", text))
            letters = f"Hebrew letters {len(_LETTER_HE.findall(text))}, Latin {len(_LETTER_LATIN.findall(text))}"
            order_name = "display" if order else "reading" if order is False else "?"
            summary = f"text {chars} chars ({letters}), Hebrew words {len(words)}, order {order_name}"
        except Exception as e:  # noqa: BLE001
            summary = f"text failed — {where(e)}"
        try:
            sizes = [f"{i.image.size[0]}x{i.image.size[1]}" for i in page.images]
            images = f"images {len(sizes)} {' '.join(sizes[:4])}"
        except Exception as e:  # noqa: BLE001
            images = f"images failed — {where(e)}"
        out.append(f"Page {number}: {summary}; {images}")
    return out
