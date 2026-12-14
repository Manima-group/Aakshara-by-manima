"""Messaging provider delivery callbacks (SEC-19): HMAC over the raw body is verified before any write;
events are deduplicated per (tenant, provider, account_ref, event_id)."""
from __future__ import annotations

import hmac
import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ...core.access import Ctx, webhook
from ...core.errors import NotFound, ProviderUnavailable, Unauthenticated, Unprocessable
from ...db import apply_context
from ..entitlements.models import ProviderReadiness
from . import service as svc
from .models import MessageDelivery, MessagingCallbackEvent

router = APIRouter(tags=["webhooks"])


def _now() -> datetime:
    return datetime.now(UTC)


@router.post("/api/v1/webhooks/messaging/{provider}/{account_ref}")
async def messaging_callback(provider: str, account_ref: str, request: Request, ctx: Ctx = webhook("messaging")):
    raw = await request.body()
    if provider not in ("email", "sms", "whatsapp"):
        raise NotFound("Unknown provider")
    # Resolve the account (read-only) under platform context; no writes before signature verification.
    apply_context(ctx.db, platform=True)
    pr = ctx.db.scalar(select(ProviderReadiness).where(ProviderReadiness.provider == provider,
                                                       ProviderReadiness.account_ref == account_ref))
    if pr is None:
        apply_context(ctx.db)
        raise NotFound("Unknown account")
    tenant_id, state = pr.tenant_id, pr.state
    apply_context(ctx.db)
    if state != "sandbox":
        raise ProviderUnavailable("Provider callbacks are not configured", code="provider_not_ready")
    sig = request.headers.get("x-aakshara-signature", "")
    if not hmac.compare_digest(sig, svc.sign(provider, account_ref, raw)):
        raise Unauthenticated("Invalid signature", code="invalid_signature")
    try:
        payload = json.loads(raw)
        event_id = str(payload["event_id"])[:120]
        pmid = str(payload["provider_message_id"])[:120]
        new_status = str(payload["status"])
    except (ValueError, KeyError, TypeError) as exc:
        raise Unprocessable("Malformed callback", code="callback_malformed") from exc
    apply_context(ctx.db, tenant_id=tenant_id)
    ins = ctx.db.execute(insert(MessagingCallbackEvent).values(
        id=uuid.uuid4(), tenant_id=tenant_id, provider=provider, account_ref=account_ref, event_id=event_id,
        payload={"provider_message_id": pmid, "status": new_status}, created_at=_now())
        .on_conflict_do_nothing(index_elements=["tenant_id", "provider", "account_ref", "event_id"]).returning(
            MessagingCallbackEvent.id))
    if ins.first() is None:
        return {"ok": True, "duplicate": True}
    d = ctx.db.scalar(select(MessageDelivery).where(MessageDelivery.provider_message_id == pmid).with_for_update())
    applied = False
    if d is not None and new_status in svc.CALLBACK_TRANSITIONS.get(d.status, set()):
        d.status = new_status
        applied = True
    return {"ok": True, "duplicate": False, "applied": applied}
