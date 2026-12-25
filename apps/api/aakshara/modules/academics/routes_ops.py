"""Academic operations (V4-07/V4-08): attendance, corrections, device + offline sync, leave, diary, PTM,
timetable (manual grid + deterministic solver), substitutions, and year rollover."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.scope import STAFF_WIDE_ROLES, campus_allowed, get_student, student_scope
from ..students.models import Student
from . import rollover as ro
from .models import AcademicYear, Enrollment, Section, Subject, TeachingAssignment
from .ops_models import (
    AttendanceCorrection,
    AttendanceEvent,
    AttendanceRecord,
    AttendanceSession,
    DeviceEvent,
    DeviceSubjectMap,
    DiaryAck,
    DiaryEntry,
    FacultyBlock,
    LeaveRequest,
    PtmSlot,
    RolloverRun,
    Room,
    SubstitutionRequest,
    TimetableSlot,
    TimetableVersion,
)
from .routes import assert_year_editable
from .timetable_solver import LessonSpec, RoomSpec, solve

router = APIRouter(prefix="/api/v1/academics", tags=["academic-ops"])
FA, FT, FR, FL, FD, FP = ("academics.attendance", "academics.timetable", "academics.rollover", "academics.leave",
                          "academics.diary", "academics.ptm")
STATUSES = r"^(present|absent|late|excused|leave)$"
LEAVE_PRINCIPAL_THRESHOLD_DAYS = 3
APPROVER_ROLES = {"principal", "institution_owner", "campus_admin"}


# ----------------------------------------------------------------------------------------------- helpers
def _section(ctx: Ctx, section_id: uuid.UUID) -> Section:
    s = ctx.db.get(Section, section_id)
    if s is None or not campus_allowed(ctx, s.campus_id):
        raise NotFound("Section not found")
    return s


def _teaches(ctx: Ctx, section: Section) -> bool:
    p = ctx.principal
    if set(p.roles) & STAFF_WIDE_ROLES:
        return True
    if section.class_teacher_user_id == p.user_id:
        return True
    return ctx.db.scalar(select(TeachingAssignment.id).where(TeachingAssignment.section_id == section.id,
                                                             TeachingAssignment.user_id == p.user_id)) is not None


def _require_teaches(ctx: Ctx, section: Section) -> None:
    if not _teaches(ctx, section):
        raise Forbidden("You are not assigned to this section", code="not_assigned")


def _editable(ctx: Ctx, section: Section) -> None:
    assert_year_editable(ctx.db.get(AcademicYear, section.academic_year_id), "attendance")


def _section_students(ctx: Ctx, section_id: uuid.UUID) -> set[uuid.UUID]:
    return set(ctx.db.scalars(select(Enrollment.student_id).where(Enrollment.section_id == section_id,
                                                                  Enrollment.status == "active")))


def _event(ctx: Ctx, rec: AttendanceRecord, from_status, source: str, reason=None, op_id=None) -> None:
    ctx.db.add(AttendanceEvent(tenant_id=ctx.tenant_id, session_id=rec.session_id, student_id=rec.student_id,
                               from_status=from_status, to_status=rec.status, source=source, reason=reason,
                               op_id=op_id, created_by=ctx.user_id))


def _approved_leave(ctx: Ctx, student_id, on: date) -> bool:
    return ctx.db.scalar(select(LeaveRequest.id).where(LeaveRequest.student_id == student_id,
                                                       LeaveRequest.status == "approved",
                                                       LeaveRequest.from_date <= on, LeaveRequest.to_date >= on)) is not None


# ----------------------------------------------------------------------------------------------- attendance
class MarkIn(BaseModel):
    student_id: uuid.UUID
    status: str = Field(pattern=STATUSES)
    note: str | None = Field(default=None, max_length=300)


class SessionIn(BaseModel):
    section_id: uuid.UUID
    on_date: date
    period: int = Field(default=0, ge=0, le=12)
    subject_id: uuid.UUID | None = None
    records: list[MarkIn] = Field(min_length=1, max_length=200)


def _session_out(ctx: Ctx, s: AttendanceSession) -> dict:
    recs = ctx.db.scalars(select(AttendanceRecord).where(AttendanceRecord.session_id == s.id))
    return {"id": str(s.id), "section_id": str(s.section_id), "on_date": s.on_date.isoformat(), "period": s.period,
            "kind": s.kind, "status": s.status, "version": s.version,
            "records": [{"id": str(r.id), "student_id": str(r.student_id), "status": r.status, "source": r.source,
                         "version": r.version} for r in recs]}


@router.post("/attendance/sessions", status_code=201)
def take_attendance(body: SessionIn, ctx: Ctx = access(FA, "academics.attendance.create")):
    sec = _section(ctx, body.section_id)
    _require_teaches(ctx, sec)
    _editable(ctx, sec)
    if body.on_date > institution_today():
        raise Unprocessable("Attendance cannot be taken for a future date", code="future_date")
    if body.period and body.subject_id is None:
        raise Unprocessable("Period attendance needs a subject", code="subject_required")
    existing = ctx.db.scalar(select(AttendanceSession).where(AttendanceSession.section_id == sec.id,
                                                             AttendanceSession.on_date == body.on_date,
                                                             AttendanceSession.period == body.period))
    if existing is not None and existing.status == "submitted":
        raise Conflict("Attendance already submitted; use a correction", code="attendance_already_taken",
                       details={"session_id": str(existing.id)})
    roster = _section_students(ctx, sec.id)
    unknown = [str(m.student_id) for m in body.records if m.student_id not in roster]
    if unknown:
        raise Unprocessable("Students are not enrolled in this section", code="not_in_section", details=unknown)
    s = existing or AttendanceSession(tenant_id=ctx.tenant_id, section_id=sec.id, on_date=body.on_date,
                                      period=body.period, subject_id=body.subject_id,
                                      kind="period" if body.period else "daily", taken_by=ctx.user_id)
    s.status = "submitted"
    if existing is None:
        ctx.db.add(s)
    ctx.db.flush()
    leave_conflicts = []
    for m in body.records:
        status = m.status
        if status == "absent" and _approved_leave(ctx, m.student_id, body.on_date):
            leave_conflicts.append(str(m.student_id))  # flagged, never silently rewritten
        # A device or QR check-in may already have opened this register: the teacher's mark is final and is
        # applied over it (with an event), instead of inserting a second row for the same student.
        r = ctx.db.scalar(select(AttendanceRecord).where(AttendanceRecord.session_id == s.id,
                                                         AttendanceRecord.student_id == m.student_id))
        if r is None:
            r = AttendanceRecord(tenant_id=ctx.tenant_id, session_id=s.id, student_id=m.student_id, status=status,
                                 source="teacher", note=m.note)
            ctx.db.add(r)
            ctx.db.flush()
            _event(ctx, r, None, "teacher")
        elif r.status != status or m.note:
            before = r.status
            r.status, r.source, r.note, r.version = status, "teacher", m.note or r.note, r.version + 1
            ctx.db.flush()
            _event(ctx, r, before, "teacher")
    alerts = 0
    if body.period == 0:  # daily register: tell guardians of each absent child (Connect applies consent/preferences)
        for m in body.records:
            if m.status != "absent" or str(m.student_id) in leave_conflicts:
                continue
            st = ctx.db.get(Student, m.student_id)
            emit(ctx.db, "connect.notification_requested", f"absence:{s.id}:{m.student_id}",
                 {"template": "absence_alert", "audience": "guardians", "student_id": str(m.student_id),
                  "student": st.full_name if st else "", "date": body.on_date.strftime("%d %b %Y")}, tenant_id=ctx.tenant_id)
            alerts += 1
    ctx.audit("attendance.taken", "attendance_session", s.id, after={"count": len(body.records), "alerts": alerts})
    out = _session_out(ctx, s)
    out["leave_conflicts"] = leave_conflicts
    out["alerts_queued"] = alerts
    return out


@router.get("/attendance/register")
def attendance_register(section_id: uuid.UUID, on_date: date, period: int = 0,
                        ctx: Ctx = access(FA, "academics.attendance.read")):
    """Roster for one section/day with any marks already taken, so a teacher can mark or review in one screen."""
    sec = _section(ctx, section_id)
    _require_teaches(ctx, sec)
    sess = ctx.db.scalar(select(AttendanceSession).where(AttendanceSession.section_id == sec.id,
                                                         AttendanceSession.on_date == on_date,
                                                         AttendanceSession.period == period))
    marks = {}
    if sess is not None:
        marks = {r.student_id: r for r in ctx.db.scalars(select(AttendanceRecord)
                                                         .where(AttendanceRecord.session_id == sess.id))}
    rows = ctx.db.execute(select(Enrollment, Student).join(Student, Student.id == Enrollment.student_id).where(
        Enrollment.section_id == sec.id, Enrollment.status == "active")).all()
    rows.sort(key=lambda t: (t[0].roll_no is None, (t[0].roll_no or "").zfill(8), t[1].first_name))
    pending = {c.record_id for c in ctx.db.scalars(select(AttendanceCorrection).where(
        AttendanceCorrection.status == "pending", AttendanceCorrection.record_id.in_([r.id for r in marks.values()])))}
    students = []
    for e, st in rows:
        r = marks.get(st.id)
        students.append({"student_id": str(st.id), "admission_no": st.admission_no, "full_name": st.full_name,
                         "roll_no": e.roll_no, "on_leave": _approved_leave(ctx, st.id, on_date),
                         "record_id": str(r.id) if r else None, "status": r.status if r else None,
                         "version": r.version if r else None, "correction_pending": bool(r and r.id in pending)})
    counts = {k: sum(1 for x in students if x["status"] == k) for k in ("present", "absent", "late", "excused", "leave")}
    return {"section": {"id": str(sec.id), "name": sec.name}, "on_date": on_date.isoformat(), "period": period,
            "session": {"id": str(sess.id), "status": sess.status} if sess else None,
            "editable": on_date <= institution_today(), "counts": counts, "students": students}


@router.get("/my-day")
def my_day(on_date: date | None = None, ctx: Ctx = access(FA, "academics.attendance.create")):
    """A teacher's day on one screen: today's periods, every section they teach with its register status, leave
    waiting in those sections, and their recent homework. Built from data the teacher can already see."""
    day = on_date or institution_today()
    uid = ctx.user_id
    v = _published(ctx)
    slots = []
    if v is not None and day.weekday() < v.days:
        slots = list(ctx.db.scalars(select(TimetableSlot).where(TimetableSlot.version_id == v.id,
                                                                TimetableSlot.user_id == uid,
                                                                TimetableSlot.day == day.weekday())
                                    .order_by(TimetableSlot.period)))
    taught = set(ctx.db.scalars(select(TeachingAssignment.section_id).where(TeachingAssignment.user_id == uid)))
    class_teacher = set(ctx.db.scalars(select(Section.id).where(Section.class_teacher_user_id == uid)))
    sec_ids = taught | class_teacher | {s.section_id for s in slots}
    active_years = select(AcademicYear.id).where(AcademicYear.status == "active")
    secs = {s.id: s for s in ctx.db.scalars(select(Section).where(Section.id.in_(sec_ids),
                                                                 Section.academic_year_id.in_(active_years)))
            if campus_allowed(ctx, s.campus_id)}
    class_teacher &= set(secs)
    subj_ids = {s.subject_id for s in slots}
    subjects = {s.id: s for s in ctx.db.scalars(select(Subject).where(Subject.id.in_(subj_ids)))}
    sessions = {(x.section_id, x.period): x for x in ctx.db.scalars(select(AttendanceSession).where(
        AttendanceSession.section_id.in_(list(secs)), AttendanceSession.on_date == day))}
    enrolled = dict(ctx.db.execute(select(Enrollment.section_id, func.count(Enrollment.id)).where(
        Enrollment.section_id.in_(list(secs)), Enrollment.status == "active").group_by(Enrollment.section_id)).all())
    absent = dict(ctx.db.execute(select(AttendanceSession.section_id, func.count(AttendanceRecord.id))
                                 .join(AttendanceRecord, AttendanceRecord.session_id == AttendanceSession.id)
                                 .where(AttendanceSession.section_id.in_(list(secs)), AttendanceSession.on_date == day,
                                        AttendanceSession.period == 0, AttendanceRecord.status == "absent")
                                 .group_by(AttendanceSession.section_id)).all())
    # Timetable periods are 0-based; shown to people as 1-based. Attendance here is the daily register (period 0).
    periods = [{"slot_id": str(s.id), "period": s.period + 1, "duration": s.duration,
                "section_id": str(s.section_id), "section": secs[s.section_id].name if s.section_id in secs else None,
                "subject": subjects[s.subject_id].name if s.subject_id in subjects else None,
                "register_taken": (s.section_id, 0) in sessions} for s in slots]
    sections = sorted(({"id": str(sid), "name": sec.name, "class_teacher": sid in class_teacher,
                        "students": enrolled.get(sid, 0), "register_taken": (sid, 0) in sessions,
                        "absent": absent.get(sid, 0)} for sid, sec in secs.items()),
                      key=lambda x: (not x["class_teacher"], x["name"]))
    students = list(ctx.db.scalars(select(Enrollment.student_id).where(Enrollment.section_id.in_(list(class_teacher)),
                                                                     Enrollment.status == "active")))
    leave = ctx.db.scalar(select(func.count(LeaveRequest.id)).where(LeaveRequest.student_id.in_(students),
                                                                    LeaveRequest.status == "submitted")) or 0
    corrections = ctx.db.scalar(select(func.count(AttendanceCorrection.id)).where(
        AttendanceCorrection.created_by == uid, AttendanceCorrection.status == "pending")) or 0
    homework = [{"id": str(e.id), "section": secs[e.section_id].name if e.section_id in secs else None,
                 "kind": e.kind, "title": e.title, "due_date": e.due_date.isoformat() if e.due_date else None}
                for e in ctx.db.scalars(select(DiaryEntry).where(DiaryEntry.created_by == uid)
                                        .order_by(DiaryEntry.created_at.desc()).limit(5))]
    return {"on_date": day.isoformat(), "weekday": day.strftime("%A"), "timetable_version": v.version_no if v else None,
            "periods": periods, "sections": sections,
            "registers_pending": sum(1 for x in sections if x["class_teacher"] and not x["register_taken"]),
            "leave_to_review": leave, "my_corrections_pending": corrections, "recent_homework": homework}


@router.get("/attendance/sessions")
def list_sessions(section_id: uuid.UUID, on_date: date | None = None,
                  ctx: Ctx = access(FA, "academics.attendance.read")):
    sec = _section(ctx, section_id)
    _require_teaches(ctx, sec)
    q = select(AttendanceSession).where(AttendanceSession.section_id == sec.id)
    if on_date:
        q = q.where(AttendanceSession.on_date == on_date)
    return [_session_out(ctx, s) for s in ctx.db.scalars(q.order_by(AttendanceSession.on_date.desc()).limit(60))]


@router.get("/attendance/students/{student_id}")
def student_attendance(student_id: uuid.UUID, ctx: Ctx = access(FA, "academics.attendance.read")):
    st = get_student(ctx, student_id)  # guardians: own (verified) children only; faculty: their sections
    rows = ctx.db.execute(select(AttendanceRecord, AttendanceSession).join(
        AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id).where(
        AttendanceRecord.student_id == st.id).order_by(AttendanceSession.on_date.desc())).all()
    daily = [(r, s) for r, s in rows if s.period == 0]
    present = sum(1 for r, _ in daily if r.status in ("present", "late"))
    pct = round(100 * present / len(daily), 2) if daily else None
    return {"student_id": str(st.id), "percentage": pct, "days": len(daily),
            "absences": [s.on_date.isoformat() for r, s in daily if r.status == "absent"],
            "records": [{"date": s.on_date.isoformat(), "period": s.period, "status": r.status} for r, s in rows[:200]]}


@router.get("/attendance/absences")
def absences(on_date: date, ctx: Ctx = access(FA, "academics.attendance.read")):
    """Absence alert candidates for a day (outbox-driven notification is owned by communications)."""
    rows = ctx.db.execute(select(AttendanceRecord.student_id, AttendanceSession.section_id).join(
        AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id).where(
        AttendanceSession.on_date == on_date, AttendanceSession.period == 0, AttendanceRecord.status == "absent",
        AttendanceRecord.student_id.in_(student_scope(ctx)))).all()
    names = {st.id: st for st in ctx.db.scalars(select(Student).where(Student.id.in_([a for a, _ in rows])))}
    secs = {x.id: x.name for x in ctx.db.scalars(select(Section).where(Section.id.in_([b for _, b in rows])))}
    return [{"student_id": str(a), "section_id": str(b), "full_name": names[a].full_name if a in names else None,
             "admission_no": names[a].admission_no if a in names else None, "section": secs.get(b),
             "on_leave": _approved_leave(ctx, a, on_date)} for a, b in rows]


class CorrectionIn(BaseModel):
    requested_status: str = Field(pattern=STATUSES)
    reason: str = Field(min_length=5, max_length=500)
    base_version: int
    evidence_file_id: uuid.UUID | None = None


@router.post("/attendance/records/{record_id}/corrections", status_code=201)
def request_correction(record_id: uuid.UUID, body: CorrectionIn, ctx: Ctx = access(FA, "academics.attendance.correct")):
    r = ctx.db.get(AttendanceRecord, record_id)
    if r is None:
        raise NotFound("Record not found")
    s = ctx.db.get(AttendanceSession, r.session_id)
    sec = _section(ctx, s.section_id)
    _require_teaches(ctx, sec)
    _editable(ctx, sec)
    if body.base_version != r.version:
        raise Conflict("Record changed since you loaded it", code="version_conflict", details={"current": r.version})
    if body.evidence_file_id:  # evidence must be a clean file of this tenant (RLS hides other tenants' files)
        from ...core.models import StoredFile
        from ...core.uploads import require_clean

        sf = ctx.db.get(StoredFile, body.evidence_file_id)
        if sf is None:
            raise Unprocessable("Evidence file not found", code="evidence_invalid")
        require_clean(sf)
    c = AttendanceCorrection(tenant_id=ctx.tenant_id, record_id=r.id, requested_status=body.requested_status,
                             reason=body.reason, base_version=body.base_version, evidence_file_id=body.evidence_file_id,
                             status="pending", created_by=ctx.user_id)
    ctx.db.add(c)
    ctx.db.flush()
    ctx.audit("attendance.correction_requested", "attendance_correction", c.id, after=body.model_dump(mode="json"))
    return {"id": str(c.id), "status": c.status}


class DecideIn(BaseModel):
    approve: bool
    reason: str = Field(min_length=3, max_length=500)


@router.get("/attendance/corrections")
def list_corrections(status: str = "pending", ctx: Ctx = access(FA, "academics.attendance.approve")):
    out = []
    q = select(AttendanceCorrection, AttendanceRecord, AttendanceSession, Student).join(
        AttendanceRecord, AttendanceRecord.id == AttendanceCorrection.record_id).join(
        AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id).join(
        Student, Student.id == AttendanceRecord.student_id).where(AttendanceCorrection.status == status,
                                                                 AttendanceRecord.student_id.in_(student_scope(ctx)))
    for c, r, s, st in ctx.db.execute(q.order_by(AttendanceCorrection.created_at.desc()).limit(200)):
        out.append({"id": str(c.id), "record_id": str(c.record_id), "requested_status": c.requested_status,
                    "reason": c.reason, "status": c.status, "current_status": r.status, "on_date": s.on_date.isoformat(),
                    "student_id": str(st.id), "full_name": st.full_name, "admission_no": st.admission_no,
                    "requested_by_me": c.created_by == ctx.user_id})
    return out


@router.post("/attendance/corrections/{correction_id}/decide")
def decide_correction(correction_id: uuid.UUID, body: DecideIn, ctx: Ctx = access(FA, "academics.attendance.approve")):
    c = ctx.db.get(AttendanceCorrection, correction_id)
    if c is None:
        raise NotFound("Correction not found")
    if c.status != "pending":
        raise Conflict("Correction already decided", code="already_decided")
    if c.created_by == ctx.user_id:
        raise Forbidden("Requester cannot approve their own correction", code="separation_of_duties")
    r = ctx.db.get(AttendanceRecord, c.record_id)
    s = ctx.db.get(AttendanceSession, r.session_id)
    _editable(ctx, _section(ctx, s.section_id))
    c.decided_by, c.decision_reason = ctx.user_id, body.reason
    if body.approve:
        if r.version != c.base_version:
            raise Conflict("Record changed after the correction was requested", code="version_conflict")
        before = r.status
        n = ctx.db.execute(update(AttendanceRecord).where(AttendanceRecord.id == r.id,
                                                          AttendanceRecord.version == c.base_version)
                           .values(status=c.requested_status, version=AttendanceRecord.version + 1,
                                   source="correction")).rowcount
        if n != 1:
            raise Conflict("Record changed concurrently", code="version_conflict")
        ctx.db.refresh(r)
        _event(ctx, r, before, "correction", reason=c.reason)
        c.status = "approved"
    else:
        c.status = "rejected"
    ctx.audit("attendance.correction_decided", "attendance_correction", c.id, after={"status": c.status},
              reason=body.reason)
    return {"id": str(c.id), "status": c.status}


class DeviceMapIn(BaseModel):
    subject_ref: str = Field(min_length=1, max_length=64)
    student_id: uuid.UUID


@router.post("/attendance/device-map", status_code=201)
def device_map(body: DeviceMapIn, ctx: Ctx = access(FA, "academics.attendance.approve")):
    get_student(ctx, body.student_id)
    stmt = pg_insert(DeviceSubjectMap).values(tenant_id=ctx.tenant_id, subject_ref=body.subject_ref,
                                              student_id=body.student_id, created_by=ctx.user_id)
    ctx.db.execute(stmt.on_conflict_do_nothing())
    ctx.audit("attendance.device_mapped", "student", body.student_id, after={"subject_ref": body.subject_ref})
    return {"ok": True}


class DeviceEventIn(BaseModel):
    external_event_id: str = Field(min_length=1, max_length=100)
    subject_ref: str = Field(min_length=1, max_length=64)
    occurred_at: datetime


class DeviceBatchIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=64)
    events: list[DeviceEventIn] = Field(min_length=1, max_length=500)


@router.post("/attendance/device-events")
def device_events(body: DeviceBatchIn, ctx: Ctx = access(FA, "academics.attendance.approve")):
    """Manual fallback (V4-08.03.05): staff upload a reader's export when the reader cannot reach the server.
    Readers that can connect post to the device webhook with their own key instead."""
    out = import_device_events(ctx, body.device_id, body.events)
    ctx.audit("attendance.device_import", "device", None, after={"device_id": body.device_id, "via": "staff", **out})
    return out


def import_device_events(ctx, device_id: str, events) -> dict:
    """Shared by staff upload and the authenticated device webhook. `ctx` needs db, tenant_id and user_id.
    Deduped on (device, external id); never overwrites a teacher's manual mark."""
    out = {"accepted": 0, "duplicates": 0, "unmapped": 0, "conflicts": 0, "applied": 0}
    for ev in events:
        dup = ctx.db.scalar(select(DeviceEvent.id).where(DeviceEvent.device_id == device_id,
                                                         DeviceEvent.external_event_id == ev.external_event_id))
        if dup:
            out["duplicates"] += 1
            continue
        sid = ctx.db.scalar(select(DeviceSubjectMap.student_id).where(DeviceSubjectMap.subject_ref == ev.subject_ref))
        de = DeviceEvent(tenant_id=ctx.tenant_id, device_id=device_id, external_event_id=ev.external_event_id,
                         subject_ref=ev.subject_ref, student_id=sid, occurred_at=ev.occurred_at, mapped=sid is not None)
        ctx.db.add(de)
        out["accepted"] += 1
        if sid is None:
            de.outcome = "unmapped"
            out["unmapped"] += 1
            continue
        day = ev.occurred_at.date()
        enr = ctx.db.scalar(select(Enrollment).where(Enrollment.student_id == sid, Enrollment.status == "active"))
        if enr is None:
            de.outcome = "not_enrolled"
            continue
        sess = ctx.db.scalar(select(AttendanceSession).where(AttendanceSession.section_id == enr.section_id,
                                                             AttendanceSession.on_date == day,
                                                             AttendanceSession.period == 0))
        if sess is None:
            sess = AttendanceSession(tenant_id=ctx.tenant_id, section_id=enr.section_id, on_date=day, period=0,
                                     kind="daily", status="open", taken_by=None)
            ctx.db.add(sess)
            ctx.db.flush()
        rec = ctx.db.scalar(select(AttendanceRecord).where(AttendanceRecord.session_id == sess.id,
                                                           AttendanceRecord.student_id == sid))
        if rec is None:
            rec = AttendanceRecord(tenant_id=ctx.tenant_id, session_id=sess.id, student_id=sid, status="present",
                                   source="device")
            ctx.db.add(rec)
            ctx.db.flush()
            _event(ctx, rec, None, "device")
            de.outcome = "applied"
            out["applied"] += 1
        elif rec.status != "present":
            de.outcome = "conflict_manual"  # teacher marked otherwise: surfaced for review, not overwritten
            out["conflicts"] += 1
        else:
            de.outcome = "already_present"
        ctx.db.flush()
    return out


