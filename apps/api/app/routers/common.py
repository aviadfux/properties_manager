"""Shared by the routers: find a row or 404, apply a partial update, write the audit log."""

import uuid
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel

from app import audit
from app.auth.deps import Ctx


def get_or_404[T](ctx: Ctx, model: type[T], row_id: uuid.UUID, code: str = "not_found", status: int = 404) -> T:
    # No organization filter needed: row-level security hides other organizations' rows, so they are "not found".
    row = ctx.db.get(model, row_id)
    if row is None:
        raise HTTPException(status, code)
    return row


def changes(body: BaseModel) -> dict[str, Any]:
    """Only the fields the request actually sent (a PATCH may send a few)."""
    return {name: getattr(body, name) for name in body.model_fields_set}


def apply(row: Any, values: dict[str, Any]) -> list[str]:
    """Sets the values that differ; returns the names of the fields that changed."""
    changed = []
    for name, value in values.items():
        if getattr(row, name) != value:
            setattr(row, name, value)
            changed.append(name)
    return sorted(changed)


def record(ctx: Ctx, action: str, entity_type: str, entity_id: uuid.UUID, fields: list[str] | None = None) -> None:
    """The audit log gets which fields changed, never their values (they may be personal data)."""
    audit.record(
        ctx.db,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        detail={"fields": fields} if fields else None,
    )
