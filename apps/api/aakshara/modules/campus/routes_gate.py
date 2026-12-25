"""Gate, visitors and pickup verification (V4-15). Gate staff see only the minimum needed to decide."""
from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import campus_allowed, get_student, student_scope
from ...core.text import clean_plain
from ..students.models import AuthorizedPickup, Student
from .common import aware, get_or_404, now, sha
from .models import GateLog, StudentGatePass, VisitorPass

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
    reason = _pickup_reason(ctx, s, p, body.phone_last4, body.pass_code, institution_today())
    if reason:
        _log(ctx, "pickup_verify", s.id, "denied", reason)
        return {"allowed": False, "reason": reason, "action": "escalate_to_office"}
    _log(ctx, "pickup_verify", s.id, "allowed")
    return {"allowed": True, "student": f"{s.first_name} {s.last_name[:1]}".strip(),
            "pickup_name": p.full_name, "relation": p.relation}


def _pickup_reason(ctx: Ctx, s: Student, p: AuthorizedPickup, phone_last4: str | None, pass_code: str | None,
                   today: date) -> str | None:
    """Why this person may not take this child now, or None. Shared by pickup checks and student gate passes."""
    if p.revoked_at is not None:
        return "authorisation_revoked"
    if p.valid_to is not None and p.valid_to < today:
        return "authorisation_expired"
    if p.guardian_id is not None and not _guardian_link_current(ctx, p.guardian_id, s.id, today):
        return "guardian_link_inactive"  # e.g. custody restriction or an ended/unverified guardian link
    if not p.phone_last4 and not p.pass_code_hash:
        return "identity_unverifiable"  # nothing on file to check the person against
    if p.phone_last4 and not phone_last4:
        return "identity_unverified"  # the gate did not check identity: send to the office, never wave through
    if p.phone_last4 and p.phone_last4 != phone_last4:
        return "identity_mismatch"
    if p.pass_code_hash and (not pass_code or sha(pass_code) != p.pass_code_hash):
        return "pass_code_mismatch"
    return None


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


# ---------------------------------------------------------------- student gate passes (V4-15.02.02, D-GATEPASS-01)
GATE_PASS_EARLY = timedelta(minutes=30)
GATE_PASS_LATE = timedelta(hours=3)


class GatePassIn(BaseModel):
    student_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=300)
    leave_at: datetime
    return_by: datetime | None = None
    pickup_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _range(self):
        if self.return_by is not None and aware(self.return_by) <= aware(self.leave_at):
            raise ValueError("return_by must be after leave_at")
        return self


class DecideIn(BaseModel):
    decision: str = Field(pattern=r"^(approve|reject)$")
    note: str | None = Field(default=None, max_length=300)


class ReleaseIn(BaseModel):
    phone_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    pass_code: str | None = Field(default=None, max_length=64)


def _gate_pass_out(ctx: Ctx, g: StudentGatePass, s: Student | None = None) -> dict:
    s = s or ctx.db.get(Student, g.student_id)
    p = ctx.db.get(AuthorizedPickup, g.pickup_id) if g.pickup_id else None
    return {"id": str(g.id), "student_id": str(g.student_id),
            "student": f"{s.first_name} {s.last_name[:1]}".strip() if s else None, "reason": g.reason,
            "leave_at": g.leave_at.isoformat(), "return_by": g.return_by.isoformat() if g.return_by else None,
            "pickup": {"id": str(p.id), "full_name": p.full_name, "relation": p.relation} if p else None,
            "status": g.status, "requested_by_me": g.requested_by == ctx.user_id,
            "decided_at": g.decided_at.isoformat() if g.decided_at else None, "decision_note": g.decision_note,
            "used_at": g.used_at.isoformat() if g.used_at else None}


def _visible_pass(ctx: Ctx, pass_id: uuid.UUID, lock: bool = False) -> tuple[StudentGatePass, Student]:
    q = select(StudentGatePass).where(StudentGatePass.id == pass_id, StudentGatePass.student_id.in_(student_scope(ctx)))
    g = ctx.db.scalar(q.with_for_update() if lock else q)
    if g is None:
        raise NotFound("Gate pass not found")
    return g, ctx.db.get(Student, g.student_id)


@router.post("/student-passes", status_code=201)
def request_gate_pass(body: GatePassIn, ctx: Ctx = access(GATE, "campus.gate.pass_request")):
    """A teacher or a guardian asks for a child to leave early. Nothing is allowed at the gate until approved."""
    s = get_student(ctx, body.student_id)  # guardians: own linked children only (SEC-09)
    if s.status != "active":
        raise Conflict("Only current students can have a gate pass", code="student_not_active")
    if body.pickup_id is not None:
        p = ctx.db.get(AuthorizedPickup, body.pickup_id)
        if p is None or p.student_id != s.id or p.revoked_at is not None:
            raise Unprocessable("Choose someone on this child's pickup list", code="pickup_not_authorised")
    elif not s.is_adult:
        raise Unprocessable("A child under 18 must leave with someone on the pickup list", code="pickup_required")
    g = StudentGatePass(student_id=s.id, campus_id=s.campus_id, reason=clean_plain(body.reason),
                        leave_at=aware(body.leave_at), return_by=aware(body.return_by) if body.return_by else None,
                        pickup_id=body.pickup_id, requested_by=ctx.user_id)
    ctx.db.add(g)
    ctx.db.flush()
    ctx.audit("gate.student_pass.requested", "student_gate_pass", g.id, after={"student_id": str(s.id)})
    return _gate_pass_out(ctx, g, s)