class SyncOp(BaseModel):
    op_id: str = Field(min_length=8, max_length=80)
    section_id: uuid.UUID
    on_date: date
    period: int = Field(default=0, ge=0, le=12)
    student_id: uuid.UUID
    status: str = Field(pattern=STATUSES)
    base_version: int = Field(ge=0)  # 0 = record did not exist on the device


class SyncIn(BaseModel):
    ops: list[SyncOp] = Field(min_length=1, max_length=500)


@router.post("/attendance/sync")
def offline_sync(body: SyncIn, ctx: Ctx = access(FA, "academics.attendance.create")):
    """Offline queue replay: each op is idempotent by op_id; stale base versions are reported, never applied."""
    results = []
    for op in body.ops:
        if ctx.db.scalar(select(AttendanceEvent.id).where(AttendanceEvent.op_id == op.op_id)):
            results.append({"op_id": op.op_id, "result": "duplicate"})
            continue
        sec = _section(ctx, op.section_id)
        _require_teaches(ctx, sec)
        _editable(ctx, sec)
        if op.student_id not in _section_students(ctx, sec.id):
            results.append({"op_id": op.op_id, "result": "rejected", "reason": "not_in_section"})
            continue
        sess = ctx.db.scalar(select(AttendanceSession).where(AttendanceSession.section_id == sec.id,
                                                             AttendanceSession.on_date == op.on_date,
                                                             AttendanceSession.period == op.period))
        if sess is None:
            sess = AttendanceSession(tenant_id=ctx.tenant_id, section_id=sec.id, on_date=op.on_date, period=op.period,
                                     kind="period" if op.period else "daily", status="submitted", taken_by=ctx.user_id)
            ctx.db.add(sess)
            ctx.db.flush()
        rec = ctx.db.scalar(select(AttendanceRecord).where(AttendanceRecord.session_id == sess.id,
                                                           AttendanceRecord.student_id == op.student_id))
        current = rec.version if rec else 0
        if current != op.base_version:
            results.append({"op_id": op.op_id, "result": "conflict", "server_version": current,
                            "server_status": rec.status if rec else None})
            continue
        before = rec.status if rec else None
        if rec is None:
            rec = AttendanceRecord(tenant_id=ctx.tenant_id, session_id=sess.id, student_id=op.student_id,
                                   status=op.status, source="offline")
            ctx.db.add(rec)
        else:
            rec.status, rec.version, rec.source = op.status, rec.version + 1, "offline"
        ctx.db.flush()
        _event(ctx, rec, before, "offline", op_id=op.op_id)
        ctx.db.flush()
        results.append({"op_id": op.op_id, "result": "applied", "record_id": str(rec.id), "version": rec.version})
    ctx.audit("attendance.offline_sync", "attendance", None,
              after={"ops": len(body.ops), "applied": sum(r["result"] == "applied" for r in results)})
    return {"results": results}


