"""Reading contracts: the owner and terms of a management agreement, the tenants and terms of a lease.

Runs on our own server with fixed rules — a document is never sent to an outside service to be read.
Everything found is a suggestion a person checks before it is saved; each value carries the line it
came from and how it was found ("label" — after "Name:", or "pattern" — from free text, check it).

Management agreements: the same rules as the screens (apps/admin/src/data/agreements.ts), tested to give
the same results on the same texts (tests/test_contracts.py), and an agreement generated from the
agreement template always reads back exactly. Leases: the same scanning, with the tenant as a party.

Works best with labeled lines ("Name: …", "ת.ז.: …") under a heading that names the party ("## The
owner", "## השוכר"); party blocks ("בין … לבין …" with "(להלן: "השוכר")") and free text are read
with patterns and are more likely to need corrections.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

from app.core.checks import is_valid_israeli_id, normalize_phone, parse_registry
from app.core.labels import DIRECTION_MARKS, EMAIL, ID_NUMBER, LABELED, PHONE_IL, label_kind, normalize_label, segments

Kind = Literal["agreement", "lease"]
Found = dict[str, Any]  # {"value": …, "line": the line it came from, "how": "label" | "pattern"}

I = re.IGNORECASE  # noqa: E741 — as JavaScript's /i

INVISIBLE = re.compile("[​-‍⁠﻿­]")  # zero-width characters Word and copy-paste leave inside words
BULLET = re.compile(r"^\s*(?:[-•*·☐]|[0-9]{1,2}[.)])\s+")
BLANK = re.compile(r"^[—_\-–.]+$")  # "—" or "______": a field left empty
BLANK_OR_SPACE = re.compile(r"^[—_\-–.\s]+$")

# Parties written as blocks, as Israeli contracts usually are:
#   בין / Between
#   <name>, ת.ז. <id> / <address> / טל: <phone>
#   (להלן: "המזמין") מצד שני          ← the designation says whose block it is
PARTY_START = re.compile(r"^(?:בין|לבין|ובין|between|and)\s*:?$", I)
# "בין : משה לוי ת.ז. …": the block's first line on the same line, after a colon.
PARTY_INLINE = re.compile(r"^((?:בין|לבין|ובין|between|and)\s*:)\s*(\S.*)$", I)
# "(להלן: "המזמין")", also with words before "להלן": "(שתיקרא להלן: …", "(שיקראו ביחד ולחוד להלן: …".
DESIGNATION = re.compile(r"\(\s*(?:[^\s()\"“”״']+\s+){0,3}(?:להלן|hereinafter)[^\"“”״']*[\"“”״']([^\"“”״']+)[\"“”״']", I)
# Inside a party block the address may follow other words: "ממועד תחילת השכירות מרחוב הדקל 5, חולון".
BLOCK_ADDRESS = re.compile(r"^(?:of|residing at|address)\s+|(?:^|\s)(?:מרחוב|מרח['׳]|רחוב)\s+", I)
ID_WORD = re.compile(r"ת\.?\s?ז|ח\.?\s?פ|זהות|\bID\b|company (?:no|number)|registration", I)

TENANT_WORDS = re.compile(r"שוכר|tenant|lessee")


def _section_role(heading: str, kind: Kind) -> str:
    h = normalize_label(heading)
    if kind == "lease" and TENANT_WORDS.search(h):
        return "tenant"
    if re.search(r"בעלים|בעל הנכס|בעלי הנכס|המשכיר|הלקוח|owner|landlord|client", h):
        return "owner"
    if re.search(r"נכס|property|properties|premises", h):
        return "property"
    if re.search(r"החברה|המנהל|company|manager", h):
        return "company"
    return "other"


def _designation_role(name: str, kind: Kind) -> str:
    n = normalize_label(name)
    if kind == "lease" and TENANT_WORDS.search(n):
        return "tenant"
    if kind == "lease" and re.search(r"lessor", n):
        return "owner"
    if re.search(r"מזמין|בעלים|בעל הנכס|בעלי הנכס|משכיר|לקוח|owner|landlord|client|principal", n):
        return "owner"
    if re.search(r"חבר|מנהל|company|manager", n):
        return "company"
    return "other"


@dataclass
class Line:
    text: str
    role: str
    block: int | None = None  # the index of the "between … and …" party block


@dataclass
class Labeled:
    label: str
    value: str
    line: str
    role: str


@dataclass
class Scan:
    lines: list[Line] = field(default_factory=list)
    labeled: list[Labeled] = field(default_factory=list)


def _party_blocks(raw: list[str], kind: Kind) -> dict[int, tuple[str, int]]:
    """The role of each line inside a party block, by the block's designation."""
    roles: dict[int, tuple[str, int]] = {}
    for i, line in enumerate(raw):
        if not PARTY_START.match(line.strip()):
            continue
        for j in range(i + 1, min(len(raw), i + 12)):
            if PARTY_START.match(raw[j].strip()):
                break
            d = DESIGNATION.search(raw[j])
            if d:
                role = _designation_role(d.group(1), kind)
                for k in range(i + 1, j + 1):
                    roles[k] = (role, i)
                break
    return roles


def _split_inline_party(line: str) -> list[str]:
    """ "בין : משה לוי ת.ז. …" → "בין :" and the block's first line, as when they are on separate lines."""
    m = PARTY_INLINE.match(line.strip())
    return [m.group(1), m.group(2)] if m else [line]


