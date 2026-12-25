"""Examinations (V4-09), OBE (V4-18) and regulatory exports (V4-19)."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from ...core import outbox
from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import STAFF_WIDE_ROLES, get_student, student_scope
from ...core.storage import storage
from ...core.text import clean_plain
from ...core.uploads import accept_upload
from ..academics.models import AcademicYear, Enrollment, Program, Section, Subject, TeachingAssignment
from ..academics.ops_models import AttendanceRecord, AttendanceSession, Room
from ..academics.routes import assert_year_editable
from ..students.models import Guardian, GuardianStudent, Student, StudentExternalId
from . import rules as R
from . import vault
from .models import (
    AttainmentRun,
    CoMapping,
    ExamDeskMovement,
    ExamIncident,
    ExamPaper,
    ExamRegistration,
    ExamSchemeVersion,
    ExamSession,
    InvigilatorAssignment,
    MarkEntry,
    Outcome,
    PaperVersion,
    RegulatoryExport,
    RegulatoryTemplate,
    ResultVersion,
    Revaluation,
    Seating,
    VaultAccessLog,
    VaultQuestion,
)

router = APIRouter(prefix="/api/v1", tags=["exams"])
FE, FV, FRV, FO, FG = "academics.exams", "exams.vault", "exams.revaluation", "academics.obe", "integration.gov"
FLOW = {"draft": "registration", "registration": "marks_entry", "marks_entry": "moderation"}


def _session(ctx: Ctx, sid: uuid.UUID) -> ExamSession:
    s = ctx.db.get(ExamSession, sid)
    if s is None:
        raise NotFound("Exam session not found")
    return s


def _rules(ctx: Ctx, s: ExamSession) -> dict:
    return ctx.db.get(ExamSchemeVersion, s.scheme_version_id).rules


def _released(s: ExamSession) -> bool:
    return s.status == "published" and (s.publish_at is None or s.publish_at <= datetime.now(UTC))


# ----------------------------------------------------------------------------------------------- schemes & sessions
class SchemeIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    rules: dict = Field(default_factory=lambda: dict(R.DEFAULT_RULES))


@router.post("/exams/schemes", status_code=201)
def create_scheme(body: SchemeIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    try:
        R.validate_rules(body.rules)
    except ValueError as e:
        raise Unprocessable(str(e), code="invalid_rules") from None
    n = (ctx.db.scalar(select(func.max(ExamSchemeVersion.version_no)).where(ExamSchemeVersion.code == body.code)) or 0) + 1
    v = ExamSchemeVersion(tenant_id=ctx.tenant_id, code=body.code, version_no=n, rules=body.rules, created_by=ctx.user_id)
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("exam.scheme_version_created", "exam_scheme_version", v.id, after={"code": body.code, "version": n})
    return {"id": str(v.id), "version_no": n}


@router.get("/exams/schemes")
def list_schemes(ctx: Ctx = access(FE, "exams.exam.read")):
    return [{"id": str(v.id), "code": v.code, "version_no": v.version_no, "rules": v.rules}
            for v in ctx.db.scalars(select(ExamSchemeVersion).order_by(ExamSchemeVersion.code, ExamSchemeVersion.version_no))]


class SessionIn(BaseModel):
    academic_year_id: uuid.UUID
    name: str = Field(min_length=2, max_length=120)
    exam_type: str = Field(default="term", pattern=r"^(term|semester|supplementary|unit)$")
    scheme_version_id: uuid.UUID
    section_ids: list[uuid.UUID] = Field(min_length=1)
    min_attendance_pct: int = Field(default=75, ge=0, le=100)


def _session_out(s: ExamSession) -> dict:
    return {"id": str(s.id), "name": s.name, "exam_type": s.exam_type, "status": s.status,
            "section_ids": s.section_ids, "publish_at": s.publish_at.isoformat() if s.publish_at else None,
            "scheme_version_id": str(s.scheme_version_id), "min_attendance_pct": s.min_attendance_pct}


@router.post("/exams/sessions", status_code=201)
def create_session(body: SessionIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    y = ctx.db.get(AcademicYear, body.academic_year_id)
    if y is None or ctx.db.get(ExamSchemeVersion, body.scheme_version_id) is None:
        raise NotFound("Academic year or scheme not found")
    assert_year_editable(y, "exams")
    for sid in body.section_ids:
        sec = ctx.db.get(Section, sid)
        if sec is None or sec.academic_year_id != y.id:
            raise Unprocessable("Section is not in this academic year", code="section_year_mismatch")
    s = ExamSession(tenant_id=ctx.tenant_id, academic_year_id=y.id, name=body.name, exam_type=body.exam_type,
                    scheme_version_id=body.scheme_version_id, section_ids=[str(x) for x in body.section_ids],
                    min_attendance_pct=body.min_attendance_pct, status="draft", created_by=ctx.user_id)
    ctx.db.add(s)
    ctx.db.flush()
    ctx.audit("exam.session_created", "exam_session", s.id, after=body.model_dump(mode="json"))
    return _session_out(s)


@router.get("/exams/sessions")
def list_sessions(ctx: Ctx = access(FE, "exams.exam.read")):
    return [_session_out(s) for s in ctx.db.scalars(select(ExamSession).order_by(ExamSession.created_at.desc()))]


@router.post("/exams/sessions/{session_id}/advance")
def advance(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.administer")):
    s = _session(ctx, session_id)
    nxt = FLOW.get(s.status)
    if nxt is None:
        raise Conflict("Session cannot advance from this state", code="invalid_transition")
    before, s.status = s.status, nxt
    ctx.audit("exam.session_advanced", "exam_session", s.id, before={"status": before}, after={"status": nxt})
    return _session_out(s)


@router.post("/exams/sessions/{session_id}/approve")
def approve_session(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.result.publish")):
    s = _session(ctx, session_id)
    if s.status != "moderation":
        raise Conflict("Results must be moderated before approval", code="invalid_transition")
    entered = set(ctx.db.scalars(select(MarkEntry.entered_by).where(MarkEntry.session_id == s.id)))
    if ctx.user_id in entered:
        raise Forbidden("Mark entry staff cannot approve results", code="separation_of_duties")
    s.status, s.approved_by = "approved", ctx.user_id
    ctx.audit("exam.results_approved", "exam_session", s.id)
    return _session_out(s)


class PaperIn(BaseModel):
    subject_id: uuid.UUID
    on_date: date
    start_period: int = Field(default=1, ge=0, le=12)
    duration_min: int = Field(default=120, ge=15, le=360)


@router.post("/exams/sessions/{session_id}/papers", status_code=201)
def add_paper(session_id: uuid.UUID, body: PaperIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    s = _session(ctx, session_id)
    if s.status not in ("draft", "registration"):
        raise Conflict("Papers are fixed after registration", code="session_locked")
    if ctx.db.get(Subject, body.subject_id) is None:
        raise NotFound("Subject not found")
    p = ExamPaper(tenant_id=ctx.tenant_id, session_id=s.id, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(p)
    ctx.db.flush()
    return {"id": str(p.id)}


def _students(ctx: Ctx, s: ExamSession) -> list[Student]:
    return list(ctx.db.scalars(select(Student).join(Enrollment, Enrollment.student_id == Student.id).where(
        Enrollment.section_id.in_([uuid.UUID(x) for x in s.section_ids]), Enrollment.status == "active")
        .order_by(Student.admission_no)))


def _attendance_pct(ctx: Ctx, student_id, year_id) -> Decimal | None:
    rows = ctx.db.execute(select(AttendanceRecord.status).join(
        AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id).join(
        Section, Section.id == AttendanceSession.section_id).where(
        AttendanceRecord.student_id == student_id, AttendanceSession.period == 0,
        Section.academic_year_id == year_id)).scalars().all()
    if not rows:
        return None
    return R.r2(Decimal(sum(1 for r in rows if r in ("present", "late", "leave", "excused")) * 100) / Decimal(len(rows)))


@router.post("/exams/sessions/{session_id}/register")
def register(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.administer")):
    """Eligibility snapshot (attendance % at registration time) is frozen on the registration row."""
    s = _session(ctx, session_id)
    if s.status != "registration":
        raise Conflict("Session is not open for registration", code="invalid_state")
    out = {"registered": 0, "ineligible": 0}
    for st in _students(ctx, s):
        if ctx.db.scalar(select(ExamRegistration.id).where(ExamRegistration.session_id == s.id,
                                                           ExamRegistration.student_id == st.id)):
            continue
        pct = _attendance_pct(ctx, st.id, s.academic_year_id)
        eligible = pct is None or pct >= s.min_attendance_pct
        ctx.db.add(ExamRegistration(tenant_id=ctx.tenant_id, session_id=s.id, student_id=st.id, eligible=eligible,
                                    eligibility_snapshot={"attendance_pct": str(pct) if pct is not None else None,
                                                          "min_pct": s.min_attendance_pct,
                                                          "at": datetime.now(UTC).isoformat()}))
        out["registered"] += 1
        out["ineligible"] += 0 if eligible else 1
    ctx.db.flush()
    ctx.audit("exam.registered", "exam_session", s.id, after=out)
    return out


@router.get("/exams/sessions/{session_id}/registrations")
def registrations(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.read")):
    regs = list(ctx.db.scalars(select(ExamRegistration).where(ExamRegistration.session_id == session_id)))
    sts = {st.id: st for st in ctx.db.scalars(select(Student).where(Student.id.in_({r.student_id for r in regs})))}
    out = [{"id": str(r.id), "student_id": str(r.student_id), "eligible": r.eligible,
            "full_name": sts[r.student_id].full_name if r.student_id in sts else None,
            "admission_no": sts[r.student_id].admission_no if r.student_id in sts else None,
            "snapshot": r.eligibility_snapshot, "exception_reason": r.exception_reason,
            "accommodations": r.accommodations, "hall_ticket_requested": r.hall_ticket_requested} for r in regs]
    return sorted(out, key=lambda x: x["admission_no"] or "")


class ExceptionIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)
    accommodations: dict = Field(default_factory=dict)


@router.post("/exams/registrations/{reg_id}/exception")
def eligibility_exception(reg_id: uuid.UUID, body: ExceptionIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    r = ctx.db.get(ExamRegistration, reg_id)
    if r is None:
        raise NotFound("Registration not found")
    r.eligible, r.exception_reason = True, body.reason
    if body.accommodations:
        r.accommodations = _accommodations(body.accommodations)
    ctx.audit("exam.eligibility_exception", "exam_registration", r.id, reason=body.reason)
    return {"id": str(r.id), "eligible": True}


ACCOMMODATION_KEYS = {"extra_time_min": int, "scribe": bool, "reader": bool, "ground_floor": bool, "large_print": bool,
                      "braille": bool, "separate_room": bool}


def _accommodations(raw: dict) -> dict:
    """Only the arrangement is kept (V4-09.02.05): never a diagnosis or reason. Unknown keys are refused."""
    bad = sorted(set(raw) - set(ACCOMMODATION_KEYS))
    if bad:
        raise Unprocessable("Only exam arrangements can be recorded here, not reasons", code="invalid_accommodation",
                            details={"unknown": bad, "allowed": sorted(ACCOMMODATION_KEYS)})
    out = {}
    for k, v in raw.items():
        if ACCOMMODATION_KEYS[k] is int:
            if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 180:
                raise Unprocessable("Extra time is minutes between 0 and 180", code="invalid_accommodation")
            if v:
                out[k] = v
        elif v is True:
            out[k] = True
    return out


class AccommodationIn(BaseModel):
    accommodations: dict = Field(default_factory=dict)


@router.post("/exams/registrations/{reg_id}/accommodations")
def set_accommodations(reg_id: uuid.UUID, body: AccommodationIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    """Approved exam arrangements (extra time, scribe, accessible formats) without changing eligibility."""
    r = ctx.db.get(ExamRegistration, reg_id)
    if r is None:
        raise NotFound("Registration not found")
    before = dict(r.accommodations or {})
    r.accommodations = _accommodations(body.accommodations)
    ctx.audit("exam.accommodations_set", "exam_registration", r.id, before=before, after=r.accommodations)
    return {"id": str(r.id), "eligible": r.eligible, "accommodations": r.accommodations}


@router.post("/exams/sessions/{session_id}/hall-tickets")
def hall_tickets(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.administer")):
    s = _session(ctx, session_id)
    regs = list(ctx.db.scalars(select(ExamRegistration).where(ExamRegistration.session_id == s.id)))
    issued = skipped = 0
    for r in regs:
        if not r.eligible:
            skipped += 1
            continue
        outbox.emit(ctx.db, "documents.issue_requested", f"hall_ticket:{r.id}",
                    {"doc_type": "hall_ticket", "subject_type": "student", "subject_id": str(r.student_id),
                     "source_key": f"hall_ticket:{r.id}", "requested_by": str(ctx.user_id),
                     "data": {"exam_session": s.name, "registration_id": str(r.id),
                              "accommodations": ", ".join(f"{k}: {v}" for k, v in (r.accommodations or {}).items())}},
                    tenant_id=ctx.tenant_id)
        r.hall_ticket_requested = True
        issued += 1
    ctx.audit("exam.hall_tickets_requested", "exam_session", s.id, after={"issued": issued, "skipped": skipped})
    return {"requested": issued, "skipped_ineligible": skipped}


class SeatingIn(BaseModel):
    room_ids: list[uuid.UUID] = Field(min_length=1)


def _overlapping_papers(ctx: Ctx, p: ExamPaper) -> list[uuid.UUID]:
    return [x.id for x in ctx.db.scalars(select(ExamPaper).where(ExamPaper.on_date == p.on_date,
                                                                 ExamPaper.start_period == p.start_period,
                                                                 ExamPaper.id != p.id))]


@router.post("/exams/papers/{paper_id}/seating")
def seating(paper_id: uuid.UUID, body: SeatingIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    p = ctx.db.get(ExamPaper, paper_id)
    if p is None:
        raise NotFound("Paper not found")
    others = _overlapping_papers(ctx, p)
    if others:
        used = set(ctx.db.scalars(select(Seating.room_id).where(Seating.paper_id.in_(others))))
        clash = [str(r) for r in body.room_ids if r in used]
        if clash:
            raise Conflict("Rooms already used by a concurrent paper", code="room_conflict", details=clash)
    rooms = [ctx.db.get(Room, r) for r in body.room_ids]
    if any(r is None for r in rooms):
        raise NotFound("Room not found")
    regs = list(ctx.db.scalars(select(ExamRegistration.student_id).where(
        ExamRegistration.session_id == p.session_id, ExamRegistration.eligible.is_(True))))
    if others:  # a student cannot sit two papers at the same time
        double = ctx.db.scalars(select(Seating.student_id).where(Seating.paper_id.in_(others),
                                                                 Seating.student_id.in_(regs))).all()
        if double:
            raise Conflict("Some students are already seated for a paper at the same time", code="student_conflict",
                           details=[str(x) for x in double[:20]])
    if sum(r.capacity for r in rooms) < len(regs):
        raise Unprocessable("Room capacity is insufficient", code="capacity_insufficient",
                            details={"needed": len(regs), "available": sum(r.capacity for r in rooms)})
    ctx.db.query(Seating).filter(Seating.paper_id == p.id).delete()
    i = 0
    for room in rooms:
        for seat in range(1, room.capacity + 1):
            if i >= len(regs):
                break
            ctx.db.add(Seating(tenant_id=ctx.tenant_id, paper_id=p.id, student_id=regs[i], room_id=room.id, seat_no=seat))
            i += 1
    ctx.db.flush()
    return {"seated": i}


@router.get("/exams/papers/{paper_id}/seating")
def seating_plan(paper_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.read")):
    """Seat plan and invigilators for one paper, plus the rooms that can be used (rooms of concurrent papers marked)."""
    from ..identity.models import User

    p = ctx.db.get(ExamPaper, paper_id)
    if p is None:
        raise NotFound("Paper not found")
    rooms = {r.id: r for r in ctx.db.scalars(select(Room).order_by(Room.code))}
    others = _overlapping_papers(ctx, p)
    busy = set(ctx.db.scalars(select(Seating.room_id).where(Seating.paper_id.in_(others)))) if others else set()
    seats = list(ctx.db.scalars(select(Seating).where(Seating.paper_id == p.id).order_by(Seating.room_id, Seating.seat_no)))
    sts = {st.id: st for st in ctx.db.scalars(select(Student).where(Student.id.in_({x.student_id for x in seats})))}
    inv = list(ctx.db.scalars(select(InvigilatorAssignment).where(InvigilatorAssignment.paper_id == p.id)))
    names = dict(ctx.db.execute(select(User.id, User.full_name).where(User.id.in_({i.user_id for i in inv})))) if inv else {}
    return {"rooms": [{"id": str(r.id), "code": r.code, "capacity": r.capacity, "kind": r.kind, "busy": r.id in busy}
                      for r in rooms.values()],
            "seats": [{"room": rooms[x.room_id].code if x.room_id in rooms else None, "seat_no": x.seat_no,
                       "student_id": str(x.student_id), "full_name": sts[x.student_id].full_name if x.student_id in sts else None,
                       "admission_no": sts[x.student_id].admission_no if x.student_id in sts else None} for x in seats],
            "invigilators": [{"room": rooms[i.room_id].code if i.room_id in rooms else None, "room_id": str(i.room_id),
                              "user_id": str(i.user_id), "name": names.get(i.user_id)} for i in inv]}


class InvigIn(BaseModel):
    room_id: uuid.UUID
    user_id: uuid.UUID


@router.post("/exams/papers/{paper_id}/invigilators", status_code=201)
def invigilator(paper_id: uuid.UUID, body: InvigIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    p = ctx.db.get(ExamPaper, paper_id)
    if p is None:
        raise NotFound("Paper not found")
    others = _overlapping_papers(ctx, p)
    if others and ctx.db.scalar(select(InvigilatorAssignment.id).where(InvigilatorAssignment.paper_id.in_(others),
                                                                       InvigilatorAssignment.user_id == body.user_id)):
        raise Conflict("Invigilator already assigned to a concurrent paper", code="invigilator_conflict")
    s = _session(ctx, p.session_id)
    if ctx.db.scalar(select(TeachingAssignment.id).where(
            TeachingAssignment.user_id == body.user_id, TeachingAssignment.subject_id == p.subject_id,
            TeachingAssignment.section_id.in_([uuid.UUID(x) for x in s.section_ids]))):
        raise Conflict("Subject teacher cannot invigilate their own paper", code="invigilator_conflict_of_interest")
    a = InvigilatorAssignment(tenant_id=ctx.tenant_id, paper_id=p.id, room_id=body.room_id, user_id=body.user_id)
    ctx.db.add(a)
    ctx.db.flush()
    return {"id": str(a.id)}


class IncidentIn(BaseModel):
    student_id: uuid.UUID | None = None
    kind: str = Field(pattern=r"^(malpractice|booklet|disruption|medical)$")
    detail: str = Field(min_length=5, max_length=2000)


@router.post("/exams/papers/{paper_id}/incidents", status_code=201)
def incident(paper_id: uuid.UUID, body: IncidentIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    if ctx.db.get(ExamPaper, paper_id) is None:
        raise NotFound("Paper not found")
    i = ExamIncident(tenant_id=ctx.tenant_id, paper_id=paper_id, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(i)
    ctx.db.flush()
    ctx.audit("exam.incident", "exam_incident", i.id, after={"kind": body.kind})
    return {"id": str(i.id)}


# ----------------------------------------------------------------------------------------- exam desk ledger
DESK_ITEMS = ("question_paper", "answer_booklet")


class DeskMoveIn(BaseModel):
    item: str = Field(pattern=r"^(question_paper|answer_booklet)$")
    action: str = Field(pattern=r"^(stock_in|issue|return_used|return_unused|spoiled)$")
    quantity: int = Field(ge=1, le=5000)
    room_id: uuid.UUID | None = None
    handed_to: uuid.UUID | None = None
    serial_from: str | None = Field(default=None, max_length=40)
    serial_to: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=300)


class DeskCloseIn(BaseModel):
    explanation: str | None = Field(default=None, min_length=5, max_length=1000)


def _desk(ctx: Ctx, p: ExamPaper) -> dict:
    """Balances per room and at the desk, computed from the append-only movements."""
    moves = list(ctx.db.scalars(select(ExamDeskMovement).where(ExamDeskMovement.paper_id == p.id)
                                .order_by(ExamDeskMovement.created_at)))
    seated = dict(ctx.db.execute(select(Seating.room_id, func.count()).where(Seating.paper_id == p.id)
                                 .group_by(Seating.room_id)).all())
    rooms = {r.id: r.code for r in ctx.db.scalars(select(Room).where(Room.id.in_(set(seated) | {m.room_id for m in moves})))}
    desk = {i: 0 for i in DESK_ITEMS}
    per: dict = {}
    for m in moves:
        if m.action == "stock_in":
            desk[m.item] += m.quantity
            continue
        r = per.setdefault(m.room_id, {i: {"issued": 0, "return_used": 0, "return_unused": 0, "spoiled": 0} for i in DESK_ITEMS})
        if m.action == "issue":
            r[m.item]["issued"] += m.quantity
            desk[m.item] -= m.quantity
        else:
            r[m.item][m.action] += m.quantity
            if m.action == "return_unused":
                desk[m.item] += m.quantity
    out_rooms = []
    for rid in sorted(set(seated) | set(per), key=lambda x: rooms.get(x, "")):
        r = per.get(rid) or {i: {"issued": 0, "return_used": 0, "return_unused": 0, "spoiled": 0} for i in DESK_ITEMS}
        bal = {i: r[i]["issued"] - r[i]["return_used"] - r[i]["return_unused"] - r[i]["spoiled"] for i in DESK_ITEMS}
        out_rooms.append({"room_id": str(rid), "room": rooms.get(rid), "seated": seated.get(rid, 0), **{
            i: {**r[i], "outstanding": bal[i]} for i in DESK_ITEMS}})
    unaccounted = [x["room"] for x in out_rooms if any(x[i]["outstanding"] for i in DESK_ITEMS)]
    return {"paper_id": str(p.id), "on_date": p.on_date.isoformat(), "desk_stock": desk, "rooms": out_rooms,
            "unaccounted_rooms": unaccounted, "closed_at": p.desk_closed_at.isoformat() if p.desk_closed_at else None,
            "movements": [{"item": m.item, "action": m.action, "quantity": m.quantity, "room": rooms.get(m.room_id),
                           "serial_from": m.serial_from, "serial_to": m.serial_to, "at": m.created_at.isoformat()}
                          for m in moves]}


@router.get("/exams/papers/{paper_id}/desk")
def exam_desk(paper_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.administer")):
    p = ctx.db.get(ExamPaper, paper_id)
    if p is None:
        raise NotFound("Paper not found")
    return _desk(ctx, p)


@router.post("/exams/papers/{paper_id}/desk/movements", status_code=201)
def exam_desk_move(paper_id: uuid.UUID, body: DeskMoveIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    """Question papers leave the desk only on the exam day and only to a seated room's assigned invigilator; nothing
    can come back from a room beyond what went there, and the desk cannot issue more than it holds."""
    from aakshara.core.clock import institution_today

    p = ctx.db.scalar(select(ExamPaper).where(ExamPaper.id == paper_id).with_for_update())
    if p is None:
        raise NotFound("Paper not found")
    if p.desk_closed_at is not None:
        raise Conflict("The exam desk for this paper is closed", code="desk_closed")
    state = _desk(ctx, p)
    if body.action != "stock_in":
        if body.room_id is None:
            raise Unprocessable("Choose the room", code="room_required")
        room = next((r for r in state["rooms"] if r["room_id"] == str(body.room_id)), None)
        if room is None or not room["seated"]:
            raise Unprocessable("No students are seated in that room for this paper", code="room_not_seated")
        if body.action == "issue":
            if body.item == "question_paper" and p.on_date != institution_today():
                raise Conflict("Question papers are released to rooms only on the exam day", code="not_exam_day")
            if body.handed_to is None or not ctx.db.scalar(select(InvigilatorAssignment.id).where(
                    InvigilatorAssignment.paper_id == p.id, InvigilatorAssignment.room_id == body.room_id,
                    InvigilatorAssignment.user_id == body.handed_to)):
                raise Unprocessable("Hand over only to the invigilator assigned to that room", code="not_room_invigilator")
            if body.quantity > state["desk_stock"][body.item]:
                raise Conflict("The desk does not hold that many", code="desk_stock_insufficient")
        elif body.quantity > room[body.item]["outstanding"]:
            raise Conflict("More than the room still holds", code="room_balance_exceeded")
    m = ExamDeskMovement(tenant_id=ctx.tenant_id, paper_id=p.id, room_id=body.room_id, item=body.item,
                         action=body.action, quantity=body.quantity, handed_to=body.handed_to,
                         serial_from=clean_plain(body.serial_from) if body.serial_from else None,
                         serial_to=clean_plain(body.serial_to) if body.serial_to else None,
                         note=clean_plain(body.note) if body.note else None, created_by=ctx.user_id)
    ctx.db.add(m)
    ctx.db.flush()
    ctx.audit("exam.desk_movement", "exam_desk_movement", m.id,
              after={"item": body.item, "action": body.action, "quantity": body.quantity})
    return _desk(ctx, p)


@router.post("/exams/papers/{paper_id}/desk/close")
def exam_desk_close(paper_id: uuid.UUID, body: DeskCloseIn, ctx: Ctx = access(FE, "exams.exam.administer")):
    """Close the desk once every room has accounted for its papers and booklets. A shortfall can be closed only with
    an explanation, which is recorded as a booklet incident for each room concerned."""
    p = ctx.db.scalar(select(ExamPaper).where(ExamPaper.id == paper_id).with_for_update())
    if p is None:
        raise NotFound("Paper not found")
    if p.desk_closed_at is not None:
        raise Conflict("Already closed", code="desk_closed")
    state = _desk(ctx, p)
    if state["unaccounted_rooms"]:
        if not body.explanation:
            raise Conflict("Some rooms have not returned everything: " + ", ".join(r or "?" for r in state["unaccounted_rooms"]),
                           code="desk_unaccounted")
        for r in state["rooms"]:
            if any(r[i]["outstanding"] for i in DESK_ITEMS):
                parts = [f"{r[i]['outstanding']} {i.replace('_', ' ')}(s)" for i in DESK_ITEMS if r[i]["outstanding"]]
                inc = ExamIncident(tenant_id=ctx.tenant_id, paper_id=p.id, kind="booklet", created_by=ctx.user_id,
                                   detail=f"Room {r['room']}: not returned {', '.join(parts)}. {clean_plain(body.explanation)}")
                ctx.db.add(inc)
                ctx.db.flush()
                ctx.audit("exam.incident", "exam_incident", inc.id, after={"kind": "booklet"})
    p.desk_closed_at, p.desk_closed_by = datetime.now(UTC), ctx.user_id
    ctx.audit("exam.desk_closed", "exam_paper", p.id, after={"unaccounted_rooms": state["unaccounted_rooms"]})
    return _desk(ctx, p)


# ----------------------------------------------------------------------------------------------- vault
def _vlog(ctx: Ctx, obj_type: str, obj_id, action: str, outcome: str) -> None:
    ctx.db.add(VaultAccessLog(tenant_id=ctx.tenant_id, user_id=ctx.user_id, object_type=obj_type, object_id=obj_id,
                              action=action, outcome=outcome))
    ctx.db.flush()


class QuestionIn(BaseModel):
    subject_id: uuid.UUID
    topic: str = Field(min_length=2, max_length=120)
    outcome_code: str | None = Field(default=None, max_length=20)
    difficulty: str = Field(default="medium", pattern=r"^(easy|medium|hard)$")
    marks: int = Field(ge=1, le=100)
    qtype: str = Field(default="descriptive", pattern=r"^(descriptive|mcq|short)$")
    body: str = Field(min_length=5, max_length=10000)
    answer_key: str | None = Field(default=None, max_length=10000)


@router.post("/exams/vault/questions", status_code=201)
def vault_add(body: QuestionIn, ctx: Ctx = access(FV, "exams.vault.author")):
    q = VaultQuestion(tenant_id=ctx.tenant_id, subject_id=body.subject_id, topic=body.topic,
                      outcome_code=body.outcome_code, difficulty=body.difficulty, marks=body.marks, qtype=body.qtype,
                      body_enc=vault.encrypt(ctx.tenant_id, body.body),
                      answer_key_enc=vault.encrypt(ctx.tenant_id, body.answer_key) if body.answer_key else None,
                      author_user_id=ctx.user_id, status="draft", created_by=ctx.user_id)
    ctx.db.add(q)
    ctx.db.flush()
    _vlog(ctx, "question", q.id, "create", "allowed")
    return {"id": str(q.id)}


@router.get("/exams/vault/questions")
def vault_index(subject_id: uuid.UUID, ctx: Ctx = access(FV, "exams.vault.review")):
    """Metadata only, per subject: no free-text search over confidential content."""
    _vlog(ctx, "subject", subject_id, "index", "allowed")
    return [{"id": str(q.id), "topic": q.topic, "difficulty": q.difficulty, "marks": q.marks, "status": q.status}
            for q in ctx.db.scalars(select(VaultQuestion).where(VaultQuestion.subject_id == subject_id))]


@router.get("/exams/vault/questions/{qid}")
def vault_get(qid: uuid.UUID, ctx: Ctx = access(FV, "exams.vault.author")):
    q = ctx.db.get(VaultQuestion, qid)
    if q is None:
        raise NotFound("Question not found")
    if q.author_user_id != ctx.user_id and "exams.vault.review" not in ctx.principal.permissions:
        _vlog(ctx, "question", q.id, "view", "denied")
        ctx.db.commit()
        raise Forbidden("Not permitted to view this question", code="vault_denied")
    _vlog(ctx, "question", q.id, "view", "allowed")
    return {"id": str(q.id), "topic": q.topic, "status": q.status, "body": vault.decrypt(ctx.tenant_id, q.body_enc),
            "answer_key": vault.decrypt(ctx.tenant_id, q.answer_key_enc) if q.answer_key_enc else None}


class ReviewIn(BaseModel):
    approve: bool
    reason: str = Field(default="reviewed", max_length=500)


@router.post("/exams/vault/questions/{qid}/review")
def vault_review(qid: uuid.UUID, body: ReviewIn, ctx: Ctx = access(FV, "exams.vault.review")):
    q = ctx.db.get(VaultQuestion, qid)
    if q is None:
        raise NotFound("Question not found")
    if q.author_user_id == ctx.user_id:
        _vlog(ctx, "question", q.id, "review", "denied")
        ctx.db.commit()
        raise Forbidden("Authors cannot review their own questions", code="separation_of_duties")
    q.status = "reviewed" if body.approve else "rejected"
    _vlog(ctx, "question", q.id, "review", "allowed")
    return {"id": str(q.id), "status": q.status}


class PaperVersionIn(BaseModel):
    question_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    blueprint: dict = Field(default_factory=dict)


@router.post("/exams/papers/{paper_id}/vault-versions", status_code=201)
def paper_version(paper_id: uuid.UUID, body: PaperVersionIn, ctx: Ctx = access(FV, "exams.vault.author")):
    p = ctx.db.get(ExamPaper, paper_id)
    if p is None:
        raise NotFound("Paper not found")
    qs = list(ctx.db.scalars(select(VaultQuestion).where(VaultQuestion.id.in_(body.question_ids))))
    if len(qs) != len(set(body.question_ids)) or any(q.status != "reviewed" or q.subject_id != p.subject_id for q in qs):
        raise Unprocessable("All questions must be reviewed and belong to the paper's subject", code="questions_invalid")
    n = (ctx.db.scalar(select(func.max(PaperVersion.version_no)).where(PaperVersion.paper_id == p.id)) or 0) + 1
    v = PaperVersion(tenant_id=ctx.tenant_id, paper_id=p.id, version_no=n, question_ids=[str(x) for x in body.question_ids],
                     blueprint=body.blueprint, author_user_id=ctx.user_id, status="draft", created_by=ctx.user_id)
    ctx.db.add(v)
    ctx.db.flush()
    _vlog(ctx, "paper_version", v.id, "create", "allowed")
    return {"id": str(v.id), "version_no": n}


class ReleaseIn(BaseModel):
    release_at: datetime


@router.post("/exams/vault/paper-versions/{vid}/approve")
def paper_approve(vid: uuid.UUID, body: ReleaseIn, ctx: Ctx = access(FV, "exams.vault.review")):
    v = ctx.db.get(PaperVersion, vid)
    if v is None:
        raise NotFound("Paper version not found")
    if v.author_user_id == ctx.user_id:
        raise Forbidden("Author cannot approve their own paper", code="separation_of_duties")
    if v.status != "draft":
        raise Conflict("Paper version already approved", code="already_decided")
    v.status, v.reviewer_user_id, v.release_at = "approved", ctx.user_id, body.release_at
    _vlog(ctx, "paper_version", v.id, "approve", "allowed")
    ctx.audit("vault.paper_approved", "vault_paper_version", v.id, after={"release_at": body.release_at.isoformat()})
    return {"id": str(v.id), "status": v.status}


@router.get("/exams/vault/paper-versions/{vid}")
def paper_get(vid: uuid.UUID, ctx: Ctx = access(FV, "exams.vault.read")):
    v = ctx.db.get(PaperVersion, vid)
    if v is None:
        raise NotFound("Paper version not found")
    now = datetime.now(UTC)
    insider = ctx.user_id in (v.author_user_id, v.reviewer_user_id)
    released = v.status in ("approved", "released") and v.release_at is not None and v.release_at <= now
    if not insider and not (released and "exams.vault.release" in ctx.principal.permissions):
        _vlog(ctx, "paper_version", v.id, "view", "denied")
        ctx.db.commit()
        raise Forbidden("Paper is not released yet", code="vault_not_released")
    _vlog(ctx, "paper_version", v.id, "view", "allowed")
    qs = ctx.db.scalars(select(VaultQuestion).where(VaultQuestion.id.in_([uuid.UUID(x) for x in v.question_ids])))
    return {"id": str(v.id), "version_no": v.version_no, "status": v.status,
            "questions": [{"id": str(q.id), "marks": q.marks, "body": vault.decrypt(ctx.tenant_id, q.body_enc)} for q in qs]}


@router.get("/exams/vault/access-log")
def vault_log(ctx: Ctx = access(FV, "exams.vault.read")):
    return [{"user_id": str(x.user_id), "object_type": x.object_type, "object_id": str(x.object_id),
             "action": x.action, "outcome": x.outcome, "at": x.created_at.isoformat()}
            for x in ctx.db.scalars(select(VaultAccessLog).order_by(VaultAccessLog.created_at.desc()).limit(500))]


# ----------------------------------------------------------------------------------------------- marks
def _can_enter(ctx: Ctx, s: ExamSession, subject_id) -> list[uuid.UUID]:
    """Sections of this session the caller may enter marks for in this subject."""
    secs = [uuid.UUID(x) for x in s.section_ids]
    if "exam_controller" in ctx.principal.roles:
        return secs
    return list(ctx.db.scalars(select(TeachingAssignment.section_id).where(
        TeachingAssignment.user_id == ctx.user_id, TeachingAssignment.subject_id == subject_id,
        TeachingAssignment.section_id.in_(secs))))


@router.get("/exams/marks/assignments")
def mark_assignments(ctx: Ctx = access(FE, "exams.marks.read")):
    out = []
    for s in ctx.db.scalars(select(ExamSession).where(ExamSession.status == "marks_entry")):
        for p in ctx.db.scalars(select(ExamPaper).where(ExamPaper.session_id == s.id)):
            if _can_enter(ctx, s, p.subject_id):
                sub = ctx.db.get(Subject, p.subject_id)
                out.append({"session_id": str(s.id), "session": s.name, "subject_id": str(p.subject_id),
                            "subject": sub.name if sub else None, "subject_code": sub.code if sub else None})
    return out


MARK_READERS = {"exam_controller", "hod", "principal", "institution_owner"}


@router.get("/exams/sessions/{session_id}/overview")
def session_overview(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.read")):
    """One screen's worth of an exam: sections, papers with marks progress, registration counts, scheme components."""
    s = _session(ctx, session_id)
    secs = [ctx.db.get(Section, uuid.UUID(x)) for x in s.section_ids]
    regs = list(ctx.db.scalars(select(ExamRegistration).where(ExamRegistration.session_id == s.id)))
    eligible = {r.student_id for r in regs if r.eligible}
    comps = _rules(ctx, s)["components"]
    papers = []
    for p in ctx.db.scalars(select(ExamPaper).where(ExamPaper.session_id == s.id).order_by(ExamPaper.on_date)):
        sub = ctx.db.get(Subject, p.subject_id)
        done = ctx.db.execute(select(MarkEntry.student_id).where(MarkEntry.session_id == s.id,
                                                                 MarkEntry.subject_id == p.subject_id)
                              .group_by(MarkEntry.student_id)
                              .having(func.count(MarkEntry.id) >= len(comps))).scalars().all()
        papers.append({"id": str(p.id), "subject_id": str(p.subject_id), "subject": sub.name if sub else None,
                       "subject_code": sub.code if sub else None, "on_date": p.on_date.isoformat(),
                       "duration_min": p.duration_min, "marks_complete": len(set(done) & eligible) if eligible else len(done),
                       "can_enter": bool(_can_enter(ctx, s, p.subject_id)) and "exams.marks.enter" in ctx.principal.permissions})
    year = ctx.db.get(AcademicYear, s.academic_year_id)
    entered_by_me = ctx.db.scalar(select(MarkEntry.id).where(MarkEntry.session_id == s.id,
                                                            MarkEntry.entered_by == ctx.user_id).limit(1)) is not None
    return {**_session_out(s), "academic_year": year.code if year else None,
            "sections": [{"id": str(x.id), "name": x.name} for x in secs if x is not None],
            "components": comps, "papers": papers,
            "registered": len(regs), "eligible": len(eligible), "ineligible": len(regs) - len(eligible),
            "entered_by_me": entered_by_me, "approved_by_me": s.approved_by == ctx.user_id}


