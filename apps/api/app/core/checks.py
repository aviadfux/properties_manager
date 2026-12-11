"""Checks that decide whether entered or imported details may be saved (apps/admin/src/data/checks.ts).

The screens show them before saving; the API enforces them, so the same rules hold whoever calls.

"error"   – cannot be saved like this.
"warning" – may be right, but a person should look (an ID with a wrong check digit may be a foreign
            passport; a property owned by someone else may be about to change hands).
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

Level = Literal["error", "warning"]

MAX_FIXED_FEE_MINOR = 1_000_000_00  # ₪1,000,000 a month: anything above is a typo

EMAIL_FORMAT = re.compile(r"^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)*\.[a-z]{2,}$", re.IGNORECASE)
_LETTER = re.compile(r"[א-תa-z]", re.IGNORECASE)


@dataclass(frozen=True)
class Check:
    code: str
    level: Level
    detail: str | None = None


def has_errors(checks: list[Check]) -> bool:
    return any(c.level == "error" for c in checks)


def normalize_phone(value: str) -> str | None:
    """An Israeli or international phone number as typed → E.164, or None when it is not a valid number."""
    trimmed = value.strip()
    digits = re.sub(r"\D", "", trimmed)
    international = trimmed.startswith(("+", "00"))
    full = digits[2:] if trimmed.startswith("00") else digits
    if international or digits.startswith("972"):
        if not full.startswith("972"):
            return f"+{full}" if 8 <= len(full) <= 15 else None
        local = re.sub(r"^0", "", full[3:])
    elif digits.startswith("0"):
        local = digits[1:]
    else:
        return None
    # Mobile and 07x numbers have 9 digits after the 0; landlines (02, 03, 04, 08, 09) have 8.
    if re.match(r"^[57]", local):
        valid = len(local) == 9
    else:
        valid = bool(re.match(r"^[2-489]", local)) and len(local) == 8
    return f"+972{local}" if valid else None


def is_valid_israeli_id(value: str) -> bool:
    """The Israeli ID / company number check digit (apps/admin/src/security/sensitive.ts)."""
    digits = re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"[0-9]{5,9}", digits) or not digits.strip("0"):
        return False
    total = 0
    for i, d in enumerate(digits.zfill(9)):
        n = int(d) * (i % 2 + 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def parse_registry(text: str) -> tuple[str, str] | None:
    """(block, parcel) — גוש / חלקה — from a property line, in either order and either language."""
    m = re.search(r"גוש\s*(\d+)\s*,?\s*ו?ב?חלקה\s*(\d+)", text) or re.search(r"block\s*(\d+)\s*,?\s*parcel\s*(\d+)", text, re.IGNORECASE)
    if m:
        return m.group(1), m.group(2)
    r = re.search(r"חלקה\s*(\d+)\s*,?\s*ו?ב?גוש\s*(\d+)", text) or re.search(r"parcel\s*(\d+)\s*,?\s*(?:in\s+)?block\s*(\d+)", text, re.IGNORECASE)
    return (r.group(2), r.group(1)) if r else None


def check_customer(*, name: str, phone: str, email: str | None = None, tax_id: str | None = None) -> list[Check]:
    checks: list[Check] = []
    name = name.strip()
    if not name or not _LETTER.search(name):
        checks.append(Check("name_missing", "error"))
    elif len(name) > 120:
        checks.append(Check("name_too_long", "error"))
    if not phone.strip():
        checks.append(Check("phone_missing", "error"))
    elif not normalize_phone(phone):
        checks.append(Check("phone_invalid", "error"))
    if email and email.strip() and not EMAIL_FORMAT.match(email.strip()):
        checks.append(Check("email_invalid", "error"))
    tax = (tax_id or "").strip()
    if tax:
        if not re.fullmatch(r"[\d\s-]+", tax):
            checks.append(Check("tax_id_not_digits", "warning"))  # e.g. a passport number
        elif not is_valid_israeli_id(tax):
            checks.append(Check("tax_id_invalid", "warning"))
    return checks


def check_terms(
    *,
    start_date: date | None,
    end_date: date | None,
    fee_model: str,
    fee_minor: int | None,
    fee_percent: Decimal | float | None,
    approval_threshold_minor: int | None,
) -> list[Check]:
    """Dates, fee and threshold. Dates arrive parsed, so "not a real date" is caught when the request is read."""
    checks: list[Check] = []
    if start_date is None:
        checks.append(Check("start_missing", "error"))
    if end_date and start_date and end_date <= start_date:
        checks.append(Check("end_before_start", "error"))

    # A percentage, an amount, or both (a percentage with a monthly minimum).
    uses_percent = fee_model != "fixed"
    uses_amount = fee_model != "percent_of_rent"
    if (uses_percent and fee_percent is None) or (uses_amount and fee_minor is None):
        checks.append(Check("fee_missing", "error"))
    elif (uses_percent and not (0 < fee_percent <= 100)) or (  # type: ignore[operator]
        uses_amount and (not isinstance(fee_minor, int) or fee_minor < 0 or fee_minor > MAX_FIXED_FEE_MINOR)
    ):
        checks.append(Check("fee_out_of_range", "error"))
    elif uses_percent and fee_percent > 30:  # type: ignore[operator]
        checks.append(Check("fee_unusual", "warning"))

    threshold = approval_threshold_minor
    if threshold is not None and (not isinstance(threshold, int) or threshold < 0 or threshold > MAX_FIXED_FEE_MINOR * 100):
        checks.append(Check("threshold_invalid", "error"))
    return checks