def _plain_heading(line: str, kind: Kind) -> str | None:
    """A heading without "##": a short line ending with ":" that is not a label, or a short line naming a
    party or the properties ("The owner", "הנכסים המנוהלים"). The document's title is not a section."""
    if len(line) > 50 or BULLET.search(line) or re.search(r"הסכם|חוזה|agreement|contract", line, I):
        return None
    if re.search(r"[:：]$", line):
        return None if label_kind(line[:-1]) else line[:-1]
    # A sentence ends with "." or ";": a clause whose number Word keeps out of the text ("Checking the property."), not a heading.
    sentence = re.search(r"[.;,]$", line)
    return line if not re.search(r"[:：]", line) and not sentence and len(line) <= 40 and _section_role(line, kind) != "other" else None


def scan(text: str, kind: Kind = "agreement") -> Scan:
    """Splits the text into lines tagged with their section, and "label: value" pairs."""
    out = Scan()
    role = "other"
    cleaned = INVISIBLE.sub("", DIRECTION_MARKS.sub("", text)).replace(" ", " ")
    raw = [part for line in re.sub(r"\r\n?", "\n", cleaned).split("\n") for part in _split_inline_party(line)]
    blocks = _party_blocks(raw, kind)
    for i, raw_line in enumerate(raw):
        line = raw_line.strip()
        if not line or PARTY_START.match(line):
            continue
        party = blocks.get(i)
        if party:
            out.lines.append(Line(line, party[0], party[1]))
            for segment in segments(line):
                m = LABELED.match(segment)
                value = m.group(4).strip() if m else ""
                if m and label_kind(m.group(2)) and value and not BLANK.match(value):
                    out.labeled.append(Labeled(m.group(2).strip(), value, line, party[0]))
            continue
        # "# Title" starts the document; "## Section" (or a short line ending with ":") names what follows.
        if re.match(r"^#\s", line):
            role = "other"
            continue
        h = re.match(r"^#{2,6}\s+(.*)$", line)
        heading = h.group(1) if h else _plain_heading(line, kind)
        if heading is not None:
            role = _section_role(heading, kind)
            continue
        out.lines.append(Line(line, role))
        for segment in segments(line):
            m = LABELED.match(BULLET.sub("", segment, count=1))
            if not m:
                continue
            value = m.group(4).strip()
            # A label alone on its line (common in Word tables): the value is on the next line.
            following = raw[i + 1] if i + 1 < len(raw) else ""
            if not value and label_kind(m.group(2)) and following.strip() and not LABELED.match(following):
                value = following.strip()
            if value and not BLANK.match(value):
                out.labeled.append(Labeled(m.group(2).strip(), value, line, role))
    return out


# ---------- values ----------

MONTHS = {
    "ינואר": 1, "ינו": 1, "פברואר": 2, "פבר": 2, "מרץ": 3, "מרס": 3, "אפריל": 4, "אפר": 4, "מאי": 5, "יוני": 6, "יולי": 7,
    "אוגוסט": 8, "אוג": 8, "ספטמבר": 9, "ספט": 9, "אוקטובר": 10, "אוק": 10, "נובמבר": 11, "נוב": 11, "דצמבר": 12, "דצמ": 12,
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6,
    "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10, "oct": 10, "november": 11,
    "nov": 11, "december": 12, "dec": 12,
}  # fmt: skip


def _month(word: str) -> int | None:
    return MONTHS.get(re.sub(r"^ב(?=[א-ת]{3})", "", re.sub(r"['׳.]", "", word.lower())))


def _iso(year: int, month: int | None, day: int) -> str | None:
    """A real calendar date (no 31 February), between 1950 and 2100, as ISO."""
    if year < 1950 or year > 2100 or not month:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


# Dates as Israeli documents write them: day first. "2026-12-31", "31/12/2026", "31.12.26",
# "1 בינואר 2026", "1 בינו׳ 2026", "1 January 2026", "January 1, 2026".
DATE_SOURCE = (
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}[./-][0-9]{1,2}[./-](?:[0-9]{4}|[0-9]{2})(?![0-9])"
    r"|[0-9]{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?[א-תa-z]+['׳.]?,?\s+[0-9]{4}|[a-z]+\.?\s+[0-9]{1,2}(?:st|nd|rd|th)?,?\s+[0-9]{4}"
)
DATE = re.compile(DATE_SOURCE, I)


def parse_date(value: str) -> str | None:
    """One date in any of the forms above → "2026-12-31"; None when it is not a real date."""
    v = value.strip()
    if m := re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", v):
        return _iso(int(m[1]), int(m[2]), int(m[3]))
    if m := re.fullmatch(r"([0-9]{1,2})[./-]([0-9]{1,2})[./-]([0-9]{2,4})", v):
        return _iso(2000 + int(m[3]) if len(m[3]) == 2 else int(m[3]), int(m[2]), int(m[1]))
    if m := re.fullmatch(r"([0-9]{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([א-תa-z]+['׳.]?),?\s+([0-9]{4})", v, I):
        return _iso(int(m[3]), _month(m[2]), int(m[1]))
    if m := re.fullmatch(r"([a-z]+)\.?\s+([0-9]{1,2})(?:st|nd|rd|th)?,?\s+([0-9]{4})", v, I):
        return _iso(int(m[3]), _month(m[1]), int(m[2]))
    return None


