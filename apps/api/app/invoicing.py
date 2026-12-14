"""Issuing a document in Green Invoice for a verified payment, never twice (rules: app/core/invoicing.py).

1. A row in issued_documents, one per payment (unique), saved before the provider is called.
2. Each attempt is counted and saved, then the provider is called outside any database transaction.
3. The outcome is saved. If it is unknown (no answer, a server error), the row stays failed with that
   reason, and the next attempt first searches the provider for our reference: a document found there
   is recorded, not issued again.

Retrying is a person's decision (the failures list); nothing retries on its own.
"""

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import audit, clock
from app.core import invoicing as rules
from app.db.models import (
    Customer,
    DocumentStatus,
    InvoicingAccount,
    IssuedDocument,
    Organization,
    Payment,
    PaymentMethod,
    PaymentRequest,
    PaymentStatus,
)
from app.db.session import org_transaction
from app.integrations.greeninvoice import GreenInvoice, GreenInvoiceError

# An attempt younger than this is still running (or its process died): left alone until then.
IN_PROGRESS = timedelta(minutes=5)

# Tests replace this with a fake provider.
make_client: Callable[[str, str, str], GreenInvoice] = lambda env, key_id, secret: GreenInvoice(env, key_id, secret)  # noqa: E731


class Refused(Exception):
    """Cannot be issued: not_connected, payment_not_verified, already_requested, in_progress."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def client_for(account: InvoicingAccount) -> GreenInvoice:
    return make_client(account.environment.value, account.key_id, account.key_secret)


def issue(organization_id: uuid.UUID, payment_id: uuid.UUID, user_id: uuid.UUID | None) -> uuid.UUID:
    """The document for this payment: issued now, or the existing one. Returns the issued_documents id."""
    try:
        with org_transaction(organization_id, user_id) as db:
            account = db.scalar(select(InvoicingAccount))
            if account is None:
                raise Refused("not_connected")
            payment = db.get(Payment, payment_id)
            if payment is None or payment.status != PaymentStatus.verified:
                raise Refused("payment_not_verified")
            existing = db.scalar(select(IssuedDocument).where(IssuedDocument.payment_id == payment_id))
            if existing is not None:
                doc_id = existing.id
            else:
                org = db.get(Organization, organization_id)
                doc = IssuedDocument(
                    organization_id=organization_id,
                    payment_id=payment_id,
                    provider=account.provider,
                    environment=account.environment,
                    document_type=rules.document_type(org.vat_mode.value),
                    reference=rules.new_reference(),
                    amount_minor=payment.amount_minor,
                    requested_by=user_id,
                    status=DocumentStatus.pending,
                    attempts=0,
                )
                db.add(doc)
                db.flush()
                doc_id = doc.id
                audit.record(
                    db,
                    organization_id=organization_id,
                    actor_user_id=user_id,
                    action="document.request",
                    entity_type="issued_document",
                    entity_id=doc_id,
                )
    except IntegrityError as e:  # the same payment, at the same moment, from somewhere else
        raise Refused("already_requested") from e
    attempt(organization_id, doc_id, user_id)
    return doc_id


def attempt(organization_id: uuid.UUID, document_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """One try at issuing (or finding) the document. Does nothing to a document already issued."""
    with org_transaction(organization_id, user_id) as db:
        doc = db.get(IssuedDocument, document_id, with_for_update=True)  # one attempt at a time
        if doc is None or doc.status == DocumentStatus.issued:
            return
        if doc.status == DocumentStatus.pending and doc.attempts > 0 and clock.now() - doc.updated_at < IN_PROGRESS:
            raise Refused("in_progress")
        account = db.scalar(select(InvoicingAccount))
        if account is None:
            raise Refused("not_connected")
        search_first = doc.attempts > 0
        doc.attempts += 1
        doc.status = DocumentStatus.pending
        payment = db.get(Payment, doc.payment_id)
        request = db.get(PaymentRequest, payment.payment_request_id)
        customer = db.get(Customer, request.customer_id)
        org = db.get(Organization, organization_id)
        provider = client_for(account)
        reference, created = doc.reference, doc.created_at.date().isoformat()
        known_client = customer.invoicing_client_id
        customer_details = {"name": customer.name, "tax_id": customer.tax_id, "email": customer.email, "address": customer.billing_address}
        body_args: dict[str, Any] = {
            "vat_mode": org.vat_mode.value,
            "reference": reference,
            "request_number": request.number,
            "request_description": request.description,
            "currency": request.currency,
            "amount_minor": payment.amount_minor,
            "paid_on": payment.paid_on,
            "bank_transfer": payment.method == PaymentMethod.bank_transfer,
            "language": customer.preferred_language.value,
        }

    outcome: dict[str, Any] = {}
    try:
        found = rules.find_ours(provider.find_documents(reference, created), reference) if search_first else None
        if found:
            outcome = {"id": found.get("id"), "number": found.get("number"), "url": (found.get("url") or {}).get("origin")}
        else:
            client_id = known_client or rules.pick_client(
                provider.find_clients(customer_details["name"]), name=customer_details["name"], tax_id=customer_details["tax_id"]
            )
            client = {"id": client_id} if client_id else rules.new_client(**customer_details)
            created_doc = provider.create_document(rules.document_body(client=client, **body_args))
            outcome = {
                "id": created_doc.get("id"),
                "number": created_doc.get("number"),
                "url": (created_doc.get("url") or {}).get("origin"),
                "client_id": client_id or (created_doc.get("client") or {}).get("id"),
            }
    except rules.AmbiguousClient:
        outcome = {"error": "client_ambiguous: several Green Invoice clients have this name; link the right one to the customer"}
    except GreenInvoiceError as e:
        note = " (the outcome is unknown: the next attempt checks Green Invoice first)" if e.uncertain else ""
        outcome = {"error": f"{e.code}: {e.detail}{note}"}

    with org_transaction(organization_id, user_id) as db:
        doc = db.get(IssuedDocument, document_id)
        if "error" in outcome:
            doc.status, doc.error = DocumentStatus.failed, outcome["error"][:300]
            action = "document.fail"
        else:
            doc.status, doc.error, doc.issued_at = DocumentStatus.issued, None, clock.now()
            doc.external_id = str(outcome["id"]) if outcome.get("id") else None
            doc.number = str(outcome["number"]) if outcome.get("number") is not None else None
            doc.url = outcome.get("url")
            action = "document.issue"
            if outcome.get("client_id"):
                customer = db.scalar(
                    select(Customer)
                    .join(PaymentRequest, PaymentRequest.customer_id == Customer.id)
                    .join(Payment, Payment.payment_request_id == PaymentRequest.id)
                    .where(Payment.id == doc.payment_id)
                )
                if customer is not None and not customer.invoicing_client_id:
                    customer.invoicing_client_id = str(outcome["client_id"])
        audit.record(db, organization_id=organization_id, actor_user_id=user_id, action=action, entity_type="issued_document", entity_id=document_id)


def issue_quietly(organization_id: uuid.UUID, payment_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """After a payment is verified (a background task): a failure lands in the failures list."""
    try:
        issue(organization_id, payment_id, user_id)
    except Refused:
        pass


def is_connected(db) -> bool:
    account = db.scalar(select(InvoicingAccount))
    return bool(account and account.issue_on_verify)
