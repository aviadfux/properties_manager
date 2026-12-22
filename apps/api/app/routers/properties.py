import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app import views
from app.auth.deps import Ctx, require
from app.db.models import Ownership, Property
from app.numbering import next_number
from app.permissions import Permission
from app.routers.common import apply, changes, get_or_404, record, used_by
from app.schemas import PropertyDetail, PropertyIn, PropertyOut, PropertyRow, PropertyUpdate

router = APIRouter(prefix="/api/properties", tags=["properties"])


@router.get("")
def list_properties(ctx: Ctx = Depends(require(Permission.properties_read))) -> list[PropertyRow]:
    """Every property, parents before their parts, with owners, tenants and occupancy."""
    return [views.property_row(r) for r in views.load_portfolio(ctx.db, ctx.organization_id).property_list()]


@router.post("", status_code=201)
def create_property(body: PropertyIn, ctx: Ctx = Depends(require(Permission.properties_write))) -> PropertyOut:
    # A parent in another organization is invisible here, so it is reported as missing.
    if body.parent_id:
        get_or_404(ctx, Property, body.parent_id, "unknown_parent", 422)
    prop = Property(**body.model_dump(), organization_id=ctx.organization_id, number=next_number(ctx.db, ctx.organization_id, "property"))
    ctx.db.add(prop)
    ctx.db.flush()
    record(ctx, "property.create", "property", prop.id)
    return views.prop(prop)


@router.get("/{property_id}")
def get_property(property_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.properties_read))) -> PropertyDetail:
    get_or_404(ctx, Property, property_id)
    m = views.load(ctx.db, ctx.organization_id)
    return views.property_detail(m.portfolio.property_detail(property_id), m)


@router.patch("/{property_id}")
def update_property(property_id: uuid.UUID, body: PropertyUpdate, ctx: Ctx = Depends(require(Permission.properties_write))) -> PropertyOut:
    prop = get_or_404(ctx, Property, property_id)
    data = changes(body)
    for required in ("kind", "address", "city"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    if data.get("parent_id"):
        get_or_404(ctx, Property, data["parent_id"], "unknown_parent", 422)
        # Not inside itself: the new parent may not be the property or one of its parts.
        if data["parent_id"] in views.load_portfolio(ctx.db, ctx.organization_id).scope(prop.id):
            raise HTTPException(422, "parent_cycle")
    changed = apply(prop, data)
    if changed:
        record(ctx, "property.update", "property", prop.id, changed)
    return views.prop(prop)


@router.delete("/{property_id}", status_code=204)
def delete_property(property_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.properties_write))) -> None:
    """Only a property without parts, leases, issues, agreements or payment requests.

    Its ownerships go with it: without the property they say nothing.
    """
    prop = get_or_404(ctx, Property, property_id)
    blocking = used_by(ctx, "properties", prop.id, ignore=frozenset({"ownerships"}))
    if blocking:
        raise HTTPException(409, {"code": "in_use", "used_by": blocking})
    for ownership in ctx.db.scalars(select(Ownership).where(Ownership.property_id == prop.id)):
        ctx.db.delete(ownership)
        record(ctx, "ownership.delete", "ownership", ownership.id)
    ctx.db.flush()
    ctx.db.delete(prop)
    ctx.db.flush()
    record(ctx, "property.delete", "property", prop.id)