def find_dates(value: str) -> list[str]:
    """Every real date in a text, in order."""
    return [d for m in DATE.finditer(value) if (d := parse_date(m.group(0)))]


def _date_tokens(value: str) -> list[str | None]:
    """Each date-like token in place, None where it is not a real date ("31/02/2026")."""
    return [parse_date(m.group(0)) for m in DATE.finditer(value)]


def parse_money(value: str) -> int | None:
    """ "₪1,200", "1,200 ש״ח", "ILS 1200.50" → minor units."""
    m = re.search(r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]{1,2}))?", DIRECTION_MARKS.sub("", value))
    if not m:
        return None
    return int(m[1].replace(",", "")) * 100 + int((m[2] or "0").ljust(2, "0"))


def clean_name(value: str) -> str | None:
    """A name without titles, quotes or "(hereinafter …)": "מר משה לוי (להלן: "הבעלים")" → "משה לוי"."""
    name = re.sub(r"\((?:להלן|hereinafter)[^)]*\)?", "", value, flags=I)
    # "בני שכירה ת.ז. 204593423": the ID that follows a name on its line is not part of it.
    name = re.sub(r"\s+(?:ת\.?\s?ז\.?|ח\.?\s?פ\.?|מ\.?\s?ע\.?)\s*:?\s*[0-9][0-9\s-]*$", "", name)
    name = re.sub(r"^\s*(?:מר|גב['׳]?|הגב['׳]?|ה[\"״]ה|ד[\"״]ר|עו[\"״]ד|mr|mrs|ms|miss|dr)\.?\s+", "", name, count=1, flags=I)
    name = re.sub(r"^[\"'“”„]+|[\"'“”„]+$", "", name)
    name = re.sub(r"[\s,;:]+$", "", name, count=1)
    name = re.sub(r"\s+", " ", name).strip()
    return name if re.search(r"[א-תa-z]", name, I) and len(name) <= 120 else None


EMAIL_FORMAT = re.compile(r"^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)*\.[a-z]{2,}$", I)


def clean_email(value: str) -> str | None:
    """The first email address in a value, lower-cased and without trailing punctuation."""
    m = EMAIL.search(value)
    email = re.sub(r"[.,;:]+$", "", m.group(0)).lower() if m else None
    return email if email and EMAIL_FORMAT.match(email) else None


VAT = re.compile(r"מע[\"״]?מ|\bvat\b", I)
CURRENCY = re.compile(r"₪|ש[\"״]ח|\bils\b|\bnis\b|שקל|shekel", I)


def _number(text: str) -> int | float:
    """As JavaScript's Number(): 6 and 8.5."""
    n = float(text)
    return int(n) if n.is_integer() else n


def parse_fee(value: str) -> dict[str, Any]:
    """A fee as agreements write it: "6% משכר הדירה", "₪620 לחודש", "8.5% + מע״מ או 400 ₪, לפי הגבוה".

    A percentage and an amount together mean a percentage with a monthly minimum.
    """
    v = DIRECTION_MARKS.sub("", value)
    pm = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*%", v)
    percent = _number(pm[1]) if pm else None
    rest = v.replace(pm[0], " ", 1) if pm else v
    amount = parse_money(rest) if CURRENCY.search(rest) or percent is None else None
    if percent is not None and amount is not None:
        model = "percent_with_minimum"
    elif percent is not None:
        model = "percent_of_rent"
    elif amount is not None:
        model = "fixed"
    else:
        model = None
    return {"model": model, "percent": percent, "amount_minor": amount, "plus_vat": bool(VAT.search(v))}


def _same_text(a: str, b: str) -> bool:
    strip = lambda s: re.sub(r"[\s\"'״׳.-]", "", s).lower()  # noqa: E731
    return strip(a) == strip(b)


def _found(value: Any, line: str, how: str) -> Found:
    return {"value": value, "line": line, "how": how}


def _language(text: str) -> str:
    hebrew = len(re.findall("[֐-׿]", text))
    latin = len(re.findall(r"[a-z]", text, I))
    return "he" if hebrew >= latin else "en"


# ---------- reading a party ----------


@dataclass
class _Reader:
    """Finds a party's details in the lines and labels of the given roles; skips the company's own values."""

    scanned: Scan
    own: dict[str, str]  # the company's name, phone (E.164) and email
    roles: tuple[str, ...]

    def is_own(self, v: str) -> bool:
        """The company's own name, email or phone (any may be empty), however the phone is written."""
        name, email, phone = self.own.get("name") or "", self.own.get("email") or "", self.own.get("phone") or ""
        own_phone = normalize_phone(phone) if phone else None
        return bool((name and _same_text(v, name)) or (email and _same_text(v, email)) or (own_phone and normalize_phone(v) == own_phone))

    @property
    def party_labeled(self) -> list[Labeled]:
        return [lab for role in self.roles for lab in self.scanned.labeled if lab.role == role and not self.is_own(lab.value)]

    @property
    def party_lines(self) -> list[Line]:
        return [line for line in self.scanned.lines if line.role in self.roles]

    def by_label(self, kind: str, parse=lambda v: v) -> Found | None:
        for lab in self.party_labeled:
            if label_kind(lab.label) != kind:
                continue
            value = parse(lab.value)
            if value:
                return _found(value, lab.line, "label")
        return None

    def by_pattern(self, pattern: re.Pattern[str] | str, parse=lambda v: v, *, near=None, not_near=None) -> Found | None:
        """The first match in the party's lines; `near` / `not_near`: a word that must / must not come just before it."""
        regex = re.compile(pattern.pattern if isinstance(pattern, re.Pattern) else pattern, I)
        for line in self.party_lines:
            for m in regex.finditer(line.text):
                before = line.text[max(0, m.start() - 20) : m.start()]
                if (near and not near.search(before)) or (not_near and not_near.search(before)):
                    continue
                raw = m.group(1) if regex.groups and m.group(1) is not None else m.group(0)
                value = parse(raw)
                if value and not BLANK_OR_SPACE.match(value) and not self.is_own(value):
                    return _found(value.strip(), line.text, "pattern")
        return None


