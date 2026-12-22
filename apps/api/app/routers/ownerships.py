"""Who owns which property, over time. Selling a property ends the ownership (end date); the row stays as history."""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.auth.deps import Ctx, require
from app.core.portfolio import FAR_FUTURE
from app.db.models import Customer, Ownership, Property
from app.permissions import Permission
from app.routers.common import apply, changes, delete_unused, get_or_404, record
from app.schemas import OwnershipIn, OwnershipOut, OwnershipUpdate

router = APIRouter(prefix="/api/ownerships", tags=["ownerships"])


def _check_shares(ctx: Ctx, property_id: uuid.UUID, share: Decimal, start: date, end: date | None, except_id: uuid.UUID | None = None) -> None:
    """The owners of a property never hold more than 100% at the same time."""
    others = ctx.db.scalars(
        select(Ownership).where(
            Ownership.property_id == property_id,
            Ownership.id != except_id,
            Ownership.start_date <= (end or FAR_FUTURE),
        )
    )
    overlapping = sum((o.share_percent for o in others if (o.end_date or FAR_FUTURE) >= start), Decimal(0))
    if overlapping + share > 100:
        raise HTTPException(422, "shares_over_100")


@router.post("", status_code=201)
def create_ownership(body: OwnershipIn, ctx: Ctx = Depends(require(Permission.properties_write))) -> OwnershipOut:
    get_or_404(ctx, Customer, body.customer_id, "unknown_customer", 422)
    get_or_404(ctx, Property, body.property_id, "unknown_property", 422)
    _check_shares(ctx, body.property_id, body.share_percent, body.start_date, body.end_date)
    ownership = Ownership(**body.model_dump(), organization_id=ctx.organization_id)
    ctx.db.add(ownership)
    ctx.db.flush()
    record(ctx, "ownership.create", "ownership", ownership.id)
    return OwnershipOut.model_validate(ownership)


@router.patch("/{ownership_id}")
def update_ownership(ownership_id: uuid.UUID, body: OwnershipUpdate, ctx: Ctx = Depends(require(Permission.properties_write))) -> OwnershipOut:
    ownership = get_or_404(ctx, Ownership, ownership_id)
    data = changes(body)
    if "share_percent" in data and data["share_percent"] is None:
        raise HTTPException(422, "share_percent_required")
    end = data.get("end_date", ownership.end_date)
    if end and end < ownership.start_date:
        raise HTTPException(422, "end_before_start")
    _check_shares(ctx, ownership.property_id, data.get("share_percent", ownership.share_percent), ownership.start_date, end, ownership.id)
    changed = apply(ownership, data)
    if changed:
        record(ctx, "ownership.update", "ownership", ownership.id, changed)
    return OwnershipOut.model_validate(ownership)


@router.delete("/{ownership_id}", status_code=204)
def delete_ownership(ownership_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.properties_write))) -> None:
    """An ownership entered by mistake. A sale ends the ownership by its end date instead."""
    delete_unused(ctx, get_or_404(ctx, Ownership, ownership_id), "ownership")
