"""Manima SaaS billing provider webhook (V4-05). Signature verified on the RAW body before any write.

Processed under platform context; idempotent on (provider, account, event id) and on provider payment id.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from sqlalchemy.dialects.postgresql import insert

from ...core.access import Ctx, webhook
from ...core.errors import AppError, NotFound, Unprocessable
from ...db import apply_context
from ..finance.ops import InvalidSignature
from ..finance.providers import SignatureError, get_provider, resolve_secret
from .models import SaasProviderEvent
from .service import apply_payment, get_invoice

router = APIRouter(tags=["webhooks"])
SAAS_ACCOUNT = "manima-saas"


@router.post("/api/v1/webhooks/saas-billing/{provider}")
async def saas_billing_webhook(provider: str, request: Request, ctx: Ctx = webhook("saas_billing")):
    raw = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    try:
        prov = get_provider(provider)
        prov.verify(resolve_secret(provider, SAAS_ACCOUNT, None if provider == "sandbox"
                                    else f"env:AAKSHARA_SAAS_{provider.upper()}_WEBHOOK_SECRET"), raw, headers)
        ev = prov.normalize(raw, headers)
    except (SignatureError, ValueError, KeyError, TypeError, AppError) as exc:
        raise InvalidSignature("Signature verification failed") from exc
    db = ctx.db
    apply_context(db, platform=True)
    new_id = db.execute(insert(SaasProviderEvent).values(
        id=uuid.uuid4(), created_at=datetime.now(UTC), provider=provider, provider_account=SAAS_ACCOUNT,
        event_id=ev.event_id[:120], event_type=ev.event_type[:80], payload=ev.raw, status="received",
    ).on_conflict_do_nothing(index_elements=["provider", "provider_account", "event_id"]).returning(SaasProviderEvent.id)).scalar()
    if new_id is None:
        return {"received": True, "status": "duplicate"}
    pe = db.get(SaasProviderEvent, new_id)
    if ev.status != "captured":
        pe.status = "ignored"
        return {"received": True, "status": pe.status}
    invoice_no = ((ev.raw.get("data") or {}).get("invoice_number")) or ev.provider_order_id
    try:
        with db.begin_nested():
            pay = apply_payment(db, invoice=get_invoice(db, str(invoice_no)), provider=provider, account=SAAS_ACCOUNT,
                                payment_id=str(ev.provider_payment_id), amount_minor=int(ev.amount_minor or 0),
                                currency=str(ev.currency))
        pe.status = "processed" if pay else "duplicate_payment"
    except (NotFound, Unprocessable) as exc:
        pe.status = "flagged"
        pe.payload = {**ev.raw, "_flag": getattr(exc, "code", "error")}
    return {"received": True, "status": pe.status}