def _tax_id_value(v: str) -> str | None:
    m = re.search(r"[0-9][0-9-]{4,}[0-9]", v)
    return m.group(0).replace("-", "") if m else None


def _is_labeled(line: Line) -> bool:
    m = LABELED.match(line.text)
    return bool(m and label_kind(m.group(2)))


def _block_line(block: list[Line], test, parse) -> Found | None:
    for line in block:
        if test(line):
            value = parse(line)
            if value:
                return _found(value, line.text, "pattern")
    return None


def _block_name(line: Line) -> str | None:
    return clean_name(re.split(r",?\s*(?:ת\.?\s?ז|ח\.?\s?פ|\bID\b|company no)", line.text, flags=I)[0])


def _block_address(line: Line) -> str | None:
    """The address in a party block; None when the street was left blank ("מרח' ______, חולון")."""
    m = BLOCK_ADDRESS.search(line.text)
    v = line.text[m.end() :].strip() if m else ""
    if not v or BLANK_OR_SPACE.match(v) or re.match(r"[_—–-]{2,}", v):
        return None
    return v


def _party_kind(tax_id: Found | None, name: Found | None) -> Found:
    is_company = bool(re.fullmatch(r"5[0-9]{8}", (tax_id or {}).get("value", ""))) or bool(
        re.search(r"בע[\"״]?מ|בעמ\b|\bltd\b|limited|\binc\b|חברה|שותפות|עמותה", (name or {}).get("value", ""), I)
    )
    return _found("company" if is_company else "individual", (tax_id or name or {}).get("line", ""), "pattern")


def _party(reader: _Reader, block_role: str) -> dict[str, Found]:
    """name, tax_id, phone, email, address and kind of the party read by `reader`; missing ones are left out."""
    lines = reader.scanned.lines
    tax_id = reader.by_label("taxId", _tax_id_value) or reader.by_pattern(ID_NUMBER, lambda v: v.replace("-", ""), near=ID_WORD)
    # In a party block: the first line is the name (with the ID after it), a line starting "מרח׳ / of" the address.
    block = [line for line in lines if line.block is not None and line.role == block_role and not DESIGNATION.search(line.text)]
    block_name = _block_line(block, lambda line: not _is_labeled(line) and not BLOCK_ADDRESS.search(line.text), _block_name)
    block_address = _block_line(block, lambda line: bool(BLOCK_ADDRESS.search(line.text)), _block_address)
    name = (
        reader.by_label("name", clean_name)
        or block_name
        or reader.by_pattern(r"(?:לבין|ובין)\s*:?\s*([^,\n(]{2,60}?)\s*(?=,|\(|ת\.?\s?ז|ח\.?\s?פ|$)", clean_name)
        or reader.by_pattern(r"between\b.*?\band\s+([^,\n(]{2,60}?)\s*(?=,|\(|\bID\b)", clean_name)
    )
    # An ID such as 034827139 also looks like a landline number; one right after "ID" is not a phone.
    phone = reader.by_label("phone", normalize_phone) or reader.by_pattern(PHONE_IL, normalize_phone, not_near=ID_WORD)
    email = reader.by_label("email", clean_email) or reader.by_pattern(EMAIL, clean_email)
    address = reader.by_label("address") or block_address
    # A party written as a block has its address there or none: an address elsewhere in the text (the
    # property's, in the recitals) is not the party's.
    if not address and not block:
        address = reader.by_pattern(
            r"(?:מרחוב|מרח['׳]|ברחוב|שכתובתו|שכתובתה|residing at|of address)\s+([^\n(]+?)"
            r"(?=\s*(?:,\s*(?:טלפון|טל|נייד|phone|tel|mobile|דוא|e-?mail)|\(|$))"
        )
    found = {"kind": _party_kind(tax_id, name), "name": name, "tax_id": tax_id, "phone": phone, "email": email, "address": address}
    return {k: v for k, v in found.items() if v}


# ---------- terms ----------

QUARTERLY = re.compile(r"רבעון|רבעוני|quarter", I)
MONTHLY = re.compile(r"כל חודש|חודשי|month", I)


