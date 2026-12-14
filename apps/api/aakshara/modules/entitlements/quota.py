"""Atomic quota reservation (V4-05, V3 p27): row-locked counter + deduplicated usage events."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ...core.errors import AppError
from .models import UsageCounter, UsageEvent
from .resolver import resolve


class QuotaExhausted(AppError):
    status, code = 429, "quota_exhausted"


def reserve(db: Session, tenant_id: uuid.UUID, feature_key: str, qty: int, dedupe_key: str) -> None:
    eff = resolve(db, tenant_id).get(feature_key)
    unit = feature_key
    ins = insert(UsageEvent).values(id=uuid.uuid4(), tenant_id=tenant_id, unit=unit, quantity=qty, dedupe_key=dedupe_key)
    res = db.execute(ins.on_conflict_do_nothing(index_elements=["tenant_id", "unit", "dedupe_key"]))
    if res.rowcount == 0:
        return  # duplicate usage event; already counted
    db.execute(insert(UsageCounter).values(id=uuid.uuid4(), tenant_id=tenant_id, unit=unit, period="current", used=0,
                                           reserved=0).on_conflict_do_nothing(index_elements=["tenant_id", "unit", "period"]))
    counter = db.scalar(select(UsageCounter).where(UsageCounter.tenant_id == tenant_id, UsageCounter.unit == unit,
                                                   UsageCounter.period == "current").with_for_update())
    limit = eff.quota if eff else None
    if limit is not None and counter.used + qty > limit:
        raise QuotaExhausted("Subscription limit reached for this feature", details={"feature": feature_key, "limit": limit,
                                                                                    "used": counter.used})
    counter.used += qty
