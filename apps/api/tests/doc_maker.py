"""Minimal Word 97–2003 (.doc) files for the tests, built here so no document is kept in the repository.

An OLE compound file (version 3, 512-byte sectors) with two streams, both padded past the 4096-byte mini
stream cutoff so they live in ordinary sectors: "WordDocument" (a FIB and the text) and "0Table" (the piece
table). Each piece is given as (text, compressed): compressed pieces are one byte per character (Windows-1252),
the others UTF-16 — as Word stores Hebrew.
"""

import struct

FREE, END, FAT_SECTOR, NONE = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFF
SECTOR = 512


def _word_streams(pieces: list[tuple[str, bool]], *, encrypted: bool) -> tuple[bytes, bytes]:
    text_at = 2048
    body, cps, fcs = b"", [0], []
    for text, compressed in pieces:
        at = text_at + len(body)
        if compressed:
            body += text.encode("cp1252")
            fcs.append((at * 2) | 0x40000000)
        else:
            body += text.encode("utf-16-le")
            fcs.append(at)
        cps.append(cps[-1] + len(text))
    plc = b"".join(struct.pack("<I", cp) for cp in cps) + b"".join(struct.pack("<HIH", 0, fc, 0) for fc in fcs)
    table = b"\x02" + struct.pack("<I", len(plc)) + plc

    fib = bytearray(text_at)
    struct.pack_into("<HH", fib, 0, 0xA5EC, 0x00C1)
    struct.pack_into("<H", fib, 0x0A, 0x0100 if encrypted else 0)  # table stream "0Table"
    struct.pack_into("<H", fib, 32, 14)  # csw
    struct.pack_into("<H", fib, 62, 22)  # cslw
    struct.pack_into("<I", fib, 64 + 4 * 3, cps[-1])  # ccpText
    struct.pack_into("<H", fib, 152, 93)  # cbRgFcLcb
    struct.pack_into("<II", fib, 154 + 8 * 33, 0, len(table))  # fcClx, lcbClx
    return bytes(fib) + body, table


def _entry(name: str, kind: int, start: int, size: int, *, left: int = NONE, child: int = NONE) -> bytes:
    encoded = (name + "\0").encode("utf-16-le") if name else b""
    out = bytearray(128)
    out[: len(encoded)] = encoded
    struct.pack_into("<HBB", out, 64, len(encoded), kind, 1)
    struct.pack_into("<III", out, 68, left, NONE, child)
    struct.pack_into("<IQ", out, 116, start, size)
    return bytes(out)


def make_doc(pieces: list[tuple[str, bool]], *, encrypted: bool = False) -> bytes:
    word, table = _word_streams(pieces, encrypted=encrypted)
    streams = [s.ljust(max(4096, -(-len(s) // SECTOR) * SECTOR), b"\0") for s in (word, table)]
    fat = [FAT_SECTOR, END]  # sector 0: the FAT, sector 1: the directory
    starts = []
    for s in streams:
        starts.append(len(fat))
        count = len(s) // SECTOR
        fat += [len(fat) + i + 1 for i in range(count - 1)] + [END]
    assert len(fat) <= SECTOR // 4
    fat_sector = b"".join(struct.pack("<I", v) for v in fat + [FREE] * (SECTOR // 4 - len(fat)))
    directory = (
        _entry("Root Entry", 5, END, 0, child=1)
        + _entry("WordDocument", 2, starts[0], len(streams[0]), left=2)
        + _entry("0Table", 2, starts[1], len(streams[1]))
        + _entry("", 0, 0, 0)
    )
    header = bytearray(SECTOR)
    header[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", header, 24, 0x003E, 0x0003, 0xFFFE, 9, 6)
    struct.pack_into("<IIIIIIIII", header, 40, 0, 1, 1, 0, 4096, END, 0, END, 0)
    struct.pack_into("<I", header, 76, 0)  # DIFAT[0]: the FAT is sector 0
    for i in range(1, 109):
        struct.pack_into("<I", header, 76 + 4 * i, FREE)
    return bytes(header) + fat_sector + directory + b"".join(streams)