def _dates_from_label(terms: dict[str, Found], label: str, lab: Labeled) -> bool:
    """Start and end from a labeled line ("Term:", "Start:", "End:"); True when the label was about dates."""
    found = lambda v: _found(v, lab.line, "label")  # noqa: E731
    if re.search(r"תקופ|תוקף|\bterm\b|period", label):
        # "start – end": positions matter, so an impossible start date is not replaced by the end date.
        tokens = _date_tokens(lab.value)
        if tokens and tokens[0]:
            terms.setdefault("start_date", found(tokens[0]))
        if len(tokens) > 1 and tokens[1]:
            terms.setdefault("end_date", found(tokens[1]))
        return True
    if re.search(r"תחיל|מיום|start|commenc|effective", label):
        if dates := find_dates(lab.value):
            terms.setdefault("start_date", found(dates[0]))
        return True
    if re.search(r"סיום|עד יום|\bend\b|expir", label):
        if dates := find_dates(lab.value):
            terms.setdefault("end_date", found(dates[0]))
        return True
    return False


START = re.compile(rf"(?:החל מיום|מיום|commencing on|starting on|effective from|from)\s+({DATE_SOURCE})", I)
END = re.compile(rf"(?:ועד יום|עד יום|ועד ליום|עד ליום|וכלה ביום|until|through|ending on)\s+({DATE_SOURCE})", I)
SIGNED = re.compile(rf"(?:נערך ונחתם|ונחתם|נחתם|made and signed on|signed on|made on)\s+(?:ביום|on)?\s*({DATE_SOURCE})", I)


def _dates_from_text(terms: dict[str, Found], line: Line, *, signed: bool = True) -> None:
    """Free text: "החל מיום 01/03/2026 ועד יום …"; in many contracts the term starts on signing."""
    found = lambda v: _found(v, line.text, "pattern")  # noqa: E731
    patterns = (("start_date", START), ("end_date", END), ("start_date", SIGNED)) if signed else (("start_date", START), ("end_date", END))
    for key, pattern in patterns:
        m = pattern.search(line.text)
        if m and (d := parse_date(m.group(1))):
            terms.setdefault(key, found(d))


def _properties(scanned: Scan) -> list[Found]:
    """Property addresses: the lines of the properties section, "Property address:" anywhere, else the recitals."""
    out: list[Found] = []
    for line in scanned.lines:
        if line.role != "property":
            continue
        text = BULLET.sub("", line.text, count=1)
        m = LABELED.match(text)
        if m and not label_kind(m.group(2)):
            continue  # another labeled detail of the property ("Area: 78")
        value = (m.group(4) if m else text).strip()
        if value and not BLANK.match(value):
            out.append(_found(value, line.text, "label"))
    out += [
        _found(lab.value, lab.line, "label")
        for lab in scanned.labeled
        if lab.role != "property" and re.search(r"כתובת הנכס|property address|premises", normalize_label(lab.label))
    ]
    if out:
        return out
    # No properties section (most contracts): the recitals that describe one, each read as one sentence even
    # when it runs over several lines ("הואיל והמזמין הינו הבעלים של דירה מס' 12 … / המצויה ברחוב הרצל 12, רמת גן").
    out = [_found(value, recital, "pattern") for recital in _recitals(scanned) if (value := _property_in(recital))]
    if out:
        return out
    # Else any line that does: "…דירה ברחוב הרצל 12 ברמת גן, הידוע כגוש 6123 חלקה 45".
    for line in scanned.lines:
        if line.role != "company" and (value := _property_in(line.text)):
            out.append(_found(value, line.text, "pattern"))
    return out


RECITAL_START = re.compile(r"^(?:הואיל|והואיל|whereas)\b", I)
RECITALS_END = re.compile(r"^(?:לפיכך|אי ?לכך|now,? therefore)", I)
STREET = re.compile(r"(?:ברחוב|ברח['׳]|at)\s+([^()\n]+?)(?=\s*,?\s*(?:הידוע|והידוע|הידועה|known as|\(|;|$))", I)
PROPERTY_WORDS = re.compile(r"נכס|דירה|דירת|property|apartment|premises", I)
UNIT = re.compile(
    r"(?:דירת|דירה)(?:\s+מגורים)?\s+(?:מס['׳]?|מספר)\s*:?\s*([0-9]{1,5}[א-ת]?)(?![0-9])|\b(?:apartment|apt\.?|unit)\s+(?:no\.?|number|#)\s*([0-9]{1,5})(?![0-9])",
    I,
)


CLAUSE_START = re.compile(r"^(?:\(?[0-9]+(?:\.[0-9]+)*[.)]?\s|\.[0-9]+\s|[א-ת][.)]\s)")


def _clause_from(lines: list, i: int) -> str:
    """A line and the lines that continue its sentence (up to three more): it ends at ".", ";" or ":", or where
    a new numbered clause, bullet or recital starts. Contracts wrap a clause over several lines."""
    parts = [lines[i].text]
    for line in lines[i + 1 :]:
        if len(parts) >= 4 or re.search(r"[.;:]\s*$", parts[-1]) or CLAUSE_START.match(line.text):
            break
        if BULLET.search(line.text) or RECITAL_START.search(line.text):
            break
        parts.append(line.text)
    return " ".join(parts)