@router.get("/exams/sessions/{session_id}/marksheet")
def marksheet(session_id: uuid.UUID, subject_id: uuid.UUID, ctx: Ctx = access(FE, "exams.marks.read")):
    """Students x components grid for one paper, limited to the sections the caller may see."""
    s = _session(ctx, session_id)
    mine = _can_enter(ctx, s, subject_id)
    if set(ctx.principal.roles) & MARK_READERS:
        secs = [uuid.UUID(x) for x in s.section_ids]
    elif mine:
        secs = mine
    else:
        raise Forbidden("You are not assigned to this subject", code="not_assigned")
    sub = ctx.db.get(Subject, subject_id)
    regs = {r.student_id: r for r in ctx.db.scalars(select(ExamRegistration).where(ExamRegistration.session_id == s.id))}
    entries: dict = {}
    for m in ctx.db.scalars(select(MarkEntry).where(MarkEntry.session_id == s.id, MarkEntry.subject_id == subject_id)):
        entries.setdefault(m.student_id, {})[m.component] = {"marks": m.marks, "code": m.code, "version": m.version,
                                                             "moderation_delta": m.moderation_delta}
    rows = ctx.db.execute(select(Student, Enrollment, Section).join(Enrollment, Enrollment.student_id == Student.id)
                          .join(Section, Section.id == Enrollment.section_id)
                          .where(Enrollment.section_id.in_(secs), Enrollment.status == "active")
                          .order_by(Section.name, Student.admission_no)).all()
    return {"session": _session_out(s), "subject": {"id": str(subject_id), "name": sub.name if sub else None,
                                                    "code": sub.code if sub else None},
            "components": _rules(ctx, s)["components"],
            "editable": s.status == "marks_entry" and bool(mine) and "exams.marks.enter" in ctx.principal.permissions,
            "students": [{"student_id": str(st.id), "full_name": st.full_name, "admission_no": st.admission_no,
                          "section": sec.name, "roll_no": e.roll_no,
                          "eligible": regs[st.id].eligible if st.id in regs else None,
                          "entries": entries.get(st.id, {})} for st, e, sec in rows]}


