"""Payment provider adapter boundary (Appendix A p11).

Capabilities: create_order, get_order, create_link, create_qr, refund, register_mandate,
revoke_mandate, schedule_debit, fetch_settlements, verify_event. Not every provider supports every
action; capability flags say which.

* SandboxProvider  - labelled simulator. Signature header
  `X-Aakshara-Signature: t=<unix>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>`, 300 s replay window.
* RazorpayProvider - contract per https://razorpay.com/docs/webhooks/validate-test/ :
  `X-Razorpay-Signature` = hex HMAC-SHA256 of the raw request body keyed by the webhook secret;
  `X-Razorpay-Event-Id` identifies the event for deduplication. Status: contract implemented,
  sandbox verification pending Manima-issued test credentials. No live calls are made by this code.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass

from ...config import get_settings

REPLAY_WINDOW_S = 300


@dataclass
class NormalizedEvent:
    event_id: str
    event_type: str
    provider_order_id: str | None
    provider_payment_id: str | None
    amount_minor: int | None
    currency: str | None
    status: str  # captured|failed|refunded|other
    raw: dict


class SignatureError(Exception):
    pass


def resolve_secret(provider: str, account_ref: str, secret_ref: str | None) -> bytes:
    """Secrets are referenced, never stored. env:NAME reads the environment (populated from the secret
    manager in deployed environments). Sandbox accounts without a ref derive a per-account test secret."""
    if secret_ref and secret_ref.startswith("env:"):
        val = os.environ.get(secret_ref[4:])
        if not val:
            raise SignatureError("secret not configured")
        return val.encode()
    if provider == "sandbox":
        if get_settings().env == "production":  # the simulator can never move a due in production
            raise SignatureError("sandbox provider disabled in production")
        return hmac.new(get_settings().secret_key.encode(), f"sandbox-webhook:{account_ref}".encode(), hashlib.sha256).digest()
    raise SignatureError("secret not configured")


class SandboxProvider:
    name = "sandbox"
    capabilities = {"create_order", "get_order", "create_link", "create_qr", "refund", "register_mandate",
                    "revoke_mandate", "schedule_debit", "fetch_settlements", "verify_event"}
    label = "SANDBOX SIMULATOR - no real money moves"

    def create_order(self, *, order_number: str, amount_minor: int, currency: str, channel: str) -> dict:
        base = get_settings().public_base_url
        return {"provider_order_id": order_number, "checkout_url": f"{base}/sandbox-checkout/{order_number}",
                "qr_payload": f"sandbox://pay/{order_number}" if channel == "qr" else None, "sandbox": True}

    def refund(self, *, provider_payment_id: str, amount_minor: int) -> dict:
        return {"provider_refund_id": f"sbx_rfnd_{uuid.uuid4().hex[:12]}", "status": "succeeded", "sandbox": True}

    def register_mandate(self, *, max_amount_minor: int, kind: str) -> dict:
        return {"provider_mandate_id": f"sbx_mdt_{uuid.uuid4().hex[:12]}", "status": "authorization_pending", "sandbox": True}

    @staticmethod
    def sign(secret: bytes, raw: bytes, ts: int | None = None) -> str:
        ts = ts or int(time.time())
        sig = hmac.new(secret, f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
        return f"t={ts},v1={sig}"

    def verify(self, secret: bytes, raw: bytes, headers) -> None:
        header = headers.get("x-aakshara-signature", "")
        parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
        try:
            ts = int(parts.get("t", ""))
        except ValueError as exc:
            raise SignatureError("malformed signature") from exc
        if abs(time.time() - ts) > REPLAY_WINDOW_S:
            raise SignatureError("timestamp outside replay window")
        expected = hmac.new(secret, f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, parts.get("v1", "")):
            raise SignatureError("signature mismatch")

    def normalize(self, raw: bytes, headers) -> NormalizedEvent:
        body = json.loads(raw)
        d = body.get("data") or {}
        status = {"payment.captured": "captured", "payment.failed": "failed", "refund.processed": "refunded"}.get(
            body.get("type", ""), "other")
        return NormalizedEvent(str(body["id"]), str(body.get("type", "")), d.get("order_ref"), d.get("payment_id"),
                               int(d["amount_minor"]) if d.get("amount_minor") is not None else None, d.get("currency"),
                               status, body)


class RazorpayProvider:
    name = "razorpay"
    capabilities = {"verify_event", "create_order", "refund", "fetch_settlements", "create_qr", "create_link"}
    label = "Razorpay (contract implemented; sandbox verification pending credentials)"

    def create_order(self, **kw) -> dict:  # pragma: no cover - requires credentials
        raise NotImplementedError("Razorpay order creation requires Manima-approved credentials")

    def refund(self, **kw) -> dict:  # pragma: no cover
        raise NotImplementedError("Razorpay refunds require Manima-approved credentials")

    def verify(self, secret: bytes, raw: bytes, headers) -> None:
        sig = headers.get("x-razorpay-signature", "")
        expected = hmac.new(secret, raw, hashlib.sha256).hexdigest()
        if not sig or not hmac.compare_digest(expected, sig):
            raise SignatureError("signature mismatch")

    def normalize(self, raw: bytes, headers) -> NormalizedEvent:
        body = json.loads(raw)
        ev_type = body.get("event", "")
        ent = ((body.get("payload") or {}).get("payment") or {}).get("entity") or {}
        event_id = headers.get("x-razorpay-event-id") or hashlib.sha256(raw).hexdigest()
        status = {"payment.captured": "captured", "payment.failed": "failed", "refund.processed": "refunded"}.get(ev_type, "other")
        return NormalizedEvent(event_id, ev_type, ent.get("order_id"), ent.get("id"),
                               int(ent["amount"]) if ent.get("amount") is not None else None,
                               ent.get("currency"), status, body)


PROVIDERS = {"sandbox": SandboxProvider(), "razorpay": RazorpayProvider()}


def get_provider(name: str):
    p = PROVIDERS.get(name)
    if p is None:
        raise SignatureError("unknown provider")
    return p
