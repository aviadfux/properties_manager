"""Management agreements: list, create from the customer's details, import from an existing document, sign.

Rules: app/core/agreements.py and checks.py. A change that fails a check is refused with the checks
(422, {"code": "checks_failed", "checks": [...]}), so the screen can explain why; the /check endpoints
give the same list before saving. Viewing is open to property managers and finance; creating,
importing and signing are the Managing Director's (pricing, spec §8).

An import receives only the details a person checked — never the document's text. The document is read
in the browser (apps/admin/src/data/agreements.ts); its file goes to private file storage later.
"""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException

from app import clock, views
from app.auth.deps import Ctx, require
from app.core.agreements import Agreements, Terms
from app.core.checks import Check, has_errors, normalize_phone
from app.core.formatting import Locale
from app.db.models import AgreementProperty, AgreementSource, Customer, ManagementAgreement
from app.numbering import next_number
from app.permissions import Permission, allowed
from app.routers.common import get_or_404, record
from app.routers.customers import _refuse_duplicate
from app.schemas import (
    AgreementImportIn,
    AgreementIn,
    AgreementRecord,
    AgreementRow,
    AgreementTermsIn,
    CheckOut,
    CustomerMatch,
    CustomerMatchIn,
    ImportResult,
    PropertyMatch,
    PropertyMatchIn,
    SignIn,
)
from app.security import crypto

router = APIRouter(prefix="/api/agreements", tags=["agreements"])

FIRST_NUMBER = 3001


def _load(ctx: Ctx) -> Agreements:
    return views.load_agreements(ctx.db, views.load(ctx.db, ctx.organization_id))


def _terms(body: AgreementTermsIn, customer_id: uuid.UUID | None) -> Terms:
    return Terms(
        customer_id=customer_id,
        property_ids=list(body.property_ids),
        start_date=body.start_date,
        end_date=body.end_date,
        fee_model=body.fee_model,
        fee_minor=body.fee_minor,
        fee_percent=body.fee_percent,
        approval_threshold_minor=body.approval_threshold_minor,
    )


def _known(ag: Agreements, customer_id: uuid.UUID | None, property_ids: list[uuid.UUID]) -> None:
    """Records of another organization are invisible here, so they are unknown too."""
    if customer_id is not None and customer_id not in ag.portfolio.customer:
        raise HTTPException(422, "unknown_customer")
    if any(pid not in ag.portfolio.property for pid in property_ids):
        raise HTTPException(422, "unknown_property")


def _refuse(checks: list[Check]) -> None:
    if has_errors(checks):
        raise HTTPException(422, {"code": "checks_failed", "checks": [views.check(c).model_dump(by_alias=True) for c in checks]})


def _add(ctx: Ctx, body: AgreementTermsIn, customer_id: uuid.UUID, source: AgreementSource, file_name: str | None = None) -> ManagementAgreement:
    if body.start_date is None:  # already refused by the checks; for the type checker
        raise HTTPException(422, "start_missing")
    a = ManagementAgreement(
        organization_id=ctx.organization_id,
        number=next_number(ctx.db, ctx.organization_id, "agreement", first=FIRST_NUMBER),
        customer_id=customer_id,
        start_date=body.start_date,
        end_date=body.end_date,
        fee_model=body.fee_model,
        # Only the fee of the chosen model is kept.
        fee_minor=None if body.fee_model == "percent_of_rent" else body.fee_minor,
        fee_percent=None if body.fee_model == "fixed" else body.fee_percent,
        plus_vat=body.plus_vat,
        billing_frequency=body.billing_frequency,
        approval_threshold_minor=body.approval_threshold_minor,
        language=body.language,
        source=source,
        file_name=file_name,
    )
    ctx.db.add(a)
    ctx.db.flush()
    for position, pid in enumerate(dict.fromkeys(body.property_ids)):
        ctx.db.add(AgreementProperty(organization_id=ctx.organization_id, agreement_id=a.id, property_id=pid, position=position))
    ctx.db.flush()
    return a


def _row(ctx: Ctx, agreement_id: uuid.UUID) -> AgreementRow:
    ag = _load(ctx)
    a = next((x for x in ag.agreements if x.id == agreement_id), None)
    if a is None:
        raise HTTPException(404, "not_found")
    return views.agreement_row(ag.row(a))


# ---------- reading ----------


@router.get("")
def list_agreements(customer_id: uuid.UUID | None = None, ctx: Ctx = Depends(require(Permission.agreements_read))) -> list[AgreementRow]:
    return [views.agreement_row(r) for r in _load(ctx).rows(customer_id)]


@router.get("/{agreement_id}")
def get_agreement(agreement_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.agreements_read))) -> AgreementRow:
    return _row(ctx, agreement_id)


@router.get("/{agreement_id}/record")
def agreement_record(
    agreement_id: uuid.UUID, locale: Locale | None = None, ctx: Ctx = Depends(require(Permission.agreements_read))
) -> AgreementRecord:
    """What the agreement's document must state, to check a generated document against its record."""
    ag = _load(ctx)
    a = next((x for x in ag.agreements if x.id == agreement_id), None)
    if a is None:
        raise HTTPException(404, "not_found")
    values = ag.record(a, locale)
    reveal = allowed(ctx.identity.role, Permission.identifiers_reveal)
    if values["tax_id"] and not reveal:
        values["tax_id"] = crypto.mask(values["tax_id"])
    elif values["tax_id"]:
        record(ctx, "agreement.record", "agreement", a.id, ["ids"])
    return AgreementRecord.model_validate(values)