class MarkIn(BaseModel):
    student_id: uuid.UUID
    component: str = Field(min_length=1, max_length=30)
    marks: int | None = Field(default=None, ge=0, le=1000)
    code: str | None = Field(default=None, pattern=r"^(AB|MP|EX)$")
    version: int | None = None  # required when updating an existing entry


class MarksIn(BaseModel):
    subject_id: uuid.UUID
    entries: list[MarkIn] = Field(min_length=1, max_length=500)


@router.post("/exams/sessions/{session_id}/marks")
def enter_marks(session_id: uuid.UUID, body: MarksIn, ctx: Ctx = access(FE, "exams.marks.enter")):
    s = _session(ctx, session_id)
    if s.status != "marks_entry":
        raise Conflict("Marks entry is closed", code="marks_entry_closed")
    secs = _can_enter(ctx, s, body.subject_id)
    if not secs:
        raise Forbidden("You are not assigned to this subject", code="not_assigned")
    allowed = set(ctx.db.scalars(select(Enrollment.student_id).where(Enrollment.section_id.in_(secs),
                                                                     Enrollment.status == "active")))
    comps = {c["key"]: int(c["max"]) for c in _rules(ctx, s)["components"]}
    saved = []
    for e in body.entries:
        if e.student_id not in allowed:
            raise Forbidden("Student is not in your assigned sections", code="not_assigned")
        if e.component not in comps:
            raise Unprocessable("Unknown component", code="invalid_component", details=e.component)
        if (e.marks is None) == (e.code is None):
            raise Unprocessable("Give either marks or a code (AB/MP/EX)", code="marks_or_code")
        if e.marks is not None and e.marks > comps[e.component]:
            raise Unprocessable("Marks exceed component maximum", code="marks_exceed_max",
                                details={"component": e.component, "max": comps[e.component]})
        cur = ctx.db.scalar(select(MarkEntry).where(MarkEntry.session_id == s.id, MarkEntry.subject_id == body.subject_id,
                                                    MarkEntry.student_id == e.student_id,
                                                    MarkEntry.component == e.component))
        if cur is None:
            if e.version not in (None, 0):
                raise Conflict("Entry no longer exists at that version", code="version_conflict")
            cur = MarkEntry(tenant_id=ctx.tenant_id, session_id=s.id, subject_id=body.subject_id,
                            student_id=e.student_id, component=e.component, marks=e.marks, code=e.code,
                            entered_by=ctx.user_id, version=1, created_by=ctx.user_id)
            ctx.db.add(cur)
            ctx.db.flush()
        else:
            if e.version != cur.version:
                raise Conflict("Marks were changed by someone else", code="version_conflict",
                               details={"student_id": str(e.student_id), "current_version": cur.version})
            n = ctx.db.execute(update(MarkEntry).where(MarkEntry.id == cur.id, MarkEntry.version == e.version).values(
                marks=e.marks, code=e.code, entered_by=ctx.user_id, version=MarkEntry.version + 1)).rowcount
            if n != 1:
                raise Conflict("Marks were changed by someone else", code="version_conflict")
            ctx.db.refresh(cur)
        saved.append({"student_id": str(e.student_id), "component": e.component, "version": cur.version})
    ctx.audit("exam.marks_entered", "exam_session", s.id, after={"subject_id": str(body.subject_id), "count": len(saved)})
    return {"saved": saved}


