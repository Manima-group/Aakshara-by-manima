from __future__ import annotations

import uuid
from contextlib import contextmanager

from sqlalchemy.orm import Session

from ..db import apply_context


@contextmanager
def as_tenant(db: Session, tenant_id: uuid.UUID):
    """Temporarily scope a platform transaction to one tenant (audited provisioning/probes only)."""
    prev = (db.info.get("tenant_id"), db.info.get("user_id"), db.info.get("platform"))
    apply_context(db, tenant_id=tenant_id, user_id=prev[1], platform=bool(prev[2]))
    try:
        yield db
    finally:
        apply_context(db, tenant_id=prev[0], user_id=prev[1], platform=bool(prev[2]))
