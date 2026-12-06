"""Professionals (plumbers, electricians, contractors …), the regions they serve, and the cities in use."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select

from app import views
from app.auth.deps import Ctx, require
from app.db.models import IssueCategory, Professional, ProfessionalServiceArea, ServiceArea
from app.numbering import next_number
from app.permissions import Permission
from app.routers.common import apply, changes, get_or_404, record
from app.schemas import (
    ProfessionalDetail,
    ProfessionalIn,
    ProfessionalOut,
    ProfessionalRow,
    ProfessionalUpdate,
    ServiceAreaIn,
    ServiceAreaOut,
    ServiceAreaUpdate,
    TaxIdOut,
)
from app.security import crypto

router = APIRouter(prefix="/api", tags=["professionals"])

REQUIRED = ("kind", "name", "phone", "trades", "service_area_ids", "extra_cities", "active")


def _values(data: dict) -> dict:
    if "tax_id" in data:
        data["tax_id"], data["tax_id_index"] = crypto.tax_id_fields(data["tax_id"])
    if data.get("email"):
        data["email"] = data["email"].lower()
    if data.get("trades") is not None:
        data["trades"] = [str(t) for t in data["trades"]]
    return data


def _area_ids(ctx: Ctx, professional_id: uuid.UUID) -> list[uuid.UUID]:
    q = select(ProfessionalServiceArea.service_area_id).where(ProfessionalServiceArea.professional_id == professional_id)
    return list(ctx.db.scalars(q.order_by(ProfessionalServiceArea.created_at, ProfessionalServiceArea.id)))


def _set_areas(ctx: Ctx, professional_id: uuid.UUID, area_ids: list[uuid.UUID]) -> bool:
    """Replaces the regions a professional serves; True when they changed."""
    if area_ids == _area_ids(ctx, professional_id):
        return False
    for area_id in area_ids:
        get_or_404(ctx, ServiceArea, area_id, "unknown_service_area", 422)
    ctx.db.execute(delete(ProfessionalServiceArea).where(ProfessionalServiceArea.professional_id == professional_id))
    for area_id in area_ids:
        ctx.db.add(ProfessionalServiceArea(organization_id=ctx.organization_id, professional_id=professional_id, service_area_id=area_id))
    ctx.db.flush()
    return True


def _out(ctx: Ctx, pro: Professional) -> ProfessionalOut:
    return views.professional(pro, _area_ids(ctx, pro.id))


# ---------- professionals ----------


@router.get("/professionals")
def list_professionals(
    trade: IssueCategory | None = None, city: str | None = None, q: str | None = None, ctx: Ctx = Depends(require(Permission.professionals_read))
) -> list[ProfessionalRow]:
    m = views.load(ctx.db, ctx.organization_id)
    return [ProfessionalRow.model_validate(views.professional_row(r, m)) for r in m.professional_list(trade, city, q)]


@router.post("/professionals", status_code=201)
def create_professional(body: ProfessionalIn, ctx: Ctx = Depends(require(Permission.professionals_write))) -> ProfessionalOut:
    data = _values(body.model_dump())
    area_ids = data.pop("service_area_ids")
    pro = Professional(**data, organization_id=ctx.organization_id, number=next_number(ctx.db, ctx.organization_id, "professional"))
    ctx.db.add(pro)
    ctx.db.flush()
    _set_areas(ctx, pro.id, area_ids)
    record(ctx, "professional.create", "professional", pro.id)
    return _out(ctx, pro)


@router.get("/professionals/{professional_id}")
def get_professional(professional_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.professionals_read))) -> ProfessionalDetail:
    get_or_404(ctx, Professional, professional_id)
    m = views.load(ctx.db, ctx.organization_id)
    return views.professional_detail(m.professional_detail(professional_id), m)


@router.patch("/professionals/{professional_id}")
def update_professional(
    professional_id: uuid.UUID, body: ProfessionalUpdate, ctx: Ctx = Depends(require(Permission.professionals_write))
) -> ProfessionalOut:
    pro = get_or_404(ctx, Professional, professional_id)
    data = changes(body)
    for required in REQUIRED:
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    data = _values(data)
    areas_changed = "service_area_ids" in data and _set_areas(ctx, pro.id, data.pop("service_area_ids"))
    changed = [f for f in apply(pro, data) if f != "tax_id_index"] + (["service_area_ids"] if areas_changed else [])
    if changed:
        record(ctx, "professional.update", "professional", pro.id, sorted(changed))
    return _out(ctx, pro)


@router.post("/professionals/{professional_id}/reveal-tax-id")
def reveal_tax_id(professional_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.identifiers_reveal))) -> TaxIdOut:
    pro = get_or_404(ctx, Professional, professional_id)
    record(ctx, "professional.reveal_tax_id", "professional", pro.id)
    return TaxIdOut(tax_id=pro.tax_id)


# ---------- service areas and cities ----------


@router.get("/service-areas")
def list_service_areas(ctx: Ctx = Depends(require(Permission.professionals_read))) -> list[ServiceAreaOut]:
    return [views.service_area(a) for a in ctx.db.scalars(select(ServiceArea).order_by(ServiceArea.name))]


@router.post("/service-areas", status_code=201)
def create_service_area(body: ServiceAreaIn, ctx: Ctx = Depends(require(Permission.professionals_write))) -> ServiceAreaOut:
    area = ServiceArea(**body.model_dump(), organization_id=ctx.organization_id)
    ctx.db.add(area)
    ctx.db.flush()  # the same name twice: the unique constraint answers 409
    record(ctx, "service_area.create", "service_area", area.id)
    return views.service_area(area)


@router.patch("/service-areas/{area_id}")
def update_service_area(area_id: uuid.UUID, body: ServiceAreaUpdate, ctx: Ctx = Depends(require(Permission.professionals_write))) -> ServiceAreaOut:
    """Changing a region's cities changes the coverage of every professional who serves it."""
    area = get_or_404(ctx, ServiceArea, area_id)
    data = changes(body)
    for required in ("name", "cities"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    changed = apply(area, data)
    if changed:
        ctx.db.flush()
        record(ctx, "service_area.update", "service_area", area.id, changed)
    return views.service_area(area)


@router.get("/cities")
def list_cities(ctx: Ctx = Depends(require(Permission.professionals_read))) -> list[str]:
    """Every city on a property, in a service area or served by a professional."""
    return views.load(ctx.db, ctx.organization_id).cities()