# ----------------------------------------------------------------------------------------------- leave
class LeaveIn(BaseModel):
    student_id: uuid.UUID
    from_date: date
    to_date: date
    reason: str = Field(min_length=3, max_length=500)
    evidence_file_id: uuid.UUID | None = None


def _leave_out(lv: LeaveRequest, st: Student | None = None) -> dict:
    d = {"id": str(lv.id), "student_id": str(lv.student_id), "from_date": lv.from_date.isoformat(),
         "to_date": lv.to_date.isoformat(), "days": lv.days, "status": lv.status,
         "requires_principal": lv.requires_principal, "version": lv.version,
         "has_evidence": lv.evidence_file_id is not None}
    if st is not None:
        d.update({"full_name": st.full_name, "admission_no": st.admission_no, "reason": lv.reason})
    return d


LEAVE_UPLOAD = "leave_evidence_upload"


@router.post("/leave/evidence", status_code=201)
async def upload_leave_evidence(file: UploadFile = File(...), ctx: Ctx = access(FL, "academics.leave.create")):
    """Upload a supporting document (medical note etc.). It stays private to the uploader until attached to a leave
    request; only the uploader can attach it (V4-07.04.01, SEC-13/16)."""
    from ...core.uploads import accept_upload, require_clean

    data = await file.read()
    f = accept_upload(ctx.db, ctx.tenant_id, purpose="evidence", filename=file.filename, content_type=file.content_type,
                      data=data, owner_type=LEAVE_UPLOAD, owner_id=ctx.user_id)
    require_clean(f)
    return {"file_id": str(f.id), "scan_status": f.scan_status}


