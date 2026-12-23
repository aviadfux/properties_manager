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
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException

from app import clock, views
from app.auth.deps import Ctx, require
from app.core.agreements import Agreements, Terms
from app.core.checks import Check, has_errors, normalize_phone
from app.core.formatting import Locale
from app.core.imports import Imports, equal_shares
from app.db.models import AgreementProperty, AgreementSource, Customer, ManagementAgreement, Ownership, Property
from app.numbering import next_number
from app.permissions import Permission, allowed
from app.routers.common import delete_unused, get_or_404, record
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
    PropertyIn,
    PropertyMatch,
    PropertyMatchIn,
    PropertyRefIn,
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


def _add(
    ctx: Ctx,
    body: AgreementTermsIn,
    customer_id: uuid.UUID,
    source: AgreementSource,
    file_name: str | None = None,
    property_ids: list[uuid.UUID] | None = None,
) -> ManagementAgreement:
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
    for position, pid in enumerate(dict.fromkeys(body.property_ids if property_ids is None else property_ids)):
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


@router.delete("/{agreement_id}", status_code=204)
def delete_agreement(agreement_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.agreements_write))) -> None:
    """An agreement entered or imported by mistake. Its property list goes with it; the customer and
    the properties stay. An agreement that really ended keeps its end date instead."""
    delete_unused(ctx, get_or_404(ctx, ManagementAgreement, agreement_id), "agreement", along=((AgreementProperty.agreement_id, None),))


# ---------- importing an existing agreement ----------


