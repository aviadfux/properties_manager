"""Hiding personal details before a text leaves our server, and putting them back into the answer.

Each detail becomes a typed placeholder — [PERSON_1], [ORG_1], [ID_1], [PHONE_1], [EMAIL_1], [BANK_1],
[ADDRESS_1], [REGISTRY_1], [UNIT_1] — the same value always the same one. The map from placeholders to values
never leaves the server: an outside service sees "המשכיר [PERSON_1] … ברחוב [ADDRESS_1]", understands which is
the landlord and which the property, answers with placeholders, and `restore` puts the values back.

Layers, in order of trust; a later layer never splits or overrides an earlier one's span:

1. known — details we already hold: the record's customers and tenants, and what the contract rules found.
2. rules — ID numbers (after an ID word, or with a valid check digit), phones, emails, bank accounts, block
   and parcel, apartment numbers.
3. addresses — a street (after a street word, or a street in the official list, places.py), its house number
   and the locality after it, as one span. So "הרצל" in "ברחוב הרצל 12, רמת גן" is part of an address, never a
   name, whatever the name model says.
4. the name model (`Recognizer`, a local model with no internet access): people and organizations in free
   text. Its spans inside an address are dropped; a "name" that is a street right before a house number
   becomes an address; the contract's own words (VOCABULARY) and the company's own name are never hidden.

When unsure, hide: hiding too much loses nothing (the value comes back from the map); hiding too little sends
a detail out. `for_outside_service` refuses without the name model and checks the result for leaks
(docs/SECURITY.md, "AI and personal data").
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from app.core.checks import is_valid_israeli_id
from app.core.labels import DIRECTION_MARKS, EMAIL, ID_NUMBER, LABELED, PHONE_IL, label_kind
from app.redaction.places import Places, normalize, places

KINDS = ("PERSON", "ORG", "ID", "PHONE", "EMAIL", "BANK", "ADDRESS", "REGISTRY", "UNIT")
PLACEHOLDER = re.compile(r"\[(" + "|".join(KINDS) + r")_([0-9]+)\]")


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str  # one of KINDS; a Recognizer may also give "LOC"


Recognizer = Callable[[str], list[Span]]  # the local name model: PERSON, ORG and LOC spans


class RedactionUnavailable(RuntimeError):
    """The name model is not available: nothing may be sent to an outside service."""


class LeakBlocked(RuntimeError):
    """A detail is still in the text to be sent; `kinds` says which kinds, never the values."""

    def __init__(self, kinds: list[str]):
        super().__init__(", ".join(kinds))
        self.kinds = kinds


@dataclass
class Redaction:
    text: str  # with placeholders
    values: dict[str, str] = field(default_factory=dict)  # placeholder → the value as written
    spans: list[Span] = field(default_factory=list)  # in the original text

    def restore(self, text: str) -> str:
        """Puts the values back; an unknown placeholder is left as it is (the caller rejects it)."""
        return PLACEHOLDER.sub(lambda m: self.values.get(m.group(0), m.group(0)), text)

    def placeholders_in(self, text: str) -> list[str]:
        return [m.group(0) for m in PLACEHOLDER.finditer(text)]


# ---------- the contract's own words, never hidden ----------

_WORDS = frozenset(
    normalize(w)
    for w in """
    הואיל והואיל להלן לפיכך הסכם חוזה נספח סעיף מבוא הצדדים צד המשכיר המשכירים השוכר השוכרים המזמין הבעלים בעל
    הנכס המושכר הדירה חברת הניהול החברה המנהל הערב הערבים ערב ערבות שטר חוב שטר דמי שכירות דמי ניהול תקופת
    השכירות תקופת ההארכה האופציה גוש חלקה תת חלקה ארנונה ועד בית חשמל מים גז מע"מ ש"ח עו"ד עורך דין נוטריון בנק
    המדד מדד המחירים לצרכן פרוטוקול מסירה כניסה יציאה קומה חדרים מחסן חניה מרפסת
    landlord lessor tenant tenants lessee owner owners company manager guarantor agreement lease property
    premises whereas hereinafter
    """.split()
) | frozenset(
    normalize(p) for p in ("חברת הניהול", "דמי שכירות", "דמי ניהול", "תקופת השכירות", "תקופת ההארכה", "שטר חוב", "ועד בית", "עורך דין", "תת חלקה")
)
# Also without the definite article, for other prefixes: "למשכיר", "לשוכר", "בנכס".
VOCABULARY = _WORDS | frozenset(w[1:] for w in _WORDS if w.startswith("ה") and len(w) > 3)
_TWO_LETTER_PREFIXES = ("וה", "וב", "ול", "ומ", "שה", "בה", "לה", "מה", "וש", "כש")


def _is_vocabulary_word(word: str) -> bool:
    w = word.lower()
    return (
        w in VOCABULARY
        or (len(w) > 3 and w[0] in "והבלמש" and w[1:] in VOCABULARY)
        or (len(w) > 4 and w[:2] in _TWO_LETTER_PREFIXES and w[2:] in VOCABULARY)
    )


def is_contract_word(text: str) -> bool:
    """Every word is one of the contract's own words, with or without a prefix letter ("והשוכר", "למשכיר")."""
    words = normalize(text).split()
    return bool(words) and (normalize(text).lower() in VOCABULARY or all(_is_vocabulary_word(w) for w in words))


