"""Opening an uploaded document and getting its text, on our own server — never sent anywhere to be read.

The same rules as the screens (apps/admin/src/data/documents.ts, docx.ts): the file's content decides
what it is, not its name, so a password-protected Word file or a renamed image gets a clear message instead
of garbage. A .docx is a zip archive whose text is in word/document.xml; the XML is read with fixed patterns,
not an XML parser, so nothing in the file can make the server fetch or expand anything. PDF files:
app/core/pdf.py. Old Word files (.doc, Word 97–2003), read here only: app/core/word97.py.
"""

import io
import logging
import re
import struct
import zipfile
from collections.abc import Callable
from dataclasses import dataclass

from app.core.pdf import OcrFailed, read_pdf, where
from app.core.word97 import Word97Protected, ole_kind, read_doc_text

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 300_000  # a long agreement is ~30,000 characters
MAX_XML_BYTES = 20 * 1024 * 1024  # guards against "zip bombs" that expand to huge sizes

ZIP = b"PK\x03\x04"
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
PDF = b"%PDF"


class DocumentError(ValueError):
    """`problem`: too_large, empty, word_protected (a password-protected Word file, .doc or .docx),
    pdf_protected (a PDF that needs a password to open), scanned (a scanned PDF, and no text recognition on the
    server), ocr_failed (text recognition stopped), unsupported, unreadable."""

    def __init__(self, problem: str):
        super().__init__(problem)
        self.problem = problem


def decode_text(data: bytes) -> str:
    """UTF-8 (with or without a BOM), UTF-16 with a BOM, and Windows-1255 when the bytes are not valid UTF-8."""
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le", errors="replace")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1255", errors="replace")


def _looks_binary(text: str) -> bool:
    """Binary content that is not text (a renamed image or program)."""
    return len(re.findall("[\x00-\x08\x0e-\x1f�]", text[:4000])) > 20


_ENTITIES = {"&lt;": "<", "&gt;": ">", "&quot;": '"', "&apos;": "'"}


def _decode_entities(s: str) -> str:
    s = re.sub(r"&#x([0-9a-fA-F]+);", lambda m: chr(int(m.group(1), 16)), s)
    s = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), s)
    for entity, char in _ENTITIES.items():
        s = s.replace(entity, char)
    return s.replace("&amp;", "&")


_RUN = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:tab\s*/>|<w:(?:br|cr)(?:\s[^>]*)?/>|<w:noBreakHyphen\s*/>")
_LEVEL = re.compile(r'<w:outlineLvl w:val="(\d)"\s*/>')


def document_xml_to_text(xml: str) -> str:
    """Only real text: runs (w:t), tabs, line breaks and non-breaking hyphens, one paragraph per line.

    Text deleted in tracked changes (w:delText), field codes (w:instrText) and everything else is left
    out. Headings (outline level 0 / 1) come back as "# " / "## ", as in templates.
    """
    body = re.sub(r"^[\s\S]*?<w:body>", "", xml, count=1)
    paragraphs = []
    for p in body.split("</w:p>"):
        text = ""
        for m in _RUN.finditer(p):
            whole = m.group(0)
            if m.group(1) is not None:
                text += _decode_entities(m.group(1))
            elif whole.startswith("<w:tab"):
                text += "\t"
            elif whole.startswith("<w:noBreak"):
                text += "-"
            else:
                text += "\n"
        level = _LEVEL.search(p)
        paragraphs.append(f"{'#' * (int(level.group(1)) + 1)} {text}" if level and text else text)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(paragraphs)).strip()


