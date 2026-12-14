"""Transactional outbox (V4-26, V3 p11). Handlers are idempotent; dispatch happens after commit."""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..db import scoped_session
from .models import OutboxEvent

log = logging.getLogger("aakshara.outbox")
HANDLERS: dict[str, Callable[[Session, uuid.UUID, dict], None]] = {}
MAX_ATTEMPTS = 8


def handler(topic: str):
    def deco(fn):
        HANDLERS[topic] = fn
        return fn

    return deco


def emit(db: Session, topic: str, dedupe_key: str, payload: dict, tenant_id: uuid.UUID | None = None) -> None:
    """Insert in the caller's transaction; duplicates (same topic+key) are ignored."""
    tid = tenant_id or db.info.get("tenant_id")
    stmt = insert(OutboxEvent).values(id=uuid.uuid4(), tenant_id=tid, topic=topic, dedupe_key=dedupe_key,
                                      payload=payload, status="pending", attempts=0,
                                      available_at=datetime.now(UTC), created_at=datetime.now(UTC))
    if tid is None:
        db.execute(stmt)  # platform-level event (e.g. password reset); key is unique per call
    else:
        db.execute(stmt.on_conflict_do_nothing(index_elements=["tenant_id", "topic", "dedupe_key"]))


def pending_tenants() -> list[uuid.UUID]:
    # Uses a SECURITY DEFINER function so the runtime role can discover which tenants have work
    # without being able to read other tenants' payloads.
    with scoped_session() as db:
        return [r[0] for r in db.execute(text("SELECT tenant_id FROM outbox_pending_tenants()"))]


def dispatch_tenant(tenant_id: uuid.UUID | None, limit: int = 100) -> int:
    """tenant_id None = platform-level events (processed under platform context)."""
    done = 0
    plat = tenant_id is None
    with scoped_session(tenant_id=tenant_id, platform=plat) as db:
        ids = list(db.scalars(
            select(OutboxEvent.id).where(OutboxEvent.status == "pending", OutboxEvent.available_at <= datetime.now(UTC))
            .order_by(OutboxEvent.created_at).limit(limit).with_for_update(skip_locked=True)
        ))
    for eid in ids:
        with scoped_session(tenant_id=tenant_id, platform=plat) as db:
            ev = db.get(OutboxEvent, eid, with_for_update={"skip_locked": True})
            if ev is None or ev.status != "pending":
                continue
            fn = HANDLERS.get(ev.topic)
            try:
                if fn is None:
                    raise RuntimeError(f"no handler for {ev.topic}")
                db.info["outbox_key"] = ev.dedupe_key  # lets bridge handlers stay idempotent per event
                with db.begin_nested():
                    fn(db, tenant_id, ev.payload)
                ev.status = "done"
                ev.processed_at = datetime.now(UTC)
                done += 1
            except Exception as exc:  # retry with bounded exponential backoff, then dead-letter
                ev.attempts += 1
                ev.last_error = type(exc).__name__ + ": " + str(exc)[:500]
                if ev.attempts >= MAX_ATTEMPTS:
                    ev.status = "dead"
                else:
                    ev.available_at = datetime.now(UTC) + timedelta(seconds=min(3600, 2 ** ev.attempts))
                log.warning("outbox_failed topic=%s attempts=%s", ev.topic, ev.attempts)
    return done


def dispatch_all() -> int:
    return sum(dispatch_tenant(t) for t in pending_tenants())


def replay_dead(db: Session, event_id: uuid.UUID) -> None:
    ev = db.get(OutboxEvent, event_id)
    if ev and ev.status == "dead":
        ev.status, ev.attempts, ev.available_at = "pending", 0, datetime.now(UTC)
