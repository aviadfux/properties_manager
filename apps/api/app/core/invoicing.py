"""What document a verified payment gets, and what it says (pure rules; app/invoicing.py does the calls).

- A licensed dealer (amounts before VAT or including VAT) issues an invoice-receipt (320); an exempt
  dealer a receipt (400).
- The document is for the money actually received. That amount already contains the VAT: in "before VAT"
  mode the request asked for the amount plus VAT, so the line is "VAT included" in both licensed modes
  and Green Invoice works out the VAT part. An exempt dealer's line is "exempt".
- Our reference goes into the description, so a document whose outcome is unknown can be found again
  before any retry: the provider has no idempotency key.
- The customer is sent only what the document needs: name, ID number, email, billing address.
"""

import re
import secrets
from datetime import date
from typing import Any

from app.integrations import greeninvoice as gi


def document_type(vat_mode: str) -> int:
    return gi.RECEIPT if vat_mode == "exempt" else gi.INVOICE_RECEIPT


def new_reference() -> str:
    return f"PM-{secrets.token_hex(5).upper()}"


def _money(minor: int) -> float:
    return round(minor / 100, 2)


def document_body(
    *,
    vat_mode: str,
    reference: str,
    request_number: int,
    request_description: str,
    currency: str,
    amount_minor: int,
    paid_on: date,
    bank_transfer: bool,
    language: str,
    client: dict[str, Any],
) -> dict[str, Any]:
    price = _money(amount_minor)
    lang = language if language in ("he", "en") else "he"
    request_label = f"Payment request {request_number}" if lang == "en" else f"דרישת תשלום {request_number}"
    return {
        "type": document_type(vat_mode),
        "lang": lang,
        "currency": currency,
        "vatType": 0,  # by the business type set in Green Invoice
        "description": f"{request_description} ({reference})",
        "remarks": request_label,
        "client": client,
        "income": [
            {
                "description": request_description,
                "quantity": 1,
                "price": price,
                "currency": currency,
                "vatType": gi.ITEM_VAT_EXEMPT if vat_mode == "exempt" else gi.ITEM_VAT_INCLUDED,
            }
        ],
        "payment": [
            {
                "date": paid_on.isoformat(),
                "type": gi.PAYMENT_BANK_TRANSFER if bank_transfer else gi.PAYMENT_OTHER,
                "price": price,
                "currency": currency,
            }
        ],
    }


def new_client(*, name: str, tax_id: str | None, email: str | None, address: str | None) -> dict[str, Any]:
    """A customer Green Invoice does not know yet: added to its clients with the document (`add`)."""
    client: dict[str, Any] = {"name": name, "add": True}
    if tax_id:
        client["taxId"] = tax_id
    if email:
        client["emails"] = [email]
    if address:
        client["address"] = address
    return client


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _same_name(a: Any, b: str) -> bool:
    return " ".join(str(a or "").split()).casefold() == " ".join(b.split()).casefold()


class AmbiguousClient(Exception):
    pass


def pick_client(candidates: list[dict[str, Any]], *, name: str, tax_id: str | None) -> str | None:
    """The Green Invoice client that is this customer: same name, and the same ID number when both have
    one. None: none found (the document adds it). Several: a person links the right one."""
    same = [c for c in candidates if _same_name(c.get("name"), name) and c.get("id")]
    if tax_id:
        with_id = [c for c in same if _digits(c.get("taxId"))]
        matching = [c for c in with_id if _digits(c.get("taxId")) == _digits(tax_id)]
        if matching:
            same = matching
        elif with_id and len(with_id) == len(same):
            return None  # same name, a different ID number: another person
    if len(same) > 1:
        raise AmbiguousClient
    return str(same[0]["id"]) if same else None


def find_ours(documents: list[dict[str, Any]], reference: str) -> dict[str, Any] | None:
    """The document we issued, among search results: its description carries our reference."""
    for d in documents:
        if reference in str(d.get("description") or ""):
            return d
    return None
