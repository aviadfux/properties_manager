"""The text of an old Word file (.doc, Word 97–2003), in memory: never sent anywhere to be read or converted.

A .doc is an OLE container (olefile, pinned) holding the "WordDocument" stream and a table stream ("0Table" or
"1Table"). The document's text is stored in pieces, listed in the table stream's piece table (the CLX, found
through the FIB at the start of WordDocument): each piece is either UTF-16 (Hebrew is always stored so) or one
byte per character (Windows-1252). Only the main text is read (not headers, footnotes or comments), up to
the length the FIB gives. Word's own marks become line breaks; fields keep the text they show, not their code.

The format: [MS-DOC] §2.5 (Fib), §2.9.38 (Clx), §2.9.177 (Pcd), §2.4.1 (retrieving text). Older formats (Word 6,
Word 95) and encrypted files raise ValueError and Word97Protected, which the caller reports.
"""

import io
import struct

import olefile

MAX_PIECES = 100_000
MAX_CHARS = 2_000_000  # far above a contract; the caller cuts the text to MAX_TEXT_CHARS


class Word97Protected(ValueError):
    """The file is encrypted (password protected)."""


def ole_kind(data: bytes) -> str | None:
    """ "word" (a .doc), "encrypted" (a password-protected Office file, such as a .docx), or None."""
    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            if ole.exists("WordDocument"):
                return "word"
            return "encrypted" if ole.exists("EncryptedPackage") else None
    except (OSError, ValueError, IndexError, struct.error):
        return None


def _u16(b: bytes, at: int) -> int:
    return struct.unpack_from("<H", b, at)[0]


def _u32(b: bytes, at: int) -> int:
    return struct.unpack_from("<I", b, at)[0]


def _pieces(table: bytes, fc_clx: int, lcb_clx: int) -> tuple[list[int], list[int]]:
    """The piece table: character positions (one more than pieces) and each piece's file position word."""
    clx = table[fc_clx : fc_clx + lcb_clx]
    at = 0
    while at < len(clx) and clx[at] == 0x01:  # Prc: formatting, skipped
        at += 3 + struct.unpack_from("<h", clx, at + 1)[0]
    if at >= len(clx) or clx[at] != 0x02:
        raise ValueError("no piece table")
    lcb = _u32(clx, at + 1)
    plc = clx[at + 5 : at + 5 + lcb]
    count = (lcb - 4) // 12
    if count <= 0 or count > MAX_PIECES or len(plc) < lcb:
        raise ValueError("bad piece table")
    cps = [_u32(plc, 4 * i) for i in range(count + 1)]
    fcs = [_u32(plc, 4 * (count + 1) + 8 * i + 2) for i in range(count)]
    return cps, fcs


def _raw_text(word: bytes, table: bytes, fc_clx: int, lcb_clx: int, ccp_text: int) -> str:
    cps, fcs = _pieces(table, fc_clx, lcb_clx)
    out: list[str] = []
    for i, fc in enumerate(fcs):
        start, end = cps[i], min(cps[i + 1], ccp_text)
        if end <= start:
            break
        n = end - start
        if fc & 0x40000000:  # compressed: one byte per character
            at = (fc & 0x3FFFFFFF) // 2
            out.append(word[at : at + n].decode("cp1252", errors="replace"))
        else:
            out.append(word[fc : fc + 2 * n].decode("utf-16-le", errors="replace"))
        if sum(map(len, out)) > MAX_CHARS:
            break
    return "".join(out)


# Word's marks: paragraph end, line break, page or section break, table cell or row end.
_MARKS = str.maketrans({"\r": "\n", "\x0b": "\n", "\x0c": "\n", "\x07": "\t", "\x1e": "-", "\xa0": " "})
_DROPPED = dict.fromkeys(map(ord, "\x01\x02\x03\x04\x05\x08\x1f"))  # objects, footnote marks, optional hyphen


def _without_field_codes(text: str) -> str:
    """Fields are \\x13 code \\x14 result \\x15 (nested too): keep the result, drop the code."""
    out, depth_in_code = [], []
    for ch in text:
        if ch == "\x13":
            depth_in_code.append(True)
        elif ch == "\x14":
            if depth_in_code:
                depth_in_code[-1] = False
        elif ch == "\x15":
            if depth_in_code:
                depth_in_code.pop()
        elif not any(depth_in_code):
            out.append(ch)
    return "".join(out)


def read_doc_text(data: bytes) -> str:
    """The main text of a Word 97–2003 file; ValueError if it is not one, Word97Protected if it is encrypted."""
    with olefile.OleFileIO(io.BytesIO(data)) as ole:
        if not ole.exists("WordDocument"):
            raise ValueError("not a Word document")
        word = ole.openstream("WordDocument").read()
        if len(word) < 0x20 or _u16(word, 0) != 0xA5EC:
            raise ValueError("not a Word 97 document")
        flags = _u16(word, 0x0A)
        if flags & 0x0100:  # fEncrypted
            raise Word97Protected("encrypted")
        table_name = "1Table" if flags & 0x0200 else "0Table"
        if not ole.exists(table_name):
            raise ValueError("no table stream")
        table = ole.openstream(table_name).read()
    # FibBase (32 bytes), then fibRgW (csw words), fibRgLw (cslw longs), fibRgFcLcb (pairs of longs).
    csw = _u16(word, 32)
    at_lw = 34 + 2 * csw
    cslw = _u16(word, at_lw)
    ccp_text = _u32(word, at_lw + 2 + 4 * 3)
    at_fclcb = at_lw + 2 + 4 * cslw + 2
    fc_clx, lcb_clx = _u32(word, at_fclcb + 8 * 33), _u32(word, at_fclcb + 8 * 33 + 4)
    text = _without_field_codes(_raw_text(word, table, fc_clx, lcb_clx, ccp_text))
    return text.translate(_MARKS).translate(_DROPPED)
