"""The organization's team: who issues can be assigned to."""

from fastapi import APIRouter, Depends

from app import views
from app.auth.deps import Ctx, require
from app.permissions import Permission
from app.schemas import UserOut

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("")
def list_users(ctx: Ctx = Depends(require(Permission.users_read))) -> list[UserOut]:
    return [views.user(u) for u in views.team(ctx.db, ctx.organization_id)]
