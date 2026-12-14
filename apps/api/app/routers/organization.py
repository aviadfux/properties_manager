"""The company's own details, printed on documents and messages ({{company.*}}).

Every member may read them (they appear on every form); only the Managing Director changes them.
"""

from fastapi import APIRouter, Depends, HTTPException

from app import views
from app.auth.deps import Ctx, current_ctx, require
from app.db.models import Organization
from app.permissions import Permission
from app.routers.common import apply, changes, record
from app.schemas import OrganizationOut, OrganizationUpdate

router = APIRouter(prefix="/api/organization", tags=["organization"])


@router.get("")
def get_organization(ctx: Ctx = Depends(current_ctx)) -> OrganizationOut:
    return views.organization(ctx.db.get(Organization, ctx.organization_id))


@router.patch("")
def update_organization(body: OrganizationUpdate, ctx: Ctx = Depends(require(Permission.settings_write))) -> OrganizationOut:
    org = ctx.db.get(Organization, ctx.organization_id)
    data = changes(body)
    for required in ("name", "default_language", "vat_mode", "vat_rate"):
        if required in data and data[required] is None:
            raise HTTPException(422, f"{required}_required")
    if data.get("email"):
        data["email"] = data["email"].lower()
    # An empty value removes the detail.
    data = {k: (None if v == "" else v) for k, v in data.items()}
    changed = apply(org, data)
    if changed:
        record(ctx, "organization.update", "organization", org.id, changed)
    return views.organization(org)