def _recitals(scanned: Scan) -> list[str]:
    """Each recital ("הואיל …", "Whereas …") as one line: its own line and the lines that continue it."""
    out: list[str] = []
    current: list[str] | None = None
    for line in scanned.lines:
        if line.role == "company" or RECITALS_END.search(line.text) or BULLET.search(line.text):
            current = None
            continue
        if RECITAL_START.search(line.text):
            current = [line.text]
            out.append("")
        elif current is None or len(current) >= 4 or re.search(r"[;.]\s*$", current[-1]):
            current = None  # a recital ends with ";" or "." (or after four lines)
            continue
        else:
            current.append(line.text)
        out[-1] = " ".join(current)
    return out


def _property_in(text: str) -> str:
    """The property a sentence describes: its street, apartment number and land registry numbers; "" if none."""
    registry = parse_registry(text)
    street = STREET.search(text)
    if not registry and not (street and PROPERTY_WORDS.search(text)):
        return ""
    address = street.group(1).strip() if street and street.group(1).strip() and not BLANK_OR_SPACE.match(street.group(1)) else ""
    unit = UNIT.search(text)
    if address and unit and not re.search(r"/|דירה|apartment|apt", address, I):
        number = unit.group(1) or unit.group(2)
        address += f", דירה {number}" if re.search("[א-ת]", address) else f", apartment {number}"
    return address + (f"{' ' if address else ''}(גוש {registry[0]}, חלקה {registry[1]})" if registry else "")


# ---------- management agreements ----------


def extract_agreement(text: str, own: dict[str, str]) -> dict[str, Any]:
    """The owner's details, the terms and the property addresses of a management agreement.

    `own`: the company's name, phone (E.164) and email, which appear in every agreement and are not the owner's.
    """
    scanned = scan(text, "agreement")
    reader = _Reader(scanned, own, ("owner", "other"))
    customer = _party(reader, "owner")
    if "address" in customer:
        customer["billing_address"] = customer.pop("address")

    terms: dict[str, Found] = {}

    def set_fee(fee: dict[str, Any], found) -> None:
        if not fee["model"]:
            return
        terms["fee_model"] = found(fee["model"])
        if fee["percent"] is not None:
            terms["fee_percent"] = found(fee["percent"])
        if fee["amount_minor"] is not None:
            terms["fee_minor"] = found(fee["amount_minor"])
        if fee["plus_vat"]:
            terms["plus_vat"] = found(True)

    # The terms: labeled anywhere outside the company's own details.
    for lab in scanned.labeled:
        if lab.role == "company":
            continue
        label = normalize_label(lab.label)
        found = lambda v, lab=lab: _found(v, lab.line, "label")  # noqa: E731
        if re.search(r"סף|אישור|threshold|approval", label):
            amount = parse_money(lab.value)
            if amount is not None:
                terms.setdefault("approval_threshold_minor", found(amount))
        elif re.search(r"מועד החיוב|חיוב|billing|billed|payment schedule", label):
            if QUARTERLY.search(lab.value):
                terms.setdefault("billing_frequency", found("quarterly"))
            elif MONTHLY.search(lab.value):
                terms.setdefault("billing_frequency", found("monthly"))
        elif re.search(r"דמי ה?ניהול|תמורה|שכט|שכר טרחה|\bfee\b|management fee", label):
            if "fee_model" not in terms:
                set_fee(parse_fee(lab.value), found)
        else:
            _dates_from_label(terms, label, lab)

    # Free-text agreements: "החל מיום 01/03/2026 ועד יום …", "a management fee of 6% of the rent".
    free = [line for line in scanned.lines if line.role != "company"]
    for i, line in enumerate(free):
        _dates_from_text(terms, line)
        found = lambda v, line=line: _found(v, line.text, "pattern")  # noqa: E731
        # The fee sentence, read on to the end of its clause ("…לשלם דמי / ניהול בסך 8.5% … / או 400 ₪ …");
        # a free-text fee needs a percentage or a currency to count.
        sentence = _clause_from(free, i)
        fee = re.search(r"(?:דמי\s+ה?ניהול|שכ[\"״]?ט|שכר טרחה|management\s+fee)(.*?)(?=\(?\s*להלן|\(hereinafter|$)", sentence, I)
        if fee and "fee_model" not in terms:
            parsed = parse_fee(fee.group(1))
            if parsed["percent"] is not None or re.search(r"₪|ש[\"״]ח|ils|nis|שקל", fee.group(1), I):
                set_fee(parsed, lambda v, sentence=sentence: _found(v, sentence, "pattern"))
        if "billing_frequency" not in terms and re.search(r"(?:בתחילת|בסוף)\s+כל\s+רבעון|quarterly|each quarter", line.text, I):
            terms["billing_frequency"] = found("quarterly")

    properties = _properties(scanned)
    property_details = _details_per_property(scanned, properties)
    co_owners = _co_owners(scanned, own)

    warnings = []
    tax_id = customer.get("tax_id")
    if tax_id and not is_valid_israeli_id(tax_id["value"]):
        warnings.append("invalid_tax_id")
    owner_ids = {re.sub(r"\D", "", lab.value) for lab in scanned.labeled if lab.role == "owner" and label_kind(lab.label) == "taxId"}
    owner_names = sum(1 for lab in scanned.labeled if lab.role == "owner" and label_kind(lab.label) == "name")
    if len(owner_ids) > 1 or owner_names > 1:
        warnings.append("multiple_owners")
    if "start_date" in terms and "end_date" in terms and terms["end_date"]["value"] <= terms["start_date"]["value"]:
        warnings.append("end_before_start")
    if "name" not in customer:
        warnings.append("no_name")
    if "phone" not in customer and "email" not in customer:
        warnings.append("no_contact")
    if "start_date" not in terms:
        warnings.append("no_start")

    return {
        "language": _language(text),
        "customer": customer,
        "co_owners": co_owners,
        "terms": terms,
        "properties": properties,
        "property_details": property_details,  # floor and rooms, one entry per property
        "warnings": warnings,
    }