# ---------- layer 2: rules ----------

ID_WORD = re.compile(r"(?:ת\.?\s?ז|ח\.?\s?פ|מ\.?\s?ע|ע\.?\s?מ|מספר זהות|זהות|דרכון|\bID\b|passport|company (?:no|number))\.?\s*:?\s*$", re.I)
ID_AFTER_WORD = re.compile(r"[0-9][0-9-]{5,10}[0-9]")
IBAN = re.compile(r"\bIL[0-9]{2}(?:\s?[0-9]{4}){4}\s?[0-9]{3}\b", re.I)
ACCOUNT = re.compile(r"(?:חשבון|ח-ן|ח\"ן|account)(?:\s+(?:בנק|מס['׳]?|מספר|no\.?|number))*\s*:?\s*([0-9][0-9-]{3,}[0-9])", re.I)
REGISTRY = re.compile(
    r"גוש\s*[0-9]+\s*,?\s*ו?ב?חלקה\s*[0-9]+(?:\s*,?\s*ו?(?:תת[- ]?חלקה)\s*[0-9]+)?"
    r"|חלקה\s*[0-9]+\s*,?\s*ו?ב?גוש\s*[0-9]+"
    r"|block\s*[0-9]+\s*,?\s*parcel\s*[0-9]+|parcel\s*[0-9]+\s*,?\s*(?:in\s+)?block\s*[0-9]+",
    re.I,
)
UNIT = re.compile(
    r"(?:דירת|דירה)(?:\s+מגורים)?\s+(?:מס['׳]?|מספר)\s*:?\s*([0-9]{1,5}[א-ת]?)(?![0-9])|\b(?:apartment|apt\.?|unit)\s+(?:no\.?|number|#)\s*([0-9]{1,5})(?![0-9])",
    re.I,
)


# A name right before an ID word, at the start of a line or after ":" or ",": "בין : משה לוי ת.ז. …", "הערב: משה לוי, ת.ז. …".
NAME_BEFORE_ID = re.compile(
    r"(?:^|[:,]|\b(?:בין|לבין|ובין|between|and))[ \t]*((?:[א-תA-Za-z][א-תA-Za-z\"'׳״.-]*[ \t]+){0,3}[א-תA-Za-z][א-תA-Za-z\"'׳״-]*)[ \t]*,?[ \t]*"
    r"(?=ת\.?\s?ז|ח\.?\s?פ|\bID\b)",
    re.M | re.I,
)


def _names_before_ids(text: str) -> list[Span]:
    out = []
    for m in NAME_BEFORE_ID.finditer(text):
        start, name = m.start(1), m.group(1)
        if lead := re.match(r"(?:בין|לבין|ובין|between|and)\s*:?\s+", name, re.I):  # the word, not the name
            start, name = start + lead.end(), name[lead.end() :]
        if name and not is_contract_word(name) and not re.fullmatch(r"(?:מר|גב['׳]?|ה\"ה|mr|mrs|ms)\.?", name, re.I):
            out.append(Span(start, m.end(1), "PERSON"))
    return out


