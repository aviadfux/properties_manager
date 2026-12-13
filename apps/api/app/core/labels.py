"""Field labels and patterns for personal details in documents ("Name:", "ת.ז.:", phones, IDs, emails).

The same rules as the screens (apps/admin/src/security/sensitive.ts), so the contract reader recognizes
the same labels. Patterns spell out ASCII digits and word characters, as JavaScript reads \\d and \\w.
"""

import re

# ---------- field labels ----------

LABEL_KINDS: list[tuple[str, re.Pattern[str]]] = [
    (
        "taxId",
        re.compile(
            r"(^|\s)(תז|חפ|עמ|עוסק מורשה|מספר זהות|מספר חברה|זהות|דרכון|id|id number|id no|company no|company number|tax id|passport)(\s|/|$)"
        ),
    ),
    ("email", re.compile(r"(דואל|אימייל|מייל|e-?mail)")),
    ("phone", re.compile(r"(^|\s)(טלפון|נייד|טל|פלאפון|phone|mobile|tel|cell)(\s|/|$)")),
    ("bank", re.compile(r"(בנק|חשבון|סניף|כרטיס|אשראי|iban|bank|account|card)")),
    ("address", re.compile(r"(כתובת|מען|address)")),
    ("name", re.compile(r"(^|\s)(ה?שם|name)(\s|$)")),
]

DIRECTION_MARKS = re.compile("[‎‏‪-‮⁦-⁩]")


def normalize_label(label: str) -> str:
    """Removes quotes, dots and direction marks: "ת.ז. / ח.פ." → "תז / חפ", "דוא״ל" → "דואל"."""
    text = DIRECTION_MARKS.sub("", label)
    text = re.sub(r"[\"'״׳.]", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def label_kind(label: str) -> str | None:
    normalized = normalize_label(label)
    return next((kind for kind, pattern in LABEL_KINDS if pattern.search(normalized)), None)


# "Label: value" (a line may hold several, separated by "·" or "|").
LABELED = re.compile(r"^(\s*)([^:：]{1,40}?)(\s*[:：]\s*)(.*)$")
SEGMENT_SEPARATOR = re.compile(r"(\s[·|]\s)")

# ---------- patterns ----------

EMAIL = re.compile(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+")
# Israeli mobile and landline numbers, local or international (052-123-4567, +972 3 612 3456).
PHONE_IL = re.compile(r"(?<![0-9+])(?:\+972[\s-]?|0)(?:5[0-9]|7[0-9]|[2-489])(?:[\s-]?[0-9]){7}(?![0-9])")
# 8–9 digits on their own (an ID or company number), or 7–8 digits, dash, check digit.
ID_NUMBER = re.compile(r"(?<![0-9-])(?:[0-9]{8,9}|[0-9]{7,8}-[0-9])(?![0-9-])")


def segments(line: str) -> list[str]:
    """The parts of a line between "·" / "|" separators."""
    return [s for s in SEGMENT_SEPARATOR.split(line) if not SEGMENT_SEPARATOR.search(s)]
