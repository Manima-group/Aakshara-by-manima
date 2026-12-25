"""Attendance readers (V4-08.03.03): each biometric/RFID reader is registered by an attendance approver and gets
its own key, shown once. Readers post events to the device webhook with that key; the server stores only a SHA-256
of it, records which reader sent each event, and a revoked reader is refused. Staff upload stays as the manual
fallback when a reader is offline (V4-08.03.05)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, text

from ...core.access import Ctx, access, webhook
from ...core.audit import record
from ...core.errors import Conflict, Forbidden, NotFound, Unauthenticated, Unprocessable
from ...db import apply_context
from ..entitlements.resolver import resolve
from .ops_models import AttendanceDevice
from .routes_ops import FA, DeviceEventIn, import_device_events

router = APIRouter(tags=["attendance-devices"])
P = "/api/v1/academics/attendance/devices"


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _out(d: AttendanceDevice) -> dict:
    return {"id": str(d.id), "code": d.code, "name": d.name, "active": d.active,
            "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None,
            "revoked_at": d.revoked_at.isoformat() if d.revoked_at else None}


class DeviceIn(BaseModel):
    code: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    name: str = Field(min_length=1, max_length=120)


@router.post(P, status_code=201)
def register_device(body: DeviceIn, ctx: Ctx = access(FA, "academics.attendance.approve")):
    if ctx.db.scalar(select(AttendanceDevice.id).where(AttendanceDevice.code == body.code)):
        raise Conflict("A reader with this code is already registered", code="duplicate_device")
    secret = secrets.token_urlsafe(32)
    d = AttendanceDevice(tenant_id=ctx.tenant_id, code=body.code, name=body.name, key_hash=_hash(secret),
                         active=True, created_by=ctx.user_id)
    ctx.db.add(d)
    ctx.db.flush()
    ctx.audit("attendance.device_registered", "attendance_device", d.id, after={"code": d.code})
    # The key is returned only here; it cannot be read back later (register a new reader to replace it).
    return {**_out(d), "key": f"{d.id}.{secret}"}


@router.get(P)
def list_devices(ctx: Ctx = access(FA, "academics.attendance.approve")):
    rows = ctx.db.scalars(select(AttendanceDevice).order_by(AttendanceDevice.code)).all()
    return {"items": [_out(d) for d in rows]}


@router.post(P + "/{device_id}/revoke")
def revoke_device(device_id: uuid.UUID, ctx: Ctx = access(FA, "academics.attendance.approve")):
    d = ctx.db.get(AttendanceDevice, device_id)
    if d is None:
        raise NotFound("Reader not found")
    if d.active:
        d.active, d.revoked_at, d.revoked_by = False, datetime.now(UTC), ctx.user_id
        ctx.audit("attendance.device_revoked", "attendance_device", d.id, after={"code": d.code})
    return _out(d)


class DeviceEventsIn(BaseModel):
    events: list[DeviceEventIn] = Field(min_length=1, max_length=500)


def _refuse():
    return Unauthenticated("Reader key not accepted", code="device_unauthenticated")


@router.post("/api/v1/webhooks/attendance-devices")
async def device_webhook(request: Request, ctx: Ctx = webhook("attendance_device")):
    raw = await request.body()
    auth = request.headers.get("authorization", "")
    if len(raw) > 256 * 1024 or not auth.startswith("Device ") or "." not in auth:
        raise _refuse()
    ident, _, secret = auth[len("Device "):].strip().partition(".")
    try:
        did = uuid.UUID(ident)
    except ValueError:
        raise _refuse() from None
    # No tenant context yet: a narrow SECURITY DEFINER lookup returns the reader's tenant and key hash only.
    row = ctx.db.execute(text("SELECT tenant_id, code, key_hash, active FROM attendance_device_lookup(:d)"),
                         {"d": did}).first()
    if row is None or not hmac.compare_digest(row.key_hash, _hash(secret)):
        raise _refuse()
    apply_context(ctx.db, tenant_id=row.tenant_id)
    if not row.active:
        record(ctx.db, action="attendance.device_refused", target_type="attendance_device", target_id=did,
               outcome="denied", reason="revoked", request_id=ctx.request_id, ip=ctx.ip, tenant_id=row.tenant_id,
               actor_label=f"device:{row.code}")
        ctx.db.commit()
        raise Forbidden("This reader has been revoked", code="device_revoked")
    eff = resolve(ctx.db, row.tenant_id).get(FA)
    if eff is None or not eff.enabled:
        raise Forbidden("Attendance is not enabled for this institution", code="feature_not_enabled")
    try:
        body = DeviceEventsIn.model_validate_json(raw)
    except ValidationError:
        raise Unprocessable("Events are not in the expected format", code="invalid_events") from None
    shim = SimpleNamespace(db=ctx.db, tenant_id=row.tenant_id, user_id=None)
    out = import_device_events(shim, row.code, body.events)
    d = ctx.db.get(AttendanceDevice, did)
    d.last_seen_at = datetime.now(UTC)
    record(ctx.db, action="attendance.device_import", target_type="attendance_device", target_id=did,
           after={"device_id": row.code, "via": "device", **out}, request_id=ctx.request_id, ip=ctx.ip,
           tenant_id=row.tenant_id, actor_label=f"device:{row.code}")
    return out
