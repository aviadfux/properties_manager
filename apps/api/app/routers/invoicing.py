"""Green Invoice: the connection (Managing Director), and the documents issued for verified payments.

The API key is checked with Green Invoice before it is saved, stored encrypted, and never returned.
Documents: one per payment, issued from the app or right after a payment is verified; failures stay in
a list until a person retries them (app/invoicing.py).
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app import clock, invoicing
from app.auth.deps import Ctx, require
from app.db.models import Customer, DocumentStatus, InvoicingAccount, IssuedDocument, Payment, PaymentRequest
from app.integrations.greeninvoice import GreenInvoiceError
from app.permissions import Permission
from app.routers.common import get_or_404, record
from app.schemas import InvoicingAccountIn, InvoicingAccountOut, InvoicingAccountUpdate, InvoicingClientIn, IssuedDocumentOut

router = APIRouter(tags=["invoicing"])

SETTINGS = require(Permission.settings_write)
READ = require(Permission.payments_read)
ISSUE = require(Permission.payments_verify)


def _account(ctx: Ctx) -> InvoicingAccount | None:
    return ctx.db.scalar(select(InvoicingAccount))


def _account_out(a: InvoicingAccount | None) -> InvoicingAccountOut:
    if a is None:
        return InvoicingAccountOut(connected=False)
    return InvoicingAccountOut(
        connected=True,
        provider=a.provider,
        environment=a.environment,
        key_hint=a.key_hint,
        issue_on_verify=a.issue_on_verify,
        checked_at=a.checked_at,
    )


def _check(environment: str, key_id: str, key_secret: str) -> None:
    try:
        invoicing.make_client(environment, key_id, key_secret).check()
    except GreenInvoiceError as e:
        raise HTTPException(422, {"code": f"invoicing_{e.code}", "detail": e.detail}) from e


@router.get("/api/invoicing")
def get_account(ctx: Ctx = Depends(READ)) -> InvoicingAccountOut:
    return _account_out(_account(ctx))


@router.put("/api/invoicing")
def connect(body: InvoicingAccountIn, ctx: Ctx = Depends(SETTINGS)) -> InvoicingAccountOut:
    """Saves the API key after Green Invoice accepts it. Replaces an earlier key."""
    _check(body.environment.value, body.key_id, body.key_secret)
    a = _account(ctx) or InvoicingAccount(organization_id=ctx.organization_id)
    a.provider, a.environment = "greeninvoice", body.environment
    a.key_id, a.key_secret, a.key_hint = body.key_id, body.key_secret, body.key_id[-4:]
    a.issue_on_verify, a.connected_by, a.checked_at = body.issue_on_verify, ctx.user.id, clock.now()
    ctx.db.add(a)
    ctx.db.flush()
    record(ctx, "invoicing.connect", "invoicing_account", a.id, ["environment", "key"])
    return _account_out(a)


@router.patch("/api/invoicing")
def update_account(body: InvoicingAccountUpdate, ctx: Ctx = Depends(SETTINGS)) -> InvoicingAccountOut:
    a = _account(ctx)
    if a is None:
        raise HTTPException(404, "not_connected")
    a.issue_on_verify = body.issue_on_verify
    record(ctx, "invoicing.update", "invoicing_account", a.id, ["issue_on_verify"])
    return _account_out(a)


@router.post("/api/invoicing/test")
def test_connection(ctx: Ctx = Depends(SETTINGS)) -> InvoicingAccountOut:
    a = _account(ctx)
    if a is None:
        raise HTTPException(404, "not_connected")
    _check(a.environment.value, a.key_id, a.key_secret)
    a.checked_at = clock.now()
    return _account_out(a)


@router.delete("/api/invoicing", status_code=204)
def disconnect(ctx: Ctx = Depends(SETTINGS)) -> None:
    """Removes the key from the system (it stays valid in Green Invoice until revoked there)."""
    a = _account(ctx)
    if a is not None:
        record(ctx, "invoicing.disconnect", "invoicing_account", a.id)
        ctx.db.delete(a)


# ---------- documents ----------


def _documents(ctx: Ctx, *where) -> list[IssuedDocumentOut]:
    ctx.db.expire_all()  # issuing writes in transactions of its own: read what they saved
    rows = ctx.db.execute(
        select(IssuedDocument, Payment.payment_request_id, PaymentRequest.number, Customer.id, Customer.name)
        .join(Payment, Payment.id == IssuedDocument.payment_id)
        .join(PaymentRequest, PaymentRequest.id == Payment.payment_request_id)
        .join(Customer, Customer.id == PaymentRequest.customer_id)
        .where(*where)
        .order_by(IssuedDocument.created_at.desc())
    )
    return [
        IssuedDocumentOut.model_validate(
            {
                **{k: getattr(d, k) for k in IssuedDocumentOut.model_fields if hasattr(d, k)},
                "payment_request_id": request_id,
                "request_number": number,
                "customer_id": customer_id,
                "customer_name": customer_name,
            }
        )
        for d, request_id, number, customer_id, customer_name in rows
    ]


@router.get("/api/documents")
def list_documents(
    status: Literal["issued", "failed", "pending", "all"] = "all", payment_request_id: uuid.UUID | None = None, ctx: Ctx = Depends(READ)
) -> list[IssuedDocumentOut]:
    where = []
    if status != "all":
        where.append(IssuedDocument.status == DocumentStatus(status))
    if payment_request_id:
        where.append(Payment.payment_request_id == payment_request_id)
    return _documents(ctx, *where)


def _issue_error(e: invoicing.Refused) -> HTTPException:
    return HTTPException(409 if e.code in ("already_requested", "in_progress") else 422, e.code)


@router.post("/api/payments/{payment_id}/document")
def issue_document(payment_id: uuid.UUID, ctx: Ctx = Depends(ISSUE)) -> IssuedDocumentOut:
    """Issues the invoice-receipt (or receipt) for a verified payment, or returns the one it has."""
    get_or_404(ctx, Payment, payment_id)
    try:
        doc_id = invoicing.issue(ctx.organization_id, payment_id, ctx.user.id)
    except invoicing.Refused as e:
        raise _issue_error(e) from e
    return _documents(ctx, IssuedDocument.id == doc_id)[0]


@router.post("/api/documents/{document_id}/retry")
def retry_document(document_id: uuid.UUID, ctx: Ctx = Depends(ISSUE)) -> IssuedDocumentOut:
    """Another attempt; Green Invoice is searched first, so a document issued already is not issued again."""
    get_or_404(ctx, IssuedDocument, document_id)
    try:
        invoicing.attempt(ctx.organization_id, document_id, ctx.user.id)
    except invoicing.Refused as e:
        raise _issue_error(e) from e
    return _documents(ctx, IssuedDocument.id == document_id)[0]


@router.put("/api/customers/{customer_id}/invoicing-client", status_code=204)
def link_client(customer_id: uuid.UUID, body: InvoicingClientIn, ctx: Ctx = Depends(ISSUE)) -> None:
    """Which Green Invoice client this customer is, when the name alone is not enough to tell."""
    c = get_or_404(ctx, Customer, customer_id)
    c.invoicing_client_id = body.client_id or None
    record(ctx, "customer.invoicing_client", "customer", c.id, ["invoicing_client_id"])
