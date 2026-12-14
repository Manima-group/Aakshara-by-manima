from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import WorkItem


def open_item(db: Session, tenant_id: uuid.UUID, *, topic: str, key: str, kind: str, title: str,
              role: str | None = None, user_id: uuid.UUID | None = None, detail: str | None = None,
              payload: dict | None = None, amount_minor: int | None = None, currency: str | None = None) -> WorkItem:
    """Idempotent on (topic, key): a redelivered outbox event never creates a second item."""
    existing = db.scalar(select(WorkItem).where(WorkItem.source_topic == topic, WorkItem.source_key == key))
    if existing is not None:
        return existing
    w = WorkItem(tenant_id=tenant_id, kind=kind, title=title[:300], detail=detail, assignee_role=role,
                 assignee_user_id=user_id, source_topic=topic, source_key=key, payload=payload or {},
                 amount_minor=amount_minor, currency=currency)
    db.add(w)
    db.flush()
    return w
