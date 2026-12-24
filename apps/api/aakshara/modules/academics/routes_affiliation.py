"""University affiliation for Kalashala (academics.affiliation, college edition; gap build 2026-12-24).

Universities the college is affiliated to, programme approvals (approved intake, approval reference, validity) with
an expiry warning and a seat check against current enrolment, and each student's university registration number.
Registration numbers can be entered one at a time or imported from CSV (dry run first, all or nothing).
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.csvimport import CsvIn, read_rows, result
from ...core.errors import Conflict, NotFound, Unprocessable
from ...core.scope import get_student, student_scope
from ...core.text import clean_plain
from ..campus.common import insert_or_conflict
from ..students.models import Student
from .models import (
    AcademicYear,
    AffiliatingUniversity,
    Enrollment,
    Program,
    ProgramAffiliation,
    Section,
    UniversityRegistration,
)

router = APIRouter(prefix="/api/v1/academics/affiliation", tags=["academic-affiliation"])
F = "academics.affiliation"
EXPIRY_WARNING_DAYS = 120


class UniversityIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{2,20}$")
    name: str = Field(min_length=3, max_length=200)
    affiliation_no: str | None = Field(default=None, max_length=80)
    affiliated_since: date | None = None
    valid_until: date | None = None
    contact: str | None = Field(default=None, max_length=200)


class ApprovalIn(BaseModel):
    program_id: uuid.UUID
    university_id: uuid.UUID
    approved_intake: int = Field(ge=0, le=10000)
    approval_ref: str | None = Field(default=None, max_length=120)
    valid_from: date
    valid_until: date
    status: str = Field(default="approved", pattern="^(approved|provisional|withdrawn)$")

    @model_validator(mode="after")
    def _dates(self):
        if self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be after valid_from")
        return self


class RegIn(BaseModel):
    university_id: uuid.UUID
    registration_no: str = Field(pattern=r"^[A-Za-z0-9/_-]{3,40}$")
    registered_on: date | None = None


class RegCsvIn(CsvIn):
    university_id: uuid.UUID


def _uni(ctx: Ctx, uid: uuid.UUID) -> AffiliatingUniversity:
    u = ctx.db.get(AffiliatingUniversity, uid)
    if u is None:
        raise NotFound("University not found")
    return u


def _uni_out(u: AffiliatingUniversity, today: date) -> dict:
    return {"id": str(u.id), "code": u.code, "name": u.name, "affiliation_no": u.affiliation_no,
            "affiliated_since": u.affiliated_since.isoformat() if u.affiliated_since else None,
            "valid_until": u.valid_until.isoformat() if u.valid_until else None, "contact": u.contact,
            "expiring": bool(u.valid_until and u.valid_until <= today + timedelta(days=EXPIRY_WARNING_DAYS)),
            "expired": bool(u.valid_until and u.valid_until < today)}


@router.get("/universities")
def list_universities(ctx: Ctx = access(F, "academics.affiliation.read")):
    today = institution_today()
    return [_uni_out(u, today) for u in ctx.db.scalars(select(AffiliatingUniversity).order_by(AffiliatingUniversity.name))]


@router.post("/universities", status_code=201)
def add_university(body: UniversityIn, ctx: Ctx = access(F, "academics.affiliation.administer")):
    u = AffiliatingUniversity(tenant_id=ctx.tenant_id, code=body.code.upper(), name=clean_plain(body.name),
                              affiliation_no=clean_plain(body.affiliation_no) if body.affiliation_no else None,
                              affiliated_since=body.affiliated_since, valid_until=body.valid_until,
                              contact=clean_plain(body.contact) if body.contact else None, created_by=ctx.user_id)
    insert_or_conflict(ctx, u, "university_exists", "A university with this code already exists")
    ctx.audit("affiliation.university_added", "affiliating_university", u.id)
    return _uni_out(u, institution_today())


def _enrolled_by_program(ctx: Ctx) -> dict[uuid.UUID, int]:
    active_years = select(AcademicYear.id).where(AcademicYear.status == "active")
    q = (select(Section.program_id, func.count(func.distinct(Enrollment.student_id)))
         .join(Enrollment, Enrollment.section_id == Section.id)
         .where(Enrollment.status == "active", Section.program_id.isnot(None), Section.academic_year_id.in_(active_years))
         .group_by(Section.program_id))
    return dict(ctx.db.execute(q).all())


@router.get("/programmes")
def list_approvals(ctx: Ctx = access(F, "academics.affiliation.read")):
    """Every programme with its approvals. Flags: no current approval, approval expiring soon, enrolment above intake."""
    today = institution_today()
    unis = {u.id: u for u in ctx.db.scalars(select(AffiliatingUniversity))}
    enrolled = _enrolled_by_program(ctx)
    apps: dict[uuid.UUID, list[ProgramAffiliation]] = {}
    for a in ctx.db.scalars(select(ProgramAffiliation).order_by(ProgramAffiliation.valid_from.desc())):
        apps.setdefault(a.program_id, []).append(a)
    out = []
    for p in ctx.db.scalars(select(Program).order_by(Program.code)):
        rows = apps.get(p.id, [])
        current = next((a for a in rows if a.status != "withdrawn" and a.valid_from <= today <= a.valid_until), None)
        n = enrolled.get(p.id, 0)
        out.append({
            "program_id": str(p.id), "code": p.code, "name": p.name, "enrolled": n,
            "current": ({"id": str(current.id), "university": unis[current.university_id].name,
                         "university_id": str(current.university_id), "approved_intake": current.approved_intake,
                         "approval_ref": current.approval_ref, "valid_until": current.valid_until.isoformat(),
                         "status": current.status} if current else None),
            "flags": [f for f, on in (("no_current_approval", current is None),
                                      ("expiring_soon", bool(current and current.valid_until <= today + timedelta(days=EXPIRY_WARNING_DAYS))),
                                      ("over_intake", bool(current and n > current.approved_intake))) if on],
            "history": [{"id": str(a.id), "university": unis[a.university_id].name, "approved_intake": a.approved_intake,
                         "approval_ref": a.approval_ref, "valid_from": a.valid_from.isoformat(),
                         "valid_until": a.valid_until.isoformat(), "status": a.status} for a in rows],
        })
    return out


@router.post("/programmes", status_code=201)
def add_approval(body: ApprovalIn, ctx: Ctx = access(F, "academics.affiliation.administer")):
    if ctx.db.get(Program, body.program_id) is None:
        raise NotFound("Programme not found")
    _uni(ctx, body.university_id)
    overlap = ctx.db.scalar(select(ProgramAffiliation.id).where(
        ProgramAffiliation.program_id == body.program_id, ProgramAffiliation.university_id == body.university_id,
        ProgramAffiliation.status != "withdrawn", ProgramAffiliation.valid_from <= body.valid_until,
        ProgramAffiliation.valid_until >= body.valid_from))
    if overlap and body.status != "withdrawn":
        raise Conflict("An approval for these dates already exists", code="approval_overlap")
    a = ProgramAffiliation(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **body.model_dump(exclude={"approval_ref"}),
                           approval_ref=clean_plain(body.approval_ref) if body.approval_ref else None)
    insert_or_conflict(ctx, a, "approval_exists", "This approval is already recorded")
    ctx.audit("affiliation.approval_added", "program_affiliation", a.id, after={"intake": a.approved_intake})
    return {"id": str(a.id)}


@router.put("/students/{student_id}/registration")
def set_registration(student_id: uuid.UUID, body: RegIn, ctx: Ctx = access(F, "academics.affiliation.administer")):
    s = get_student(ctx, student_id)
    _uni(ctx, body.university_id)
    taken = ctx.db.scalar(select(UniversityRegistration).where(UniversityRegistration.university_id == body.university_id,
                                                               UniversityRegistration.registration_no == body.registration_no.upper()))
    if taken is not None and taken.student_id != s.id:
        raise Conflict("This registration number belongs to another student", code="registration_taken")
    r = ctx.db.scalar(select(UniversityRegistration).where(UniversityRegistration.university_id == body.university_id,
                                                           UniversityRegistration.student_id == s.id))
    before = r.registration_no if r else None
    if r is None:
        r = UniversityRegistration(tenant_id=ctx.tenant_id, student_id=s.id, university_id=body.university_id,
                                   registration_no=body.registration_no.upper(), created_by=ctx.user_id)
        ctx.db.add(r)
    r.registration_no, r.registered_on = body.registration_no.upper(), body.registered_on
    ctx.db.flush()
    ctx.audit("affiliation.registration_set", "student", s.id, before={"registration_no": before},
              after={"registration_no": r.registration_no})
    return {"student_id": str(s.id), "registration_no": r.registration_no}


@router.get("/registrations")
def registrations(university_id: uuid.UUID, program_id: uuid.UUID | None = None, missing_only: bool = False,
                  ctx: Ctx = access(F, "academics.affiliation.read")):
    """Students in the active year (optionally one programme) with their registration number at this university."""
    u = _uni(ctx, university_id)
    active_years = select(AcademicYear.id).where(AcademicYear.status == "active")
    q = (select(Student, Section).join(Enrollment, Enrollment.student_id == Student.id)
         .join(Section, Section.id == Enrollment.section_id)
         .where(Enrollment.status == "active", Section.academic_year_id.in_(active_years), Section.program_id.isnot(None),
                Student.id.in_(student_scope(ctx))))
    if program_id:
        q = q.where(Section.program_id == program_id)
    regs = {r.student_id: r for r in ctx.db.scalars(select(UniversityRegistration).where(UniversityRegistration.university_id == u.id))}
    rows = []
    for st, sec in ctx.db.execute(q.order_by(Student.admission_no).limit(2000)):
        r = regs.get(st.id)
        if missing_only and r:
            continue
        rows.append({"student_id": str(st.id), "admission_no": st.admission_no, "name": st.full_name, "section": sec.name,
                     "semester": sec.semester, "registration_no": r.registration_no if r else None})
    return {"university": _uni_out(u, institution_today()), "students": rows,
            "missing": sum(1 for x in rows if not x["registration_no"])}


@router.post("/registrations/import")
def import_registrations(body: RegCsvIn, ctx: Ctx = access(F, "academics.affiliation.administer")):
    u = _uni(ctx, body.university_id)
    rows = read_rows(body.csv, {"admission_no", "registration_no"})
    students = {s.admission_no.upper(): s for s in ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx))))}
    taken = {r.registration_no: r.student_id for r in ctx.db.scalars(select(UniversityRegistration).where(
        UniversityRegistration.university_id == u.id))}
    errors, plan, seen_no, seen_st = [], [], set(), set()
    for line, r in rows:
        st = students.get(r.get("admission_no", "").strip().upper())
        no = r.get("registration_no", "").strip().upper()
        if st is None:
            errors.append({"line": line, "field": "admission_no", "message": f"no student '{r.get('admission_no')}'"})
            continue
        try:
            RegIn(university_id=u.id, registration_no=no)
        except ValueError:
            errors.append({"line": line, "field": "registration_no", "message": "use 3-40 letters, numbers, / _ -"})
            continue
        if no in seen_no or st.id in seen_st:
            errors.append({"line": line, "field": "registration_no", "message": "appears twice in this file"})
            continue
        if taken.get(no) not in (None, st.id):
            errors.append({"line": line, "field": "registration_no", "message": "already belongs to another student"})
            continue
        seen_no.add(no)
        seen_st.add(st.id)
        plan.append((st.id, no))
    apply = not body.dry_run and not errors
    if apply:
        for sid, no in plan:
            set_registration(sid, RegIn(university_id=u.id, registration_no=no), ctx)
    elif not body.dry_run and not plan and not errors:
        raise Unprocessable("Nothing to import", code="csv_empty")
    return result(len(rows), errors, apply, updates=len(plan))