@router.get("/exams/sessions/{session_id}/marks")
def get_marks(session_id: uuid.UUID, subject_id: uuid.UUID, ctx: Ctx = access(FE, "exams.marks.read")):
    s = _session(ctx, session_id)
    if not (set(ctx.principal.roles) & {"exam_controller", "hod", "principal", "institution_owner"}) \
            and not _can_enter(ctx, s, subject_id):
        raise Forbidden("You are not assigned to this subject", code="not_assigned")
    return [{"student_id": str(m.student_id), "component": m.component, "marks": m.marks, "code": m.code,
             "moderation_delta": m.moderation_delta, "version": m.version}
            for m in ctx.db.scalars(select(MarkEntry).where(MarkEntry.session_id == s.id, MarkEntry.subject_id == subject_id))]


class ModerateIn(BaseModel):
    subject_id: uuid.UUID
    component: str
    delta: int = Field(ge=-20, le=20)
    reason: str = Field(min_length=5, max_length=500)


@router.post("/exams/sessions/{session_id}/moderate")
def moderate(session_id: uuid.UUID, body: ModerateIn, ctx: Ctx = access(FE, "exams.marks.moderate")):
    s = _session(ctx, session_id)
    if s.status != "moderation":
        raise Conflict("Session is not in moderation", code="invalid_state")
    n = ctx.db.execute(update(MarkEntry).where(MarkEntry.session_id == s.id, MarkEntry.subject_id == body.subject_id,
                                               MarkEntry.component == body.component, MarkEntry.marks.isnot(None))
                       .values(moderated=True, moderation_delta=body.delta, version=MarkEntry.version + 1)).rowcount
    ctx.audit("exam.moderated", "exam_session", s.id, after=body.model_dump(mode="json"), reason=body.reason)
    return {"updated": n}


