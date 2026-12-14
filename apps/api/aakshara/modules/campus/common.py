"""Shared helpers for campus routes."""
from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...core.access import Ctx
from ...core.errors import Conflict, NotFound
from ...core.scope import campus_allowed


def now() -> datetime:
    return datetime.now(UTC)


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def get_or_404(ctx: Ctx, model, oid: uuid.UUID, label: str, *, lock: bool = False):
    if lock:
        obj = ctx.db.scalar(select(model).where(model.id == oid).with_for_update())
    else:
        obj = ctx.db.get(model, oid)
    if obj is None:
        raise NotFound(f"{label} not found")
    campus_id = getattr(obj, "campus_id", None)
    if campus_id is not None and not campus_allowed(ctx, campus_id):
        raise NotFound(f"{label} not found")
    return obj


def insert_or_conflict(ctx: Ctx, obj, code: str, message: str):
    """Insert inside a savepoint so a unique/exclusion violation becomes a precise 409."""
    try:
        with ctx.db.begin_nested():
            ctx.db.add(obj)
            ctx.db.flush()
    except IntegrityError as exc:
        raise Conflict(message, code=code) from exc
    return obj


def sid(v) -> str | None:
    return str(v) if v is not None else None


def aware(dt: datetime) -> datetime:
    """Treat naive timestamps from devices as UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def staff_only(ctx: Ctx) -> None:
    """Operational lists (fleet, occupancy) are not for guardian/student self-service sessions.
    core.access.access(self_service_ok=False) is accepted but not enforced by core, so enforce it here."""
    from ...core.errors import Forbidden
    from ...registry.permissions import SELF_SERVICE_ROLES

    roles = set(ctx.principal.roles or [])
    if roles and roles <= SELF_SERVICE_ROLES:
        raise Forbidden("Not available in the self-service portal", code="self_service_forbidden")