@router.post("/leave", status_code=201)
def request_leave(body: LeaveIn, ctx: Ctx = access(FL, "academics.leave.create")):
    st = get_student(ctx, body.student_id)
    if body.to_date < body.from_date:
        raise Unprocessable("End date before start date", code="invalid_dates")
    days = (body.to_date - body.from_date).days + 1
    if days > 60:
        raise Unprocessable("Leave longer than 60 days needs an office request", code="too_long")
    lv = LeaveRequest(tenant_id=ctx.tenant_id, student_id=st.id, from_date=body.from_date, to_date=body.to_date,
                     days=days, reason=body.reason, evidence_file_id=body.evidence_file_id,
                     requires_principal=days > LEAVE_PRINCIPAL_THRESHOLD_DAYS, status="submitted",
                     created_by=ctx.user_id)
    sf = None
    if body.evidence_file_id:
        from ...core.models import StoredFile
        from ...core.uploads import require_clean

        sf = ctx.db.scalar(select(StoredFile).where(StoredFile.id == body.evidence_file_id).with_for_update())
        if sf is None or sf.purpose != "evidence" or sf.owner_type != LEAVE_UPLOAD or sf.owner_id != ctx.user_id:
            raise Unprocessable("Evidence file not found", code="evidence_invalid")
        require_clean(sf)
    ctx.db.add(lv)
    ctx.db.flush()
    if sf is not None:
        sf.owner_type, sf.owner_id = "student_leave_request", lv.id
    ctx.audit("leave.requested", "student_leave_request", lv.id, after={"days": days})
    return _leave_out(lv)


@router.get("/leave")
def list_leave(status: str | None = None, ctx: Ctx = access(FL, "academics.leave.read")):
    q = select(LeaveRequest).where(LeaveRequest.student_id.in_(student_scope(ctx)))
    if status:
        q = q.where(LeaveRequest.status == status)
    rows = list(ctx.db.scalars(q.order_by(LeaveRequest.created_at.desc()).limit(200)))
    names = {st.id: st for st in ctx.db.scalars(select(Student).where(Student.id.in_([lv.student_id for lv in rows])))}
    return [_leave_out(lv, names.get(lv.student_id)) for lv in rows]


class LeaveDecideIn(DecideIn):
    version: int


@router.get("/leave/{leave_id}/evidence")
def leave_evidence(leave_id: uuid.UUID, ctx: Ctx = access(FL, "academics.leave.read")):
    from ...core.models import StoredFile
    from ...core.storage import storage

    lv = ctx.db.scalar(select(LeaveRequest).where(LeaveRequest.id == leave_id,
                                                 LeaveRequest.student_id.in_(student_scope(ctx))))
    if lv is None or lv.evidence_file_id is None:
        raise NotFound("No evidence on this request")
    f = ctx.db.get(StoredFile, lv.evidence_file_id)
    ctx.audit("leave.evidence_viewed", "student_leave_request", lv.id)
    return {"url": storage().signed_url(f.object_key, 300, f.display_name, f.content_type), "name": f.display_name}


@router.post("/leave/{leave_id}/decide")
def decide_leave(leave_id: uuid.UUID, body: LeaveDecideIn, ctx: Ctx = access(FL, "academics.leave.approve")):
    lv = ctx.db.scalar(select(LeaveRequest).where(LeaveRequest.id == leave_id,
                                                 LeaveRequest.student_id.in_(student_scope(ctx))))
    if lv is None:
        raise NotFound("Leave request not found")
    if lv.version != body.version:
        raise Conflict("Leave request changed", code="version_conflict")
    roles = set(ctx.principal.roles)
    is_principal = bool(roles & APPROVER_ROLES)
    if lv.status == "submitted":
        if not is_principal and "faculty" not in roles:
            raise Forbidden("Only the class teacher or principal can decide", code="not_approver")
        lv.teacher_decision_by = ctx.user_id
        if not body.approve:
            lv.status = "rejected"
        elif lv.requires_principal and not is_principal:
            lv.status = "teacher_approved"
        else:
            lv.status = "approved"
    elif lv.status == "teacher_approved":
        if not is_principal:
            raise Forbidden("Principal approval required", code="principal_required")
        if lv.teacher_decision_by == ctx.user_id:
            raise Forbidden("Second approval must be a different person", code="separation_of_duties")
        lv.principal_decision_by = ctx.user_id
        lv.status = "approved" if body.approve else "rejected"
    else:
        raise Conflict("Leave request already decided", code="already_decided")
    lv.decision_reason = body.reason
    lv.version += 1
    pending = 0
    if lv.status == "approved":
        # Existing absences in range become *pending corrections* to 'leave' — never silently overwritten.
        recs = ctx.db.scalars(select(AttendanceRecord).join(AttendanceSession,
                                                            AttendanceSession.id == AttendanceRecord.session_id).where(
            AttendanceRecord.student_id == lv.student_id, AttendanceRecord.status == "absent",
            AttendanceSession.on_date >= lv.from_date, AttendanceSession.on_date <= lv.to_date))
        for r in recs:
            ctx.db.add(AttendanceCorrection(tenant_id=ctx.tenant_id, record_id=r.id, requested_status="leave",
                                            reason=f"Approved leave {lv.id}", base_version=r.version, status="pending",
                                            created_by=ctx.user_id))
            pending += 1
    ctx.audit("leave.decided", "student_leave_request", lv.id, after={"status": lv.status}, reason=body.reason)
    return {**_leave_out(lv), "corrections_created": pending}


# ----------------------------------------------------------------------------------------------- diary
class DiaryIn(BaseModel):
    section_id: uuid.UUID
    subject_id: uuid.UUID | None = None
    kind: str = Field(pattern=r"^(homework|classwork|notice)$")
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    due_date: date | None = None
    requires_ack: bool = False


def _visible_sections(ctx: Ctx) -> list[uuid.UUID]:
    return list(ctx.db.scalars(select(Enrollment.section_id).where(Enrollment.status == "active",
                                                                   Enrollment.student_id.in_(student_scope(ctx)))))


@router.get("/diary/sections")
def diary_sections(ctx: Ctx = access(FD, "academics.diary.create")):
    """Sections the caller may post homework to."""
    return _my_sections(ctx)


def _my_sections(ctx: Ctx) -> list[dict]:
    """Taught or class-teacher sections (every allowed section for staff-wide roles), each with the subjects the caller
    teaches there. Only years that still accept entries."""
    p = ctx.principal
    wide = bool(set(p.roles) & STAFF_WIDE_ROLES)
    years = {y.id: y for y in ctx.db.scalars(select(AcademicYear).where(AcademicYear.status.in_(("draft", "active", "closing"))))}
    q = select(Section).where(Section.academic_year_id.in_(list(years)))
    rows = [s for s in ctx.db.scalars(q.order_by(Section.name)) if campus_allowed(ctx, s.campus_id)]
    tas = ctx.db.execute(select(TeachingAssignment.section_id, Subject).join(Subject, Subject.id == TeachingAssignment.subject_id)
                         .where(TeachingAssignment.user_id == p.user_id)).all()
    subj: dict[uuid.UUID, list[dict]] = {}
    for sid, sub in tas:
        subj.setdefault(sid, []).append({"id": str(sub.id), "name": sub.name, "code": sub.code})
    every_subject = None
    out = []
    for s in rows:
        if not (wide or s.class_teacher_user_id == p.user_id or s.id in subj):
            continue
        mine = subj.get(s.id, [])
        if not mine:  # class teacher or staff-wide role with no subject assignment here: offer the school's subjects
            if every_subject is None:
                every_subject = [{"id": str(x.id), "name": x.name, "code": x.code}
                                 for x in ctx.db.scalars(select(Subject).order_by(Subject.code).limit(60))]
            mine = every_subject
        y = years[s.academic_year_id]
        out.append({"id": str(s.id), "name": s.name, "class_teacher": s.class_teacher_user_id == p.user_id,
                    "year": y.code, "year_status": y.status, "subjects": sorted(mine, key=lambda x: x["code"])})
    # this year's classes first, then next year's draft classes
    out.sort(key=lambda x: (x["year_status"] != "active", x["name"]))
    return out


