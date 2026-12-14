"""Payment provider webhook (SEC-19). The RAW body is verified before any database write or queueing."""
from __future__ import annotations

from fastapi import APIRouter, Request

from ...core.access import Ctx, webhook
from . import ops

router = APIRouter(tags=["webhooks"])


@router.post("/api/v1/webhooks/payments/{provider}/{account_ref}")
async def payment_webhook(provider: str, account_ref: str, request: Request, ctx: Ctx = webhook("payments")):
    raw = await request.body()
    if len(raw) > 256 * 1024 or len(provider) > 30 or len(account_ref) > 80:
        raise ops.InvalidSignature("Signature verification failed")
    headers = {k.lower(): v for k, v in request.headers.items()}
    res = ops.ingest_provider_event(ctx.db, provider, account_ref, raw, headers)
    # Providers retry on non-2xx; duplicates and parked events are acknowledged (idempotent).
    return {"received": True, "status": res["status"]}
