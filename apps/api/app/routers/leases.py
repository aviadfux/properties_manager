"""Leases: which tenant rents which property, from when to when, for how much (agorot)."""

import uuid

from fastapi import APIRouter, Depends, HTTPException

from app.auth.deps import Ctx, require
from app.db.models import Lease, Property, Tenant
from app.permissions import Permission
from app.routers.common import apply, changes, delete_unused, get_or_404, record
from app.schemas import LeaseIn, LeaseOut, LeaseUpdate

router = APIRouter(prefix="/api/leases", tags=["leases"])


@router.post("", status_code=201)
def create_lease(body: LeaseIn, ctx: Ctx = Depends(require(Permission.leases_write))) -> LeaseOut:
    get_or_404(ctx, Property, body.property_id, "unknown_property", 422)
    get_or_404(ctx, Tenant, body.tenant_id, "unknown_tenant", 422)
    lease = Lease(**body.model_dump(), organization_id=ctx.organization_id, currency="ILS")
    ctx.db.add(lease)
    ctx.db.flush()
    record(ctx, "lease.create", "lease", lease.id)
    return LeaseOut.model_validate(lease)


@router.patch("/{lease_id}")
def update_lease(lease_id: uuid.UUID, body: LeaseUpdate, ctx: Ctx = Depends(require(Permission.leases_write))) -> LeaseOut:
    lease = get_or_404(ctx, Lease, lease_id)
    data = changes(body)
    for required in ("start_date", "end_date", "monthly_rent_minor"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    if data.get("end_date", lease.end_date) < data.get("start_date", lease.start_date):
        raise HTTPException(422, "end_before_start")
    changed = apply(lease, data)
    if changed:
        record(ctx, "lease.update", "lease", lease.id, changed)
    return LeaseOut.model_validate(lease)


@router.delete("/{lease_id}", status_code=204)
def delete_lease(lease_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.leases_write))) -> None:
    """A lease entered by mistake. A lease that really ended keeps its end date instead."""
    delete_unused(ctx, get_or_404(ctx, Lease, lease_id), "lease")