INVISIBLE = re.compile("[\u200b-\u200d\u2060\ufeff\u00ad]")  # zero-width characters Word leaves inside words
LABEL_KINDS = {"name": "PERSON", "taxId": "ID", "phone": "PHONE", "email": "EMAIL", "address": "ADDRESS"}


def _labeled(text: str) -> list[Span]:
    """The value of a labeled line ("שם: דנה כץ", "Phone: …"), or of the next line when the label is alone."""
    out, at = [], 0
    lines = text.split("\n")
    for i, line in enumerate(lines):
        clean = INVISIBLE.sub("", DIRECTION_MARKS.sub("", line)).replace("\xa0", " ")
        m = LABELED.match(clean)
        kind = LABEL_KINDS.get(label_kind(m.group(2)) or "") if m else None
        if kind and clean == line and m.group(4).strip():
            value = m.group(4).strip()
            start = line.index(value, m.start(4))
            out.append(Span(at + start, at + start + len(value), kind))
        elif kind and m.group(4).strip():  # direction marks inside: hide the whole value part of the line
            out.append(Span(at + line.find(":") + 1 if ":" in line else at, at + len(line), kind))
        elif kind and i + 1 < len(lines) and lines[i + 1].strip() and not LABELED.match(lines[i + 1]):
            nxt = at + len(line) + 1
            out.append(Span(nxt + len(lines[i + 1]) - len(lines[i + 1].lstrip()), nxt + len(lines[i + 1].rstrip()), kind))
        at += len(line) + 1
    return [s for s in out if not re.fullmatch(r"[\s_\-–—.]*", text[s.start : s.end])]


def _rules(text: str) -> list[Span]:
    out = [Span(m.start(), m.end(), "EMAIL") for m in EMAIL.finditer(text)]
    # An ID such as 034827139 also looks like a landline number; one right after an ID word is an ID.
    out += [Span(m.start(), m.end(), "PHONE") for m in PHONE_IL.finditer(text) if not ID_WORD.search(text[max(0, m.start() - 20) : m.start()])]
    out += _names_before_ids(text)
    out += [s for s in _labeled(text) if s.kind in ("PERSON", "ADDRESS")]  # IDs, phones, emails: their own patterns
    out += [Span(m.start(), m.end(), "BANK") for m in IBAN.finditer(text)]
    out += [Span(m.start(1), m.end(1), "BANK") for m in ACCOUNT.finditer(text)]
    for m in ID_AFTER_WORD.finditer(text):  # any number after an ID word, valid or not ("ת.ז. 9999999")
        if ID_WORD.search(text[max(0, m.start() - 20) : m.start()]):
            out.append(Span(m.start(), m.end(), "ID"))
    out += [Span(m.start(), m.end(), "ID") for m in ID_NUMBER.finditer(text) if is_valid_israeli_id(m.group(0).replace("-", ""))]
    out += [Span(m.start(), m.end(), "REGISTRY") for m in REGISTRY.finditer(text)]
    out += [Span(m.start(m.lastindex), m.end(m.lastindex), "UNIT") for m in UNIT.finditer(text)]
    return out


# ---------- layer 3: addresses ----------

STREET_WORD = re.compile(r"(?<![א-ת])(?:[בומל]|מה)?(רחוב|רח['׳]|שדרות|שד['׳]|שדרת|סמטת|סמ['׳]|שכונת|דרך|כיכר|ככר)[ \t]+")
# Also everyday words ("בכל דרך שהיא"): a street only when a house number follows.
NEEDS_NUMBER = frozenset({"דרך", "כיכר", "ככר"})
HOUSE_NUMBER = re.compile(r"\s*([0-9]{1,4}[א-ת]?)(?![0-9.,/:%₪]*[0-9%₪])(?:\s*/\s*[0-9]{1,4}[א-ת]?)?")
_WORD = re.compile(r"[א-ת][א-ת\"'׳״-]*")
ENGLISH_ADDRESS = re.compile(
    r"\b[0-9]{1,4}[A-Za-z]?\s+(?:[A-Z][a-z]+\s+){1,3}(?:St|Street|Rd|Road|Blvd|Boulevard|Ave|Avenue|Lane|Ln|Way)\b\.?(?:\s*/\s*[0-9]{1,4})?"
    r"(?:\s*,\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)?"
    # Israeli addresses in English put the number after the street: "Weizmann 31 / 14, Kfar Saba".
    r"|\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\s+[0-9]{1,4}[A-Za-z]?(?:\s*/\s*[0-9]{1,4})?\s*,\s*[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+)?"
)


