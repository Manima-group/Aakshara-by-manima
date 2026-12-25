"""Academic structure: years, terms, grades/programs, sections, subjects, enrollments, teaching assignments."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import campus_allowed, get_student, student_scope
from ..identity.models import User
from ..tenancy.models import Membership
from .models import (
    AcademicYear,
    CourseRegistration,
    CreditTransfer,
    Department,
    Enrollment,
    Grade,
    Program,
    Section,
    Subject,
    TeachingAssignment,
    Term,
    YearReopenRequest,
)

router = APIRouter(prefix="/api/v1/academics", tags=["academics"])
F = "academics.structure"


def year_or_404(ctx: Ctx, yid: uuid.UUID) -> AcademicYear:
    y = ctx.db.get(AcademicYear, yid)
    if y is None:
        raise NotFound("Academic year not found")
    return y


REOPEN_AREAS = ("structure", "enrollment", "attendance", "exams", "timetable")


def assert_year_editable(y: AcademicYear, area: str = "structure") -> None:
    """Locked/archived years reject edits unless an approved, time-bound reopen covering this area is active (V4-07)."""
    if y.status == "archived":
        raise Conflict("Academic year is archived", code="year_locked")
    if y.status == "locked":
        active = y.reopen_until and y.reopen_until >= institution_today()
        if not active or area not in (y.reopen_scope or []):
            raise Conflict("Academic year is locked", code="year_locked",
                           details={"area": area, "reopened_for": y.reopen_scope if active else []})


@router.get("/years")
def years(ctx: Ctx = access(F, "academics.structure.read")):
    return [{"id": str(y.id), "code": y.code, "start_date": y.start_date.isoformat(), "end_date": y.end_date.isoformat(),
             "status": y.status} for y in ctx.db.scalars(select(AcademicYear).order_by(AcademicYear.start_date))]


class YearIn(BaseModel):
    code: str = Field(pattern=r"^\d{4}-\d{2}$")
    start_date: date
    end_date: date


@router.post("/years", status_code=201)
def create_year(body: YearIn, ctx: Ctx = access(F, "academics.structure.administer")):
    if body.end_date <= body.start_date:
        raise Unprocessable("End date must be after start date", code="invalid_dates")
    y = AcademicYear(tenant_id=ctx.tenant_id, code=body.code, start_date=body.start_date, end_date=body.end_date, status="draft")
    ctx.db.add(y)
    ctx.db.flush()
    ctx.audit("academic_year.created", "academic_year", y.id, after=body.model_dump(mode="json"))
    return {"id": str(y.id)}


class YearStatusIn(BaseModel):
    status: str = Field(pattern=r"^(active|closing|locked|archived)$")
    reason: str = Field(min_length=5, max_length=500)
    override_checklist: bool = False  # owner only; the pending items and reason are recorded


TRANSITIONS = {"draft": {"active"}, "active": {"closing"}, "closing": {"locked", "active"}, "locked": {"archived"}}


def closing_checklist(ctx: Ctx, y: AcademicYear) -> list[dict]:
    """Year-close checklist (V4-07.03.02). Academic only: fiscal periods close separately (V4-07.03.04)."""
    from ..campus.models import BedAllocation, Loan
    from ..exams.models import ExamSession
    from ..finance.models import BankStatementLine, InvoiceLine, Payment
    from .ops_models import AttendanceCorrection, AttendanceRecord, AttendanceSession

    secs = select(Section.id).where(Section.academic_year_id == y.id)
    studs = select(Enrollment.student_id).where(Enrollment.academic_year_id == y.id)
    n = lambda q: ctx.db.scalar(select(func.count()).select_from(q.subquery())) or 0  # noqa: E731
    checks = [
        ("attendance", "Attendance registers finalised",
         n(select(AttendanceSession.id).where(AttendanceSession.section_id.in_(secs), AttendanceSession.status != "published")),
         "register(s) still in draft"),
        ("attendance_corrections", "Attendance corrections decided",
         n(select(AttendanceCorrection.id).join(AttendanceRecord, AttendanceRecord.id == AttendanceCorrection.record_id)
           .join(AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id)
           .where(AttendanceSession.section_id.in_(secs), AttendanceCorrection.status == "pending")),
         "correction(s) waiting for approval"),
        ("exams", "Exam results published",
         n(select(ExamSession.id).where(ExamSession.academic_year_id == y.id, ExamSession.status != "published")),
         "exam session(s) not published"),
        ("enrollment", "Every student has a year-end outcome",
         n(select(Enrollment.id).where(Enrollment.academic_year_id == y.id, Enrollment.status == "active")),
         "student(s) still active with no promotion, retention or exit"),
        ("fee_disputes", "No open fee disputes",
         n(select(InvoiceLine.id).where(InvoiceLine.disputed.is_(True), InvoiceLine.status == "open",
                                        InvoiceLine.student_id.in_(studs))),
         "disputed fee line(s)"),
        ("fee_reconciliation", "Collections reconciled",
         n(select(Payment.id).where(Payment.status == "pending_clearance", Payment.student_id.in_(studs)))
         + n(select(BankStatementLine.id).where(BankStatementLine.status == "suspense",
                                                BankStatementLine.value_date.between(y.start_date, y.end_date))),
         "payment(s) not cleared or bank line(s) in suspense"),
        ("library", "Library books returned",
         n(select(Loan.id).where(Loan.borrower_type == "student", Loan.borrower_id.in_(studs), Loan.returned_at.is_(None))),
         "book(s) still out"),
        ("hostel", "Hostel rooms cleared for leavers",
         n(select(BedAllocation.id).where(BedAllocation.active.is_(True), BedAllocation.student_id.in_(
             select(Enrollment.student_id).where(Enrollment.academic_year_id == y.id,
                                                 Enrollment.status.in_(("completed", "withdrawn", "transferred")))))),
         "leaver(s) still allotted a bed"),
        ("approvals", "No reopen request waiting",
         n(select(YearReopenRequest.id).where(YearReopenRequest.academic_year_id == y.id,
                                             YearReopenRequest.status == "pending")),
         "request(s) waiting"),
    ]
    return [{"key": k, "label": label, "status": "pending" if c else "clear", "count": c,
             "detail": f"{c} {what}" if c else "Done"} for k, label, c, what in checks]


@router.get("/years/{year_id}/closing-checklist")
def year_checklist(year_id: uuid.UUID, ctx: Ctx = access(F, "academics.structure.read")):
    y = year_or_404(ctx, year_id)
    items = closing_checklist(ctx, y)
    return {"year_id": str(y.id), "status": y.status, "clear": all(i["status"] == "clear" for i in items),
            "items": items, "can_override": "institution_owner" in ctx.principal.roles}


@router.post("/years/{year_id}/status")
def year_status(year_id: uuid.UUID, body: YearStatusIn, ctx: Ctx = access(F, "academics.year.administer")):
    y = year_or_404(ctx, year_id)
    if body.status not in TRANSITIONS.get(y.status, set()):
        raise Conflict(f"Cannot move year from {y.status} to {body.status}", code="invalid_transition")
    overridden: list[str] = []
    if body.status == "locked":
        pending = [i for i in closing_checklist(ctx, y) if i["status"] == "pending"]
        if pending and not body.override_checklist:
            raise Conflict("The closing checklist is not complete", code="checklist_pending", details=pending)
        if pending:
            if "institution_owner" not in ctx.principal.roles:
                raise Forbidden("Only the institution owner can lock with open items", code="override_not_allowed")
            if len(body.reason.strip()) < 15:
                raise Unprocessable("Explain why the year is locked with open items", code="reason_required")
            overridden = [i["key"] for i in pending]
    before = y.status
    y.status = body.status
    if body.status == "locked":
        y.reopen_until, y.reopen_reason, y.reopen_scope = None, None, None
    ctx.audit("academic_year.status", "academic_year", y.id, before={"status": before},
              after={"status": y.status, "checklist_overridden": overridden}, reason=body.reason)
    return {"status": y.status, "checklist_overridden": overridden}


class ReopenIn(BaseModel):
    days: int = Field(ge=1, le=14)
    reason: str = Field(min_length=10, max_length=1000)
    approver_user_id: uuid.UUID
    scope: list[str] = Field(min_length=1, max_length=5)


class ReopenDecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


def _reopen_out(r: YearReopenRequest) -> dict:
    return {"id": str(r.id), "academic_year_id": str(r.academic_year_id), "scope": r.scope, "days": r.days,
            "reason": r.reason, "approver_user_id": str(r.approver_user_id), "status": r.status,
            "requested_by": str(r.created_by) if r.created_by else None,
            "reopen_until": r.reopen_until.isoformat() if r.reopen_until else None}


@router.post("/years/{year_id}/reopen", status_code=201)
def reopen_year(year_id: uuid.UUID, body: ReopenIn, ctx: Ctx = access(F, "academics.year.reopen")):
    """Ask to reopen a locked year for named areas, for a few days, with a reason. Nothing opens until the named
    second person (owner or principal, not the requester) approves."""
    y = year_or_404(ctx, year_id)
    if y.status != "locked":
        raise Conflict("Only locked years can be reopened", code="not_locked")
    bad = sorted(set(body.scope) - set(REOPEN_AREAS))
    if bad:
        raise Unprocessable("Unknown reopen area", code="invalid_scope", details={"allowed": list(REOPEN_AREAS)})
    if body.approver_user_id == ctx.user_id:
        raise Forbidden("Second approver must be a different person", code="self_approval_forbidden")
    m = ctx.db.scalar(select(Membership).where(Membership.user_id == body.approver_user_id))
    if m is None or not ({"institution_owner", "principal"} & set(m.roles)):
        raise Forbidden("Approver lacks authority", code="approver_invalid")
    if ctx.db.scalar(select(YearReopenRequest.id).where(YearReopenRequest.academic_year_id == y.id,
                                                       YearReopenRequest.status == "pending")):
        raise Conflict("A reopen request is already waiting", code="reopen_pending")
    r = YearReopenRequest(tenant_id=ctx.tenant_id, academic_year_id=y.id, scope=sorted(set(body.scope)), days=body.days,
                          reason=body.reason, approver_user_id=body.approver_user_id, created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("academic_year.reopen_requested", "academic_year", y.id, after=_reopen_out(r), reason=body.reason)
    return _reopen_out(r)


@router.get("/years/{year_id}/reopen-requests")
def reopen_requests(year_id: uuid.UUID, ctx: Ctx = access(F, "academics.structure.read")):
    y = year_or_404(ctx, year_id)
    return [_reopen_out(r) for r in ctx.db.scalars(select(YearReopenRequest).where(
        YearReopenRequest.academic_year_id == y.id).order_by(YearReopenRequest.created_at.desc()))]


@router.post("/years/reopen-requests/{request_id}/decide")
def decide_reopen(request_id: uuid.UUID, body: ReopenDecisionIn, ctx: Ctx = access(F, "academics.structure.read")):
    r = ctx.db.scalar(select(YearReopenRequest).where(YearReopenRequest.id == request_id).with_for_update())
    if r is None:
        raise NotFound("Request not found")
    if r.approver_user_id != ctx.user_id or r.created_by == ctx.user_id:
        raise Forbidden("Only the named second approver can decide", code="not_the_approver")
    if r.status != "pending":
        raise Conflict("Already decided", code="invalid_state")
    y = year_or_404(ctx, r.academic_year_id)
    r.status, r.decided_at = ("approved" if body.approve else "rejected"), datetime.now(UTC)
    if body.approve:
        if y.status != "locked":
            raise Conflict("The year is no longer locked", code="not_locked")
        r.reopen_until = institution_today() + timedelta(days=r.days)
        y.reopen_until, y.reopen_reason, y.reopen_scope = r.reopen_until, r.reason, r.scope
    ctx.audit(f"academic_year.reopen_{r.status}", "academic_year", y.id, after=_reopen_out(r), reason=body.note)
    return _reopen_out(r)


class TermIn(BaseModel):
    academic_year_id: uuid.UUID
    name: str = Field(max_length=40)
    start_date: date
    end_date: date


@router.post("/terms", status_code=201)
def create_term(body: TermIn, ctx: Ctx = access(F, "academics.structure.administer")):
    y = year_or_404(ctx, body.academic_year_id)
    assert_year_editable(y)
    t = Term(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(t)
    ctx.db.flush()
    return {"id": str(t.id)}


@router.get("/terms")
def list_terms(academic_year_id: uuid.UUID | None = None, ctx: Ctx = access(F, "academics.structure.read")):
    stmt = select(Term).order_by(Term.start_date)
    if academic_year_id:
        stmt = stmt.where(Term.academic_year_id == academic_year_id)
    return [{"id": str(t.id), "academic_year_id": str(t.academic_year_id), "name": t.name,
             "start_date": t.start_date.isoformat(), "end_date": t.end_date.isoformat()} for t in ctx.db.scalars(stmt)]


@router.get("/structure")
def structure(ctx: Ctx = access(F, "academics.structure.read")):
    return {
        "edition": ctx.principal.edition,
        "grades": [{"id": str(g.id), "code": g.code, "name": g.name, "ordinal": g.ordinal, "board": g.board}
                   for g in ctx.db.scalars(select(Grade).order_by(Grade.ordinal))],
        "departments": [{"id": str(d.id), "code": d.code, "name": d.name} for d in ctx.db.scalars(select(Department).order_by(Department.code))],
        "programs": [{"id": str(p.id), "code": p.code, "name": p.name, "department_id": str(p.department_id),
                      "semesters": p.semesters, "credits_required": p.credits_required, "scheme_version": p.scheme_version}
                     for p in ctx.db.scalars(select(Program).order_by(Program.code))],
        "subjects": [{"id": str(s.id), "code": s.code, "name": s.name, "credits": s.credits, "kind": s.kind,
                      "grade_id": str(s.grade_id) if s.grade_id else None, "program_id": str(s.program_id) if s.program_id else None,
                      "semester": s.semester, "prerequisites": s.prerequisites}
                     for s in ctx.db.scalars(select(Subject).order_by(Subject.code))],
    }


class GradeIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9-]{1,20}$")
    name: str = Field(max_length=60)
    ordinal: int = Field(ge=0, le=20)
    board: str | None = Field(default=None, pattern=r"^(CBSE|ICSE|STATE|IB|OTHER)$")


@router.post("/grades", status_code=201)
def create_grade(body: GradeIn, ctx: Ctx = access(F, "academics.structure.administer")):
    g = Grade(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(g)
    ctx.db.flush()
    return {"id": str(g.id)}


class DeptIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9-]{1,20}$")
    name: str = Field(max_length=200)


@router.post("/departments", status_code=201)
def create_department(body: DeptIn, ctx: Ctx = access(F, "academics.structure.administer")):
    d = Department(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(d)
    ctx.db.flush()
    return {"id": str(d.id)}


class ProgramIn(BaseModel):
    department_id: uuid.UUID
    code: str = Field(pattern=r"^[A-Za-z0-9-]{1,20}$")
    name: str = Field(max_length=200)
    degree: str = Field(max_length=40)
    semesters: int = Field(ge=1, le=12)
    credits_required: int = Field(ge=0, le=400)


@router.post("/programs", status_code=201)
def create_program(body: ProgramIn, ctx: Ctx = access("academics.credits", "academics.structure.administer")):
    p = Program(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(p)
    ctx.db.flush()
    return {"id": str(p.id)}


class SubjectIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9-]{1,20}$")
    name: str = Field(max_length=200)
    grade_id: uuid.UUID | None = None
    program_id: uuid.UUID | None = None
    semester: int | None = Field(default=None, ge=1, le=12)
    credits: int = Field(default=0, ge=0, le=40)
    kind: str = Field(default="theory", pattern=r"^(theory|practical|elective)$")
    elective_capacity: int | None = Field(default=None, ge=1)
    prerequisites: list[str] = []


@router.post("/subjects", status_code=201)
def create_subject(body: SubjectIn, ctx: Ctx = access(F, "academics.structure.administer")):
    if (body.grade_id is None) == (body.program_id is None):
        raise Unprocessable("Provide exactly one of grade_id or program_id", code="grade_xor_program")
    s = Subject(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(s)
    ctx.db.flush()
    return {"id": str(s.id)}


@router.get("/sections")
def sections(academic_year_id: uuid.UUID | None = None, ctx: Ctx = access(F, "academics.structure.read")):
    stmt = select(Section).order_by(Section.name)
    if academic_year_id:
        stmt = stmt.where(Section.academic_year_id == academic_year_id)
    p = ctx.principal
    out = []
    for s in ctx.db.scalars(stmt):
        if not campus_allowed(ctx, s.campus_id):
            continue
        count = ctx.db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.section_id == s.id,
                                                                                 Enrollment.status == "active"))
        out.append({"id": str(s.id), "name": s.name, "academic_year_id": str(s.academic_year_id), "campus_id": str(s.campus_id),
                    "grade_id": str(s.grade_id) if s.grade_id else None, "program_id": str(s.program_id) if s.program_id else None,
                    "semester": s.semester, "capacity": s.capacity, "enrolled": count,
                    "class_teacher": s.class_teacher_user_id == p.user_id})
    return out


class SectionIn(BaseModel):
    academic_year_id: uuid.UUID
    campus_id: uuid.UUID
    grade_id: uuid.UUID | None = None
    program_id: uuid.UUID | None = None
    semester: int | None = None
    name: str = Field(max_length=40)
    capacity: int = Field(default=40, ge=1, le=500)
    class_teacher_user_id: uuid.UUID | None = None


TEACHING_ROLES = {"faculty", "hod", "principal", "campus_admin", "exam_controller", "institution_owner"}


def _active_member(ctx: Ctx, user_id: uuid.UUID) -> Membership:
    m = ctx.db.scalar(select(Membership).where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == user_id,
                                               Membership.status == "active"))
    if m is None:
        raise Unprocessable("Choose an active staff member of this institution", code="teacher_not_member")
    return m


@router.post("/sections", status_code=201)
def create_section(body: SectionIn, ctx: Ctx = access(F, "academics.structure.administer")):
    assert_year_editable(year_or_404(ctx, body.academic_year_id), "structure")
    if not campus_allowed(ctx, body.campus_id):
        raise Forbidden("Campus not in your scope", code="campus_not_allowed")
    # A section belongs to exactly one grade (school) or one programme + semester (college).
    if (body.grade_id is None) == (body.program_id is None):
        raise Unprocessable("Choose a grade (school) or a programme (college) for the section", code="section_grade_or_program")
    if body.grade_id and ctx.db.get(Grade, body.grade_id) is None:
        raise NotFound("Grade not found")
    if body.program_id:
        prog = ctx.db.get(Program, body.program_id)
        if prog is None:
            raise NotFound("Programme not found")
        if body.semester is None or not 1 <= body.semester <= prog.semesters:
            raise Unprocessable(f"Choose a semester between 1 and {prog.semesters}", code="section_semester")
    if body.class_teacher_user_id:
        _active_member(ctx, body.class_teacher_user_id)
    dup = ctx.db.scalar(select(Section.id).where(
        Section.academic_year_id == body.academic_year_id, Section.campus_id == body.campus_id,
        Section.grade_id.is_(None) if body.grade_id is None else Section.grade_id == body.grade_id,
        Section.program_id.is_(None) if body.program_id is None else Section.program_id == body.program_id,
        Section.semester.is_(None) if body.semester is None else Section.semester == body.semester,
        Section.name == body.name.strip()))
    if dup:
        raise Conflict(f"Section {body.name.strip()} already exists for this year, campus and grade/programme",
                       code="section_exists")
    s = Section(tenant_id=ctx.tenant_id, **{**body.model_dump(), "name": body.name.strip()})
    ctx.db.add(s)
    ctx.db.flush()
    ctx.audit("section.created", "section", s.id, after={"name": s.name, "academic_year_id": str(s.academic_year_id)})
    return {"id": str(s.id)}


class EnrollIn(BaseModel):
    student_id: uuid.UUID
    section_id: uuid.UUID
    roll_no: str | None = Field(default=None, max_length=20)


@router.post("/enrollments", status_code=201)
def enroll(body: EnrollIn, ctx: Ctx = access(F, "academics.structure.administer")):
    st = get_student(ctx, body.student_id)
    sec = ctx.db.get(Section, body.section_id, with_for_update=True)
    if sec is None:
        raise NotFound("Section not found")
    assert_year_editable(year_or_404(ctx, sec.academic_year_id), "enrollment")
    n = ctx.db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.section_id == sec.id, Enrollment.status == "active"))
    if n >= sec.capacity:
        raise Conflict("Section is at capacity", code="capacity_full")
    e = Enrollment(tenant_id=ctx.tenant_id, student_id=st.id, academic_year_id=sec.academic_year_id, section_id=sec.id,
                   roll_no=body.roll_no)
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("enrollment.created", "enrollment", e.id, after={"student_id": str(st.id), "section_id": str(sec.id)})
    return {"id": str(e.id)}


class TAIn(BaseModel):
    academic_year_id: uuid.UUID
    user_id: uuid.UUID
    section_id: uuid.UUID
    subject_id: uuid.UUID
    periods_per_week: int = Field(default=4, ge=1, le=20)


@router.post("/teaching-assignments", status_code=201)
def assign_teacher(body: TAIn, ctx: Ctx = access(F, "academics.structure.administer")):
    sec = ctx.db.get(Section, body.section_id)
    if sec is None or not campus_allowed(ctx, sec.campus_id):
        raise NotFound("Section not found")
    if sec.academic_year_id != body.academic_year_id:
        raise Unprocessable("The section belongs to a different academic year", code="year_mismatch")
    assert_year_editable(year_or_404(ctx, sec.academic_year_id))
    sub = ctx.db.get(Subject, body.subject_id)
    if sub is None:
        raise NotFound("Subject not found")
    if (sub.grade_id and sub.grade_id != sec.grade_id) or (sub.program_id and sub.program_id != sec.program_id):
        raise Unprocessable("This subject is not taught in the section's grade or programme", code="subject_not_in_section")
    m = _active_member(ctx, body.user_id)
    if not set(m.roles or []) & TEACHING_ROLES:
        raise Unprocessable("This staff member has no teaching role (for example Faculty)", code="teacher_role_required")
    if ctx.db.scalar(select(TeachingAssignment.id).where(TeachingAssignment.section_id == sec.id,
                                                        TeachingAssignment.subject_id == sub.id,
                                                        TeachingAssignment.user_id == body.user_id)):
        raise Conflict("This teacher is already assigned to that subject in this section", code="assignment_exists")
    ta = TeachingAssignment(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(ta)
    ctx.db.flush()
    ctx.audit("teaching_assignment.created", "teaching_assignment", ta.id,
              after={"section_id": str(sec.id), "subject_id": str(sub.id), "user_id": str(body.user_id)})
    return {"id": str(ta.id)}


@router.get("/teaching-assignments")
def list_assignments(section_id: uuid.UUID, ctx: Ctx = access(F, "academics.structure.read")):
    sec = ctx.db.get(Section, section_id)
    if sec is None or not campus_allowed(ctx, sec.campus_id):
        raise NotFound("Section not found")
    rows = ctx.db.execute(select(TeachingAssignment, Subject, User).join(Subject, Subject.id == TeachingAssignment.subject_id)
                          .join(User, User.id == TeachingAssignment.user_id)
                          .where(TeachingAssignment.section_id == sec.id).order_by(Subject.code))
    return [{"id": str(t.id), "subject_id": str(sub.id), "subject": sub.name, "subject_code": sub.code,
             "user_id": str(u.id), "teacher": u.full_name, "periods_per_week": t.periods_per_week} for t, sub, u in rows]


@router.get("/teaching-assignments/mine")
def my_assignments(ctx: Ctx = access(F, "academics.timetable.read")):
    rows = ctx.db.execute(select(TeachingAssignment, Section, Subject).join(Section, Section.id == TeachingAssignment.section_id)
                          .join(Subject, Subject.id == TeachingAssignment.subject_id)
                          .where(TeachingAssignment.user_id == ctx.user_id))
    return [{"id": str(t.id), "section_id": str(s.id), "section": s.name, "subject_id": str(sub.id), "subject": sub.name,
             "subject_code": sub.code} for t, s, sub in rows]


# ---- College course registration (V4-18) ----

class RegIn(BaseModel):
    student_id: uuid.UUID
    subject_id: uuid.UUID
    academic_year_id: uuid.UUID
    semester: int = Field(ge=1, le=12)


@router.post("/course-registrations", status_code=201)
def register_course(body: RegIn, ctx: Ctx = access("academics.credits", "academics.credits.administer")):
    st = get_student(ctx, body.student_id)
    sub = ctx.db.get(Subject, body.subject_id, with_for_update=True)  # lock for capacity check
    if sub is None:
        raise NotFound("Subject not found")
    # prerequisites: each prerequisite code must be completed (or approved transfer credit)
    for code in sub.prerequisites or []:
        pre = ctx.db.scalar(select(Subject).where(Subject.code == code))
        done = pre and ctx.db.scalar(select(CourseRegistration.id).where(
            CourseRegistration.student_id == st.id, CourseRegistration.subject_id == pre.id,
            CourseRegistration.status == "completed"))
        transfer = pre and ctx.db.scalar(select(CreditTransfer.id).where(
            CreditTransfer.student_id == st.id, CreditTransfer.equivalent_subject_id == pre.id, CreditTransfer.status == "approved"))
        if not (done or transfer):
            raise Conflict(f"Prerequisite {code} not satisfied", code="prerequisite_missing")
    if sub.elective_capacity is not None:
        n = ctx.db.scalar(select(func.count()).select_from(CourseRegistration).where(
            CourseRegistration.subject_id == sub.id, CourseRegistration.academic_year_id == body.academic_year_id,
            CourseRegistration.status == "registered"))
        if n >= sub.elective_capacity:
            raise Conflict("Course is full", code="capacity_full")
    attempt = (ctx.db.scalar(select(func.max(CourseRegistration.attempt)).where(
        CourseRegistration.student_id == st.id, CourseRegistration.subject_id == sub.id)) or 0) + 1
    r = CourseRegistration(tenant_id=ctx.tenant_id, student_id=st.id, subject_id=sub.id,
                           academic_year_id=body.academic_year_id, semester=body.semester, attempt=attempt)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("course.registered", "course_registration", r.id, after=body.model_dump(mode="json"))
    return {"id": str(r.id), "attempt": attempt}


@router.post("/course-registrations/{reg_id}/drop")
def drop_course(reg_id: uuid.UUID, ctx: Ctx = access("academics.credits", "academics.credits.administer")):
    r = ctx.db.get(CourseRegistration, reg_id)
    if r is None:
        raise NotFound("Registration not found")
    get_student(ctx, r.student_id)
    if r.status != "registered":
        raise Conflict("Only registered courses can be dropped", code="invalid_transition")
    r.status = "dropped"
    ctx.audit("course.dropped", "course_registration", r.id)
    return {"status": "dropped"}


class TransferIn(BaseModel):
    student_id: uuid.UUID
    source_institution: str = Field(max_length=200)
    source_course: str = Field(max_length=200)
    equivalent_subject_id: uuid.UUID | None = None
    credits: int = Field(ge=1, le=40)


@router.post("/credit-transfers", status_code=201)
def request_transfer(body: TransferIn, ctx: Ctx = access("academics.credits", "academics.credits.administer")):
    st = get_student(ctx, body.student_id)
    ct = CreditTransfer(tenant_id=ctx.tenant_id, student_id=st.id, source_institution=body.source_institution,
                        source_course=body.source_course, equivalent_subject_id=body.equivalent_subject_id, credits=body.credits, created_by=ctx.user_id)
    ctx.db.add(ct)
    ctx.db.flush()
    return {"id": str(ct.id), "status": "requested"}


class DecideIn(BaseModel):
    approve: bool
    reason: str = Field(min_length=3, max_length=500)


@router.post("/credit-transfers/{ct_id}/decide")
def decide_transfer(ct_id: uuid.UUID, body: DecideIn, ctx: Ctx = access("academics.credits", "academics.credits.approve")):
    ct = ctx.db.get(CreditTransfer, ct_id)
    if ct is None or ct.status != "requested":
        raise NotFound("Pending transfer not found")
    if ct.created_by == ctx.user_id:
        raise Forbidden("Requester cannot approve", code="self_approval_forbidden")
    ct.status, ct.decided_by = ("approved" if body.approve else "rejected"), ctx.user_id
    ctx.audit("credit_transfer.decided", "credit_transfer", ct.id, after={"status": ct.status}, reason=body.reason)
    return {"status": ct.status}


@router.get("/course-registrations")
def list_course_registrations(student_id: uuid.UUID, ctx: Ctx = access("academics.credits", "academics.credits.read")):
    st = get_student(ctx, student_id)
    rows = ctx.db.execute(select(CourseRegistration, Subject).join(Subject, Subject.id == CourseRegistration.subject_id)
                          .where(CourseRegistration.student_id == st.id)
                          .order_by(CourseRegistration.semester, Subject.code, CourseRegistration.attempt))
    return [{"id": str(r.id), "subject_id": str(sub.id), "subject": sub.name, "subject_code": sub.code, "credits": sub.credits,
             "semester": r.semester, "attempt": r.attempt, "status": r.status, "academic_year_id": str(r.academic_year_id)}
            for r, sub in rows]


@router.get("/credit-transfers")
def list_credit_transfers(student_id: uuid.UUID | None = None, status: str | None = None,
                          ctx: Ctx = access("academics.credits", "academics.credits.read")):
    from ..students.models import Student

    q = select(CreditTransfer).where(CreditTransfer.student_id.in_(student_scope(ctx)))
    if student_id:
        q = q.where(CreditTransfer.student_id == get_student(ctx, student_id).id)
    if status:
        q = q.where(CreditTransfer.status == status)
    rows = list(ctx.db.scalars(q.order_by(CreditTransfer.created_at.desc()).limit(200)))
    sts = {x.id: x for x in ctx.db.scalars(select(Student).where(Student.id.in_({r.student_id for r in rows})))}
    subs = {x.id: x for x in ctx.db.scalars(select(Subject).where(Subject.id.in_({r.equivalent_subject_id for r in rows if r.equivalent_subject_id})))}
    return [{"id": str(r.id), "student_id": str(r.student_id), "full_name": sts[r.student_id].full_name if r.student_id in sts else None,
             "admission_no": sts[r.student_id].admission_no if r.student_id in sts else None,
             "source_institution": r.source_institution, "source_course": r.source_course, "credits": r.credits,
             "equivalent": subs[r.equivalent_subject_id].code if r.equivalent_subject_id in subs else None,
             "status": r.status, "requested_by_me": r.created_by == ctx.user_id, "created_at": r.created_at.isoformat()}
            for r in rows]


_ = (datetime, UTC)