@router.post("/diary", status_code=201)
def create_diary(body: DiaryIn, ctx: Ctx = access(FD, "academics.diary.create")):
    sec = _section(ctx, body.section_id)
    _require_teaches(ctx, sec)
    _editable(ctx, sec)
    e = DiaryEntry(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("diary.created", "diary_entry", e.id, after={"kind": e.kind, "section_id": str(sec.id)})
    return {"id": str(e.id)}


@router.get("/diary")
def list_diary(section_id: uuid.UUID | None = None, ctx: Ctx = access(FD, "academics.diary.read")):
    roles = set(ctx.principal.roles)
    q = select(DiaryEntry)
    if roles & {"guardian", "student"} and not roles & STAFF_WIDE_ROLES and "faculty" not in roles:
        q = q.where(DiaryEntry.section_id.in_(_visible_sections(ctx)))
    elif section_id:
        _require_teaches(ctx, _section(ctx, section_id))
    if section_id:
        q = q.where(DiaryEntry.section_id == section_id)
    acked = set(ctx.db.scalars(select(DiaryAck.entry_id).where(DiaryAck.user_id == ctx.user_id)))
    entries = list(ctx.db.scalars(q.order_by(DiaryEntry.created_at.desc()).limit(100)))
    names = {s.id: s.name for s in ctx.db.scalars(select(Section).where(Section.id.in_({e.section_id for e in entries})))}
    return [{"id": str(e.id), "section_id": str(e.section_id), "section": names.get(e.section_id), "kind": e.kind,
             "title": e.title, "body": e.body, "created_at": e.created_at.isoformat(),
             "due_date": e.due_date.isoformat() if e.due_date else None, "requires_ack": e.requires_ack,
             "acknowledged": e.id in acked}
            for e in entries]


class AckIn(BaseModel):
    student_id: uuid.UUID


@router.post("/diary/{entry_id}/ack")
def ack_diary(entry_id: uuid.UUID, body: AckIn, ctx: Ctx = access(FD, "academics.diary.read")):
    st = get_student(ctx, body.student_id)
    e = ctx.db.get(DiaryEntry, entry_id)
    if e is None or e.section_id not in _visible_sections(ctx) or st.id not in _section_students(ctx, e.section_id):
        raise NotFound("Diary entry not found")
    ctx.db.execute(pg_insert(DiaryAck).values(tenant_id=ctx.tenant_id, entry_id=e.id, student_id=st.id,
                                              user_id=ctx.user_id, created_by=ctx.user_id).on_conflict_do_nothing())
    return {"ok": True}


@router.get("/diary/{entry_id}/acks")
def diary_acks(entry_id: uuid.UUID, ctx: Ctx = access(FD, "academics.diary.create")):
    e = ctx.db.get(DiaryEntry, entry_id)
    if e is None:
        raise NotFound("Diary entry not found")
    _require_teaches(ctx, _section(ctx, e.section_id))
    acked = set(ctx.db.scalars(select(DiaryAck.student_id).where(DiaryAck.entry_id == e.id)))
    roster = _section_students(ctx, e.section_id)
    return {"acknowledged": len(acked & roster), "pending": [str(s) for s in roster - acked]}


# ----------------------------------------------------------------------------------------------- PTM
class PtmIn(BaseModel):
    section_id: uuid.UUID
    starts_at: datetime
    slot_minutes: int = Field(default=10, ge=5, le=60)
    count: int = Field(default=6, ge=1, le=40)


@router.post("/ptm/slots", status_code=201)
def create_ptm(body: PtmIn, ctx: Ctx = access(FP, "academics.ptm.create")):
    sec = _section(ctx, body.section_id)
    _require_teaches(ctx, sec)
    ids = []
    for i in range(body.count):
        st = body.starts_at + timedelta(minutes=i * body.slot_minutes)
        s = PtmSlot(tenant_id=ctx.tenant_id, teacher_user_id=ctx.user_id, section_id=sec.id, starts_at=st,
                    ends_at=st + timedelta(minutes=body.slot_minutes), created_by=ctx.user_id)
        ctx.db.add(s)
        ctx.db.flush()
        ids.append(str(s.id))
    ctx.audit("ptm.slots_created", "section", sec.id, after={"count": body.count})
    return {"ids": ids}


@router.get("/ptm/slots")
def list_ptm(section_id: uuid.UUID, ctx: Ctx = access(FP, "academics.ptm.read")):
    roles = set(ctx.principal.roles)
    staff = bool(roles & STAFF_WIDE_ROLES) or "faculty" in roles
    if not staff and section_id not in _visible_sections(ctx):
        raise NotFound("Section not found")
    mine = set(ctx.db.scalars(student_scope(ctx))) if not staff else set()
    from ..identity.models import User

    out = []
    slots = list(ctx.db.scalars(select(PtmSlot).where(PtmSlot.section_id == section_id).order_by(PtmSlot.starts_at)))
    names = dict(ctx.db.execute(select(User.id, User.full_name).where(User.id.in_({x.teacher_user_id for x in slots}))).all())
    kids = {k.id: k.full_name for k in ctx.db.scalars(select(Student).where(
        Student.id.in_({x.booked_student_id for x in slots if x.booked_student_id})))}
    for s in slots:
        row = {"id": str(s.id), "starts_at": s.starts_at.isoformat(), "ends_at": s.ends_at.isoformat(),
               "booked": s.booked_student_id is not None, "version": s.version,
               "teacher": names.get(s.teacher_user_id), "mine": s.teacher_user_id == ctx.user_id}
        if staff or s.booked_student_id in mine:
            row["booked_student_id"] = str(s.booked_student_id) if s.booked_student_id else None
            row["student"] = kids.get(s.booked_student_id)
        if staff and s.teacher_user_id == ctx.user_id:
            row["confidential_notes"] = s.confidential_notes
        out.append(row)
    return out


@router.get("/ptm/sections")
def ptm_sections(ctx: Ctx = access(FP, "academics.ptm.create")):
    """Sections the caller may open meeting slots for."""
    return _my_sections(ctx)


@router.get("/ptm/mine")
def ptm_mine(ctx: Ctx = access(FP, "academics.ptm.read")):
    """Guardian view: each linked child's class, its open meeting slots and the child's booking."""
    if "guardian" not in ctx.principal.roles:
        raise Forbidden("Only guardians book PTM slots", code="guardian_only")
    from ..identity.models import User

    t = datetime.now(UTC)
    out = []
    for st in ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx))).order_by(Student.admission_no)):
        sec = ctx.db.scalar(select(Section).join(Enrollment, Enrollment.section_id == Section.id)
                            .where(Enrollment.student_id == st.id, Enrollment.status == "active"))
        if sec is None:
            continue
        slots = list(ctx.db.scalars(select(PtmSlot).where(PtmSlot.section_id == sec.id).order_by(PtmSlot.starts_at)))
        names = dict(ctx.db.execute(select(User.id, User.full_name).where(User.id.in_({x.teacher_user_id for x in slots}))).all())
        booked = next((x for x in slots if x.booked_student_id == st.id), None)
        out.append({"student_id": str(st.id), "student": st.full_name, "section_id": str(sec.id), "section": sec.name,
                    "booked": {"id": str(booked.id), "starts_at": booked.starts_at.isoformat(), "ends_at": booked.ends_at.isoformat(),
                               "teacher": names.get(booked.teacher_user_id)} if booked else None,
                    "open": [{"id": str(x.id), "starts_at": x.starts_at.isoformat(), "ends_at": x.ends_at.isoformat(),
                              "teacher": names.get(x.teacher_user_id)}
                             for x in slots if x.booked_student_id is None and x.starts_at > t]})
    return out


@router.post("/ptm/slots/{slot_id}/book")
def book_ptm(slot_id: uuid.UUID, body: AckIn, ctx: Ctx = access(FP, "academics.ptm.read")):
    if "guardian" not in ctx.principal.roles:
        raise Forbidden("Only guardians book PTM slots", code="guardian_only")
    st = get_student(ctx, body.student_id)
    slot = ctx.db.get(PtmSlot, slot_id)
    if slot is None or slot.section_id not in _visible_sections(ctx) or st.id not in _section_students(ctx, slot.section_id):
        raise NotFound("Slot not found")
    if ctx.db.scalar(select(PtmSlot.id).where(PtmSlot.section_id == slot.section_id,
                                              PtmSlot.booked_student_id == st.id)):
        raise Conflict("A slot is already booked for this student", code="already_booked")
    n = ctx.db.execute(update(PtmSlot).where(PtmSlot.id == slot.id, PtmSlot.booked_student_id.is_(None))
                       .values(booked_student_id=st.id, booked_by=ctx.user_id, version=PtmSlot.version + 1)).rowcount
    if n != 1:
        raise Conflict("Slot already booked", code="slot_taken")
    ctx.audit("ptm.booked", "ptm_slot", slot.id)
    return {"ok": True}