# ----------------------------------------------------------------------------------------------- results
def compute_student(ctx_db, s: ExamSession, rules: dict, student_id, overrides: dict | None = None) -> dict:
    papers = list(ctx_db.scalars(select(ExamPaper).where(ExamPaper.session_id == s.id)))
    subjects = {}
    for p in papers:
        subj = ctx_db.get(Subject, p.subject_id)
        entries = {}
        for m in ctx_db.scalars(select(MarkEntry).where(MarkEntry.session_id == s.id, MarkEntry.subject_id == p.subject_id,
                                                        MarkEntry.student_id == student_id)):
            entries[m.component] = {"marks": m.marks, "code": m.code, "delta": m.moderation_delta}
        for comp, val in ((overrides or {}).get(subj.code) or {}).items():
            entries[comp] = {**entries.get(comp, {"delta": 0}), "marks": int(val), "code": None}
        if any(e.get("code") == "EX" for e in entries.values()):
            continue
        subjects[subj.code] = R.subject_result(entries, rules, subj.credits)
    return {"subjects": subjects, **R.session_result(subjects)}


def _publish_rows(ctx: Ctx, s: ExamSession) -> int:
    rules = _rules(ctx, s)
    regs = list(ctx.db.scalars(select(ExamRegistration.student_id).where(ExamRegistration.session_id == s.id,
                                                                         ExamRegistration.eligible.is_(True))))
    data = {str(sid): compute_student(ctx.db, s, rules, sid) for sid in regs}
    ranks = R.competition_rank({k: v["total"] for k, v in data.items() if not v["withheld"]})
    for sid, d in data.items():
        d["rank"] = ranks.get(sid)
        d["rules_version"] = str(s.scheme_version_id)
        d["rounding"] = "ROUND_HALF_UP 2dp"
        d["ranking"] = "competition (1,2,2,4) on total"
        ctx.db.add(ResultVersion(tenant_id=ctx.tenant_id, session_id=s.id, student_id=uuid.UUID(sid), version_no=1,
                                 data=d, reason="initial publication", created_by=ctx.user_id))
    ctx.db.flush()
    return len(data)


