import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app import views
from app.auth.deps import Ctx, require
from app.db.models import Customer, Ownership
from app.numbering import next_number
from app.permissions import Permission
from app.routers.common import apply, changes, delete_unused, get_or_404, record
from app.schemas import CustomerDetail, CustomerIn, CustomerOut, CustomerRow, CustomerUpdate, TaxIdOut
from app.security import crypto

router = APIRouter(prefix="/api/customers", tags=["customers"])


def _refuse_duplicate(ctx: Ctx, index: str | None, except_id: uuid.UUID | None = None) -> None:
    """The same ID number twice is the same person: refuse, so their records are not split in two."""
    if index and ctx.db.scalar(select(Customer.id).where(Customer.tax_id_index == index, Customer.id != except_id)):
        raise HTTPException(409, "duplicate_tax_id")


def _values(data: dict) -> dict:
    """Request fields → columns: the ID number is stored with its fingerprint, the email in lower case."""
    if "tax_id" in data:
        data["tax_id"], data["tax_id_index"] = crypto.tax_id_fields(data["tax_id"])
    if data.get("email"):
        data["email"] = data["email"].lower()
    return data


@router.get("")
def list_customers(ctx: Ctx = Depends(require(Permission.customers_read))) -> list[CustomerRow]:
    return [views.customer_row(r) for r in views.load_portfolio(ctx.db, ctx.organization_id).customer_rows()]


@router.post("", status_code=201)
def create_customer(body: CustomerIn, ctx: Ctx = Depends(require(Permission.customers_write))) -> CustomerOut:
    values = _values(body.model_dump())
    _refuse_duplicate(ctx, values["tax_id_index"])
    customer = Customer(**values, organization_id=ctx.organization_id, number=next_number(ctx.db, ctx.organization_id, "customer"))
    ctx.db.add(customer)
    ctx.db.flush()
    record(ctx, "customer.create", "customer", customer.id)
    return views.customer(customer)


@router.get("/{customer_id}")
def get_customer(customer_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.customers_read))) -> CustomerDetail:
    get_or_404(ctx, Customer, customer_id)
    m = views.load(ctx.db, ctx.organization_id)
    return views.customer_detail(m.portfolio.customer_detail(customer_id), m)


@router.patch("/{customer_id}")
def update_customer(customer_id: uuid.UUID, body: CustomerUpdate, ctx: Ctx = Depends(require(Permission.customers_write))) -> CustomerOut:
    customer = get_or_404(ctx, Customer, customer_id)
    data = changes(body)
    for required in ("kind", "name", "phone", "preferred_language", "preferred_channel", "status"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    values = _values(data)
    if "tax_id_index" in values:
        _refuse_duplicate(ctx, values["tax_id_index"], except_id=customer.id)
    changed = [f for f in apply(customer, values) if f != "tax_id_index"]
    if changed:
        record(ctx, "customer.update", "customer", customer.id, changed)
    return views.customer(customer)


@router.delete("/{customer_id}", status_code=204)
def delete_customer(customer_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.customers_write))) -> None:
    """Only a customer without agreements, issues, payment requests or sent messages.

    Their ownerships go with them, as a property's do: the properties stay, without this owner.
    """
    delete_unused(ctx, get_or_404(ctx, Customer, customer_id), "customer", along=((Ownership.customer_id, "ownership"),))


@router.post("/{customer_id}/reveal-tax-id")
def reveal_tax_id(customer_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.identifiers_reveal))) -> TaxIdOut:
    """The full ID number. Every reveal is written to the audit log (docs/SECURITY.md §1)."""
    customer = get_or_404(ctx, Customer, customer_id)
    record(ctx, "customer.reveal_tax_id", "customer", customer.id)
    return TaxIdOut(tax_id=customer.tax_id)