class PtmNotesIn(BaseModel):
    notes: str = Field(max_length=4000)
    version: int


@router.post("/ptm/slots/{slot_id}/notes")
def ptm_notes(slot_id: uuid.UUID, body: PtmNotesIn, ctx: Ctx = access(FP, "academics.ptm.update")):
    slot = ctx.db.get(PtmSlot, slot_id)
    if slot is None or slot.teacher_user_id != ctx.user_id:
        raise NotFound("Slot not found")
    n = ctx.db.execute(update(PtmSlot).where(PtmSlot.id == slot.id, PtmSlot.version == body.version)
                       .values(confidential_notes=body.notes, version=PtmSlot.version + 1)).rowcount
    if n != 1:
        raise Conflict("Slot changed", code="version_conflict")
    ctx.audit("ptm.notes_updated", "ptm_slot", slot.id)
    return {"ok": True}


# ----------------------------------------------------------------------------------------------- timetable
class RoomIn(BaseModel):
    campus_id: uuid.UUID
    code: str = Field(min_length=1, max_length=20)
    capacity: int = Field(ge=1, le=1000)
    kind: str = Field(default="classroom", pattern=r"^(classroom|lab|hall)$")


@router.post("/rooms", status_code=201)
def create_room(body: RoomIn, ctx: Ctx = access(FT, "academics.timetable.administer")):
    if not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    r = Room(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("room.created", "room", r.id, after=body.model_dump(mode="json"))
    return {"id": str(r.id)}


@router.get("/rooms")
def list_rooms(ctx: Ctx = access(FT, "academics.timetable.read")):
    return [{"id": str(r.id), "code": r.code, "capacity": r.capacity, "kind": r.kind}
            for r in ctx.db.scalars(select(Room).order_by(Room.code))]


class BlockIn(BaseModel):
    user_id: uuid.UUID
    day: int = Field(ge=0, le=6)
    period: int = Field(ge=0, le=12)
    reason: str | None = Field(default=None, max_length=200)


@router.post("/timetable/faculty-blocks", status_code=201)
def faculty_block(body: BlockIn, ctx: Ctx = access(FT, "academics.timetable.administer")):
    b = FacultyBlock(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(b)
    ctx.db.flush()
    return {"id": str(b.id)}


class TTVersionIn(BaseModel):
    academic_year_id: uuid.UUID
    days: int = Field(default=5, ge=1, le=7)
    periods_per_day: int = Field(default=6, ge=1, le=12)
    mode: str = Field(default="solver", pattern=r"^(manual|solver)$")
    section_ids: list[uuid.UUID] | None = None


def _lessons(ctx: Ctx, year_id, section_ids) -> tuple[list[LessonSpec], dict]:
    q = select(TeachingAssignment, Subject).join(Subject, Subject.id == TeachingAssignment.subject_id).where(
        TeachingAssignment.academic_year_id == year_id)
    if section_ids:
        q = q.where(TeachingAssignment.section_id.in_(section_ids))
    lessons, meta = [], {}
    sizes = dict(ctx.db.execute(select(Enrollment.section_id, func.count()).where(Enrollment.status == "active")
                                .group_by(Enrollment.section_id)).all())
    for ta, subj in ctx.db.execute(q.order_by(TeachingAssignment.section_id, Subject.code)).all():
        lab = subj.kind == "practical"
        dur = 2 if lab else 1
        ppw = max(dur, (ta.periods_per_week // dur) * dur)
        lessons.append(LessonSpec(section=str(ta.section_id), subject=str(subj.id), teacher=str(ta.user_id),
                                  periods_per_week=ppw, duration=dur, needs_lab=lab,
                                  size=sizes.get(ta.section_id, 0), label=subj.code))
        meta[str(subj.id)] = subj.code
    return lessons, meta


def _conflicts(ctx: Ctx, v: TimetableVersion) -> list[dict]:
    slots = list(ctx.db.scalars(select(TimetableSlot).where(TimetableSlot.version_id == v.id)))
    blocked = {(str(b.user_id), b.day, b.period) for b in ctx.db.scalars(select(FacultyBlock))}
    seen: dict = {}
    out = []
    for s in slots:
        for p in range(s.period, s.period + s.duration):
            for kind, key in (("section", s.section_id), ("faculty", s.user_id), ("room", s.room_id)):
                if key is None:
                    continue
                k = (kind, key, s.day, p)
                if k in seen and seen[k] != s.id:
                    out.append({"kind": f"{kind}_clash", "day": s.day, "period": p, "slots": [str(seen[k]), str(s.id)]})
                seen[k] = s.id
            if (str(s.user_id), s.day, p) in blocked:
                out.append({"kind": "faculty_blocked", "day": s.day, "period": p, "slots": [str(s.id)]})
            if p >= v.periods_per_day:
                out.append({"kind": "out_of_grid", "day": s.day, "period": p, "slots": [str(s.id)]})
    return out


def _tt_out(ctx: Ctx, v: TimetableVersion) -> dict:
    slots = list(ctx.db.scalars(select(TimetableSlot).where(TimetableSlot.version_id == v.id)
                                .order_by(TimetableSlot.day, TimetableSlot.period)))
    lab = _slot_labels(ctx, slots)
    y = ctx.db.get(AcademicYear, v.academic_year_id)
    return {"id": str(v.id), "version_no": v.version_no, "status": v.status, "generator": v.generator,
            "academic_year_id": str(v.academic_year_id), "academic_year": y.code if y else None,
            "days": v.days, "periods_per_day": v.periods_per_day, "soft_score": v.soft_score,
            "infeasibility": v.infeasibility, "published_at": v.published_at.isoformat() if v.published_at else None,
            "slots": [_slot_view(s, lab) for s in slots]}


@router.get("/timetable/versions")
def list_tt(ctx: Ctx = access(FT, "academics.timetable.administer")):
    out = []
    for v in ctx.db.scalars(select(TimetableVersion).order_by(TimetableVersion.created_at.desc()).limit(30)):
        y = ctx.db.get(AcademicYear, v.academic_year_id)
        n = ctx.db.scalar(select(func.count()).select_from(TimetableSlot).where(TimetableSlot.version_id == v.id))
        out.append({"id": str(v.id), "version_no": v.version_no, "status": v.status, "generator": v.generator,
                    "academic_year": y.code if y else None, "slots": n, "infeasible": bool(v.infeasibility),
                    "published_at": v.published_at.isoformat() if v.published_at else None})
    return out


@router.post("/timetable/versions", status_code=201)
def create_tt(body: TTVersionIn, ctx: Ctx = access(FT, "academics.timetable.administer")):
    y = ctx.db.get(AcademicYear, body.academic_year_id)
    if y is None:
        raise NotFound("Academic year not found")
    assert_year_editable(y, "timetable")
    n = (ctx.db.scalar(select(func.max(TimetableVersion.version_no)).where(
        TimetableVersion.academic_year_id == y.id)) or 0) + 1
    v = TimetableVersion(tenant_id=ctx.tenant_id, academic_year_id=y.id, version_no=n, status="draft",
                         days=body.days, periods_per_day=body.periods_per_day, generator=body.mode,
                         infeasibility=[], created_by=ctx.user_id)
    ctx.db.add(v)
    ctx.db.flush()
    if body.mode == "solver":
        lessons, _ = _lessons(ctx, y.id, body.section_ids)
        rooms = [RoomSpec(id=str(r.id), capacity=r.capacity, kind=r.kind) for r in ctx.db.scalars(select(Room))]
        blocked = {(str(b.user_id), b.day, b.period) for b in ctx.db.scalars(select(FacultyBlock))}
        res = solve(lessons, rooms, days=body.days, periods=body.periods_per_day, blocked=blocked)
        v.infeasibility, v.soft_score = res.infeasible, res.soft_score
        if res.ok:
            for sl in res.slots:
                ctx.db.add(TimetableSlot(tenant_id=ctx.tenant_id, version_id=v.id, section_id=uuid.UUID(sl["section"]),
                                         subject_id=uuid.UUID(sl["subject"]), user_id=uuid.UUID(sl["teacher"]),
                                         room_id=uuid.UUID(sl["room"]) if sl.get("room") else None, day=sl["day"],
                                         period=sl["period"], duration=sl["duration"]))
        ctx.db.flush()
    ctx.audit("timetable.version_created", "timetable_version", v.id,
              after={"mode": body.mode, "feasible": not v.infeasibility})
    return _tt_out(ctx, v)


@router.get("/timetable/versions/{version_id}")
def get_tt(version_id: uuid.UUID, ctx: Ctx = access(FT, "academics.timetable.administer")):
    v = ctx.db.get(TimetableVersion, version_id)
    if v is None:
        raise NotFound("Timetable version not found")
    return {**_tt_out(ctx, v), "conflicts": _conflicts(ctx, v)}


class SlotIn(BaseModel):
    section_id: uuid.UUID
    subject_id: uuid.UUID
    user_id: uuid.UUID
    room_id: uuid.UUID | None = None
    day: int = Field(ge=0, le=6)
    period: int = Field(ge=0, le=12)
    duration: int = Field(default=1, ge=1, le=4)


@router.post("/timetable/versions/{version_id}/slots", status_code=201)
def add_slot(version_id: uuid.UUID, body: SlotIn, ctx: Ctx = access(FT, "academics.timetable.administer")):
    v = ctx.db.get(TimetableVersion, version_id)
    if v is None:
        raise NotFound("Timetable version not found")
    if v.status != "draft":
        raise Conflict("Published versions are immutable; create a new draft", code="version_not_draft")
    s = TimetableSlot(tenant_id=ctx.tenant_id, version_id=v.id, **body.model_dump())
    ctx.db.add(s)
    ctx.db.flush()
    clashes = [c for c in _conflicts(ctx, v) if str(s.id) in c["slots"]]
    if clashes:
        raise Conflict("Slot conflicts with the grid", code="timetable_conflict", details=clashes)
    return {"id": str(s.id)}


@router.delete("/timetable/versions/{version_id}/slots/{slot_id}")
def delete_slot(version_id: uuid.UUID, slot_id: uuid.UUID, ctx: Ctx = access(FT, "academics.timetable.administer")):
    v = ctx.db.get(TimetableVersion, version_id)
    s = ctx.db.get(TimetableSlot, slot_id)
    if v is None or s is None or s.version_id != v.id:
        raise NotFound("Slot not found")
    if v.status != "draft":
        raise Conflict("Published versions are immutable", code="version_not_draft")
    ctx.db.delete(s)
    return {"ok": True}


@router.post("/timetable/versions/{version_id}/publish")
def publish_tt(version_id: uuid.UUID, ctx: Ctx = access(FT, "academics.timetable.publish")):
    v = ctx.db.get(TimetableVersion, version_id)
    if v is None:
        raise NotFound("Timetable version not found")
    if v.status != "draft":
        raise Conflict("Only drafts can be published", code="version_not_draft")
    if v.infeasibility or _conflicts(ctx, v):
        raise Unprocessable("Timetable has conflicts", code="timetable_conflict", details=_conflicts(ctx, v))
    if not ctx.db.scalar(select(func.count()).select_from(TimetableSlot).where(TimetableSlot.version_id == v.id)):
        raise Unprocessable("Timetable is empty", code="timetable_empty")
    prev = ctx.db.scalar(select(TimetableVersion).where(TimetableVersion.academic_year_id == v.academic_year_id,
                                                        TimetableVersion.status == "published"))
    ctx.db.execute(update(TimetableVersion).where(TimetableVersion.academic_year_id == v.academic_year_id,
                                                  TimetableVersion.status == "published")
                   .values(status="superseded"))  # previous kept for history
    v.status, v.published_at = "published", datetime.now(UTC)
    teachers, students = _affected_by(ctx, prev, v)
    from ..communications import service as connect

    for kind, ids in (("user", teachers), ("student", students)):
        for rid in ids:
            connect.send_notification(ctx.db, ctx.tenant_id, event="timetable_changed", recipient_type=kind,
                                      recipient_id=rid, channel="inapp", template_key="timetable_changed",
                                      data={"from": "the next school day"}, dedupe_key=f"tt:{v.id}:{kind}:{rid}")
    ctx.audit("timetable.published", "timetable_version", v.id,
              after={"notified_teachers": len(teachers), "notified_students": len(students)})
    return {"id": str(v.id), "status": v.status, "notified_teachers": len(teachers), "notified_students": len(students)}


def _affected_by(ctx: Ctx, prev: TimetableVersion | None, new: TimetableVersion) -> tuple[set, set]:
    """Teachers and students whose periods differ between the previous and new published versions (V4-08.02.05)."""
    def grid(ver):
        if ver is None:
            return set()
        return {(s.section_id, s.subject_id, s.user_id, s.room_id, s.day, s.period, s.duration)
                for s in ctx.db.scalars(select(TimetableSlot).where(TimetableSlot.version_id == ver.id))}
    changed = grid(prev) ^ grid(new)
    teachers = {c[2] for c in changed}
    sections = {c[0] for c in changed}
    students = set(ctx.db.scalars(select(Enrollment.student_id).where(Enrollment.section_id.in_(sections),
                                                                      Enrollment.status == "active"))) if sections else set()
    return teachers, students


def _slot_labels(ctx: Ctx, slots: list[TimetableSlot]) -> dict:
    """Display names for a set of slots (subject, teacher, section, room)."""
    from ..identity.models import User
    subj = {x.id: x for x in ctx.db.scalars(select(Subject).where(Subject.id.in_({s.subject_id for s in slots})))}
    users = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_({s.user_id for s in slots})))}
    secs = {x.id: x.name for x in ctx.db.scalars(select(Section).where(Section.id.in_({s.section_id for s in slots})))}
    rooms = {x.id: x.code for x in ctx.db.scalars(select(Room).where(Room.id.in_({s.room_id for s in slots if s.room_id})))}
    return {"subject": subj, "user": users, "section": secs, "room": rooms}


def _slot_view(s: TimetableSlot, lab: dict) -> dict:
    sub = lab["subject"].get(s.subject_id)
    return {"id": str(s.id), "day": s.day, "period": s.period, "duration": s.duration,
            "section_id": str(s.section_id), "section": lab["section"].get(s.section_id),
            "subject_id": str(s.subject_id), "subject": sub.name if sub else None, "subject_code": sub.code if sub else None,
            "user_id": str(s.user_id), "teacher": lab["user"].get(s.user_id),
            "room_id": str(s.room_id) if s.room_id else None, "room": lab["room"].get(s.room_id) if s.room_id else None}


def _published(ctx: Ctx) -> TimetableVersion | None:
    return ctx.db.scalar(select(TimetableVersion).where(TimetableVersion.status == "published")
                         .order_by(TimetableVersion.published_at.desc()))


@router.get("/timetable/sections/{section_id}")
def section_tt(section_id: uuid.UUID, ctx: Ctx = access(FT, "academics.timetable.read")):
    roles = set(ctx.principal.roles)
    if not (roles & STAFF_WIDE_ROLES or "faculty" in roles) and section_id not in _visible_sections(ctx):
        raise NotFound("Section not found")
    v = _published(ctx)
    if v is None:
        return {"version": None, "slots": []}
    slots = list(ctx.db.scalars(select(TimetableSlot).where(TimetableSlot.version_id == v.id,
                                                            TimetableSlot.section_id == section_id)))
    lab = _slot_labels(ctx, slots)
    return {"version": v.version_no, "days": v.days, "periods_per_day": v.periods_per_day,
            "slots": [_slot_view(s, lab) for s in slots]}


@router.get("/timetable/mine")
def my_tt(ctx: Ctx = access(FT, "academics.timetable.read")):
    v = _published(ctx)
    if v is None:
        return {"version": None, "slots": []}
    slots = list(ctx.db.scalars(select(TimetableSlot).where(TimetableSlot.version_id == v.id,
                                                            TimetableSlot.user_id == ctx.user_id)))
    lab = _slot_labels(ctx, slots)
    return {"version": v.version_no, "days": v.days, "periods_per_day": v.periods_per_day,
            "slots": [_slot_view(s, lab) for s in slots]}


class SubIn(BaseModel):
    slot_id: uuid.UUID
    on_date: date


@router.post("/timetable/substitutions", status_code=201)
def request_substitution(body: SubIn, ctx: Ctx = access(FT, "academics.timetable.administer")):
    slot = ctx.db.get(TimetableSlot, body.slot_id)
    v = ctx.db.get(TimetableVersion, slot.version_id) if slot else None
    if slot is None or v is None or v.status != "published":
        raise NotFound("Published slot not found")
    day = body.on_date.weekday()
    if day != slot.day:
        raise Unprocessable("Date does not fall on the slot's day", code="day_mismatch")
    faculty = set(ctx.db.scalars(select(TeachingAssignment.user_id).where(
        TeachingAssignment.academic_year_id == v.academic_year_id)))
    busy = set(ctx.db.scalars(select(TimetableSlot.user_id).where(
        TimetableSlot.version_id == v.id, TimetableSlot.day == slot.day,
        TimetableSlot.period <= slot.period + slot.duration - 1,
        TimetableSlot.period + TimetableSlot.duration - 1 >= slot.period)))
    blocked = set(ctx.db.scalars(select(FacultyBlock.user_id).where(FacultyBlock.day == slot.day,
                                                                    FacultyBlock.period == slot.period)))
    taken = set(ctx.db.scalars(select(SubstitutionRequest.substitute_user_id).join(
        TimetableSlot, TimetableSlot.id == SubstitutionRequest.slot_id).where(
        SubstitutionRequest.on_date == body.on_date, TimetableSlot.period == slot.period,
        SubstitutionRequest.status == "assigned")))
    free = faculty - busy - blocked - taken - {slot.user_id}
    qualified = set(ctx.db.scalars(select(TeachingAssignment.user_id).where(
        TeachingAssignment.academic_year_id == v.academic_year_id, TeachingAssignment.subject_id == slot.subject_id)))
    # qualified (teaches this subject) first, then other free staff (V4-08.02.06)
    cands = sorted(str(u) for u in free & qualified) + sorted(str(u) for u in free - qualified)
    r = SubstitutionRequest(tenant_id=ctx.tenant_id, slot_id=slot.id, on_date=body.on_date,
                            absent_user_id=slot.user_id, candidates=cands, status="open", created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    return {"id": str(r.id), "candidates": cands, "qualified": sorted(str(u) for u in free & qualified)}


@router.get("/timetable/substitutions")
def list_substitutions(on_date: date, ctx: Ctx = access(FT, "academics.timetable.administer")):
    from ..identity.models import User
    reqs = list(ctx.db.scalars(select(SubstitutionRequest).where(SubstitutionRequest.on_date == on_date)))
    slots = {s.id: s for s in ctx.db.scalars(select(TimetableSlot).where(TimetableSlot.id.in_([r.slot_id for r in reqs])))}
    lab = _slot_labels(ctx, list(slots.values()))
    uids = {u for r in reqs for u in [r.absent_user_id, r.substitute_user_id, *[uuid.UUID(c) for c in r.candidates]] if u}
    names = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(uids)))}
    return [{"id": str(r.id), "status": r.status, "slot": _slot_view(slots[r.slot_id], lab) if r.slot_id in slots else None,
             "absent": names.get(r.absent_user_id), "substitute": names.get(r.substitute_user_id),
             "candidates": [{"user_id": c, "name": names.get(uuid.UUID(c))} for c in r.candidates]} for r in reqs]