def _locality_after(text: str, at: int, known: Places) -> int:
    """The end of a locality written right after `at` (", רמת גן", " ברמת גן"); `at` if there is none."""
    m = re.match(r"\s*,?\s*", text[at:])
    start = at + (m.end() if m else 0)
    words = list(_WORD.finditer(text, start, min(len(text), start + 40)))
    if not words or words[0].start() != start:
        return at
    for n in range(min(4, len(words)), 0, -1):
        if any(text[words[i].end() : words[i + 1].start()].strip() not in ("", "-") for i in range(n - 1)):
            continue
        candidate = text[start : words[n - 1].end()]
        for name in (candidate, re.sub(r"^[בו]", "", candidate)):
            if known.is_locality(name):
                return words[n - 1].end()
    return at


def _street_before(text: str, end: int, known: Places) -> int | None:
    """The start of a street in the official list that ends at `end` (up to four words), or None."""
    words = [m for m in _WORD.finditer(text, max(0, end - 60), end)]
    if not words or text[words[-1].end() : end].strip():
        return None
    for n in range(min(4, len(words)), 0, -1):
        first = words[-n]
        name = text[first.start() : words[-1].end()]
        if any(text[words[i].end() : words[i + 1].start()].strip() not in ("", "-") for i in range(len(words) - n, len(words) - 1)):
            continue
        if known.is_street(name) and not is_contract_word(name):
            return first.start()
    return None


def _addresses(text: str, known: Places) -> list[Span]:
    out: list[Span] = []
    # After a street word: the street's name (1–4 words), the house number if any, the locality if any.
    for m in STREET_WORD.finditer(text):
        name = re.match(r"(?:[^\s0-9,;()\"“”]+[ \t]*){1,4}?(?=[ \t]*(?:[0-9]|,|;|\(|$|\n))", text[m.end() :])
        if not name or not name.group(0).strip() or re.fullmatch(r"[_\-–—.\s]+", name.group(0)):
            continue
        end = m.end() + len(name.group(0).rstrip())
        number = HOUSE_NUMBER.match(text, end)
        if number:
            end = number.end()
        elif m.group(1) in NEEDS_NUMBER:
            continue
        out.append(Span(m.end(), _locality_after(text, end, known), "ADDRESS"))
    # Without a street word: a street from the official list, a house number, and a locality after it.
    for number in re.finditer(r"(?<=\s)[0-9]{1,4}[א-ת]?(?=[\s,/]|$)", text):
        start = _street_before(text, number.start(), known)
        if start is None:
            continue
        after = HOUSE_NUMBER.match(text, number.start())
        end = _locality_after(text, after.end() if after else number.end(), known)
        if end > number.end():  # a locality must follow, so "סעיף 5" or "המבוא 1" is not an address
            out.append(Span(start, end, "ADDRESS"))
    out += [Span(m.start(), m.end(), "ADDRESS") for m in ENGLISH_ADDRESS.finditer(text)]
    return out


# ---------- layer 4: the name model, corrected by context ----------


def _from_model(text: str, recognizer: Recognizer, known: Places, allowed: set[str]) -> list[Span]:
    out = []
    for s in recognizer(text):
        value = text[s.start : s.end]
        if is_contract_word(value) or normalize(value).lower() in allowed:
            continue
        if s.kind == "LOC":
            if known.is_locality(re.sub(r"^[בו]", "", value)):
                continue  # a locality alone says little; with a street it is part of the address
            out.append(Span(s.start, s.end, "ADDRESS"))
            continue
        # A "name" that is a street, right before a house number or after a street word: an address.
        number = HOUSE_NUMBER.match(text, s.end)
        after_street_word = STREET_WORD.search(text[max(0, s.start - 12) : s.start] + " ")
        if s.kind == "PERSON" and ((number and known.is_street(value)) or after_street_word):
            end = number.end() if number else s.end
            out.append(Span(s.start, _locality_after(text, end, known), "ADDRESS"))
        elif s.kind in ("PERSON", "ORG"):
            out.append(Span(s.start, s.end, s.kind))
    return out