def _zip_entry(archive: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise ValueError("document too large")
    with archive.open(info) as f:
        data = f.read(MAX_XML_BYTES + 1)  # the size in the archive may lie
    if len(data) > MAX_XML_BYTES:
        raise ValueError("document too large")
    return data


def read_docx_text(data: bytes) -> str:
    """The text of a .docx file, one paragraph per line."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        # The main part is usually word/document.xml; the package's relationships say for sure.
        rels = _zip_entry(archive, "_rels/.rels")
        target = rels and re.search(
            r'Type="[^"]*/officeDocument"[^>]*Target="/?([^"]+)"|Target="/?([^"]+)"[^>]*Type="[^"]*/officeDocument"',
            rels.decode("utf-8", errors="replace"),
        )
        xml = (target and _zip_entry(archive, target.group(1) or target.group(2))) or _zip_entry(archive, "word/document.xml")
    if not xml:
        raise ValueError("not a Word document")
    return document_xml_to_text(xml.decode("utf-8", errors="replace"))


@dataclass(frozen=True)
class DocumentText:
    text: str
    recognized_pages: int = 0  # scanned pages read by text recognition: check the values with extra care
    unread_pages: int = 0  # scanned pages that could not be read


def _read_pdf(data: bytes, recognize: Callable[[bytes], str] | None) -> DocumentText:
    try:
        pdf = read_pdf(data, recognize)
    except PermissionError as e:
        raise DocumentError("pdf_protected") from e
    except OcrFailed as e:
        log.warning("PDF text recognition failed: %s", e)
        raise DocumentError("ocr_failed") from e
    except Exception as e:  # noqa: BLE001 — a damaged PDF can fail in many ways inside pypdf; it is never a server error
        log.warning("PDF could not be read: %s", where(e))  # where it failed, never the message or the content
        raise DocumentError("unreadable") from e
    if pdf.unread_pages and not _has_words(pdf.text):
        raise DocumentError("scanned")
    return DocumentText(pdf.text, pdf.recognized_pages, pdf.unread_pages)


def _has_words(text: str) -> bool:
    return bool(re.sub(r"[\s_\-–—.]", "", text))


def read_document(data: bytes, file_name: str) -> str:
    """The text of an uploaded document, or DocumentError saying why it cannot be read."""
    return read_document_text(data, file_name).text


def read_document_text(data: bytes, file_name: str, recognize: Callable[[bytes], str] | None = None) -> DocumentText:
    """As read_document, with scanned PDF pages read by `recognize` (app/ocr.py) when given."""
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError("too_large")
    name = file_name.lower()
    pdf = None
    if data.startswith(OLE):
        # An old Word file (.doc), or a password-protected .docx (an OLE file with the encrypted package).
        kind = ole_kind(data)
        if kind != "word":
            damaged = "unreadable" if name.endswith((".doc", ".docx")) else "unsupported"
            raise DocumentError("word_protected" if kind == "encrypted" else damaged)
        try:
            text = read_doc_text(data)
        except Word97Protected:
            raise DocumentError("word_protected") from None
        except (ValueError, OSError, struct.error, IndexError) as e:
            raise DocumentError("unreadable") from e
    elif data.startswith(PDF):
        pdf = _read_pdf(data, recognize)
        text = pdf.text
    elif data.startswith(ZIP):
        try:
            text = read_docx_text(data)
        except (ValueError, zipfile.BadZipFile, KeyError, EOFError, NotImplementedError, RuntimeError) as e:
            raise DocumentError("unreadable" if name.endswith(".docx") else "unsupported") from e
    elif name.endswith((".txt", ".text")) or not re.search(r"\.[a-z0-9]+$", name):
        text = decode_text(data)
        if _looks_binary(text):
            raise DocumentError("unsupported")
    elif name.endswith(".doc"):
        raise DocumentError("unreadable")  # named .doc, but not a Word file
    else:
        raise DocumentError("unsupported")

    text = re.sub(r"\r\n?", "\n", text).removeprefix("﻿")
    if not _has_words(text):
        raise DocumentError("empty")
    return DocumentText(text[:MAX_TEXT_CHARS], pdf.recognized_pages if pdf else 0, pdf.unread_pages if pdf else 0)
