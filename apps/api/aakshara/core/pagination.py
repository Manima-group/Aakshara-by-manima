"""Cursor/limit pagination with stable sort and allowlisted sort fields (SEC-06)."""
from __future__ import annotations

import base64

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from .errors import Unprocessable


def _dec(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return max(0, int(base64.urlsafe_b64decode(cursor + "==").decode()))
    except ValueError as exc:
        raise Unprocessable("Invalid cursor", code="invalid_cursor") from exc


def _enc(n: int) -> str:
    return base64.urlsafe_b64encode(str(n).encode()).decode().rstrip("=")


def paginate(db: Session, stmt: Select, *, cursor: str | None, limit: int, sort: str | None,
             allowed: dict, default: str, tiebreak) -> dict:
    limit = max(1, min(limit, 200))
    key = sort or default
    desc = key.startswith("-")
    col = allowed.get(key.lstrip("-"))
    if col is None:
        raise Unprocessable("Sort field not allowed", code="sort_not_allowed", details={"allowed": sorted(allowed)})
    off = _dec(cursor)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.execute(stmt.order_by(col.desc() if desc else col.asc(), tiebreak).offset(off).limit(limit)).all()
    nxt = _enc(off + limit) if off + limit < total else None
    return {"rows": rows, "next_cursor": nxt, "total": total}