class PublishIn(BaseModel):
    publish_at: datetime | None = None


@router.post("/exams/sessions/{session_id}/publish")
def publish(session_id: uuid.UUID, body: PublishIn, ctx: Ctx = access(FE, "exams.result.publish")):
    s = _session(ctx, session_id)
    if s.status != "approved":
        raise Conflict("Results must be approved before publication", code="not_approved")
    n = _publish_rows(ctx, s)
    s.status, s.publish_at = "published", body.publish_at or datetime.now(UTC)
    outbox.emit(ctx.db, "exams.results_published", f"results:{s.id}",
                {"session_id": str(s.id), "publish_at": s.publish_at.isoformat(), "count": n}, tenant_id=ctx.tenant_id)
    ctx.audit("exam.results_published", "exam_session", s.id, after={"count": n, "publish_at": s.publish_at.isoformat()})
    return {**_session_out(s), "results": n}


def _latest(ctx: Ctx, session_id, student_id) -> ResultVersion | None:
    return ctx.db.scalar(select(ResultVersion).where(ResultVersion.session_id == session_id,
                                                     ResultVersion.student_id == student_id)
                         .order_by(ResultVersion.version_no.desc()))


def _staff_results(ctx: Ctx) -> bool:
    return bool(set(ctx.principal.roles) & (STAFF_WIDE_ROLES | {"faculty"})) and "exams.exam.read" in ctx.principal.permissions


@router.get("/exams/sessions/{session_id}/results")
def session_results(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.result.read")):
    """Published results for staff, ranked; students and guardians use the per-student endpoint."""
    s = _session(ctx, session_id)
    if not _staff_results(ctx):
        raise Forbidden("Staff only", code="permission_denied")
    out = []
    scope = set(ctx.db.scalars(student_scope(ctx)))
    for st in _students(ctx, s):
        if st.id not in scope:
            continue
        rv = _latest(ctx, s.id, st.id)
        if rv is None:
            continue
        d = rv.data
        out.append({"student_id": str(st.id), "full_name": st.full_name, "admission_no": st.admission_no,
                    "total": d.get("total"), "max": d.get("max"), "pct": d.get("pct"), "sgpa": d.get("sgpa"),
                    "rank": d.get("rank"), "passed": d.get("passed"), "withheld": d.get("withheld"),
                    "backlogs": d.get("backlogs"), "version_no": rv.version_no,
                    "subjects": {k: {kk: v.get(kk) for kk in ("grade", "total", "max", "status")}
                                 for k, v in (d.get("subjects") or {}).items()}})
    out.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, r["full_name"]))
    return {"session": _session_out(s), "released": _released(s), "items": out}


@router.get("/exams/students/{student_id}/results")
def student_results(student_id: uuid.UUID, ctx: Ctx = access(FE, "exams.result.read")):
    st = get_student(ctx, student_id)
    out = []
    for s in ctx.db.scalars(select(ExamSession).where(ExamSession.status == "published")):
        if not _released(s) and not _staff_results(ctx):
            continue  # scheduled publication: invisible to students/guardians until publish_at
        rv = _latest(ctx, s.id, st.id)
        if rv is None:
            continue
        rules = _rules(ctx, s)
        maxes = {c["key"]: int(c["max"]) for c in rules["components"]}
        out.append({"session_id": str(s.id), "session": s.name, "version_no": rv.version_no, "reason": rv.reason,
                    "sgpa": rv.data["sgpa"], "pct": rv.data["pct"], "rank": rv.data.get("rank"),
                    "passed": rv.data["passed"], "backlogs": rv.data["backlogs"],
                    "subjects": {k: {**{kk: v.get(kk) for kk in ("grade", "total", "max", "status", "credits", "pct")},
                                     "inputs": _calc_inputs(v.get("inputs") or {}, maxes)}
                                 for k, v in rv.data["subjects"].items()},
                    # how the numbers were produced (V4-09.03.02): the rule version and the rules that were applied
                    "calculation": {"rules_version": rv.data.get("rules_version"), "rounding": rv.data.get("rounding"),
                                    "ranking": rv.data.get("ranking"), "pass_pct": rules.get("pass_pct"),
                                    "component_min_pct": rules.get("component_min_pct") or {}}})
    return out


def _calc_inputs(entries: dict, maxes: dict) -> list[dict]:
    """Component marks as used in the total: entered marks, moderation and the capped mark that counted."""
    rows = []
    for comp, mx in maxes.items():
        e = entries.get(comp) or {}
        marks, delta = e.get("marks"), int(e.get("delta") or 0)
        rows.append({"component": comp, "max": mx, "entered": marks, "code": e.get("code"), "moderation": delta,
                     "counted": None if marks is None else min(mx, int(marks) + delta)})
    return rows


@router.get("/exams/students/{student_id}/transcript")
def transcript(student_id: uuid.UUID, ctx: Ctx = access(FE, "exams.result.read")):
    st = get_student(ctx, student_id)
    sessions = []
    for s in ctx.db.scalars(select(ExamSession).where(ExamSession.status == "published").order_by(ExamSession.created_at)):
        if not _released(s) and not _staff_results(ctx):
            continue
        rv = _latest(ctx, s.id, st.id)
        if rv is not None:
            sessions.append({"session": s.name, "exam_type": s.exam_type, "version_no": rv.version_no, **{
                k: rv.data[k] for k in ("sgpa", "credits_attempted", "credits_earned", "backlogs", "passed")}})
    return {"student_id": str(st.id), "admission_no": st.admission_no, "sessions": sessions,
            "cgpa": R.cgpa(sessions), "credits_earned": sum(x["credits_earned"] for x in sessions)}


