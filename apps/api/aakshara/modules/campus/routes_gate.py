"""Gate, visitors and pickup verification (V4-15). Gate staff see only the minimum needed to decide."""
from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, NotFound, Unprocessable
from ...core.scope import campus_allowed, get_student, student_scope
from ...core.text import clean_plain
from ..students.models import AuthorizedPickup, Student
from .common import aware, get_or_404, now, sha
from .models import GateLog, VisitorPass

router = APIRouter(prefix="/api/v1/campus/gate", tags=["campus-gate"])
GATE = "campus.gate"
VISITORS = "campus.visitors"


class PassIn(BaseModel):
    campus_id: uuid.UUID | None = None
    visitor_name: str = Field(min_length=2, max_length=200)
    purpose: str = Field(min_length=2, max_length=200)
    host_name: str | None = Field(default=None, max_length=200)
    id_evidence_last4: str | None = Field(default=None, pattern=r"^[0-9A-Za-z]{4}$")
    valid_from: datetime
    valid_to: datetime

    @model_validator(mode="after")
    def _range(self):
        if aware(self.valid_to) <= aware(self.valid_from):
            raise ValueError("valid_to must be after valid_from")
        return self


class TokenIn(BaseModel):
    token: str = Field(min_length=16, max_length=128)


class PickupVerifyIn(BaseModel):
    student_id: uuid.UUID
    pickup_id: uuid.UUID
    phone_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    pass_code: str | None = Field(default=None, max_length=64)


def _log(ctx: Ctx, kind: str, subject_id, outcome: str, reason: str | None = None) -> None:
    ctx.db.add(GateLog(kind=kind, subject_id=subject_id, outcome=outcome, reason=reason, operator_user_id=ctx.user_id))


