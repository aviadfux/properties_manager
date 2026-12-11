"""Values as documents and messages print them, in Hebrew or English — the same text the screens produce.

The screens format with the browser's Intl (apps/admin/src/i18n/index.tsx, `formatters`); these are the
same rules written out, and tests/test_formatting.py holds the browser's own output for comparison.
Only the labels that documents use are here (apps/admin/src/i18n/he.ts and en.ts).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from app.clock import TIMEZONE

Locale = Literal["he", "en"]

RLM, NBSP = "‏", " "  # right-to-left mark, no-break space: as Intl writes Hebrew amounts

MONTHS = {
    "he": ["בינו׳", "בפבר׳", "במרץ", "באפר׳", "במאי", "ביוני", "ביולי", "באוג׳", "בספט׳", "באוק׳", "בנוב׳", "בדצמ׳"],
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sept", "Oct", "Nov", "Dec"],
}


def money(minor: int, locale: Locale) -> str:
    """₪1,234 — agorot only when there are some, so a document never rounds an agreed amount."""
    if minor < 0:
        raise ValueError("documents print amounts, not debts")
    amount = f"{Decimal(minor) / 100:,.2f}" if minor % 100 else f"{minor // 100:,}"
    return f"{RLM}{amount}{NBSP}{RLM}₪" if locale == "he" else f"₪{amount}"


def day(value: date | datetime, locale: Locale) -> str:
    """5 בנוב׳ 2026 / 5 Nov 2026. A time is first moved to the organization's time zone."""
    d = value.astimezone(TIMEZONE).date() if isinstance(value, datetime) else value
    return f"{d.day} {MONTHS[locale][d.month - 1]} {d.year}"


def numeric_date(d: date) -> str:
    """31/12/2026: contracts use numeric dates, which also read back unambiguously on import."""
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def phone(e164: str) -> str:
    """Stored in E.164, shown in local format: 052-123-4567, 03-612-3456."""
    local = "0" + e164[4:] if e164.startswith("+972") else e164
    if len(local) == 10:
        return f"{local[:3]}-{local[3:6]}-{local[6:]}"
    if len(local) == 9:
        return f"{local[:2]}-{local[2:5]}-{local[5:]}"
    return local


def number(value: Decimal | float | int) -> str:
    """8.5, 7, 3.5 — as JavaScript prints a number (no trailing zeros)."""
    return format(Decimal(str(value)).normalize(), "f")


PROPERTY_KINDS = {
    "he": {
        "complex": "מתחם",
        "building": "בניין",
        "apartment": "דירה",
        "office": "משרד",
        "shop": "חנות",
        "commercial": "מסחרי",
        "parking": "חניה",
        "storage": "מחסן",
        "other": "אחר",
    },
    "en": {
        "complex": "Complex",
        "building": "Building",
        "apartment": "Apartment",
        "office": "Office",
        "shop": "Shop",
        "commercial": "Commercial",
        "parking": "Parking",
        "storage": "Storage",
        "other": "Other",
    },
}

CATEGORIES = {
    "he": {
        "plumbing": "אינסטלציה",
        "electrical": "חשמל",
        "hvac": "מיזוג",
        "structural": "מבנה",
        "appliances": "מכשירי חשמל",
        "pests": "הדברה",
        "locks": "מנעולים",
        "elevator": "מעלית",
        "cleaning": "ניקיון",
        "other": "אחר",
    },
    "en": {
        "plumbing": "Plumbing",
        "electrical": "Electrical",
        "hvac": "Air conditioning",
        "structural": "Structural",
        "appliances": "Appliances",
        "pests": "Pest control",
        "locks": "Locks",
        "elevator": "Elevator",
        "cleaning": "Cleaning",
        "other": "Other",
    },
}

URGENCY = {
    "he": {"low": "נמוכה", "normal": "רגילה", "high": "גבוהה", "emergency": "חירום"},
    "en": {"low": "Low", "normal": "Normal", "high": "High", "emergency": "Emergency"},
}

BILLINGS = {
    "he": {"monthly": "בתחילת כל חודש", "quarterly": "בתחילת כל רבעון"},
    "en": {"monthly": "at the start of each month", "quarterly": "at the start of each quarter"},
}

NO_END = {"he": "ללא מועד סיום", "en": "no end date"}
PLUS_VAT = {"he": " בתוספת מע״מ", "en": " plus VAT"}
ID_LABEL = {"he": "ת.ז. / ח.פ.", "en": "ID / company no."}


def fee(model: str, fee_minor: int | None, fee_percent: Decimal | float | None, plus_vat: bool, locale: Locale) -> str:
    """The fee as written in the agreement: "8.5% of the rent or ₪400 per month, whichever is higher, plus VAT"."""
    amount = money(fee_minor or 0, locale)
    percent = number(fee_percent or 0)
    if model == "fixed":
        base = f"{amount} לחודש" if locale == "he" else f"{amount} per month"
    elif model == "percent_of_rent":
        base = f"{percent}% משכר הדירה" if locale == "he" else f"{percent}% of the rent"
    else:
        base = (
            f"{percent}% משכר הדירה או {amount} לחודש, לפי הגבוה מביניהם"
            if locale == "he"
            else f"{percent}% of the rent or {amount} per month, whichever is higher"
        )
    return base + PLUS_VAT[locale] if plus_vat else base