def _labeled_groups(scanned: Scan, role: str, own: dict[str, str]) -> list[dict[str, Found]]:
    """Several people under one heading ("Name: … ID: … Name: … ID: …"): a new person at each name label."""
    reader = _Reader(scanned, own, (role,))
    groups: list[dict[str, Found]] = []
    for lab in reader.party_labeled:
        kind = label_kind(lab.label)
        parse = {"name": clean_name, "taxId": _tax_id_value, "phone": normalize_phone, "email": clean_email, "address": lambda v: v}.get(kind or "")
        if not parse:
            continue
        value = parse(lab.value)
        if not value:
            continue
        key = {"taxId": "tax_id"}.get(kind, kind)
        if kind == "name" or not groups or key in groups[-1]:
            groups.append({})
        groups[-1][key] = _found(value, lab.line, "label")
    for g in groups:
        g["kind"] = _party_kind(g.get("tax_id"), g.get("name"))
    return groups


def _co_owners(scanned: Scan, own: dict[str, str]) -> list[dict[str, Found]]:
    """The other owners named in the owner's section, after the first (who is `customer`)."""
    return _labeled_groups(scanned, "owner", own)[1:]


# ---------- leases ----------

RENT_WORDS = re.compile(r"דמי ה?שכירות|שכר ה?דירה|\brent\b|monthly rent", I)


def extract_lease(text: str, own: dict[str, str]) -> dict[str, Any]:
    """The tenants, the landlord, the property and the terms (dates, monthly rent) of a lease."""
    scanned = scan(text, "lease")
    # The party block ("לבין: …") names one tenant; labels in the tenant's sections may name several ("שם: …
    # ת.ז.: …" for each). One labeled name does not beat the block: it may be about something else (a
    # promissory note's "שם עושה השטר:" far below, in a section the scan still takes as the tenant's).
    tenant = _party(_Reader(scanned, own, ("tenant",)), "tenant")
    tenants = _labeled_groups(scanned, "tenant", own)
    if "name" in tenant and sum("name" in t for t in tenants) < 2:
        tenants = [tenant]
    if not any("name" in t for t in tenants):
        tenants = [tenant] if set(tenant) - {"kind"} else []
    landlord = _party(_Reader(scanned, own, ("owner",)), "owner")

    terms: dict[str, Found] = {}
    for lab in scanned.labeled:
        if lab.role == "company":
            continue
        label = normalize_label(lab.label)
        if RENT_WORDS.search(label):
            amount = parse_money(lab.value)
            if amount is not None:
                terms.setdefault("monthly_rent_minor", _found(amount, lab.line, "label"))
        else:
            _dates_from_label(terms, label, lab)
    lines = [line for line in scanned.lines if line.role != "company"]
    # A lease usually says when it starts ("החל מיום"); the signing date only when it does not. Each line is
    # read with the next one too, in order: "…וכלה ביום" may end a line and its date start the next, and the
    # first end date is the term's (a later one may be an extension's).
    for line, following in zip(lines, [*lines[1:], None], strict=True):
        _dates_from_text(terms, line, signed=False)
        if following is not None:
            _dates_from_text(terms, Line(f"{line.text} {following.text}", line.role), signed=False)
    for line in lines:
        _dates_from_text(terms, line)
    for line in lines:
        # "דמי השכירות החודשיים יהיו בסך 5,500 ₪": the first amount after the word, when the line names a currency.
        rent = RENT_WORDS.search(line.text)
        if rent and "monthly_rent_minor" not in terms and CURRENCY.search(line.text[rent.end() :]):
            amount = parse_money(re.sub(DATE, " ", line.text[rent.end() :]))
            if amount is not None:
                terms["monthly_rent_minor"] = _found(amount, line.text, "pattern")
        # "לתקופה של 12 חודשים" with a start date and no end date: the day before the same date that many months on.
        months = re.search(
            r"(?:(?:לתקופה של|תקופה של|for a (?:term|period) of)\s+|(?:הינה|היא|תהיה)\s+ל-?\s*)([0-9]{1,3})\s+(?:חודשים|months)", line.text, I
        )
        if months and "start_date" in terms and "end_date" not in terms:
            end = _months_later(date.fromisoformat(terms["start_date"]["value"]), int(months.group(1)))
            terms["end_date"] = _found(end.isoformat(), line.text, "pattern")

    properties = _properties(scanned)
    details = _property_details(scanned)

    warnings = []
    if not tenants:
        warnings.append("no_tenant")
    if any(t.get("tax_id") and not is_valid_israeli_id(t["tax_id"]["value"]) for t in tenants):
        warnings.append("invalid_tax_id")
    if any("phone" not in t and "email" not in t for t in tenants):
        warnings.append("no_contact")
    if not properties:
        warnings.append("no_property")
    if "start_date" not in terms:
        warnings.append("no_start")
    if "end_date" not in terms:
        warnings.append("no_end")
    if "start_date" in terms and "end_date" in terms and terms["end_date"]["value"] < terms["start_date"]["value"]:
        warnings.append("end_before_start")
    if "monthly_rent_minor" not in terms:
        warnings.append("no_rent")

    return {
        "language": _language(text),
        "tenants": tenants,
        "landlord": landlord if set(landlord) - {"kind"} else None,
        "terms": terms,
        "properties": properties,
        "property_details": details,
        "warnings": warnings,
    }


