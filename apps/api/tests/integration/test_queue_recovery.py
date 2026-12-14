"""T-12 (queue failure): a failing consumer retries with backoff, dead-letters, then an operator replays it once."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from aakshara.core import outbox
from aakshara.core.outbox import HANDLERS, MAX_ATTEMPTS, dispatch_tenant, emit, handler
from aakshara.db import scoped_session

from .w4_support import tenant_id

CALLS: list[str] = []
FAIL = {"on": True}


@handler("test.flaky")
def _flaky(db, tid, payload):
    if FAIL["on"]:
        raise ConnectionError("provider unavailable")
    CALLS.append(payload["k"])


def _make_due(owner_db, key):
    owner_db.execute(text("UPDATE outbox_event SET available_at = now() - interval '1 second' WHERE dedupe_key = :k"), {"k": key})
    owner_db.commit()


def test_retry_backoff_dead_letter_and_single_replay(login, owner_db):
    tid = tenant_id(owner_db, "school-a")
    key = f"flaky-{uuid.uuid4().hex[:8]}"
    with scoped_session(tenant_id=tid) as db:
        emit(db, "test.flaky", key, {"k": key})
    delays = []
    for _ in range(MAX_ATTEMPTS):
        dispatch_tenant(tid)
        row = owner_db.execute(text("SELECT status, attempts, available_at, last_error FROM outbox_event WHERE dedupe_key = :k"),
                               {"k": key}).one()
        owner_db.commit()
        if row.status == "dead":
            break
        delays.append((row.available_at - datetime.now(UTC)).total_seconds())
        _make_due(owner_db, key)
    assert row.status == "dead" and row.attempts == MAX_ATTEMPTS and row.last_error.startswith("ConnectionError")
    assert all(b > a for a, b in zip(delays, delays[1:], strict=False)), delays  # exponential backoff
    assert CALLS == []

    # Control Centre: operator sees the dead letter without payload, replays it once
    op = login("operator@manima.example", portal="platform")
    dead = op.get("/api/v1/platform/outbox/dead").json()["items"]
    ev = next(d for d in dead if d["topic"] == "test.flaky" and d["tenant_id"] == str(tid))
    assert "payload" not in ev and ev["error_class"] == "ConnectionError"
    assert login("support@manima.example", portal="platform").post(
        f"/api/v1/platform/outbox/{ev['id']}/replay", json={"tenant_id": str(tid), "reason": "provider back"}).status_code == 403
    assert login("owner@school-a.example").get("/api/v1/platform/outbox/dead").status_code in (401, 403)
    FAIL["on"] = False
    r = op.post(f"/api/v1/platform/outbox/{ev['id']}/replay", json={"tenant_id": str(tid), "reason": "Provider recovered"})
    assert r.status_code == 200, r.text
    again = op.post(f"/api/v1/platform/outbox/{ev['id']}/replay", json={"tenant_id": str(tid), "reason": "Provider recovered"})
    assert again.status_code == 409
    dispatch_tenant(tid)
    dispatch_tenant(tid)
    assert CALLS == [key]  # processed exactly once
    assert owner_db.execute(text("SELECT status FROM outbox_event WHERE dedupe_key = :k"), {"k": key}).scalar() == "done"
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'platform.outbox.replay' "
                                 "AND target_id = :i"), {"i": ev["id"]}).scalar() == 1
    HANDLERS.pop("test.flaky", None)
    assert outbox  # module imported for handler registry


def test_dispatch_skips_unavailable_events(owner_db):
    """Backoff is honoured: an event whose available_at is in the future is not picked up early."""
    tid = tenant_id(owner_db, "school-b")
    key = f"later-{uuid.uuid4().hex[:8]}"
    with scoped_session(tenant_id=tid) as db:
        emit(db, "identity.invitation", key, {"user_id": str(uuid.uuid4())})
    owner_db.execute(text("UPDATE outbox_event SET available_at = :t WHERE dedupe_key = :k"),
                     {"t": datetime.now(UTC) + timedelta(hours=1), "k": key})
    owner_db.commit()
    dispatch_tenant(tid)
    assert owner_db.execute(text("SELECT status FROM outbox_event WHERE dedupe_key = :k"), {"k": key}).scalar() == "pending"