@router.post("/customer-matches")
def customer_matches(body: CustomerMatchIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> list[CustomerMatch]:
    """Existing customers that look like the owner in the document (spec §2: possible-duplicate warning)."""
    matches = _load(ctx).customer_matches(tax_id=body.tax_id, email=body.email, phone=body.phone)
    return [CustomerMatch(customer=views.customer(m["person"]), by=m["by"]) for m in matches]


@router.post("/property-matches")
def property_matches(body: PropertyMatchIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> list[PropertyMatch]:
    """The property each address in the document refers to, or none."""
    return [
        PropertyMatch(text=m["text"], property=views.prop(m["property"]) if m["property"] else None)
        for m in _load(ctx).match_properties(list(body.addresses))
    ]


def _existing_ids(body: AgreementImportIn) -> list[uuid.UUID]:
    refs = body.agreement.properties
    return [r.id for r in refs if r.id] if refs is not None else list(body.agreement.property_ids)


def _new_properties(body: AgreementImportIn) -> list[PropertyIn]:
    return [r.new for r in body.agreement.properties or [] if r.new]


def _shares(body: AgreementImportIn) -> tuple[list[Decimal] | None, list[Check]]:
    """The owners' shares, owner first: as given, or equal when none is given."""
    if not body.record_ownership:
        return None, []
    given = [body.owner_share_percent, *(o.share_percent for o in body.co_owners)]
    if all(s is None for s in given):
        return equal_shares(len(given)), []
    if any(s is None for s in given):
        return None, [Check("share_missing", "error")]
    return [s for s in given if s is not None], []


def _import_checks(ag: Agreements, body: AgreementImportIn) -> list[Check]:
    existing = _existing_ids(body)
    _known(ag, body.existing_customer_id, existing)
    for o in body.co_owners:
        _known(ag, o.existing_customer_id, [])
    for new in _new_properties(body):
        if new.parent_id and new.parent_id not in ag.portfolio.property:
            raise HTTPException(422, "unknown_parent")
    c = body.customer
    fields = {"name": c.name, "phone": c.phone, "email": c.email, "tax_id": c.tax_id}
    is_new = body.existing_customer_id is None
    terms = _terms(body.agreement, body.existing_customer_id)
    terms.property_ids = existing
    checks = ag.import_checks(terms, fields, is_new=is_new, unmatched=list(body.unmatched_addresses))
    imports = Imports(ag)
    shares, share_checks = _shares(body)
    checks += imports.new_property_checks(_new_properties(body)) + imports.co_owner_checks(body.co_owners, shares) + share_checks
    linked = [i for i in (body.existing_customer_id, *(o.existing_customer_id for o in body.co_owners)) if i]
    if len(linked) != len(set(linked)):
        checks.append(Check("same_person_twice", "error"))
    return checks


@router.post("/import/check")
def check_import(body: AgreementImportIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> list[CheckOut]:
    """The checks for an import, for the screen to show before saving."""
    return [views.check(c) for c in _import_checks(_load(ctx), body)]


def save_person(ctx: Ctx, model: type, c, existing_id: uuid.UUID | None, *, counter: str) -> tuple:
    """A person from a contract: a new customer or tenant, or the existing one with only its empty details
    filled in (an import never overwrites what is there). Returns (row, created, filled fields)."""
    entity = model.__tablename__.rstrip("s")
    details = {
        "name": re.sub(r"\s+", " ", c.name.strip()),
        "phone": normalize_phone(c.phone),
        "tax_id": re.sub(r"[\s-]", "", c.tax_id or "") or None,
        "email": (c.email or "").strip().lower() or None,
        "billing_address": (getattr(c, "billing_address", None) or "").strip() or None,
    }
    fillable = [("tax_id", "taxId"), ("email", "email")] + ([("billing_address", "billingAddress")] if model is Customer else [])
    if existing_id:
        row = get_or_404(ctx, model, existing_id)
        filled: list[str] = []
        for key, camel in fillable:
            if not getattr(row, key) and details[key]:
                if key == "tax_id":
                    row.tax_id, row.tax_id_index = crypto.tax_id_fields(details["tax_id"])
                    if model is Customer:
                        _refuse_duplicate(ctx, row.tax_id_index, except_id=row.id)
                else:
                    setattr(row, key, details[key])
                filled.append(camel)
        if filled:
            record(ctx, f"{entity}.update", entity, row.id, sorted(filled))
        return row, False, filled
    tax_id, tax_id_index = crypto.tax_id_fields(details["tax_id"])
    values = {
        "organization_id": ctx.organization_id,
        "number": next_number(ctx.db, ctx.organization_id, counter),
        "kind": c.kind,
        "name": details["name"],
        "tax_id": tax_id,
        "tax_id_index": tax_id_index,
        "phone": details["phone"],
        "email": details["email"],
        "preferred_language": c.preferred_language,
    }
    if model is Customer:
        _refuse_duplicate(ctx, tax_id_index)
        values |= {"billing_address": details["billing_address"], "preferred_channel": "email" if details["email"] else "whatsapp"}
    row = model(**values)
    ctx.db.add(row)
    ctx.db.flush()
    record(ctx, f"{entity}.create", entity, row.id)
    return row, True, []


def create_property(ctx: Ctx, new: PropertyIn) -> Property:
    prop = Property(**new.model_dump(), organization_id=ctx.organization_id, number=next_number(ctx.db, ctx.organization_id, "property"))
    ctx.db.add(prop)
    ctx.db.flush()
    record(ctx, "property.create", "property", prop.id)
    return prop


@router.post("/import", status_code=201)
def import_agreement(body: AgreementImportIn, ctx: Ctx = Depends(require(Permission.agreements_write))) -> ImportResult:
    """Saves what was read from an agreement after a person checked it: the owner (new, or an existing customer
    with only its empty details filled in), the co-owners, new properties, the agreement, and who owns what."""
    ag = _load(ctx)
    _refuse(_import_checks(ag, body))
    shares, _ = _shares(body)

    # The properties in the document's order: existing ones, and new ones created now.
    created: list[uuid.UUID] = []
    parent_of: dict[uuid.UUID, uuid.UUID | None] = {}  # a new property inside an existing one
    property_ids: list[uuid.UUID] = []
    refs = body.agreement.properties
    for ref in refs if refs is not None else [PropertyRefIn(id=pid) for pid in body.agreement.property_ids]:
        if ref.new:
            prop = create_property(ctx, ref.new)
            created.append(prop.id)
            parent_of[prop.id] = ref.new.parent_id
            property_ids.append(prop.id)
        elif ref.id:
            property_ids.append(ref.id)

    customer, is_new, filled = save_person(ctx, Customer, body.customer, body.existing_customer_id, counter="customer")
    co_owners = [save_person(ctx, Customer, o.customer, o.existing_customer_id, counter="customer")[0] for o in body.co_owners]
    a = _add(ctx, body.agreement, customer.id, AgreementSource.imported, body.agreement.file_name, property_ids)
    record(ctx, "agreement.import", "agreement", a.id)

    # Who owns what — only where nobody is recorded as owner yet (directly or through a larger property).
    made, kept = 0, []
    if shares is not None:
        start = body.ownership_start or body.agreement.start_date
        for pid in dict.fromkeys(property_ids):
            source = parent_of[pid] if pid in parent_of else pid
            if source and ag.portfolio.effective_ownerships(source)[0]:
                kept.append(pid)
                continue
            for owner, share in zip((customer, *co_owners), shares, strict=True):
                o = Ownership(organization_id=ctx.organization_id, customer_id=owner.id, property_id=pid, share_percent=share, start_date=start)
                ctx.db.add(o)
                ctx.db.flush()
                record(ctx, "ownership.create", "ownership", o.id)
                made += 1
    return ImportResult(
        customer_id=customer.id,
        agreement_id=a.id,
        created=is_new,
        filled=filled,
        co_owner_ids=[c.id for c in co_owners],
        created_property_ids=created,
        ownerships_created=made,
        properties_with_owners=kept,
    )