@router.post("/visitor-passes", status_code=201)
def create_pass(body: PassIn, ctx: Ctx = access(VISITORS, "campus.gate.administer")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    token = secrets.token_urlsafe(24)
    vp = VisitorPass(campus_id=body.campus_id, visitor_name=clean_plain(body.visitor_name), purpose=clean_plain(body.purpose),
                     host_name=clean_plain(body.host_name) if body.host_name else None,
                     id_evidence_last4=body.id_evidence_last4, token_hash=sha(token),
                     valid_from=aware(body.valid_from), valid_to=aware(body.valid_to))
    ctx.db.add(vp)
    ctx.db.flush()
    ctx.audit("gate.visitor_pass.created", "visitor_pass", vp.id, after={"visitor": vp.visitor_name})
    # The QR token is returned exactly once; only its hash is stored.
    return {"id": str(vp.id), "qr_token": token, "valid_from": vp.valid_from.isoformat(),
            "valid_to": vp.valid_to.isoformat()}


@router.post("/visitor-passes/{pass_id}/revoke")
def revoke_pass(pass_id: uuid.UUID, ctx: Ctx = access(VISITORS, "campus.gate.administer")):
    vp = get_or_404(ctx, VisitorPass, pass_id, "Visitor pass")
    vp.status = "revoked"
    ctx.audit("gate.visitor_pass.revoked", "visitor_pass", vp.id)
    return {"id": str(vp.id), "status": vp.status}


@router.post("/visitor-passes/check-in")
def check_in(body: TokenIn, ctx: Ctx = access(VISITORS, "campus.gate.operate")):
    vp = ctx.db.scalar(select(VisitorPass).where(VisitorPass.token_hash == sha(body.token)).with_for_update())
    t = now()
    if vp is None:
        _log(ctx, "visitor_in", None, "denied", "unknown_token")
        return {"allowed": False, "reason": "unknown_pass"}
    reason = None
    if vp.status != "approved":
        reason = f"pass_{vp.status}"
    elif not (vp.valid_from <= t <= vp.valid_to):
        reason = "outside_validity_window"
    elif vp.campus_id and not campus_allowed(ctx, vp.campus_id):
        reason = "wrong_campus"
    if reason:
        _log(ctx, "visitor_in", vp.id, "denied", reason)
        return {"allowed": False, "reason": reason}
    vp.status, vp.checked_in_at = "checked_in", t
    _log(ctx, "visitor_in", vp.id, "allowed")
    return {"allowed": True, "pass_id": str(vp.id), "visitor_name": vp.visitor_name, "purpose": vp.purpose,
            "host_name": vp.host_name}


@router.post("/visitor-passes/{pass_id}/check-out")
def check_out(pass_id: uuid.UUID, ctx: Ctx = access(VISITORS, "campus.gate.operate")):
    vp = get_or_404(ctx, VisitorPass, pass_id, "Visitor pass", lock=True)
    if vp.status != "checked_in":
        raise Conflict("Visitor is not checked in", code="not_checked_in")
    vp.status, vp.checked_out_at = "checked_out", now()
    _log(ctx, "visitor_out", vp.id, "allowed")
    return {"id": str(vp.id), "status": vp.status}


@router.get("/visitors/on-campus")
def on_campus(ctx: Ctx = access(VISITORS, "campus.gate.read")):
    rows = ctx.db.scalars(select(VisitorPass).where(VisitorPass.status == "checked_in").order_by(VisitorPass.checked_in_at))
    return [{"id": str(v.id), "visitor_name": v.visitor_name, "purpose": v.purpose,
             "checked_in_at": v.checked_in_at.isoformat() if v.checked_in_at else None}
            for v in rows if not v.campus_id or campus_allowed(ctx, v.campus_id)]


@router.post("/pickup/verify")
def verify_pickup(body: PickupVerifyIn, ctx: Ctx = access(GATE, "campus.gate.operate")):
    """Revoked or expired authorisations are never accepted. Response is deliberately minimal."""
    s = get_student(ctx, body.student_id)
    p = ctx.db.get(AuthorizedPickup, body.pickup_id)
    if p is None or p.student_id != s.id:
        _log(ctx, "pickup_verify", s.id, "denied", "not_authorised")
        return {"allowed": False, "reason": "not_authorised", "action": "escalate_to_office"}
    reason = None
    today = institution_today()
    if p.revoked_at is not None:
        reason = "authorisation_revoked"
    elif p.valid_to is not None and p.valid_to < today:
        reason = "authorisation_expired"
    elif p.guardian_id is not None and not _guardian_link_current(ctx, p.guardian_id, s.id, today):
        reason = "guardian_link_inactive"  # e.g. custody restriction or an ended/unverified guardian link
    elif not p.phone_last4 and not p.pass_code_hash:
        reason = "identity_unverifiable"  # nothing on file to check the person against
    elif p.phone_last4 and not body.phone_last4:
        reason = "identity_unverified"  # the gate did not check identity: send to the office, never wave through
    elif p.phone_last4 and p.phone_last4 != body.phone_last4:
        reason = "identity_mismatch"
    elif p.pass_code_hash and (not body.pass_code or sha(body.pass_code) != p.pass_code_hash):
        reason = "pass_code_mismatch"
    if reason:
        _log(ctx, "pickup_verify", s.id, "denied", reason)
        return {"allowed": False, "reason": reason, "action": "escalate_to_office"}
    _log(ctx, "pickup_verify", s.id, "allowed")
    return {"allowed": True, "student": f"{s.first_name} {s.last_name[:1]}".strip(),
            "pickup_name": p.full_name, "relation": p.relation}


def _guardian_link_current(ctx: Ctx, guardian_id, student_id, today) -> bool:
    from ..students.models import GuardianStudent
    link = ctx.db.scalar(select(GuardianStudent).where(GuardianStudent.guardian_id == guardian_id,
                                                       GuardianStudent.student_id == student_id))
    return bool(link and link.verified and link.can_view and (link.valid_from is None or link.valid_from <= today)
                and (link.valid_to is None or link.valid_to >= today))


@router.get("/students/{student_id}/pickups")
def gate_pickups(student_id: uuid.UUID, ctx: Ctx = access(GATE, "campus.gate.read")):
    """Currently valid pickup persons only (names + relation); no contact or address data."""
    s = get_student(ctx, student_id)
    today = institution_today()
    rows = ctx.db.scalars(select(AuthorizedPickup).where(AuthorizedPickup.student_id == s.id,
                                                         AuthorizedPickup.revoked_at.is_(None)))
    return {"student": f"{s.first_name} {s.last_name[:1]}".strip(),
            "pickups": [{"id": str(p.id), "full_name": p.full_name, "relation": p.relation}
                        for p in rows if p.valid_to is None or p.valid_to >= today]}


@router.get("/log")
def gate_log(limit: int = 100, ctx: Ctx = access(GATE, "campus.gate.administer")):
    if not 1 <= limit <= 500:
        raise Unprocessable("limit must be 1..500", code="invalid_limit")
    rows = list(ctx.db.scalars(select(GateLog).order_by(GateLog.created_at.desc()).limit(limit)))
    ids = {g.subject_id for g in rows if g.subject_id}
    visitors = {v.id: v.visitor_name for v in ctx.db.scalars(select(VisitorPass).where(VisitorPass.id.in_(ids)))}
    students = {s.id: f"{s.first_name} {s.last_name[:1]}".strip() for s in ctx.db.scalars(select(Student).where(Student.id.in_(ids)))}
    return [{"kind": g.kind, "subject_id": str(g.subject_id) if g.subject_id else None,
             "subject": visitors.get(g.subject_id) or students.get(g.subject_id), "outcome": g.outcome,
             "reason": g.reason, "at": g.created_at.isoformat()} for g in rows]


@router.get("/students")
def gate_student_search(q: str = Query(min_length=2, max_length=60), ctx: Ctx = access(GATE, "campus.gate.operate")):
    """Pickup desk lookup: first name + last initial and admission number only (minimum needed to decide)."""
    term = f"%{q.strip()[:60]}%"
    rows = ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx)), Student.status == "active",
                                                or_(Student.first_name.ilike(term), Student.last_name.ilike(term),
                                                    Student.admission_no.ilike(term)))
                          .order_by(Student.first_name).limit(10))
    return [{"id": str(s.id), "name": f"{s.first_name} {s.last_name[:1]}".strip(), "admission_no": s.admission_no}
            for s in rows]


@router.get("/visitor-passes")
def list_passes(on_date: date | None = None, ctx: Ctx = access(VISITORS, "campus.gate.administer")):
    """Passes valid on a day (default today), for the front office."""
    d = on_date or institution_today()
    tz = ZoneInfo("Asia/Kolkata")  # institution day (all tenants are India-based in V4)
    start = datetime(d.year, d.month, d.day, tzinfo=tz)
    end = datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=tz)
    rows = ctx.db.scalars(select(VisitorPass).where(VisitorPass.valid_from <= end, VisitorPass.valid_to >= start)
                          .order_by(VisitorPass.valid_from))
    return [{"id": str(v.id), "visitor_name": v.visitor_name, "purpose": v.purpose, "host_name": v.host_name,
             "valid_from": v.valid_from.isoformat(), "valid_to": v.valid_to.isoformat(), "status": v.status,
             "checked_in_at": v.checked_in_at.isoformat() if v.checked_in_at else None}
            for v in rows if not v.campus_id or campus_allowed(ctx, v.campus_id)]