def _months_later(start: date, months: int) -> date:
    month = start.month - 1 + months
    year, month = start.year + month // 12, month % 12 + 1
    day = min(start.day, [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return date(year, month, day) - timedelta(days=1)


FLOOR_WORDS = {
    "קרקע": 0, "ראשונה": 1, "שנייה": 2, "שניה": 2, "שלישית": 3, "רביעית": 4, "חמישית": 5, "שישית": 6, "שביעית": 7,
    "שמינית": 8, "תשיעית": 9, "עשירית": 10,
}  # fmt: skip


FLOOR = re.compile(rf"(?:קומ[הת]|floor)\s*:?\s*(?:(-?[0-9]{{1,3}})(?![0-9])|({'|'.join(FLOOR_WORDS)})(?![א-ת]))", I)
ROOMS = re.compile(r"([0-9]{1,2}(?:\.5)?)\s*(?:חדרים|חד['׳]|rooms?)(?![\w])|(?:חדרים|rooms)\s*:\s*([0-9]{1,2}(?:\.5)?)", I)


def details_in(text: str) -> dict[str, int | float]:
    """Floor and rooms a sentence states ("קומה 2", "קומה חמישית", "3.5 חדרים", "Rooms: 3"). The same rules as
    detailsIn in apps/admin/src/data/agreements.ts."""
    out: dict[str, int | float] = {}
    if f := FLOOR.search(text):
        out["floor"] = int(f.group(1)) if f.group(1) else FLOOR_WORDS[f.group(2)]
    if r := ROOMS.search(text):
        out["rooms"] = _number(r.group(1) or r.group(2))
    return out


def _property_details(scanned: Scan) -> dict[str, Found]:
    """Floor and rooms wherever the contract states them, the first of each, outside the company's own details."""
    out: dict[str, Found] = {}
    for line in scanned.lines:
        if line.role != "company":
            for key, value in details_in(line.text).items():
                out.setdefault(key, _found(value, line.text, "pattern"))
    return out


def _details_per_property(scanned: Scan, properties: list[Found]) -> list[dict[str, Found]]:
    """Each property's floor and rooms: from the sentence that names it; with one property, also from anywhere
    else in the contract ("Floor: 3" in the property's section)."""
    anywhere = _property_details(scanned) if len(properties) == 1 else {}
    return [{**anywhere, **{k: _found(v, p["line"], "pattern") for k, v in details_in(p["line"]).items()}} for p in properties]


# ---------- which kind, and the parts of an address ----------


def detect_kind(text: str) -> Kind:
    """A lease names a tenant or calls itself a lease; anything else is read as a management agreement."""
    head = text[:1500]
    if re.search(r"(?:הסכם|חוזה)\s+(?:שכירות|שכירת)|lease agreement|rental agreement|tenancy agreement|\blease\b", head, I):
        return "lease"
    if re.search(r"[\"“”״']\s*השוכר|השוכרים|\(\s*hereinafter[^)]*tenant", text, I) and not re.search(r"הסכם ניהול|management agreement", head, I):
        return "lease"
    return "agreement"


def split_address(text: str) -> dict[str, Any]:
    """The parts of a property line, to create a property: "הרצל 12 / 5, רמת גן (גוש 6123, חלקה 45)" →
    address "הרצל 12", unit "5", city "רמת גן", block "6123", parcel "45". What is not there is left out."""
    out: dict[str, Any] = {}
    if registry := parse_registry(text):
        out["block"], out["parcel"] = registry
    rest = re.sub(r"\((?:[^)]*(?:גוש|block)[^)]*)\)|(?:,\s*)?(?:הידוע|known as)[^,;]*|גוש\s*[0-9]+\s*,?\s*ו?ב?חלקה\s*[0-9]+", "", text, flags=I)
    rest = re.sub(r"\s+", " ", rest).strip(" ,;")
    unit = re.search(
        r"\s*/\s*([0-9A-Za-zא-ת-]{1,10})(?=\s*(?:,|$))|,?\s*(?:דירה|דירת|apartment|apt\.?|unit)\s*(?:מס['׳]?\s*)?([0-9A-Za-z-]{1,10})", rest, I
    )
    if unit:
        out["unit"] = unit.group(1) or unit.group(2)
        rest = (rest[: unit.start()] + rest[unit.end() :]).strip(" ,")
    if "," in rest:
        address, city = rest.rsplit(",", 1)
        out["address"], out["city"] = address.strip(), city.strip()
    elif m := re.match(r"^(.*?[0-9]+[א-ת]?)\s+ב([א-ת][א-ת\s'\"״-]+)$", rest):
        out["address"], out["city"] = m.group(1).strip(), m.group(2).strip()  # "הרצל 12 ברמת גן"
    elif rest:
        out["address"] = rest
    return {k: v for k, v in out.items() if v}
