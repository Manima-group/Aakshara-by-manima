"""CCTV camera register and footage requests (gap build 2026-12-24, D-CCTV-01).

The app does not show live or recorded video: no camera stream URL or recorder password is stored. Video stays on
the institution's own recorder. What the app keeps:
- the camera register (where each camera is, which recorder channel, how long footage is kept, whether it works),
- append-only daily checks by gate or security staff,
- footage requests: who wants to see which cameras for which time and why. A different person with
  campus.cctv.approve must approve before anyone looks at footage on the recorder, and the outcome is recorded.
A live viewing integration needs a provider, credentials and Manima approval (blocked-on-manima list).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_, select

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import campus_allowed
from ...core.text import clean_plain
from ..identity.models import User
from .common import get_or_404, insert_or_conflict, now
from .models import Camera, CameraCheck, FootageRequest

router = APIRouter(prefix="/api/v1/campus/cctv", tags=["campus-cctv"])
FC = "campus.cctv"
AREAS = "^(gate|corridor|classroom|playground|parking|office|lab|hostel|other)$"


class CameraIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9/_-]{2,30}$")
    location: str = Field(min_length=2, max_length=200)
    campus_id: uuid.UUID | None = None
    area: str = Field(pattern=AREAS)
    recorder: str | None = Field(default=None, max_length=120)
    channel: int | None = Field(default=None, ge=1, le=256)
    retention_days: int = Field(default=30, ge=1, le=365)
    status: str = Field(default="working", pattern="^(working|faulty|offline|removed)$")


class CheckIn(BaseModel):
    status: str = Field(pattern="^(working|faulty|offline)$")
    note: str | None = Field(default=None, max_length=500)


class RequestIn(BaseModel):
    camera_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    from_at: datetime
    to_at: datetime
    purpose: str = Field(pattern="^(incident|safety|lost_property|complaint|police)$")
    reason: str = Field(min_length=10, max_length=1000)

    @model_validator(mode="after")
    def _range(self):
        if self.to_at <= self.from_at:
            raise ValueError("end time must be after start time")
        if self.to_at - self.from_at > timedelta(hours=24):
            raise ValueError("ask for at most 24 hours of footage at a time")
        return self


class DecideIn(BaseModel):
    approve: bool
    note: str = Field(min_length=3, max_length=500)


class CloseIn(BaseModel):
    outcome: str = Field(min_length=3, max_length=500)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _cam_out(c: Camera) -> dict:
    return {"id": str(c.id), "code": c.code, "location": c.location, "campus_id": str(c.campus_id) if c.campus_id else None,
            "area": c.area, "recorder": c.recorder, "channel": c.channel, "retention_days": c.retention_days,
            "status": c.status, "last_checked_at": c.last_checked_at.isoformat() if c.last_checked_at else None}


def _req_out(ctx: Ctx, r: FootageRequest) -> dict:
    cams = {c.id: c.code for c in ctx.db.scalars(select(Camera).where(Camera.id.in_([uuid.UUID(x) for x in r.camera_ids])))}
    by = ctx.db.get(User, r.created_by) if r.created_by else None
    dec = ctx.db.get(User, r.decided_by) if r.decided_by else None
    return {"id": str(r.id), "cameras": [cams.get(uuid.UUID(x), "?") for x in r.camera_ids], "camera_ids": r.camera_ids,
            "from_at": r.from_at.isoformat(), "to_at": r.to_at.isoformat(), "purpose": r.purpose, "reason": r.reason,
            "status": r.status, "requested_by": by.full_name if by else None, "mine": r.created_by == ctx.user_id,
            "decided_by": dec.full_name if dec else None, "decision_note": r.decision_note, "outcome": r.outcome,
            "requested_at": r.created_at.isoformat()}


def _visible(ctx: Ctx):
    q = select(Camera)
    if ctx.principal.campus_ids:
        q = q.where(or_(Camera.campus_id.is_(None), Camera.campus_id.in_(ctx.principal.campus_ids)))
    return q


@router.get("/cameras")
def cameras(ctx: Ctx = access(FC, "campus.cctv.read")):
    rows = [_cam_out(c) for c in ctx.db.scalars(_visible(ctx).order_by(Camera.code))]
    live = [r for r in rows if r["status"] != "removed"]
    stale = now() - timedelta(hours=36)
    return {"items": rows, "summary": {"cameras": len(live), "working": sum(r["status"] == "working" for r in live),
                                       "not_checked": sum(1 for r in live if not r["last_checked_at"] or
                                                          datetime.fromisoformat(r["last_checked_at"]) < stale)},
            "can_administer": ctx.principal.has("campus.cctv.administer"),
            "can_check": ctx.principal.has("campus.cctv.operate") or ctx.principal.has("campus.cctv.administer"),
            "can_approve": ctx.principal.has("campus.cctv.approve")}


@router.post("/cameras", status_code=201)
def add_camera(body: CameraIn, ctx: Ctx = access(FC, "campus.cctv.administer")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    c = Camera(tenant_id=ctx.tenant_id, code=body.code.upper(), location=clean_plain(body.location), campus_id=body.campus_id,
               area=body.area, recorder=clean_plain(body.recorder) if body.recorder else None, channel=body.channel,
               retention_days=body.retention_days, status=body.status, created_by=ctx.user_id)
    insert_or_conflict(ctx, c, "camera_exists", "A camera with this code already exists")
    ctx.audit("cctv.camera_added", "cctv_camera", c.id, after=_cam_out(c))
    return _cam_out(c)


@router.put("/cameras/{camera_id}")
def update_camera(camera_id: uuid.UUID, body: CameraIn, ctx: Ctx = access(FC, "campus.cctv.administer")):
    c = get_or_404(ctx, Camera, camera_id, "Camera")
    before = _cam_out(c)
    c.location, c.area, c.recorder = clean_plain(body.location), body.area, clean_plain(body.recorder) if body.recorder else None
    c.channel, c.retention_days, c.status, c.campus_id = body.channel, body.retention_days, body.status, body.campus_id
    ctx.audit("cctv.camera_updated", "cctv_camera", c.id, before=before, after=_cam_out(c))
    return _cam_out(c)


@router.post("/cameras/{camera_id}/checks", status_code=201)
def check_camera(camera_id: uuid.UUID, body: CheckIn, ctx: Ctx = access(FC, "campus.cctv.read")):
    if not (ctx.principal.has("campus.cctv.operate") or ctx.principal.has("campus.cctv.administer")):
        raise Forbidden("You cannot record camera checks", code="forbidden")
    c = get_or_404(ctx, Camera, camera_id, "Camera")
    if c.status == "removed":
        raise Conflict("This camera has been removed", code="camera_removed")
    if body.status != "working" and not body.note:
        raise Unprocessable("Say what is wrong", code="note_required")
    ctx.db.add(CameraCheck(tenant_id=ctx.tenant_id, camera_id=c.id, status=body.status,
                           note=clean_plain(body.note) if body.note else None, created_by=ctx.user_id))
    c.status, c.last_checked_at = body.status, now()
    ctx.audit("cctv.checked", "cctv_camera", c.id, after={"status": body.status})
    return _cam_out(c)


@router.get("/cameras/{camera_id}/checks")
def camera_checks(camera_id: uuid.UUID, ctx: Ctx = access(FC, "campus.cctv.read")):
    c = get_or_404(ctx, Camera, camera_id, "Camera")
    rows = ctx.db.scalars(select(CameraCheck).where(CameraCheck.camera_id == c.id).order_by(CameraCheck.created_at.desc()).limit(60))
    return {"camera": _cam_out(c), "items": [{"status": k.status, "note": k.note, "at": k.created_at.isoformat()} for k in rows]}


# ----------------------------------------------------------------------------------------- footage requests
@router.get("/footage-requests")
def footage_requests(status: str | None = None, ctx: Ctx = access(FC, "campus.cctv.read")):
    q = select(FootageRequest)
    if not (ctx.principal.has("campus.cctv.approve") or ctx.principal.has("campus.cctv.administer")):
        q = q.where(FootageRequest.created_by == ctx.user_id)  # others see only their own requests
    if status:
        q = q.where(FootageRequest.status == status)
    return {"items": [_req_out(ctx, r) for r in ctx.db.scalars(q.order_by(FootageRequest.created_at.desc()).limit(200))]}


@router.post("/footage-requests", status_code=201)
def request_footage(body: RequestIn, ctx: Ctx = access(FC, "campus.cctv.read")):
    if not (ctx.principal.has("campus.cctv.operate") or ctx.principal.has("campus.cctv.administer")):
        raise Forbidden("You cannot ask for footage", code="forbidden")
    cams = list(ctx.db.scalars(_visible(ctx).where(Camera.id.in_(body.camera_ids))))
    if len(cams) != len(set(body.camera_ids)):
        raise NotFound("Camera not found")
    start, end = _aware(body.from_at), _aware(body.to_at)
    if end > now() + timedelta(minutes=5):
        raise Unprocessable("Footage cannot be asked for a time that has not happened", code="future_footage")
    oldest = now() - timedelta(days=min(c.retention_days for c in cams))
    if start < oldest:
        raise Unprocessable("Footage that old is no longer kept on the recorder", code="beyond_retention",
                            details={"oldest": oldest.isoformat()})
    r = FootageRequest(tenant_id=ctx.tenant_id, camera_ids=[str(c.id) for c in cams], from_at=start, to_at=end,
                       purpose=body.purpose, reason=clean_plain(body.reason), created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("cctv.footage_requested", "cctv_footage_request", r.id,
              after={"cameras": [c.code for c in cams], "purpose": body.purpose})
    return _req_out(ctx, r)


@router.post("/footage-requests/{request_id}/decide")
def decide(request_id: uuid.UUID, body: DecideIn, ctx: Ctx = access(FC, "campus.cctv.approve")):
    r = ctx.db.scalar(select(FootageRequest).where(FootageRequest.id == request_id).with_for_update())
    if r is None:
        raise NotFound("Request not found")
    if r.status != "pending":
        raise Conflict("Already decided", code="invalid_state")
    if r.created_by == ctx.user_id:
        raise Forbidden("Someone else must approve your own request", code="second_person_required")
    r.status = "approved" if body.approve else "rejected"
    r.decided_by, r.decided_at, r.decision_note = ctx.user_id, now(), clean_plain(body.note)
    ctx.audit(f"cctv.footage_{r.status}", "cctv_footage_request", r.id, reason=r.decision_note)
    return _req_out(ctx, r)


@router.post("/footage-requests/{request_id}/close")
def close(request_id: uuid.UUID, body: CloseIn, ctx: Ctx = access(FC, "campus.cctv.read")):
    r = ctx.db.get(FootageRequest, request_id)
    if r is None or (r.created_by != ctx.user_id and not ctx.principal.has("campus.cctv.approve")):
        raise NotFound("Request not found")
    if r.status != "approved":
        raise Conflict("Only an approved request can be closed", code="invalid_state")
    r.status, r.outcome = "closed", clean_plain(body.outcome)
    ctx.audit("cctv.footage_closed", "cctv_footage_request", r.id, after={"outcome": r.outcome})
    return _req_out(ctx, r)