class SubAssignIn(BaseModel):
    substitute_user_id: uuid.UUID


@router.post("/timetable/substitutions/{sub_id}/assign")
def assign_substitution(sub_id: uuid.UUID, body: SubAssignIn, ctx: Ctx = access(FT, "academics.timetable.administer")):
    r = ctx.db.get(SubstitutionRequest, sub_id)
    if r is None:
        raise NotFound("Substitution not found")
    if str(body.substitute_user_id) not in r.candidates:
        raise Conflict("Substitute is not free for this period", code="substitute_unavailable")
    if r.status != "open":
        raise Conflict("Substitution already assigned", code="invalid_state")
    r.substitute_user_id, r.status, r.approved_by = body.substitute_user_id, "assigned", ctx.user_id
    slot = ctx.db.get(TimetableSlot, r.slot_id)
    if slot is not None:
        from ..communications import service as connect

        lab = _slot_labels(ctx, [slot])
        sub = lab["subject"].get(slot.subject_id)
        connect.send_notification(ctx.db, ctx.tenant_id, event="substitution_assigned", recipient_type="user",
                                  recipient_id=body.substitute_user_id, channel="inapp",
                                  template_key="substitution_assigned",
                                  data={"subject": sub.name if sub else "", "section": lab["section"].get(slot.section_id, ""),
                                        "date": r.on_date.isoformat(), "period": str(slot.period)},
                                  dedupe_key=f"sub:{r.id}:{body.substitute_user_id}")
    ctx.audit("timetable.substitution_assigned", "substitution_request", r.id,
              after={"substitute": str(body.substitute_user_id)})
    return {"id": str(r.id), "status": r.status}


