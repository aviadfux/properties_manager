import uuid

from fastapi import APIRouter, Depends, HTTPException

from app import views
from app.auth.deps import Ctx, require
from app.db.models import Tenant
from app.numbering import next_number
from app.permissions import Permission
from app.routers.common import apply, changes, delete_unused, get_or_404, record
from app.schemas import TaxIdOut, TenantDetail, TenantIn, TenantOut, TenantRow, TenantUpdate
from app.security import crypto

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


def _values(data: dict) -> dict:
    if "tax_id" in data:
        data["tax_id"], data["tax_id_index"] = crypto.tax_id_fields(data["tax_id"])
    if data.get("email"):
        data["email"] = data["email"].lower()
    return data


@router.get("")
def list_tenants(ctx: Ctx = Depends(require(Permission.tenants_read))) -> list[TenantRow]:
    return [views.tenant_row(r) for r in views.load_portfolio(ctx.db, ctx.organization_id).tenant_rows()]


@router.post("", status_code=201)
def create_tenant(body: TenantIn, ctx: Ctx = Depends(require(Permission.tenants_write))) -> TenantOut:
    tenant = Tenant(**_values(body.model_dump()), organization_id=ctx.organization_id, number=next_number(ctx.db, ctx.organization_id, "tenant"))
    ctx.db.add(tenant)
    ctx.db.flush()
    record(ctx, "tenant.create", "tenant", tenant.id)
    return views.tenant(tenant)


@router.get("/{tenant_id}")
def get_tenant(tenant_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.tenants_read))) -> TenantDetail:
    get_or_404(ctx, Tenant, tenant_id)
    m = views.load(ctx.db, ctx.organization_id)
    return views.tenant_detail(m.portfolio.tenant_detail(tenant_id), m)


@router.patch("/{tenant_id}")
def update_tenant(tenant_id: uuid.UUID, body: TenantUpdate, ctx: Ctx = Depends(require(Permission.tenants_write))) -> TenantOut:
    tenant = get_or_404(ctx, Tenant, tenant_id)
    data = changes(body)
    for required in ("kind", "name", "phone", "preferred_language"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    changed = [f for f in apply(tenant, _values(data)) if f != "tax_id_index"]
    if changed:
        record(ctx, "tenant.update", "tenant", tenant.id, changed)
    return views.tenant(tenant)


@router.delete("/{tenant_id}", status_code=204)
def delete_tenant(tenant_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.tenants_write))) -> None:
    """Only a tenant without leases."""
    delete_unused(ctx, get_or_404(ctx, Tenant, tenant_id), "tenant")


@router.post("/{tenant_id}/reveal-tax-id")
def reveal_tax_id(tenant_id: uuid.UUID, ctx: Ctx = Depends(require(Permission.identifiers_reveal))) -> TaxIdOut:
    tenant = get_or_404(ctx, Tenant, tenant_id)
    record(ctx, "tenant.reveal_tax_id", "tenant", tenant.id)
    return TaxIdOut(tax_id=tenant.tax_id)