# ---------- creating from the customer's details ----------


@router.post("/check")
def check_new_agreement(body: AgreementIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> list[CheckOut]:
    """The checks for a new agreement, for the screen to show before saving."""
    ag = _load(ctx)
    _known(ag, body.customer_id, body.property_ids)
    return [views.check(c) for c in ag.checks(_terms(body, body.customer_id))]


@router.post("", status_code=201)
def create_agreement(body: AgreementIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> AgreementRow:
    """A new agreement, as a draft until it is signed."""
    ag = _load(ctx)
    _known(ag, body.customer_id, body.property_ids)
    _refuse(ag.checks(_terms(body, body.customer_id)))
    a = _add(ctx, body, body.customer_id, AgreementSource.generated)
    record(ctx, "agreement.create", "agreement", a.id)
    return _row(ctx, a.id)


@router.post("/{agreement_id}/sign")
def sign_agreement(agreement_id: uuid.UUID, body: SignIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> AgreementRow:
    a = get_or_404(ctx, ManagementAgreement, agreement_id)
    if a.signed_at:
        raise HTTPException(409, "already_signed")
    a.signed_at = body.on or clock.today()
    record(ctx, "agreement.sign", "agreement", a.id, ["signed_at"])
    ctx.db.flush()
    return _row(ctx, a.id)


# ---------- importing an existing agreement ----------


@router.post("/customer-matches")
def customer_matches(body: CustomerMatchIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> list[CustomerMatch]:
    """Existing customers that look like the owner in the document (spec §2: possible-duplicate warning)."""
    matches = _load(ctx).customer_matches(tax_id=body.tax_id, email=body.email, phone=body.phone)
    return [CustomerMatch(customer=views.customer(m["customer"]), by=m["by"]) for m in matches]


@router.post("/property-matches")
def property_matches(body: PropertyMatchIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> list[PropertyMatch]:
    """The property each address in the document refers to, or none."""
    return [
        PropertyMatch(text=m["text"], property=views.prop(m["property"]) if m["property"] else None)
        for m in _load(ctx).match_properties(list(body.addresses))
    ]


def _import_checks(ag: Agreements, body: AgreementImportIn) -> list[Check]:
    _known(ag, body.existing_customer_id, body.agreement.property_ids)
    c = body.customer
    fields = {"name": c.name, "phone": c.phone, "email": c.email, "tax_id": c.tax_id}
    is_new = body.existing_customer_id is None
    return ag.import_checks(_terms(body.agreement, body.existing_customer_id), fields, is_new=is_new, unmatched=list(body.unmatched_addresses))


@router.post("/import/check")
def check_import(body: AgreementImportIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> list[CheckOut]:
    """The checks for an import, for the screen to show before saving."""
    return [views.check(c) for c in _import_checks(_load(ctx), body)]


@router.post("/import", status_code=201)
def import_agreement(body: AgreementImportIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> ImportResult:
    """Saves what was read from an agreement after a person checked it: a new customer, or the existing
    one with only its empty details filled in (an import never overwrites what is there), and the agreement."""
    ag = _load(ctx)
    _refuse(_import_checks(ag, body))
    c = body.customer
    # Saved as the system stores them: E.164 phone, digits-only ID, lower-case email, trimmed text.
    details = {
        "name": re.sub(r"\s+", " ", c.name.strip()),
        "phone": normalize_phone(c.phone),
        "tax_id": re.sub(r"[\s-]", "", c.tax_id or "") or None,
        "email": (c.email or "").strip().lower() or None,
        "billing_address": (c.billing_address or "").strip() or None,
    }
    filled: list[str] = []
    if body.existing_customer_id:
        customer = get_or_404(ctx, Customer, body.existing_customer_id)
        for key, camel in (("tax_id", "taxId"), ("email", "email"), ("billing_address", "billingAddress")):
            if not getattr(customer, key) and details[key]:
                if key == "tax_id":
                    customer.tax_id, customer.tax_id_index = crypto.tax_id_fields(details["tax_id"])
                    _refuse_duplicate(ctx, customer.tax_id_index, except_id=customer.id)
                else:
                    setattr(customer, key, details[key])
                filled.append(camel)
        if filled:
            record(ctx, "customer.update", "customer", customer.id, sorted(filled))
    else:
        tax_id, tax_id_index = crypto.tax_id_fields(details["tax_id"])
        _refuse_duplicate(ctx, tax_id_index)
        customer = Customer(
            organization_id=ctx.organization_id,
            number=next_number(ctx.db, ctx.organization_id, "customer"),
            kind=c.kind,
            name=details["name"],
            tax_id=tax_id,
            tax_id_index=tax_id_index,
            phone=details["phone"],
            email=details["email"],
            billing_address=details["billing_address"],
            preferred_language=c.preferred_language,
            preferred_channel="email" if details["email"] else "whatsapp",
        )
        ctx.db.add(customer)
        ctx.db.flush()
        record(ctx, "customer.create", "customer", customer.id)
    a = _add(ctx, body.agreement, customer.id, AgreementSource.imported, body.agreement.file_name)
    record(ctx, "agreement.import", "agreement", a.id)
    return ImportResult(customer_id=customer.id, agreement_id=a.id, created=body.existing_customer_id is None, filled=filled)
