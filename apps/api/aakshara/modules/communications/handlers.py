"""Outbox handlers for Aakshara Connect. ``connect.notify`` is the cross-module entry point."""
from __future__ import annotations

import uuid

from ...core.outbox import handler
from . import service as svc


@handler("connect.notify")
def on_notify(db, tenant_id: uuid.UUID, payload: dict) -> None:
    svc.send_notification(db, tenant_id, event=payload["event"], recipient_type=payload["recipient_type"],
                          recipient_id=uuid.UUID(str(payload["recipient_id"])), channel=payload["channel"],
                          template_key=payload["template_key"], data=payload.get("data") or {},
                          purpose=payload.get("purpose", "transactional"), dedupe_key=payload.get("dedupe_key"))


@handler("connect.deliver")
def on_deliver(db, tenant_id: uuid.UUID, payload: dict) -> None:
    svc.deliver(db, tenant_id, uuid.UUID(payload["delivery_id"]))