@router.get("/student-passes/pickup-options/{student_id}")
def gate_pass_pickup_options(student_id: uuid.UUID, ctx: Ctx = access(GATE, "campus.gate.pass_request")):
    """Who may collect this child today: names and relation only, for the person asking for a pass."""
    s = get_student(ctx, student_id)
    today = institution_today()
    rows = ctx.db.scalars(select(AuthorizedPickup).where(AuthorizedPickup.student_id == s.id,
                                                         AuthorizedPickup.revoked_at.is_(None)))
    return [{"id": str(p.id), "full_name": p.full_name, "relation": p.relation}
            for p in rows if p.valid_to is None or p.valid_to >= today]


@router.get("/student-passes")
def list_gate_passes(status: str | None = Query(default=None, pattern=r"^(requested|approved|rejected|cancelled|used)$"),
                     student_id: uuid.UUID | None = None,
                     ctx: Ctx = access(GATE, "campus.gate.pass_request")):
    q = select(StudentGatePass).where(StudentGatePass.student_id.in_(student_scope(ctx)))  # guardians: own children
    if status:
        q = q.where(StudentGatePass.status == status)
    if student_id:
        q = q.where(StudentGatePass.student_id == student_id)
    rows = ctx.db.scalars(q.order_by(StudentGatePass.leave_at.desc()).limit(200))
    return [_gate_pass_out(ctx, g) for g in rows]


@router.post("/student-passes/{pass_id}/decision")
def decide_gate_pass(pass_id: uuid.UUID, body: DecideIn, ctx: Ctx = access(GATE, "campus.gate.pass_approve")):
    g, s = _visible_pass(ctx, pass_id, lock=True)
    if g.status != "requested":
        raise Conflict("This gate pass was already decided", code="invalid_state")
    if g.requested_by == ctx.user_id:
        raise Forbidden("Someone else must approve a gate pass you asked for", code="separation_of_duties")
    if g.campus_id and not campus_allowed(ctx, g.campus_id):
        raise NotFound("Gate pass not found")
    g.status = "approved" if body.decision == "approve" else "rejected"
    g.decided_by, g.decided_at = ctx.user_id, now()
    g.decision_note = clean_plain(body.note) if body.note else None
    ctx.audit(f"gate.student_pass.{g.status}", "student_gate_pass", g.id, after={"note": g.decision_note})
    return _gate_pass_out(ctx, g, s)


@router.post("/student-passes/{pass_id}/cancel")
def cancel_gate_pass(pass_id: uuid.UUID, ctx: Ctx = access(GATE, "campus.gate.pass_request")):
    g, s = _visible_pass(ctx, pass_id, lock=True)
    if g.requested_by != ctx.user_id and not ctx.principal.has("campus.gate.pass_approve"):
        raise Forbidden("Only the person who asked, or an approver, can cancel", code="forbidden")
    if g.status not in ("requested", "approved"):
        raise Conflict("This gate pass can no longer be cancelled", code="invalid_state")
    g.status = "cancelled"
    ctx.audit("gate.student_pass.cancelled", "student_gate_pass", g.id)
    return _gate_pass_out(ctx, g, s)


@router.get("/students/{student_id}/passes-today")
def gate_passes_today(student_id: uuid.UUID, ctx: Ctx = access(GATE, "campus.gate.operate")):
    """What the gate needs to decide: approved passes for today, names and times only."""
    s = get_student(ctx, student_id)
    tz = ZoneInfo("Asia/Kolkata")
    start = datetime.combine(institution_today(), datetime.min.time(), tzinfo=tz)
    rows = ctx.db.scalars(select(StudentGatePass).where(
        StudentGatePass.student_id == s.id, StudentGatePass.status == "approved",
        StudentGatePass.leave_at >= start, StudentGatePass.leave_at < start + timedelta(days=1)))
    out = []
    for g in rows:
        full = _gate_pass_out(ctx, g, s)
        out.append({"id": full["id"], "leave_at": full["leave_at"], "return_by": full["return_by"], "pickup": full["pickup"]})
    return out


@router.post("/student-passes/{pass_id}/release")
def release_on_gate_pass(pass_id: uuid.UUID, body: ReleaseIn, ctx: Ctx = access(GATE, "campus.gate.operate")):
    """The gate lets the child go only on an approved pass, in its time window, at the child's own campus, with the
    named pickup person's identity checked against the current pickup list and guardian link. Otherwise: office."""
    g, s = _visible_pass(ctx, pass_id, lock=True)
    t = now()
    reason = None
    if g.status == "used":
        reason = "pass_already_used"
    elif g.status != "approved":
        reason = "pass_not_approved"
    elif not (g.leave_at - GATE_PASS_EARLY <= t <= g.leave_at + GATE_PASS_LATE):
        reason = "outside_pass_window"
    elif g.campus_id and not campus_allowed(ctx, g.campus_id):
        reason = "wrong_campus"
    elif s.status != "active":
        reason = "student_not_active"
    elif g.pickup_id is not None:
        reason = _pickup_reason(ctx, s, ctx.db.get(AuthorizedPickup, g.pickup_id), body.phone_last4, body.pass_code,
                                institution_today())
    elif not s.is_adult:
        reason = "pickup_required"
    if reason:
        _log(ctx, "gate_pass", s.id, "escalated", reason)
        return {"allowed": False, "reason": reason, "action": "escalate_to_office"}
    g.status, g.used_at, g.used_by_operator = "used", t, ctx.user_id
    _log(ctx, "gate_pass", s.id, "allowed")
    ctx.audit("gate.student_pass.used", "student_gate_pass", g.id)
    return {"allowed": True, "student": f"{s.first_name} {s.last_name[:1]}".strip(),
            "pickup_name": (ctx.db.get(AuthorizedPickup, g.pickup_id).full_name if g.pickup_id else None)}