@router.get("/exams/students/{student_id}/graduation-audit")
def graduation_audit(student_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.read")):
    st = get_student(ctx, student_id)
    prog = ctx.db.scalar(select(Program).join(Section, Section.program_id == Program.id).join(
        Enrollment, Enrollment.section_id == Section.id).where(Enrollment.student_id == st.id))
    t = transcript.__wrapped__(st.id, ctx) if hasattr(transcript, "__wrapped__") else transcript(st.id, ctx)
    required = prog.credits_required if prog else None
    open_backlogs = sorted({b for x in t["sessions"] for b in x["backlogs"]} - {
        k for x in t["sessions"] for k in () })
    return {"student_id": str(st.id), "program": prog.code if prog else None, "credits_required": required,
            "credits_earned": t["credits_earned"], "cgpa": t["cgpa"], "open_backlogs": open_backlogs,
            "eligible": required is not None and t["credits_earned"] >= required and not open_backlogs,
            "shortfall": max(0, (required or 0) - t["credits_earned"])}


class RevalIn(BaseModel):
    subject_id: uuid.UUID | None = None
    subject_code: str | None = Field(default=None, max_length=20)  # results list subjects by code


@router.post("/exams/sessions/{session_id}/students/{student_id}/revaluation", status_code=201)
def request_reval(session_id: uuid.UUID, student_id: uuid.UUID, body: RevalIn,
                  ctx: Ctx = access(FRV, "exams.revaluation.request")):
    st = get_student(ctx, student_id)
    s = _session(ctx, session_id)
    if not _released(s):
        raise NotFound("Results not found")
    if body.subject_id is None and body.subject_code:
        body.subject_id = ctx.db.scalar(select(Subject.id).where(Subject.code == body.subject_code))
    if body.subject_id is None or ctx.db.get(Subject, body.subject_id) is None:
        raise Unprocessable("Choose the subject to re-check", code="subject_required")
    if ctx.db.scalar(select(Revaluation.id).where(Revaluation.session_id == s.id, Revaluation.student_id == st.id,
                                                  Revaluation.subject_id == body.subject_id,
                                                  Revaluation.status == "requested")):
        raise Conflict("A revaluation request is already open", code="revaluation_open")
    fee = int(_rules(ctx, s).get("revaluation_fee_minor", 0))
    r = Revaluation(tenant_id=ctx.tenant_id, session_id=s.id, student_id=st.id, subject_id=body.subject_id,
                    status="requested", fee_minor=fee, requested_by=ctx.user_id, created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    if fee:
        outbox.emit(ctx.db, "exams.revaluation_fee_due", f"reval_fee:{r.id}",
                    {"revaluation_id": str(r.id), "student_id": str(st.id), "amount_minor": fee,
                     "currency": _rules(ctx, s).get("currency", "INR"), "fee_head_code": "REVAL"}, tenant_id=ctx.tenant_id)
    ctx.audit("exam.revaluation_requested", "exam_revaluation", r.id)
    return {"id": str(r.id), "status": r.status, "fee_minor": fee}


@router.get("/exams/revaluations")
def list_revaluations(status: str | None = None, student_id: uuid.UUID | None = None,
                      ctx: Ctx = access(FRV, "exams.revaluation.read")):
    q = select(Revaluation).where(Revaluation.student_id.in_(student_scope(ctx)))
    if status:
        q = q.where(Revaluation.status == status)
    if student_id:
        q = q.where(Revaluation.student_id == get_student(ctx, student_id).id)
    rows = list(ctx.db.scalars(q.order_by(Revaluation.created_at.desc()).limit(200)))
    sts = {x.id: x for x in ctx.db.scalars(select(Student).where(Student.id.in_({r.student_id for r in rows})))}
    subs = {x.id: x for x in ctx.db.scalars(select(Subject).where(Subject.id.in_({r.subject_id for r in rows})))}
    sess = {x.id: x for x in ctx.db.scalars(select(ExamSession).where(ExamSession.id.in_({r.session_id for r in rows})))}
    return [{"id": str(r.id), "session_id": str(r.session_id), "session": sess[r.session_id].name if r.session_id in sess else None,
             "student_id": str(r.student_id), "full_name": sts[r.student_id].full_name if r.student_id in sts else None,
             "admission_no": sts[r.student_id].admission_no if r.student_id in sts else None,
             "subject_id": str(r.subject_id), "subject": subs[r.subject_id].name if r.subject_id in subs else None,
             "subject_code": subs[r.subject_id].code if r.subject_id in subs else None,
             "status": r.status, "fee_minor": r.fee_minor, "reason": r.reason, "new_marks": r.new_marks,
             "created_at": r.created_at.isoformat()} for r in rows]


class RevalDecideIn(BaseModel):
    outcome: str = Field(pattern=r"^(upheld|amended|rejected)$")
    new_marks: dict[str, int] | None = None  # component -> marks (amended only)
    reason: str = Field(min_length=5, max_length=500)


@router.post("/exams/revaluations/{reval_id}/decide")
def decide_reval(reval_id: uuid.UUID, body: RevalDecideIn, ctx: Ctx = access(FRV, "exams.revaluation.decide")):
    r = ctx.db.get(Revaluation, reval_id)
    if r is None:
        raise NotFound("Revaluation not found")
    if r.status != "requested":
        raise Conflict("Revaluation already decided", code="already_decided")
    r.status, r.decided_by, r.reason = body.outcome, ctx.user_id, body.reason
    out = {"id": str(r.id), "status": r.status}
    if body.outcome == "amended":
        if not body.new_marks:
            raise Unprocessable("Amended outcome needs new marks", code="new_marks_required")
        s = _session(ctx, r.session_id)
        rules = _rules(ctx, s)
        subj = ctx.db.get(Subject, r.subject_id)
        prev = _latest(ctx, s.id, r.student_id)
        overrides = {subj.code: body.new_marks}
        # carry forward earlier amendments recorded in the previous version
        for code, comps in ((prev.data.get("amendments") or {}) if prev else {}).items():
            overrides.setdefault(code, comps)
        d = compute_student(ctx.db, s, rules, r.student_id, overrides)
        d["rank"] = prev.data.get("rank") if prev else None  # rank is not recomputed for other students
        d["amendments"] = {**((prev.data.get("amendments") or {}) if prev else {}), subj.code: body.new_marks}
        d["rules_version"], d["rounding"] = str(s.scheme_version_id), "ROUND_HALF_UP 2dp"
        rv = ResultVersion(tenant_id=ctx.tenant_id, session_id=s.id, student_id=r.student_id,
                           version_no=(prev.version_no + 1) if prev else 1, data=d,
                           reason=f"revaluation {r.id}", supersedes=prev.id if prev else None, created_by=ctx.user_id)
        ctx.db.add(rv)
        ctx.db.flush()
        r.new_marks = body.new_marks
        out["result_version"] = rv.version_no
    ctx.audit("exam.revaluation_decided", "exam_revaluation", r.id, after=out, reason=body.reason)
    return out


@router.get("/exams/sessions/{session_id}/backlogs")
def backlogs(session_id: uuid.UUID, ctx: Ctx = access(FE, "exams.exam.read")):
    """Candidates for a supplementary session (latest result version per student)."""
    out = []
    for sid in set(ctx.db.scalars(select(ResultVersion.student_id).where(ResultVersion.session_id == session_id))):
        rv = _latest(ctx, session_id, sid)
        if rv.data["backlogs"]:
            out.append({"student_id": str(sid), "backlogs": rv.data["backlogs"]})
    return out


# ----------------------------------------------------------------------------------------------- OBE
class OutcomeIn(BaseModel):
    kind: str = Field(pattern=r"^(PO|PSO|CO)$")
    code: str = Field(min_length=2, max_length=20)
    program_id: uuid.UUID | None = None
    subject_id: uuid.UUID | None = None
    statement: str = Field(min_length=5, max_length=2000)
    target_pct: int = Field(default=60, ge=1, le=100)


@router.post("/obe/outcomes", status_code=201)
def create_outcome(body: OutcomeIn, ctx: Ctx = access(FO, "academics.obe.administer")):
    if body.kind == "CO" and not body.subject_id:
        raise Unprocessable("Course outcomes need a subject", code="subject_required")
    if body.kind in ("PO", "PSO") and not body.program_id:
        raise Unprocessable("Programme outcomes need a programme", code="program_required")
    n = (ctx.db.scalar(select(func.max(Outcome.version_no)).where(Outcome.kind == body.kind, Outcome.code == body.code,
                                                                   Outcome.program_id == body.program_id,
                                                                   Outcome.subject_id == body.subject_id)) or 0) + 1
    o = Outcome(tenant_id=ctx.tenant_id, version_no=n, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(o)
    ctx.db.flush()
    ctx.audit("obe.outcome_created", "obe_outcome", o.id, after={"code": o.code, "version": n})
    return {"id": str(o.id), "version_no": n}


@router.get("/obe/outcomes")
def list_outcomes(ctx: Ctx = access(FO, "academics.obe.read")):
    outs = ctx.db.scalars(select(Outcome).order_by(Outcome.kind, Outcome.code, Outcome.version_no)).all()
    progs = {p.id: p.name for p in ctx.db.scalars(select(Program))}
    subs = {x.id: f"{x.code} {x.name}" for x in ctx.db.scalars(select(Subject))}
    codes = {o.id: o.code for o in outs}
    maps: dict = {}
    for m in ctx.db.scalars(select(CoMapping)):
        maps.setdefault(m.co_id, []).append({"id": str(m.id), "component": m.component,
                                             "po": codes.get(m.po_id) if m.po_id else None, "weight": m.weight})
    return [{"id": str(o.id), "kind": o.kind, "code": o.code, "version_no": o.version_no, "statement": o.statement,
             "target_pct": o.target_pct, "program_id": str(o.program_id) if o.program_id else None,
             "program": progs.get(o.program_id), "subject_id": str(o.subject_id) if o.subject_id else None,
             "subject": subs.get(o.subject_id), "mappings": maps.get(o.id, [])} for o in outs]


@router.get("/obe/options")
def obe_options(ctx: Ctx = access(FO, "academics.obe.read")):
    """Programmes, subjects and exam sessions an OBE user picks from (names only)."""
    return {"programs": [{"id": str(p.id), "name": f"{p.code} {p.name}"} for p in ctx.db.scalars(select(Program).order_by(Program.code))],
            "subjects": [{"id": str(x.id), "name": f"{x.code} {x.name}", "program_id": str(x.program_id) if x.program_id else None}
                         for x in ctx.db.scalars(select(Subject).order_by(Subject.code))],
            "sessions": [{"id": str(x.id), "name": x.name, "status": x.status}
                         for x in ctx.db.scalars(select(ExamSession).order_by(ExamSession.created_at.desc()))]}


@router.get("/obe/components")
def obe_components(session_id: uuid.UUID, ctx: Ctx = access(FO, "academics.obe.read")):
    """Assessment components of an exam session's scheme, for CO-to-component mapping."""
    s = _session(ctx, session_id)
    return [{"key": c["key"], "max": c["max"], "label": c.get("label") or c["key"]} for c in _rules(ctx, s)["components"]]


@router.get("/obe/attainment")
def list_attainment(subject_id: uuid.UUID | None = None, ctx: Ctx = access(FO, "academics.obe.read")):
    stmt = select(AttainmentRun).order_by(AttainmentRun.created_at.desc()).limit(100)
    if subject_id:
        stmt = stmt.where(AttainmentRun.subject_id == subject_id)
    runs = ctx.db.scalars(stmt).all()
    subs = {x.id: f"{x.code} {x.name}" for x in ctx.db.scalars(select(Subject))}
    sess = {x.id: x.name for x in ctx.db.scalars(select(ExamSession).where(ExamSession.id.in_({r.session_id for r in runs})))} if runs else {}
    return [{"id": str(r.id), "subject": subs.get(r.subject_id), "session": sess.get(r.session_id), "status": r.status,
             "formula_version": r.formula_version, "result": r.result, "threshold_pct": r.inputs.get("threshold_pct"),
             "prepared_by_me": r.created_by == ctx.user_id,
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in runs]


class MappingIn(BaseModel):
    co_id: uuid.UUID
    component: str | None = None
    po_id: uuid.UUID | None = None
    weight: int = Field(default=1, ge=1, le=3)


@router.post("/obe/mappings", status_code=201)
def create_mapping(body: MappingIn, ctx: Ctx = access(FO, "academics.obe.administer")):
    co = ctx.db.get(Outcome, body.co_id)
    if co is None or co.kind != "CO":
        raise Unprocessable("co_id must reference a course outcome", code="invalid_co")
    if (body.component is None) == (body.po_id is None):
        raise Unprocessable("Map a CO to exactly one of component or PO", code="invalid_mapping")
    if body.po_id:
        po = ctx.db.get(Outcome, body.po_id)
        if po is None or po.kind not in ("PO", "PSO"):
            raise Unprocessable("po_id must reference a PO/PSO", code="invalid_po")
    m = CoMapping(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **body.model_dump())
    ctx.db.add(m)
    ctx.db.flush()
    return {"id": str(m.id)}


class AttainIn(BaseModel):
    subject_id: uuid.UUID
    session_id: uuid.UUID
    threshold_pct: int = Field(default=60, ge=1, le=100)
    indirect: dict[str, float] = Field(default_factory=dict)  # CO code -> survey level 0..3


def attainment(db, subject_id, session_id, threshold_pct: int, indirect: dict, rules: dict) -> dict:
    comps = {c["key"]: int(c["max"]) for c in rules["components"]}
    cos = list(db.scalars(select(Outcome).where(Outcome.kind == "CO", Outcome.subject_id == subject_id)))
    marks: dict = {}
    for m in db.scalars(select(MarkEntry).where(MarkEntry.session_id == session_id, MarkEntry.subject_id == subject_id)):
        marks.setdefault(m.student_id, {})[m.component] = (m.marks or 0) + (m.moderation_delta or 0)
    co_levels, detail, po = {}, {}, {}
    for co in cos:
        mapped = [m.component for m in db.scalars(select(CoMapping).where(CoMapping.co_id == co.id,
                                                                         CoMapping.component.isnot(None)))]
        mx = sum(comps.get(c, 0) for c in mapped)
        scores = [R.r2(Decimal(sum(v.get(c, 0) for c in mapped) * 100) / Decimal(mx)) for v in marks.values()] if mx else []
        d = R.co_direct_attainment(scores, threshold_pct)
        ind = indirect.get(co.code)
        final = R.co_final(d["level"], Decimal(str(ind)) if ind is not None else None)
        co_levels[co.code] = Decimal(final)
        detail[co.code] = {**d, "components": mapped, "indirect": ind, "final": final}
        for pm in db.scalars(select(CoMapping).where(CoMapping.co_id == co.id, CoMapping.po_id.isnot(None))):
            pcode = db.get(Outcome, pm.po_id).code
            po.setdefault(pcode, {})[co.code] = pm.weight
    return {"formula": R.OBE_FORMULA,
            "formula_text": "CO direct level: % students >= threshold -> >=70:3, >=60:2, >=50:1 else 0; "
                            "CO final = 0.8*direct + 0.2*indirect; PO = sum(CO*w)/sum(w)",
            "co": detail, "po": {p: R.po_attainment(co_levels, w) for p, w in po.items()}}


@router.post("/obe/attainment", status_code=201)
def run_attainment(body: AttainIn, ctx: Ctx = access(FO, "academics.obe.administer")):
    s = _session(ctx, body.session_id)
    res = attainment(ctx.db, body.subject_id, s.id, body.threshold_pct, body.indirect, _rules(ctx, s))
    run = AttainmentRun(tenant_id=ctx.tenant_id, subject_id=body.subject_id, session_id=s.id,
                        formula_version=R.OBE_FORMULA, inputs=body.model_dump(mode="json"), result=res,
                        status="computed", created_by=ctx.user_id)
    ctx.db.add(run)
    ctx.db.flush()
    ctx.audit("obe.attainment_computed", "obe_attainment_run", run.id)
    return {"id": str(run.id), **res}


@router.post("/obe/attainment/{run_id}/approve")
def approve_attainment(run_id: uuid.UUID, ctx: Ctx = access(FO, "academics.obe.approve")):
    run = ctx.db.get(AttainmentRun, run_id)
    if run is None:
        raise NotFound("Attainment run not found")
    if run.created_by == ctx.user_id:
        raise Forbidden("Preparer cannot approve", code="separation_of_duties")
    run.status, run.approved_by = "approved", ctx.user_id
    ctx.audit("obe.attainment_approved", "obe_attainment_run", run.id)
    return {"id": str(run.id), "status": run.status}


# ----------------------------------------------------------------------------------------------- regulatory exports
SOURCES = {
    "student.admission_no": lambda c: c["student"].admission_no,
    "student.first_name": lambda c: c["student"].first_name,
    "student.last_name": lambda c: c["student"].last_name,
    "student.date_of_birth": lambda c: c["student"].date_of_birth.isoformat() if c["student"].date_of_birth else None,
    "student.gender": lambda c: c["student"].gender,
    "student.status": lambda c: c["student"].status,
    "enrollment.section": lambda c: c["section"].name if c["section"] else None,
    "external_id.APAAR": lambda c: c["ext"].get("APAAR"),
    "external_id.UDISE_PEN": lambda c: c["ext"].get("PEN"),
    "guardian.name": lambda c: c["guardian"],
}


class TemplateIn(BaseModel):
    scheme: str = Field(pattern=r"^(UDISE|APAAR|AISHE)$")
    mapping: list[dict] = Field(min_length=1, max_length=200)


@router.post("/regulatory/templates", status_code=201)
def create_template(body: TemplateIn, ctx: Ctx = access(FG, "regulatory.template.administer")):
    for m in body.mapping:
        if not isinstance(m.get("field"), str) or m.get("source") not in SOURCES:
            raise Unprocessable("Each mapping needs field and a known source", code="invalid_mapping",
                                details={"allowed_sources": sorted(SOURCES)})
    n = (ctx.db.scalar(select(func.max(RegulatoryTemplate.version_no)).where(
        RegulatoryTemplate.scheme == body.scheme)) or 0) + 1
    t = RegulatoryTemplate(tenant_id=ctx.tenant_id, scheme=body.scheme, version_no=n, mapping=body.mapping,
                           approved_by_institution=False, created_by=ctx.user_id)
    ctx.db.add(t)
    ctx.db.flush()
    ctx.audit("regulatory.template_created", "regulatory_template", t.id, after={"scheme": body.scheme, "version": n})
    return {"id": str(t.id), "version_no": n}


@router.get("/regulatory/sources")
def regulatory_sources(ctx: Ctx = access(FG, "regulatory.template.read")):
    """Approved data sources a template column may map to."""
    return sorted(SOURCES)


@router.get("/regulatory/templates")
def regulatory_templates(ctx: Ctx = access(FG, "regulatory.template.read")):
    return [{"id": str(t.id), "scheme": t.scheme, "version_no": t.version_no, "mapping": t.mapping,
             "created_at": t.created_at.isoformat()}
            for t in ctx.db.scalars(select(RegulatoryTemplate).order_by(RegulatoryTemplate.scheme,
                                                                         RegulatoryTemplate.version_no.desc()))]


@router.get("/regulatory/exports")
def regulatory_exports(ctx: Ctx = access(FG, "regulatory.export.read")):
    rows = list(ctx.db.scalars(select(RegulatoryExport).order_by(RegulatoryExport.created_at.desc()).limit(100)))
    return [{"id": str(e.id), "template_id": str(e.template_id), "scheme": (e.lineage or {}).get("scheme"),
             "template_version": (e.lineage or {}).get("template_version"), "rows": e.row_count,
             "missing": len(e.missing or []), "status": e.status, "created_at": e.created_at.isoformat()} for e in rows]


@router.post("/regulatory/exports", status_code=201)
def generate_export(body: dict, ctx: Ctx = access(FG, "regulatory.export.generate")):
    """Generates a file for manual upload by the institution. Aakshara never submits to government portals."""
    try:
        tid = uuid.UUID(str(body.get("template_id")))
    except ValueError:
        raise Unprocessable("template_id required", code="invalid_template") from None
    t = ctx.db.get(RegulatoryTemplate, tid)
    if t is None:
        raise NotFound("Template not found")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([m["field"] for m in t.mapping])
    missing, rows = [], 0
    for st in ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx))).order_by(Student.admission_no)):
        sec = ctx.db.scalar(select(Section).join(Enrollment, Enrollment.section_id == Section.id).where(
            Enrollment.student_id == st.id, Enrollment.status == "active"))
        ext = {e.scheme: e.value for e in ctx.db.scalars(select(StudentExternalId).where(StudentExternalId.student_id == st.id))}
        g = ctx.db.scalar(select(Guardian.full_name).join(GuardianStudent, GuardianStudent.guardian_id == Guardian.id)
                          .where(GuardianStudent.student_id == st.id, GuardianStudent.is_primary.is_(True)))
        c = {"student": st, "section": sec, "ext": ext, "guardian": g}
        vals = []
        for m in t.mapping:
            v = SOURCES[m["source"]](c)
            if v in (None, "") and m.get("required"):
                missing.append({"admission_no": st.admission_no, "field": m["field"], "source": m["source"]})
            vals.append("" if v is None else str(v).replace("\n", " "))
        w.writerow(["'" + v if v[:1] in ("=", "+", "-", "@") else v for v in vals])  # CSV-injection safe
        rows += 1
    f = accept_upload(ctx.db, ctx.tenant_id, purpose="import", filename=f"{t.scheme.lower()}_v{t.version_no}.csv",
                      content_type="text/csv", data=buf.getvalue().encode(), owner_type="regulatory_template",
                      owner_id=t.id)
    lineage = {m["field"]: {"source": m["source"], "required": bool(m.get("required"))} for m in t.mapping}
    e = RegulatoryExport(tenant_id=ctx.tenant_id, template_id=t.id, file_id=f.id, row_count=rows, missing=missing,
                         lineage={"template_version": t.version_no, "scheme": t.scheme, "fields": lineage},
                         status="generated", created_by=ctx.user_id)
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("regulatory.export_generated", "regulatory_export", e.id, after={"rows": rows, "missing": len(missing)})
    return {"id": str(e.id), "rows": rows, "missing": missing, "lineage": e.lineage, "status": e.status,
            "submission": "manual upload by the institution; no direct submission"}


@router.get("/regulatory/exports/{export_id}/download")
def download_export(export_id: uuid.UUID, ctx: Ctx = access(FG, "regulatory.export.generate")):
    e = ctx.db.get(RegulatoryExport, export_id)
    if e is None or e.file_id is None:
        raise NotFound("Export not found")
    from ...core.models import StoredFile

    f = ctx.db.get(StoredFile, e.file_id)
    ctx.audit("regulatory.export_downloaded", "regulatory_export", e.id)
    return {"url": storage().signed_url(f.object_key, 300, f.display_name, f.content_type)}
