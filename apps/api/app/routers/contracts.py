"""Importing from contracts: read a management agreement or a lease, then save what a person checked.

1. POST /api/contracts/read (the file as the request body: Word, PDF or text) or /read-text (pasted text): the server reads
   the document (app/core/documents.py, contracts.py) and returns suggestions — each value with the line
   it came from — and the existing customers, tenants and properties they match. Nothing is saved, the
   document's text is not kept and the file is not stored; the audit log notes that a contract was read.
2. Saving: an agreement through POST /api/agreements/import (owners, co-owners, new properties,
   ownership), a lease through POST /api/leases/import (tenants, the property, one lease row per tenant).

POST /api/contracts/text returns only a file's text, for the screens' own reader (PDF files).

Reading an agreement needs agreements.write (the Managing Director); reading or importing a lease
needs leases.write (also property managers).
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app import audit, ocr, views
from app.auth.deps import Ctx, current_ctx, require
from app.core.checks import Check, has_errors
from app.core.contracts import detect_kind
from app.core.documents import MAX_FILE_BYTES, DocumentError, DocumentText, read_document_text
from app.core.imports import Imports
from app.db.models import Lease, Organization, Tenant
from app.permissions import Permission, allowed
from app.routers.agreements import create_property, save_person
from app.routers.common import record
from app.schemas import CheckOut, ContractReading, ContractText, ContractTextIn, LeaseImportIn, LeaseImportResult

router = APIRouter(tags=["contracts"])

KindParam = Literal["auto", "agreement", "lease"]
NEEDS = {"agreement": Permission.agreements_write, "lease": Permission.leases_write}


async def _file(request: Request) -> bytes:
    """The uploaded file, read up to the size limit (a larger one is refused before it is all received)."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "too_large")
    return bytes(data)


def _document(data: bytes, file_name: str) -> DocumentText:
    """The file's text; scanned PDF pages are read by text recognition on this server when it is installed."""
    try:
        return read_document_text(data, file_name, ocr.recognizer())
    except DocumentError as e:
        raise HTTPException(422, {"code": "document_unreadable", "problem": e.problem}) from None


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(w.capitalize() for w in rest)


def _person(p: dict[str, Any]) -> dict[str, Any]:
    matches = [{"id": m["person"].id, "number": m["person"].number, "name": m["person"].name, "by": m["by"]} for m in p.get("matches", [])]
    return {**{k: v for k, v in p.items() if k != "matches"}, "matches": matches}


def _property(p: dict[str, Any]) -> dict[str, Any]:
    return {"text": p["text"], "property": views.prop(p["property"]) if p["property"] else None, "parts": p["parts"]}


def _may_read_contracts(ctx: Ctx) -> None:
    if not any(allowed(ctx.identity.role, p) for p in NEEDS.values()):
        raise HTTPException(403, "not_allowed")


def _read(ctx: Ctx, text: str, kind: KindParam) -> ContractReading:
    _may_read_contracts(ctx)
    chosen = detect_kind(text) if kind == "auto" else kind
    if not allowed(ctx.identity.role, NEEDS[chosen]):
        raise HTTPException(403, "not_allowed")
    org = ctx.db.get(Organization, ctx.organization_id)
    # The company's own details appear in every contract and are never taken for a party's.
    own = {"name": org.name, "phone": org.phone or "", "email": org.email or ""}
    m = views.load(ctx.db, ctx.organization_id)
    imports = Imports(views.load_agreements(ctx.db, m))
    # Which kind was read, never what it says.
    audit.record(ctx.db, organization_id=ctx.organization_id, actor_user_id=ctx.user.id, action="contract.read", detail={"kind": chosen})
    if chosen == "agreement":
        x = imports.read_agreement(text, own)
        reading = {
            **x,
            "customer": _person(x["customer"]),
            "co_owners": [_person(o) for o in x["co_owners"]],
            "terms": {_camel(k): v for k, v in x["terms"].items()},
            "properties": [_property(p) for p in x["properties"]],
        }
        return ContractReading.model_validate({"kind": "agreement", "agreement": reading})
    x = imports.read_lease(text, own)
    reading = {
        **x,
        "tenants": [_person(t) for t in x["tenants"]],
        "landlord": _person(x["landlord"]) if x["landlord"] else None,
        "terms": {_camel(k): v for k, v in x["terms"].items()},
        "properties": [_property(p) for p in x["properties"]],
    }
    return ContractReading.model_validate({"kind": "lease", "lease": reading})


