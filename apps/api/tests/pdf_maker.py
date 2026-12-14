"""Builds small PDF files with invented text for the tests: PDF files are never committed (.gitignore).

The font maps one-byte codes to any characters through a ToUnicode table, which is what text extraction
reads, so Hebrew needs no real font. `visual=True` stores each line the way many programs that save Hebrew
documents as PDF do: in display order, left to right (Hebrew reversed, numbers and Latin as they are).
"""

import re

# The same simplified Unicode rules as app/core/pdf.py: a Latin piece runs on to its last letter or digit; a
# number keeps its inner separators and a touching currency sign.
_LTR_RUN = re.compile(r"[A-Za-z][A-Za-z0-9@.,:/\-+_'&() ]*[A-Za-z0-9]|[A-Za-z]|[₪$€%]?[0-9]+(?:[.,:/\-][0-9]+)*[₪$€%]?")
_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")


def visual_order(line: str) -> str:
    """The line as drawn from left to right: in a Hebrew line, Hebrew and the spaces and punctuation around it
    run right to left (brackets mirrored), Latin pieces and numbers left to right."""
    if not re.search(r"[\u0590-\u05ff]", line):
        return line
    pieces, at = [], 0
    for found in _LTR_RUN.finditer(line):
        pieces += [line[at : found.start()][::-1].translate(_MIRROR), found.group(0)]
        at = found.end()
    pieces.append(line[at:][::-1].translate(_MIRROR))
    return "".join(reversed(pieces))


def make_pdf(pages: list[list[str]], visual: bool = False, encrypt_with: str | None = None) -> bytes:
    chars = sorted({c for page in pages for line in page for c in line} - {" "})
    if len(chars) > 200:
        raise ValueError("too many different characters for a one-byte font")
    code = {" ": 0x20} | {c: 0x21 + i for i, c in enumerate(chars)}
    cmap_lines = "\n".join(f"<{code[c]:02X}> <{ord(c):04X}>" for c in code)
    cmap = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CMapName /Test def /CodeSpaceRange 1 begincodespacerange <00> <FF> endcodespacerange\n"
        f"{len(code)} beginbfchar\n{cmap_lines}\nendbfchar\nendcmap CMapName currentdict /CMap defineresource pop end end"
    ).encode()

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    def stream(data: bytes) -> bytes:
        return b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"

    to_unicode = add(stream(cmap))
    widths = " ".join(["500"] * 224)
    font = add(
        f"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /FirstChar 32 /LastChar 255 /Widths [{widths}] /ToUnicode {to_unicode} 0 R >>".encode()
    )
    pages_id = len(objects) + 1 + 2 * len(pages)  # after the page and content objects
    page_ids = []
    for page in pages:
        ops = [b"BT /F1 11 Tf 14 TL 50 790 Td"]
        for line in page:
            shown = visual_order(line) if visual else line
            hexed = "".join(f"{code[c]:02X}" for c in shown)
            ops.append(f"<{hexed}> Tj T*".encode())
        ops.append(b"ET")
        content = add(stream(b"\n".join(ops)))
        resources = f"<< /Font << /F1 {font} 0 R >> >>"
        box = "/MediaBox [0 0 595 842]"
        page_ids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R {box} /Resources {resources} /Contents {content} 0 R >>".encode()))
    kids = " ".join(f"{p} 0 R" for p in page_ids)
    assert add(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()) == pages_id
    catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, catalog, xref)
    data = bytes(out)
    if encrypt_with is not None:
        import io

        from pypdf import PdfReader, PdfWriter

        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
        writer.encrypt(encrypt_with, algorithm="AES-128")
        buffer = io.BytesIO()
        writer.write(buffer)
        data = buffer.getvalue()
    return data
