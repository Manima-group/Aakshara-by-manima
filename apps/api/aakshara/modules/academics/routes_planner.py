"""Lesson planner and QR self check-in for attendance (gap build 2026-12-24).

Lesson plans: a teacher drafts plans for sections they teach and submits them; a different person with
academics.lesson_plan.approve approves or returns them with a note (maker-checker).

QR check-in: a teacher opens a short window and shows a code that rotates every ROTATE_SECONDS. A student
scans it in the app and is marked present in that register. The code is an HMAC over the window and time step,
so it cannot be guessed, and an old photo stops working within two steps. A teacher's own mark is never
overwritten by a check-in, and a submitted register cannot be changed through QR (corrections only).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import campus_allowed, student_scope
from ...core.text import clean_plain
from ..students.models import Student
from .models import Enrollment, Section, Subject, TeachingAssignment
from .ops_models import AttendanceRecord, AttendanceSession, LessonPlan, QrAttendanceWindow
from .routes_ops import _editable, _event, _my_sections, _require_teaches, _section, _section_students

router = APIRouter(prefix="/api/v1/academics", tags=["academic-planner"])
FLP, FA = "academics.lesson_plan", "academics.attendance"
ROTATE_SECONDS = 20


def _now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------------------------- lesson plans
class PlanIn(BaseModel):
    section_id: uuid.UUID
    subject_id: uuid.UUID
    plan_date: date
    period: int = Field(default=0, ge=0, le=12)
    topic: str = Field(min_length=2, max_length=200)
    objectives: str = Field(min_length=2, max_length=4000)
    activities: str = Field(min_length=2, max_length=8000)
    resources: str | None = Field(default=None, max_length=4000)
    homework: str | None = Field(default=None, max_length=4000)


class PlanUpdate(PlanIn):
    version: int = Field(ge=1)


class ReviewIn(BaseModel):
    decision: str = Field(pattern="^(approve|return)$")
    note: str | None = Field(default=None, max_length=1000)


class DeliveredIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


def _plan_out(ctx: Ctx, p: LessonPlan, names: dict | None = None) -> dict:
    sec = ctx.db.get(Section, p.section_id)
    sub = ctx.db.get(Subject, p.subject_id)
    return {"id": str(p.id), "section_id": str(p.section_id), "section": sec.name if sec else None,
            "subject_id": str(p.subject_id), "subject": sub.name if sub else None, "plan_date": p.plan_date.isoformat(),
            "period": p.period, "topic": p.topic, "objectives": p.objectives, "activities": p.activities,
            "resources": p.resources, "homework": p.homework, "status": p.status, "version": p.version,
            "teacher_user_id": str(p.teacher_user_id), "teacher": (names or {}).get(p.teacher_user_id),
            "mine": p.teacher_user_id == ctx.user_id, "review_note": p.review_note,
            "reviewed_at": p.reviewed_at.isoformat() if p.reviewed_at else None, "delivered_note": p.delivered_note}


def _names(ctx: Ctx, ids) -> dict:
    from ..identity.models import User

    ids = {i for i in ids if i}
    return {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def _check_subject(ctx: Ctx, sec: Section, subject_id: uuid.UUID) -> None:
    if ctx.db.get(Subject, subject_id) is None:
        raise Unprocessable("Subject not found", code="subject_not_found")
    if ctx.principal.has("academics.lesson_plan.approve") or sec.class_teacher_user_id == ctx.user_id:
        return
    taught = ctx.db.scalar(select(TeachingAssignment.id).where(TeachingAssignment.section_id == sec.id,
                                                              TeachingAssignment.user_id == ctx.user_id,
                                                              TeachingAssignment.subject_id == subject_id))
    if taught is None:
        raise Forbidden("You do not teach this subject in this section", code="not_assigned")


def _own_plan(ctx: Ctx, plan_id: uuid.UUID) -> LessonPlan:
    p = ctx.db.get(LessonPlan, plan_id)
    if p is None or not _plan_visible(ctx, p):
        raise NotFound("Lesson plan not found")
    return p


def _plan_visible(ctx: Ctx, p: LessonPlan) -> bool:
    if p.teacher_user_id == ctx.user_id:
        return True
    sec = ctx.db.get(Section, p.section_id)
    return bool(sec and campus_allowed(ctx, sec.campus_id) and ctx.principal.has("academics.lesson_plan.approve"))


@router.get("/lesson-plans/sections")
def plan_sections(ctx: Ctx = access(FLP, "academics.lesson_plan.create")):
    """Classes the caller can plan for, with the subjects they teach there (this year first)."""
    return _my_sections(ctx)


@router.get("/lesson-plans")
def list_plans(section_id: uuid.UUID | None = None, status: str | None = None, start: date | None = None,
               end: date | None = None, mine: bool = False, ctx: Ctx = access(FLP, "academics.lesson_plan.read")):
    """Teachers see their own plans. Reviewers (academics.lesson_plan.approve) see plans in their campuses;
    with no filter they get the review queue first."""
    q = select(LessonPlan).join(Section, Section.id == LessonPlan.section_id)
    if mine or not ctx.principal.has("academics.lesson_plan.approve"):
        q = q.where(LessonPlan.teacher_user_id == ctx.user_id)
    elif ctx.principal.campus_ids:
        q = q.where(Section.campus_id.in_(ctx.principal.campus_ids))
    if section_id:
        q = q.where(LessonPlan.section_id == section_id)
    if status:
        q = q.where(LessonPlan.status == status)
    if start:
        q = q.where(LessonPlan.plan_date >= start)
    if end:
        q = q.where(LessonPlan.plan_date <= end)
    rows = list(ctx.db.scalars(q.order_by(LessonPlan.plan_date.desc(), LessonPlan.period).limit(300)))
    names = _names(ctx, [r.teacher_user_id for r in rows])
    return [_plan_out(ctx, r, names) for r in rows]


@router.post("/lesson-plans", status_code=201)
def create_plan(body: PlanIn, ctx: Ctx = access(FLP, "academics.lesson_plan.create")):
    sec = _section(ctx, body.section_id)
    _require_teaches(ctx, sec)
    _editable(ctx, sec)
    _check_subject(ctx, sec, body.subject_id)
    p = LessonPlan(tenant_id=ctx.tenant_id, section_id=sec.id, subject_id=body.subject_id, teacher_user_id=ctx.user_id,
                   plan_date=body.plan_date, period=body.period, topic=clean_plain(body.topic),
                   objectives=clean_plain(body.objectives), activities=clean_plain(body.activities),
                   resources=clean_plain(body.resources) if body.resources else None,
                   homework=clean_plain(body.homework) if body.homework else None, created_by=ctx.user_id)
    ctx.db.add(p)
    ctx.db.flush()
    ctx.audit("lesson_plan.created", "lesson_plan", p.id)
    return _plan_out(ctx, p)


@router.put("/lesson-plans/{plan_id}")
def update_plan(plan_id: uuid.UUID, body: PlanUpdate, ctx: Ctx = access(FLP, "academics.lesson_plan.create")):
    p = _own_plan(ctx, plan_id)
    if p.teacher_user_id != ctx.user_id:
        raise Forbidden("Only the author can edit a lesson plan", code="not_author")
    if p.status not in ("draft", "returned"):
        raise Conflict("Only draft or returned plans can be edited", code="plan_locked")
    if body.version != p.version:
        raise Conflict("This plan changed since you opened it", code="version_conflict", details={"version": p.version})
    sec = _section(ctx, body.section_id)
    _require_teaches(ctx, sec)
    _check_subject(ctx, sec, body.subject_id)
    p.section_id, p.subject_id, p.plan_date, p.period = sec.id, body.subject_id, body.plan_date, body.period
    p.topic, p.objectives, p.activities = clean_plain(body.topic), clean_plain(body.objectives), clean_plain(body.activities)
    p.resources = clean_plain(body.resources) if body.resources else None
    p.homework = clean_plain(body.homework) if body.homework else None
    p.version += 1
    ctx.audit("lesson_plan.updated", "lesson_plan", p.id)
    return _plan_out(ctx, p)


@router.post("/lesson-plans/{plan_id}/submit")
def submit_plan(plan_id: uuid.UUID, ctx: Ctx = access(FLP, "academics.lesson_plan.create")):
    p = _own_plan(ctx, plan_id)
    if p.teacher_user_id != ctx.user_id:
        raise Forbidden("Only the author can submit a lesson plan", code="not_author")
    if p.status not in ("draft", "returned"):
        raise Conflict("Plan is already submitted", code="plan_locked")
    p.status, p.version = "submitted", p.version + 1
    ctx.audit("lesson_plan.submitted", "lesson_plan", p.id)
    return _plan_out(ctx, p)


@router.post("/lesson-plans/{plan_id}/review")
def review_plan(plan_id: uuid.UUID, body: ReviewIn, ctx: Ctx = access(FLP, "academics.lesson_plan.approve")):
    p = _own_plan(ctx, plan_id)
    if p.teacher_user_id == ctx.user_id:
        raise Forbidden("A different person must review this plan", code="second_person_required")
    if p.status != "submitted":
        raise Conflict("Only submitted plans can be reviewed", code="plan_not_submitted")
    if body.decision == "return" and not (body.note and body.note.strip()):
        raise Unprocessable("Say what to change when returning a plan", code="note_required")
    before = p.status
    p.status = "approved" if body.decision == "approve" else "returned"
    p.reviewer_user_id, p.reviewed_at = ctx.user_id, _now()
    p.review_note = clean_plain(body.note) if body.note else None
    p.version += 1
    ctx.audit("lesson_plan.reviewed", "lesson_plan", p.id, before={"status": before}, after={"status": p.status})
    return _plan_out(ctx, p)


@router.post("/lesson-plans/{plan_id}/delivered")
def mark_delivered(plan_id: uuid.UUID, body: DeliveredIn, ctx: Ctx = access(FLP, "academics.lesson_plan.create")):
    p = _own_plan(ctx, plan_id)
    if p.teacher_user_id != ctx.user_id:
        raise Forbidden("Only the author can mark a lesson as taught", code="not_author")
    if p.status != "approved":
        raise Conflict("Only approved plans can be marked as taught", code="plan_not_approved")
    p.status, p.delivered_note, p.version = "delivered", clean_plain(body.note) if body.note else None, p.version + 1
    ctx.audit("lesson_plan.delivered", "lesson_plan", p.id)
    return _plan_out(ctx, p)


@router.get("/lesson-plans/coverage")
def coverage(section_id: uuid.UUID, ctx: Ctx = access(FLP, "academics.lesson_plan.read")):
    """Per subject: how many lessons are planned, approved and taught in a section."""
    sec = _section(ctx, section_id)
    q = select(LessonPlan.subject_id, LessonPlan.status, func.count()).where(LessonPlan.section_id == sec.id)
    if not ctx.principal.has("academics.lesson_plan.approve"):
        q = q.where(LessonPlan.teacher_user_id == ctx.user_id)
    out: dict = {}
    for sub_id, st, n in ctx.db.execute(q.group_by(LessonPlan.subject_id, LessonPlan.status)):
        row = out.setdefault(sub_id, {"planned": 0, "approved": 0, "delivered": 0})
        row["planned"] += n
        if st in ("approved", "delivered"):
            row["approved"] += n
        if st == "delivered":
            row["delivered"] += n
    subs = {s.id: s.name for s in ctx.db.scalars(select(Subject).where(Subject.id.in_(list(out))))} if out else {}
    return [{"subject_id": str(k), "subject": subs.get(k), **v} for k, v in out.items()]


# --------------------------------------------------------------------------------------------- QR check-in
class QrOpenIn(BaseModel):
    section_id: uuid.UUID
    period: int = Field(default=0, ge=0, le=12)
    subject_id: uuid.UUID | None = None
    minutes: int = Field(default=10, ge=2, le=30)


class CheckInIn(BaseModel):
    code: str = Field(min_length=10, max_length=120)


def _step(at: datetime) -> int:
    return int(at.timestamp()) // ROTATE_SECONDS


def _sign(w: QrAttendanceWindow, step: int) -> str:
    return hmac.new(w.secret.encode(), f"{w.id}:{step}".encode(), hashlib.sha256).hexdigest()[:20]


def _code(w: QrAttendanceWindow, at: datetime) -> str:
    s = _step(at)
    return f"{w.id}.{s}.{_sign(w, s)}"


def _window_session(ctx: Ctx, w: QrAttendanceWindow) -> AttendanceSession | None:
    return ctx.db.scalar(select(AttendanceSession).where(AttendanceSession.section_id == w.section_id,
                                                         AttendanceSession.on_date == w.on_date,
                                                         AttendanceSession.period == w.period))


def _window_out(ctx: Ctx, w: QrAttendanceWindow) -> dict:
    sess = _window_session(ctx, w)
    roster = _section_students(ctx, w.section_id)
    checked = set()
    if sess is not None:
        checked = set(ctx.db.scalars(select(AttendanceRecord.student_id).where(
            AttendanceRecord.session_id == sess.id, AttendanceRecord.source == "qr")))
    at = _now()
    live = w.status == "open" and at < w.closes_at
    return {"id": str(w.id), "section_id": str(w.section_id), "on_date": w.on_date.isoformat(), "period": w.period,
            "status": "open" if live else "closed", "closes_at": w.closes_at.isoformat(),
            "code": _code(w, at) if live else None, "rotates_every_seconds": ROTATE_SECONDS,
            "checked_in": len(checked & roster), "roster": len(roster)}


def _teacher_window(ctx: Ctx, window_id: uuid.UUID) -> QrAttendanceWindow:
    w = ctx.db.get(QrAttendanceWindow, window_id)
    if w is None:
        raise NotFound("Check-in window not found")
    _require_teaches(ctx, _section(ctx, w.section_id))
    return w


@router.get("/attendance/qr-sections")
def qr_sections(ctx: Ctx = access(FA, "academics.attendance.create")):
    """Classes the caller can open check-in for (this year first)."""
    return _my_sections(ctx)


@router.post("/attendance/qr", status_code=201)
def open_qr(body: QrOpenIn, ctx: Ctx = access(FA, "academics.attendance.create")):
    sec = _section(ctx, body.section_id)
    _require_teaches(ctx, sec)
    _editable(ctx, sec)
    if body.period and body.subject_id is None:
        raise Unprocessable("Period attendance needs a subject", code="subject_required")
    today = institution_today()
    sess = ctx.db.scalar(select(AttendanceSession).where(AttendanceSession.section_id == sec.id,
                                                         AttendanceSession.on_date == today,
                                                         AttendanceSession.period == body.period))
    if sess is not None and sess.status == "submitted":
        raise Conflict("Attendance already submitted; use a correction", code="attendance_already_taken")
    for old in ctx.db.scalars(select(QrAttendanceWindow).where(QrAttendanceWindow.section_id == sec.id,
                                                               QrAttendanceWindow.on_date == today,
                                                               QrAttendanceWindow.period == body.period,
                                                               QrAttendanceWindow.status == "open")):
        old.status = "closed"
    w = QrAttendanceWindow(tenant_id=ctx.tenant_id, section_id=sec.id, on_date=today, period=body.period,
                           subject_id=body.subject_id, opened_by=ctx.user_id,
                           closes_at=_now() + timedelta(minutes=body.minutes), secret=secrets.token_hex(32))
    ctx.db.add(w)
    ctx.db.flush()
    ctx.audit("attendance.qr.opened", "qr_attendance_window", w.id, after={"section_id": str(sec.id), "minutes": body.minutes})
    return _window_out(ctx, w)


@router.get("/attendance/qr/{window_id}")
def qr_window(window_id: uuid.UUID, ctx: Ctx = access(FA, "academics.attendance.create")):
    """The classroom screen polls this for the current code and the live count."""
    return _window_out(ctx, _teacher_window(ctx, window_id))


@router.post("/attendance/qr/{window_id}/close")
def close_qr(window_id: uuid.UUID, ctx: Ctx = access(FA, "academics.attendance.create")):
    """Close the window and list who has not checked in, so the teacher can finish the register."""
    w = _teacher_window(ctx, window_id)
    w.status = "closed"
    sess = _window_session(ctx, w)
    marked = set()
    if sess is not None:
        marked = set(ctx.db.scalars(select(AttendanceRecord.student_id).where(AttendanceRecord.session_id == sess.id)))
    missing = _section_students(ctx, w.section_id) - marked
    rows = ctx.db.scalars(select(Student).where(Student.id.in_(missing)).order_by(Student.admission_no)) if missing else []
    ctx.audit("attendance.qr.closed", "qr_attendance_window", w.id)
    out = _window_out(ctx, w)
    out["not_checked_in"] = [{"student_id": str(s.id), "name": s.full_name, "admission_no": s.admission_no} for s in rows]
    return out


@router.post("/attendance/qr/check-in")
def qr_check_in(body: CheckInIn, ctx: Ctx = access(FA, "academics.attendance.self_mark")):
    parts = body.code.strip().split(".")
    if len(parts) != 3:
        raise Unprocessable("This is not an Aakshara attendance code", code="qr_invalid")
    try:
        wid, step = uuid.UUID(parts[0]), int(parts[1])
    except ValueError as exc:
        raise Unprocessable("This is not an Aakshara attendance code", code="qr_invalid") from exc
    w = ctx.db.get(QrAttendanceWindow, wid)
    if w is None or not hmac.compare_digest(_sign(w, step), parts[2]):
        raise Unprocessable("This is not an Aakshara attendance code", code="qr_invalid")
    at = _now()
    if w.status != "open" or at >= w.closes_at:
        raise Conflict("Check-in for this class has closed", code="qr_closed")
    if _step(at) - step > 1 or step > _step(at):
        raise Conflict("This code has expired. Scan the code on the screen again.", code="qr_expired")
    me = ctx.db.scalar(select(Student).where(Student.id.in_(student_scope(ctx)), Student.user_id == ctx.user_id))
    if me is None:
        raise Forbidden("Only students can check in", code="not_a_student")
    enrolled = ctx.db.scalar(select(Enrollment.id).where(Enrollment.student_id == me.id, Enrollment.section_id == w.section_id,
                                                         Enrollment.status == "active"))
    if enrolled is None:
        raise Forbidden("You are not in this class", code="not_in_section")
    sess = _window_session(ctx, w)
    if sess is not None and sess.status == "submitted":
        raise Conflict("Your teacher has already submitted this register", code="attendance_already_taken")
    if sess is None:
        sess = AttendanceSession(tenant_id=ctx.tenant_id, section_id=w.section_id, on_date=w.on_date, period=w.period,
                                 subject_id=w.subject_id, kind="period" if w.period else "daily", status="open",
                                 taken_by=None)
        ctx.db.add(sess)
        ctx.db.flush()
    rec = ctx.db.scalar(select(AttendanceRecord).where(AttendanceRecord.session_id == sess.id,
                                                       AttendanceRecord.student_id == me.id))
    if rec is not None:
        return {"result": "already_marked", "status": rec.status}
    rec = AttendanceRecord(tenant_id=ctx.tenant_id, session_id=sess.id, student_id=me.id, status="present", source="qr")
    ctx.db.add(rec)
    ctx.db.flush()
    _event(ctx, rec, None, "qr")
    ctx.audit("attendance.qr.check_in", "attendance_record", rec.id)
    return {"result": "checked_in", "status": "present"}

