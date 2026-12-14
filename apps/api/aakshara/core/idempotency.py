"""Idempotency-Key handling (V4-29): same key + same payload returns stored result; different payload = 409."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select

from .access import Ctx
from .errors import Conflict, Unprocessable
from .models import IdempotencyRecord


def fingerprint(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def key_from(ctx: Ctx, required: bool = True) -> str | None:
    key = ctx.request.headers.get("idempotency-key")
    if not key:
        if required:
            raise Unprocessable("Idempotency-Key header is required", code="idempotency_key_required")
        return None
    if len(key) > 200 or not key.isascii():
        raise Unprocessable("Invalid Idempotency-Key", code="idempotency_key_invalid")
    return key


def lookup(ctx: Ctx, operation: str, key: str, payload) -> dict | None:
    fp = fingerprint(payload)
    rec = ctx.db.scalar(select(IdempotencyRecord).where(
        IdempotencyRecord.operation == operation, IdempotencyRecord.key == key))
    if rec is None:
        return None
    if rec.fingerprint != fp:
        raise Conflict("Idempotency-Key reused with a different request", code="idempotency_conflict")
    return rec.response


def store(ctx: Ctx, operation: str, key: str, payload, response: dict, status_code: int = 200) -> None:
    ctx.db.add(IdempotencyRecord(operation=operation, key=key, fingerprint=fingerprint(payload),
                                 response=response, status_code=status_code, actor_user_id=ctx.user_id,
                                 tenant_id=ctx.tenant_id))
    ctx.db.flush()