# ----------------------------------------------------------------------------------------------- rollover
class RolloverIn(BaseModel):
    from_year_id: uuid.UUID
    to_year_id: uuid.UUID


def _run_out(run: RolloverRun, ctx: Ctx | None = None) -> dict:
    rows = [dict(r) for r in ro.effective_rows(run)]
    out = {"id": str(run.id), "status": run.status, "counts": run.preview.get("counts"),
           "rows": rows, "section_map": run.section_map, "executed_count": run.executed_count,
           "capacity": run.preview.get("capacity", []), "dues": run.preview.get("dues")}
    if ctx is None:
        return out
    # names for the review screen; counts reflect exceptions
    ids = [uuid.UUID(r["student_id"]) for r in rows]
    names = {st.id: st.full_name for st in ctx.db.scalars(select(Student).where(Student.id.in_(ids)))} if ids else {}
    sec_ids = {uuid.UUID(x) for r in rows for x in (r["from_section_id"], r.get("target_section_id")) if x}
    secs = {sc.id: sc.name for sc in ctx.db.scalars(select(Section).where(Section.id.in_(sec_ids)))} if sec_ids else {}
    fy, ty = ctx.db.get(AcademicYear, run.from_year_id), ctx.db.get(AcademicYear, run.to_year_id)
    eff = {k: 0 for k in ro.OUTCOMES}
    for r in rows:
        eff[r["outcome"]] += 1
        r["full_name"] = names.get(uuid.UUID(r["student_id"]))
        r["from_section"] = secs.get(uuid.UUID(r["from_section_id"]))
        r["target_section"] = secs.get(uuid.UUID(r["target_section_id"])) if r.get("target_section_id") else None
    out.update({"counts": eff, "from_year": fy.code if fy else None, "to_year": ty.code if ty else None,
                "created_by_me": run.created_by == ctx.user_id, "created_at": run.created_at.isoformat()})
    return out


@router.get("/rollover")
def rollover_runs(ctx: Ctx = access(FR, "academics.rollover.read")):
    years = {y.id: y.code for y in ctx.db.scalars(select(AcademicYear))}
    return [{"id": str(r.id), "status": r.status, "from_year": years.get(r.from_year_id), "to_year": years.get(r.to_year_id),
             "counts": r.preview.get("counts"), "executed_count": r.executed_count, "created_at": r.created_at.isoformat()}
            for r in ctx.db.scalars(select(RolloverRun).order_by(RolloverRun.created_at.desc()))]


@router.post("/rollover/preview", status_code=201)
def rollover_preview(body: RolloverIn, ctx: Ctx = access(FR, "academics.rollover.administer")):
    fy, ty = ctx.db.get(AcademicYear, body.from_year_id), ctx.db.get(AcademicYear, body.to_year_id)
    if fy is None or ty is None:
        raise NotFound("Academic year not found")
    run = ctx.db.scalar(select(RolloverRun).where(RolloverRun.from_year_id == fy.id, RolloverRun.to_year_id == ty.id,
                                                  RolloverRun.status.in_(("previewed", "approved", "executed"))))
    if run is not None and run.status != "previewed":
        return _run_out(run, ctx)
    preview, smap = ro.build_preview(ctx.db, ctx.tenant_id, fy, ty)
    if run is None:
        run = RolloverRun(tenant_id=ctx.tenant_id, from_year_id=fy.id, to_year_id=ty.id, status="previewed",
                          preview=preview, exceptions={}, section_map=smap, executed_count=0, created_by=ctx.user_id)
        ctx.db.add(run)
    else:
        run.preview, run.section_map = preview, smap
    ctx.db.flush()
    ctx.audit("rollover.previewed", "rollover_run", run.id, after=preview["counts"])
    return _run_out(run, ctx)


class ExceptionIn(BaseModel):
    student_id: uuid.UUID
    outcome: str = Field(pattern=r"^(promoted|retained|withdrawn|completed|backlog)$")
    reason: str = Field(min_length=5, max_length=500)


@router.post("/rollover/{run_id}/exceptions")
def rollover_exception(run_id: uuid.UUID, body: ExceptionIn, ctx: Ctx = access(FR, "academics.rollover.administer")):
    run = ctx.db.get(RolloverRun, run_id)
    if run is None:
        raise NotFound("Rollover run not found")
    if run.status != "previewed":
        raise Conflict("Exceptions are only allowed before approval", code="rollover_locked")
    row = next((r for r in run.preview["rows"] if r["student_id"] == str(body.student_id)), None)
    if row is None:
        raise NotFound("Student not in this rollover")
    smap = run.section_map.get(row["from_section_id"], {})
    target = {"promoted": smap.get("next"), "backlog": smap.get("next"), "retained": smap.get("same")}.get(body.outcome)
    if body.outcome in ("promoted", "backlog") and target is None:
        raise Unprocessable("No next section exists for promotion", code="no_next_section")
    run.exceptions = {**run.exceptions, str(body.student_id): {"outcome": body.outcome, "reason": body.reason,
                                                               "target_section_id": target}}
    ctx.audit("rollover.exception", "rollover_run", run.id, after=body.model_dump(mode="json"), reason=body.reason)
    return _run_out(run, ctx)


@router.post("/rollover/{run_id}/approve")
def rollover_approve(run_id: uuid.UUID, ctx: Ctx = access(FR, "academics.rollover.approve")):
    run = ctx.db.get(RolloverRun, run_id)
    if run is None:
        raise NotFound("Rollover run not found")
    if run.status != "previewed":
        raise Conflict("Rollover already approved", code="already_decided")
    if run.created_by == ctx.user_id:
        raise Forbidden("Preparer cannot approve the rollover", code="separation_of_duties")
    run.status, run.approved_by = "approved", ctx.user_id
    ctx.audit("rollover.approved", "rollover_run", run.id)
    return _run_out(run, ctx)


@router.post("/rollover/{run_id}/execute")
def rollover_execute(run_id: uuid.UUID, ctx: Ctx = access(FR, "academics.rollover.administer")):
    run = ctx.db.scalar(select(RolloverRun).where(RolloverRun.id == run_id).with_for_update())
    if run is None:
        raise NotFound("Rollover run not found")
    created = ro.execute(ctx.db, ctx.tenant_id, run, ctx.user_id)
    ctx.audit("rollover.executed", "rollover_run", run.id, after={"created": created})
    return {**_run_out(run, ctx), "created_now": created}


@router.get("/rollover/{run_id}")
def rollover_get(run_id: uuid.UUID, ctx: Ctx = access(FR, "academics.rollover.read")):
    run = ctx.db.get(RolloverRun, run_id)
    if run is None:
        raise NotFound("Rollover run not found")
    return _run_out(run, ctx)