@router.post(
    "/api/contracts/read",
    openapi_extra={"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
)
def read_contract_file(
    data: bytes = Depends(_file),
    file_name: str = Query("", alias="fileName", max_length=255),
    kind: KindParam = "auto",
    ctx: Ctx = Depends(current_ctx),
) -> ContractReading:
    """Reads a Word, PDF or text file sent as the request body. Its content decides what it is, not its name."""
    _may_read_contracts(ctx)  # before any work on the file
    document = _document(data, file_name)
    reading = _read(ctx, document.text, kind)
    return reading.model_copy(update={"recognized_pages": document.recognized_pages, "unread_pages": document.unread_pages})


@router.post(
    "/api/contracts/text",
    openapi_extra={"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
)
def contract_file_text(
    data: bytes = Depends(_file),
    file_name: str = Query("", alias="fileName", max_length=255),
    ctx: Ctx = Depends(current_ctx),
) -> ContractText:
    """Only the text of a file (a PDF, which the browser cannot read), for a screen that reads the contract
    itself. The same people as reading a contract; the file and its text are not kept."""
    _may_read_contracts(ctx)
    document = _document(data, file_name)
    return ContractText(text=document.text, recognized_pages=document.recognized_pages, unread_pages=document.unread_pages)


@router.post("/api/contracts/read-text")
def read_contract_text(body: ContractTextIn, ctx: Ctx = Depends(current_ctx)) -> ContractReading:
    """Reads pasted text."""
    return _read(ctx, body.text, body.kind)


# ---------- leases ----------


def _lease_checks(ctx: Ctx, imports: Imports, body: LeaseImportIn) -> list[Check]:
    p = imports.portfolio
    ref = body.property
    if ref.id and ref.id not in p.property:
        raise HTTPException(422, "unknown_property")
    if ref.new and ref.new.parent_id and ref.new.parent_id not in p.property:
        raise HTTPException(422, "unknown_parent")
    for t in body.tenants:
        if t.existing_tenant_id and t.existing_tenant_id not in p.tenant:
            raise HTTPException(422, "unknown_tenant")
    checks = imports.lease_checks(
        tenants=body.tenants,
        property_id=ref.id,
        new_property=ref.new,
        start_date=body.start_date,
        end_date=body.end_date,
        monthly_rent_minor=body.monthly_rent_minor,
        landlord=body.landlord,
    )
    linked = [t.existing_tenant_id for t in body.tenants if t.existing_tenant_id]
    if len(linked) != len(set(linked)):
        checks.append(Check("same_person_twice", "error"))
    return checks


def _imports(ctx: Ctx) -> Imports:
    return Imports(views.load_agreements(ctx.db, views.load(ctx.db, ctx.organization_id)))


@router.post("/api/leases/import/check")
def check_lease_import(body: LeaseImportIn, ctx: Ctx = Depends(require(Permission.leases_write))) -> list[CheckOut]:
    """The checks for a lease import, for the screen to show before saving."""
    return [views.check(c) for c in _lease_checks(ctx, _imports(ctx), body)]


@router.post("/api/leases/import", status_code=201)
def import_lease(body: LeaseImportIn, ctx: Ctx = Depends(require(Permission.leases_write))) -> LeaseImportResult:
    """Saves what was read from a lease after a person checked it: the tenants (new, or existing ones with only
    their empty details filled in), the property if it is new, and one lease row per tenant."""
    for needed in (Permission.tenants_write, *([Permission.properties_write] if body.property.new else [])):
        if not allowed(ctx.identity.role, needed):
            raise HTTPException(403, "not_allowed")
    checks = _lease_checks(ctx, _imports(ctx), body)
    if has_errors(checks):
        raise HTTPException(422, {"code": "checks_failed", "checks": [views.check(c).model_dump(by_alias=True) for c in checks]})
    assert body.start_date and body.end_date and body.monthly_rent_minor is not None  # noqa: S101 — refused above otherwise

    property_id: uuid.UUID
    if body.property.new:
        property_id = create_property(ctx, body.property.new).id
    else:
        property_id = body.property.id  # type: ignore[assignment]
    people = [save_person(ctx, Tenant, t.tenant, t.existing_tenant_id, counter="tenant") for t in body.tenants]
    leases = []
    for tenant, _, _ in people:
        lease = Lease(
            organization_id=ctx.organization_id,
            property_id=property_id,
            tenant_id=tenant.id,
            start_date=body.start_date,
            end_date=body.end_date,
            monthly_rent_minor=body.monthly_rent_minor,
            currency="ILS",
        )
        ctx.db.add(lease)
        ctx.db.flush()
        record(ctx, "lease.import", "lease", lease.id)
        leases.append(lease.id)
    return LeaseImportResult(
        property_id=property_id,
        property_created=body.property.new is not None,
        tenant_ids=[t.id for t, _, _ in people],
        created=[c for _, c, _ in people],
        filled=[f for _, _, f in people],
        lease_ids=leases,
    )