# ---------- putting it together ----------


def _known_spans(text: str, known: Iterable[tuple[str, str]]) -> list[Span]:
    out = []
    for kind, value in known:
        v = normalize(value or "")
        if len(v) < 2 or is_contract_word(v):
            continue
        pattern = r"\s+".join(re.escape(part) for part in v.split())
        pattern = pattern.replace('"', '["״”“]').replace("'", "['׳’]")
        out += [Span(m.start(), m.end(), kind) for m in re.finditer(pattern, text.translate(_SAME_LENGTH), re.I)]
    return out


# Quotes as normalize() writes them, one character for one, so positions stay those of the original text.
_SAME_LENGTH = str.maketrans({"״": '"', "”": '"', "“": '"', "׳": "'", "’": "'"})


def _resolve(layers: list[list[Span]]) -> list[Span]:
    """Earlier layers first; within a layer, longer spans first. A span overlapping an accepted one is dropped."""
    accepted: list[Span] = []
    for layer in layers:
        for s in sorted(layer, key=lambda s: (s.start - s.end, s.start)):
            if s.end > s.start and not any(s.start < a.end and a.start < s.end for a in accepted):
                accepted.append(s)
    return sorted(accepted, key=lambda s: s.start)


def redact(
    text: str,
    *,
    known: Iterable[tuple[str, str]] = (),
    recognizer: Recognizer | None = None,
    allowed: Iterable[str] = (),
    lists: Places | None = None,
) -> Redaction:
    """`known`: (kind, value) pairs to hide wherever they appear; `allowed`: names never hidden (the company's own)."""
    lists = lists or places()
    allow = {normalize(a).lower() for a in allowed if a}
    layers = [_known_spans(text, known), _rules(text), _addresses(text, lists)]
    if recognizer is not None:
        layers.append(_from_model(text, recognizer, lists, allow))
    spans = _resolve(layers)
    out, values, tokens, counts, at = [], {}, {}, dict.fromkeys(KINDS, 0), 0
    for s in spans:
        value = text[s.start : s.end]
        key = (s.kind, normalize(value).lower())
        if key not in tokens:
            counts[s.kind] += 1
            tokens[key] = f"[{s.kind}_{counts[s.kind]}]"
            values[tokens[key]] = value
        out += [text[at : s.start], tokens[key]]
        at = s.end
    out.append(text[at:])
    return Redaction("".join(out), values, spans)


def leaks(outgoing: str, redaction: Redaction, known: Iterable[tuple[str, str]] = ()) -> list[str]:
    """The kinds of detail still in a text about to be sent: any hidden or known value, or anything the rules
    find (a valid ID, a phone, an email). Kinds only, never the values."""
    found = set()
    plain = normalize(PLACEHOLDER.sub(" ", outgoing)).lower()
    for token, value in redaction.values.items():
        v = normalize(value).lower()
        if len(v) >= 3 and re.search(rf"(?<![\w]){re.escape(v)}(?![\w])", plain):
            found.add(PLACEHOLDER.match(token).group(1))
    for kind, value in known:
        v = normalize(value or "").lower()
        if len(v) >= 3 and not is_contract_word(v) and re.search(rf"(?<![\w]){re.escape(v)}(?![\w])", plain):
            found.add(kind)
    for s in _rules(PLACEHOLDER.sub(" ", outgoing)):
        if s.kind in ("ID", "PHONE", "EMAIL", "BANK"):
            found.add(s.kind)
    return sorted(found)


def for_outside_service(text: str, *, known: Iterable[tuple[str, str]] = (), recognizer: Recognizer | None, allowed: Iterable[str] = ()) -> Redaction:
    """The text ready to be sent out, or an error: never without the name model, never with a leak."""
    if recognizer is None:
        raise RedactionUnavailable("the name model is not available")
    known = list(known)
    r = redact(text, known=known, recognizer=recognizer, allowed=allowed)
    if found := leaks(r.text, r, known):
        raise LeakBlocked(found)
    return r
