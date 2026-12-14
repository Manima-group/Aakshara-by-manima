"""/api/v1/inbox — a member sees only items addressed to one of their roles or to them personally."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from ...core.access import SELF_SERVICE_ROLES, Ctx, authenticated
from ...core.errors import Conflict, Forbidden, NotFound
from ...core.text import clean_plain
from .models import WorkItem

router = APIRouter(prefix="/api/v1/inbox", tags=["inbox"])


def _staff(ctx: Ctx) -> list[str]:
    p = ctx.principal
    if p.tenant_id is None:
        raise Forbidden("Institution session required", code="tenant_required")
    roles = [r for r in p.roles if r not in SELF_SERVICE_ROLES]
    if not roles:
        raise Forbidden("Staff access required", code="permission_denied")
    return roles


def _mine(ctx: Ctx, roles: list[str]):
    return or_(WorkItem.assignee_role.in_(roles), WorkItem.assignee_user_id == ctx.user_id)


def _out(w: WorkItem) -> dict:
    return {"id": str(w.id), "kind": w.kind, "title": w.title, "detail": w.detail, "assignee_role": w.assignee_role,
            "status": w.status, "amount_minor": w.amount_minor, "currency": w.currency, "source_topic": w.source_topic,
            "payload": w.payload, "created_at": w.created_at.isoformat() if w.created_at else None,
            "closed_at": w.closed_at.isoformat() if w.closed_at else None, "resolution": w.resolution}


@router.get("")
def list_items(status: str = "open", ctx: Ctx = authenticated()):
    roles = _staff(ctx)
    q = select(WorkItem).where(_mine(ctx, roles))
    if status in ("open", "done", "dismissed"):
        q = q.where(WorkItem.status == status)
    items = [_out(w) for w in ctx.db.scalars(q.order_by(WorkItem.created_at.desc()).limit(200))]
    return {"items": items, "total": len(items), "next_cursor": None}


class CloseIn(BaseModel):
    status: str = Field(pattern="^(done|dismissed)$")
    resolution: str = Field(min_length=3, max_length=1000)


@router.post("/{item_id}/close")
def close_item(item_id: uuid.UUID, body: CloseIn, ctx: Ctx = authenticated()):
    roles = _staff(ctx)
    w = ctx.db.scalar(select(WorkItem).where(WorkItem.id == item_id, _mine(ctx, roles)).with_for_update())
    if w is None:
        raise NotFound("Item not found")
    if w.status != "open":
        raise Conflict("Item already closed", code="already_closed")
    w.status, w.resolution = body.status, clean_plain(body.resolution)
    w.closed_by, w.closed_at = ctx.user_id, datetime.now(UTC)
    ctx.audit("inbox.item_closed", "work_item", w.id, after={"status": w.status, "kind": w.kind}, reason=w.resolution)
    return _out(w)
