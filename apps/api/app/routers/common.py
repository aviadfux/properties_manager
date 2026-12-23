"""Shared by the routers: find a row or 404, apply a partial update, write the audit log."""

import uuid
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app import audit
from app.auth.deps import Ctx
from app.db.base import Base
from app.db.models import ActorType, Issue, IssueEvent

# Who reported an issue, or acted in it, is kept by type and id, without a foreign key.
_ACTORS = {"customers": ActorType.customer, "tenants": ActorType.tenant}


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


def used_by(ctx: Ctx, table: str, row_id: uuid.UUID, ignore: frozenset[str] = frozenset()) -> list[str]:
    """The tables with rows that still point to this one (empty: nothing uses it).

    Read from the foreign keys themselves, so a table added later is counted without changing this;
    and an issue reported by (or with notes from) a customer or tenant counts as using them.
    """
    found = []
    for other in Base.metadata.sorted_tables:
        if other.name in ignore:
            continue
        for fk in other.foreign_key_constraints:
            if fk.referred_table.name != table:
                continue
            column = next(c for c in fk.columns if c.name != "organization_id")
            if ctx.db.scalar(select(column).where(column == row_id).limit(1)) is not None:
                found.append(other.name)
                break
    if table in _ACTORS and "issues" not in found:
        kind = _ACTORS[table]
        reported = select(Issue.id).where(Issue.reporter_type == kind, Issue.reporter_id == row_id).limit(1)
        acted = select(IssueEvent.id).where(IssueEvent.actor_type == kind, IssueEvent.actor_id == row_id).limit(1)
        if ctx.db.scalar(reported) is not None or ctx.db.scalar(acted) is not None:
            found.append("issues")
    return found


def delete_unused(
    ctx: Ctx,
    row: Any,
    entity_type: str,
    ignore: frozenset[str] = frozenset(),
    along: tuple[tuple[Any, str | None], ...] = (),
) -> None:
    """Deletes a record only when nothing points to it; otherwise 409 with what still uses it.

    For records made by mistake. A record with history (leases, issues, payments…) stays: a customer
    is made inactive, a lease or an ownership ends by its date. The audit log keeps that it was deleted.

    `along`: (column, audit entity type) of rows that say nothing without this record, so they are
    deleted with it rather than blocking it (a property's or customer's ownerships, an agreement's
    property list). With an entity type, each one's deletion is written to the audit log too.
    """
    blocking = used_by(ctx, row.__tablename__, row.id, ignore | {column.class_.__tablename__ for column, _ in along})
    if blocking:
        raise HTTPException(409, {"code": "in_use", "used_by": blocking})
    for column, kind in along:
        for other in ctx.db.scalars(select(column.class_).where(column == row.id)):
            ctx.db.delete(other)
            if kind:
                record(ctx, f"{kind}.delete", kind, other.id)
    ctx.db.flush()
    ctx.db.delete(row)
    ctx.db.flush()
    record(ctx, f"{entity_type}.delete", entity_type, row.id)
