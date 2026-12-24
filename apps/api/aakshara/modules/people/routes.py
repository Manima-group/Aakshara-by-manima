"""Aakshara People APIs (/api/v1/people)."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.text import clean_plain, csv_safe
from ..identity.models import AuthSession
from ..tenancy.models import Membership
from . import service
from .models import (
    Applicant,
    Appraisal,
    ContractVersion,
    Designation,
    Employee,
    ExpenseClaim,
    Interview,
    LeaveBalance,
    OnboardingTask,
    PayrollLine,
    PayrollRun,
    SalaryStructureVersion,
    StaffAttendance,
    StaffLeaveRequest,
    StatutoryRule,
    Vacancy,
)

router = APIRouter(prefix="/api/v1/people", tags=["people"])
HR = "people.hr"
ONBOARDING = ["Collect signed contract", "Verify qualifications", "Issue ID card", "Create staff account", "Induction session",
              "Asset allocation"]
YEARLY_LEAVE_DAYS = {"casual": 12, "sick": 6}
OFFBOARDING = ["Return assets", "Clear library/stores dues", "Handover", "Full and final settlement", "Relieving letter"]


def emp_out(e: Employee) -> dict:
    return {"id": str(e.id), "employee_no": e.employee_no, "full_name": e.full_name, "status": e.status,
            "campus_id": str(e.campus_id) if e.campus_id else None,
            "department_id": str(e.department_id) if e.department_id else None,
            "designation_id": str(e.designation_id) if e.designation_id else None,
            "join_date": e.join_date.isoformat(), "exit_date": e.exit_date.isoformat() if e.exit_date else None,
            "user_id": str(e.user_id) if e.user_id else None,
            "date_of_birth": e.date_of_birth.isoformat() if e.date_of_birth else None}


def get_emp(ctx: Ctx, eid: uuid.UUID) -> Employee:
    e = ctx.db.get(Employee, eid)
    if e is None:
        raise NotFound("Employee not found")
    p = ctx.principal
    if p.campus_ids and e.campus_id and e.campus_id not in p.campus_ids:
        raise NotFound("Employee not found")
    return e


def my_employee(ctx: Ctx) -> Employee:
    e = ctx.db.scalar(select(Employee).where(Employee.user_id == ctx.user_id))
    if e is None:
        raise NotFound("No employee record linked to your account", code="employee_not_linked")
    return e


# ---------------- Employees ----------------

def _visible_employees(ctx: Ctx) -> list[Employee]:
    return [e for e in ctx.db.scalars(select(Employee).order_by(Employee.employee_no))
            if not ctx.principal.campus_ids or e.campus_id in ctx.principal.campus_ids or e.campus_id is None]


def _names(ctx: Ctx) -> tuple[dict, dict]:
    from ..academics.models import Department
    return ({d.id: d.name for d in ctx.db.scalars(select(Designation))},
            {d.id: d.name for d in ctx.db.scalars(select(Department))})


@router.get("/employees")
def list_employees(ctx: Ctx = access(HR, "people.employee.read")):
    desig, dept = _names(ctx)
    return [emp_out(e) | {"designation": desig.get(e.designation_id), "department": dept.get(e.department_id)}
            for e in _visible_employees(ctx)]


@router.get("/designations")
def list_designations(ctx: Ctx = access(HR, "people.employee.read")):
    return [{"id": str(d.id), "code": d.code, "name": d.name} for d in ctx.db.scalars(select(Designation).order_by(Designation.name))]


class EmployeeIn(BaseModel):
    employee_no: str = Field(pattern=r"^[A-Za-z0-9/_-]{1,30}$")
    full_name: str = Field(min_length=2, max_length=200)
    user_id: uuid.UUID | None = None
    campus_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    designation_id: uuid.UUID | None = None
    join_date: date
    date_of_birth: date | None = None
    bank_account_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    annual_leave_days: int = Field(default=12, ge=0, le=60)

    @field_validator("full_name")
    @classmethod
    def _c(cls, v):
        return clean_plain(v)


def _create_employee(ctx: Ctx, body: EmployeeIn) -> Employee:
    e = Employee(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **body.model_dump(exclude={"annual_leave_days"}))
    ctx.db.add(e)
    ctx.db.flush()
    ctx.db.add(ContractVersion(tenant_id=ctx.tenant_id, employee_id=e.id, version_no=1, start_date=body.join_date,
                               terms={"type": "permanent"}))
    for t in ONBOARDING:
        ctx.db.add(OnboardingTask(tenant_id=ctx.tenant_id, employee_id=e.id, title=t, kind="onboarding"))
    for lt, days in (("casual", body.annual_leave_days), ("sick", 6)):
        ctx.db.add(LeaveBalance(tenant_id=ctx.tenant_id, employee_id=e.id, leave_type=lt, year=body.join_date.year,
                                balance_half_days=days * 2))
    ctx.audit("employee.created", "employee", e.id, after={"employee_no": e.employee_no})
    return e


@router.post("/employees", status_code=201)
def create_employee(body: EmployeeIn, ctx: Ctx = access(HR, "people.employee.create")):
    return {"id": str(_create_employee(ctx, body).id)}


@router.get("/employees/{employee_id}")
def get_employee(employee_id: uuid.UUID, ctx: Ctx = access(HR, "people.employee.read")):
    e = get_emp(ctx, employee_id)
    out = emp_out(e)
    out["contracts"] = [{"version_no": c.version_no, "start_date": c.start_date.isoformat(), "terms": c.terms}
                        for c in ctx.db.scalars(select(ContractVersion).where(ContractVersion.employee_id == e.id)
                                                .order_by(ContractVersion.version_no))]
    out["tasks"] = [{"id": str(t.id), "title": t.title, "kind": t.kind, "done": t.done}
                    for t in ctx.db.scalars(select(OnboardingTask).where(OnboardingTask.employee_id == e.id))]
    return out


@router.post("/onboarding-tasks/{task_id}/done")
def task_done(task_id: uuid.UUID, ctx: Ctx = access(HR, "people.employee.update")):
    t = ctx.db.get(OnboardingTask, task_id)
    if t is None:
        raise NotFound("Task not found")
    t.done = True
    return {"ok": True}


class DesignationIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,30}$")
    name: str = Field(max_length=120)


@router.post("/designations", status_code=201)
def create_designation(body: DesignationIn, ctx: Ctx = access(HR, "people.employee.create")):
    d = Designation(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(d)
    ctx.db.flush()
    return {"id": str(d.id)}


class ExitIn(BaseModel):
    exit_date: date
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/employees/{employee_id}/exit")
def exit_employee(employee_id: uuid.UUID, body: ExitIn, ctx: Ctx = access(HR, "people.employee.update")):
    """Offboarding: keep work history, disable membership, revoke all active sessions."""
    e = get_emp(ctx, employee_id)
    if e.status == "exited":
        raise Conflict("Employee already exited", code="invalid_transition")
    e.status, e.exit_date = "exited", body.exit_date
    revoked = 0
    if e.user_id:
        if e.user_id == ctx.user_id:
            raise Forbidden("You cannot offboard yourself", code="self_action_forbidden")
        m = ctx.db.scalar(select(Membership).where(Membership.user_id == e.user_id, Membership.tenant_id == ctx.tenant_id))
        if m:
            m.status = "disabled"
        now = datetime.now(UTC)
        for s in ctx.db.scalars(select(AuthSession).where(AuthSession.user_id == e.user_id, AuthSession.revoked_at.is_(None))):
            s.revoked_at = now
            revoked += 1
    for t in OFFBOARDING:
        ctx.db.add(OnboardingTask(tenant_id=ctx.tenant_id, employee_id=e.id, title=t, kind="offboarding"))
    ctx.audit("employee.exited", "employee", e.id, after={"exit_date": body.exit_date.isoformat(), "sessions_revoked": revoked},
              reason=body.reason)
    return {"status": "exited", "sessions_revoked": revoked}


# ---------------- Recruitment ----------------

class VacancyIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    department_id: uuid.UUID | None = None
    campus_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=5000)
    openings: int = Field(default=1, ge=1, le=100)


@router.get("/vacancies")
def vacancies(ctx: Ctx = access("people.recruit", "people.recruit.read")):
    return [{"id": str(v.id), "title": v.title, "status": v.status, "openings": v.openings}
            for v in ctx.db.scalars(select(Vacancy).order_by(Vacancy.created_at.desc()))]


@router.post("/vacancies", status_code=201)
def create_vacancy(body: VacancyIn, ctx: Ctx = access("people.recruit", "people.recruit.administer")):
    v = Vacancy(tenant_id=ctx.tenant_id, created_by=ctx.user_id, title=clean_plain(body.title),
                department_id=body.department_id, campus_id=body.campus_id,
                description=clean_plain(body.description) if body.description else None, openings=body.openings)
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("vacancy.created", "vacancy", v.id, after={"title": v.title})
    return {"id": str(v.id)}


class ApplicantIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 ]{7,20}$")


@router.post("/vacancies/{vacancy_id}/applicants", status_code=201)
def add_applicant(vacancy_id: uuid.UUID, body: ApplicantIn, ctx: Ctx = access("people.recruit", "people.recruit.administer")):
    v = ctx.db.get(Vacancy, vacancy_id)
    if v is None or v.status != "open":
        raise NotFound("Open vacancy not found")
    a = Applicant(tenant_id=ctx.tenant_id, vacancy_id=v.id, full_name=clean_plain(body.full_name), email=body.email.lower(),
                  phone=body.phone)
    ctx.db.add(a)
    ctx.db.flush()
    return {"id": str(a.id)}


@router.get("/vacancies/{vacancy_id}/applicants")
def list_applicants(vacancy_id: uuid.UUID, ctx: Ctx = access("people.recruit", "people.recruit.read")):
    return [{"id": str(a.id), "full_name": a.full_name, "stage": a.stage}
            for a in ctx.db.scalars(select(Applicant).where(Applicant.vacancy_id == vacancy_id))]


STAGES = {"applied": {"screening", "rejected", "withdrawn"}, "screening": {"interview", "rejected", "withdrawn"},
          "interview": {"offered", "rejected", "withdrawn"}, "offered": {"hired", "rejected", "withdrawn"}}


class StageIn(BaseModel):
    stage: str = Field(pattern=r"^(screening|interview|offered|rejected|withdrawn)$")
    offer_ctc_minor: int | None = Field(default=None, ge=0)


@router.post("/applicants/{applicant_id}/stage")
def applicant_stage(applicant_id: uuid.UUID, body: StageIn, ctx: Ctx = access("people.recruit", "people.recruit.administer")):
    a = ctx.db.get(Applicant, applicant_id)
    if a is None:
        raise NotFound("Applicant not found")
    if body.stage not in STAGES.get(a.stage, set()):
        raise Conflict(f"Cannot move from {a.stage} to {body.stage}", code="invalid_transition")
    a.stage = body.stage
    if body.stage == "offered":
        a.offer_ctc_minor = body.offer_ctc_minor
    ctx.audit("applicant.stage", "job_applicant", a.id, after={"stage": a.stage})
    return {"stage": a.stage}


class InterviewIn(BaseModel):
    scheduled_at: datetime
    panel_user_ids: list[uuid.UUID] = []


@router.post("/applicants/{applicant_id}/interviews", status_code=201)
def schedule_interview(applicant_id: uuid.UUID, body: InterviewIn, ctx: Ctx = access("people.recruit", "people.recruit.administer")):
    a = ctx.db.get(Applicant, applicant_id)
    if a is None:
        raise NotFound("Applicant not found")
    i = Interview(tenant_id=ctx.tenant_id, applicant_id=a.id, scheduled_at=body.scheduled_at,
                  panel_user_ids=[str(x) for x in body.panel_user_ids])
    ctx.db.add(i)
    ctx.db.flush()
    return {"id": str(i.id)}


class FeedbackIn(BaseModel):
    feedback: str = Field(min_length=2, max_length=3000)
    score: int = Field(ge=1, le=10)


@router.post("/interviews/{interview_id}/feedback")
def interview_feedback(interview_id: uuid.UUID, body: FeedbackIn, ctx: Ctx = access("people.recruit", "people.recruit.administer")):
    i = ctx.db.get(Interview, interview_id)
    if i is None:
        raise NotFound("Interview not found")
    i.feedback, i.score, i.status = clean_plain(body.feedback), body.score, "completed"
    return {"ok": True}


class HireIn(BaseModel):
    employee_no: str = Field(pattern=r"^[A-Za-z0-9/_-]{1,30}$")
    join_date: date
    campus_id: uuid.UUID | None = None


@router.post("/applicants/{applicant_id}/hire", status_code=201)
def hire(applicant_id: uuid.UUID, body: HireIn, ctx: Ctx = access("people.recruit", "people.employee.create")):
    a = ctx.db.get(Applicant, applicant_id, with_for_update=True)
    if a is None:
        raise NotFound("Applicant not found")
    if a.stage != "offered" or a.employee_id:
        raise Conflict("Applicant must hold an offer and not yet be hired", code="invalid_transition")
    v = ctx.db.get(Vacancy, a.vacancy_id)
    e = _create_employee(ctx, EmployeeIn(employee_no=body.employee_no, full_name=a.full_name, join_date=body.join_date,
                                         campus_id=body.campus_id or v.campus_id, department_id=v.department_id))
    e.status = "onboarding"
    a.stage, a.employee_id = "hired", e.id
    return {"employee_id": str(e.id), "status": "onboarding"}


@router.post("/employees/{employee_id}/activate")
def activate(employee_id: uuid.UUID, ctx: Ctx = access(HR, "people.employee.update")):
    e = get_emp(ctx, employee_id)
    pending = [t.title for t in ctx.db.scalars(select(OnboardingTask).where(
        OnboardingTask.employee_id == e.id, OnboardingTask.kind == "onboarding", OnboardingTask.done.is_(False)))]
    if e.status != "onboarding":
        raise Conflict("Employee is not onboarding", code="invalid_transition")
    if pending:
        raise Conflict("Onboarding checklist incomplete", code="checklist_incomplete", details=pending)
    e.status = "active"
    return {"status": "active"}


# ---------------- Attendance & leave ----------------

class AttendanceRow(BaseModel):
    employee_id: uuid.UUID
    day: date
    status: str = Field(pattern=r"^(present|absent|half_day|leave|holiday)$")
    overtime_minutes: int = Field(default=0, ge=0, le=720)


class AttendanceIn(BaseModel):
    rows: list[AttendanceRow] = Field(min_length=1, max_length=500)
    correction_reason: str | None = Field(default=None, max_length=500)


@router.post("/attendance")
def record_attendance(body: AttendanceIn, ctx: Ctx = access("people.attendance", "people.attendance.create")):
    created, corrected = 0, 0
    for r in body.rows:
        get_emp(ctx, r.employee_id)
        row = ctx.db.scalar(select(StaffAttendance).where(StaffAttendance.employee_id == r.employee_id, StaffAttendance.day == r.day))
        if row is None:
            ctx.db.add(StaffAttendance(tenant_id=ctx.tenant_id, employee_id=r.employee_id, day=r.day, status=r.status,
                                       overtime_minutes=r.overtime_minutes, created_by=ctx.user_id))
            created += 1
        elif row.status != r.status:
            if not body.correction_reason:
                raise Unprocessable("Correcting recorded attendance requires a reason", code="correction_reason_required")
            ctx.audit("staff_attendance.corrected", "staff_attendance", row.id, before={"status": row.status},
                      after={"status": r.status}, reason=body.correction_reason)
            row.status, row.source = r.status, "correction"
            corrected += 1
    return {"created": created, "corrected": corrected}


class LeaveIn(BaseModel):
    leave_type: str = Field(pattern=r"^(casual|sick|earned|unpaid)$")
    start_date: date
    end_date: date
    half_day: bool = False
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/leave-requests", status_code=201)
def request_leave(body: LeaveIn, ctx: Ctx = access(HR, "people.leave.create")):
    e = my_employee(ctx)
    if body.end_date < body.start_date:
        raise Unprocessable("End date before start date", code="invalid_dates")
    units = 1 if body.half_day else ((body.end_date - body.start_date).days + 1) * 2
    lr = StaffLeaveRequest(tenant_id=ctx.tenant_id, employee_id=e.id, leave_type=body.leave_type, start_date=body.start_date,
                           end_date=body.end_date, half_days=units, reason=body.reason, created_by=ctx.user_id)
    ctx.db.add(lr)
    ctx.db.flush()
    return {"id": str(lr.id), "status": "pending"}


def _leave_out(x: StaffLeaveRequest, e: Employee | None, uid: uuid.UUID) -> dict:
    return {"id": str(x.id), "employee_id": str(x.employee_id), "leave_type": x.leave_type, "start_date": x.start_date.isoformat(),
            "end_date": x.end_date.isoformat(), "half_days": x.half_days, "days": x.half_days / 2, "status": x.status,
            "reason": x.reason, "employee": e.full_name if e else None, "employee_no": e.employee_no if e else None,
            "is_mine": bool(e and e.user_id == uid)}


@router.get("/leave-requests")
def list_leave(status: str | None = None, ctx: Ctx = access(HR, "people.leave.read")):
    stmt = select(StaffLeaveRequest).order_by(StaffLeaveRequest.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(StaffLeaveRequest.status == status)
    emps = {e.id: e for e in _visible_employees(ctx)}
    return [_leave_out(x, emps[x.employee_id], ctx.user_id) for x in ctx.db.scalars(stmt) if x.employee_id in emps]


@router.get("/me/leave-requests")
def my_leave(ctx: Ctx = access(HR, "people.self.read")):
    e = my_employee(ctx)
    return [_leave_out(x, e, ctx.user_id) for x in ctx.db.scalars(select(StaffLeaveRequest).where(
        StaffLeaveRequest.employee_id == e.id).order_by(StaffLeaveRequest.start_date.desc()).limit(100))]


@router.get("/attendance")
def staff_register(day: date, ctx: Ctx = access("people.attendance", "people.attendance.create")):
    """Staff register for one day: every current employee with any status already recorded."""
    rows = {r.employee_id: r for r in ctx.db.scalars(select(StaffAttendance).where(StaffAttendance.day == day))}
    return {"day": day.isoformat(), "taken": bool(rows),
            "staff": [{"employee_id": str(e.id), "employee_no": e.employee_no, "full_name": e.full_name,
                       "status": rows[e.id].status if e.id in rows else None,
                       "source": rows[e.id].source if e.id in rows else None}
                      for e in _visible_employees(ctx) if e.status in ("active", "notice") and e.join_date <= day]}


class DecisionIn(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=500)


@router.post("/leave-requests/{request_id}/decide")
def decide_leave(request_id: uuid.UUID, body: DecisionIn, ctx: Ctx = access(HR, "people.leave.approve")):
    lr = ctx.db.get(StaffLeaveRequest, request_id, with_for_update=True)
    if lr is None or lr.status != "pending":
        raise NotFound("Pending leave request not found")
    emp = ctx.db.get(Employee, lr.employee_id)
    if emp.user_id == ctx.user_id:
        raise Forbidden("You cannot approve your own leave", code="self_approval_forbidden")
    if body.approve and lr.leave_type != "unpaid":
        bal = ctx.db.scalar(select(LeaveBalance).where(LeaveBalance.employee_id == lr.employee_id,
                                                       LeaveBalance.leave_type == lr.leave_type,
                                                       LeaveBalance.year == lr.start_date.year).with_for_update())
        if bal is None and lr.leave_type in YEARLY_LEAVE_DAYS:
            # New calendar year: open the year's balance at the default entitlement (decision D-HR-01).
            bal = LeaveBalance(tenant_id=ctx.tenant_id, employee_id=lr.employee_id, leave_type=lr.leave_type,
                               year=lr.start_date.year, balance_half_days=YEARLY_LEAVE_DAYS[lr.leave_type] * 2)
            ctx.db.add(bal)
            ctx.db.flush()
        if bal is None or bal.balance_half_days < lr.half_days:
            raise Conflict("Insufficient leave balance", code="insufficient_balance")
        bal.balance_half_days -= lr.half_days
    lr.status, lr.decided_by = ("approved" if body.approve else "rejected"), ctx.user_id
    if body.approve:
        d = lr.start_date
        while d <= lr.end_date:
            row = ctx.db.scalar(select(StaffAttendance).where(StaffAttendance.employee_id == lr.employee_id, StaffAttendance.day == d))
            st = "absent" if lr.leave_type == "unpaid" else "leave"
            if row is None:
                ctx.db.add(StaffAttendance(tenant_id=ctx.tenant_id, employee_id=lr.employee_id, day=d, status=st, source="leave"))
            d += timedelta(days=1)
    ctx.audit("staff_leave.decided", "staff_leave_request", lr.id, after={"status": lr.status}, reason=body.reason)
    return {"status": lr.status}


# ---------------- Salary & payroll ----------------

class Component(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{2,20}$")
    name: str = Field(max_length=100)
    kind: str = Field(pattern=r"^(earning|deduction)$")
    amount_minor: int = Field(ge=0)


class StructureIn(BaseModel):
    effective_from: date
    components: list[Component] = Field(min_length=1, max_length=40)


@router.post("/employees/{employee_id}/salary-structures", status_code=201)
def add_structure(employee_id: uuid.UUID, body: StructureIn, ctx: Ctx = access("people.payroll", "people.salary.administer")):
    e = get_emp(ctx, employee_id)
    if not any(c.code == "BASIC" and c.kind == "earning" for c in body.components):
        raise Unprocessable("Structure requires a BASIC earning component", code="basic_required")
    n = len(list(ctx.db.scalars(select(SalaryStructureVersion.id).where(SalaryStructureVersion.employee_id == e.id)))) + 1
    v = SalaryStructureVersion(tenant_id=ctx.tenant_id, employee_id=e.id, version_no=n, effective_from=body.effective_from,
                               components=[c.model_dump() for c in body.components], created_by=ctx.user_id)
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("salary.structure_versioned", "employee", e.id, after={"version_no": n, "effective_from": body.effective_from.isoformat()})
    return {"version_no": n}


@router.get("/employees/{employee_id}/salary")
def get_salary(employee_id: uuid.UUID, ctx: Ctx = access("people.payroll", "people.salary.read", history=True)):
    e = get_emp(ctx, employee_id)
    service.log_access(ctx.db, ctx.tenant_id, ctx.user_id, "salary_structure", e.id)
    return [{"version_no": v.version_no, "effective_from": v.effective_from.isoformat(), "components": v.components}
            for v in ctx.db.scalars(select(SalaryStructureVersion).where(SalaryStructureVersion.employee_id == e.id)
                                    .order_by(SalaryStructureVersion.version_no))]


class RuleIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{2,20}$")
    basis: str = Field(default="basic", pattern=r"^(basic|gross)$")
    rate_bps: int = Field(default=0, ge=0, le=10000)
    flat_minor: int = Field(default=0, ge=0)
    cap_minor: int | None = Field(default=None, ge=0)
    applies_below_gross_minor: int | None = Field(default=None, ge=0)
    effective_from: date
    notes: str | None = Field(default=None, max_length=1000)


@router.get("/statutory-rules")
def list_rules(ctx: Ctx = access("people.payroll", "people.payroll.read", history=True)):
    return [{"id": str(r.id), "code": r.code, "version_no": r.version_no, "rate_bps": r.rate_bps, "flat_minor": r.flat_minor,
             "cap_minor": r.cap_minor, "basis": r.basis, "effective_from": r.effective_from.isoformat(),
             "verified": r.verified, "verified_by": r.verified_by, "notes": r.notes}
            for r in ctx.db.scalars(select(StatutoryRule).order_by(StatutoryRule.code, StatutoryRule.version_no))]


@router.post("/statutory-rules", status_code=201)
def add_rule(body: RuleIn, ctx: Ctx = access("people.payroll", "people.salary.administer")):
    """New version of a configurable statutory component; always starts unverified."""
    n = len(list(ctx.db.scalars(select(StatutoryRule.id).where(StatutoryRule.code == body.code)))) + 1
    r = StatutoryRule(tenant_id=ctx.tenant_id, version_no=n, verified=False, **body.model_dump())
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("statutory_rule.versioned", "statutory_rule", r.id, after=body.model_dump(mode="json"))
    return {"id": str(r.id), "version_no": n, "verified": False}


class VerifyIn(BaseModel):
    verified_by: str = Field(min_length=3, max_length=200)
    evidence: str = Field(min_length=5, max_length=1000)


@router.post("/statutory-rules/{rule_id}/verify")
def verify_rule(rule_id: uuid.UUID, body: VerifyIn, ctx: Ctx = access("people.payroll", "people.payroll.approve")):
    r = ctx.db.get(StatutoryRule, rule_id)
    if r is None:
        raise NotFound("Rule not found")
    r.verified, r.verified_by = True, body.verified_by
    ctx.audit("statutory_rule.verified", "statutory_rule", r.id, after={"verified_by": body.verified_by}, reason=body.evidence)
    return {"verified": True}


def run_out(run: PayrollRun) -> dict:
    return {"id": str(run.id), "period": run.period, "status": run.status, "gross_minor": run.gross_minor,
            "deductions_minor": run.deductions_minor, "net_minor": run.net_minor, "currency": run.currency,
            "warnings": run.warnings, "bank_export_generated": run.bank_export_generated,
            "payment_confirmed": run.payment_confirmed}


class RunIn(BaseModel):
    period: str = Field(pattern=r"^\d{4}-\d{2}$")


@router.post("/payroll-runs", status_code=201)
def create_run(body: RunIn, ctx: Ctx = access("people.payroll", "people.payroll.run")):
    try:
        with ctx.db.begin_nested():
            run = service.build_run(ctx.db, ctx.tenant_id, body.period, ctx.user_id)
    except IntegrityError as exc:
        raise Conflict("A payroll run already exists for this period", code="duplicate_payroll_run") from exc
    ctx.audit("payroll.run_created", "payroll_run", run.id, after={"period": body.period})
    return run_out(run)


def _run(ctx: Ctx, run_id: uuid.UUID, lock: bool = False) -> PayrollRun:
    r = ctx.db.get(PayrollRun, run_id, with_for_update=lock)
    if r is None:
        raise NotFound("Payroll run not found")
    return r


@router.get("/payroll-runs")
def list_runs(ctx: Ctx = access("people.payroll", "people.payroll.read", history=True)):
    """Run headers only (totals and status); per-employee lines stay behind the single-run read, which is access-logged."""
    return [run_out(r) for r in ctx.db.scalars(select(PayrollRun).order_by(PayrollRun.period.desc()).limit(60))]


@router.get("/payroll-runs/{run_id}")
def get_run(run_id: uuid.UUID, ctx: Ctx = access("people.payroll", "people.payroll.read", history=True)):
    r = _run(ctx, run_id)
    service.log_access(ctx.db, ctx.tenant_id, ctx.user_id, "payroll_run", r.id)
    out = run_out(r)
    emps = {e.id: e for e in ctx.db.scalars(select(Employee))}
    out["can_approve"] = r.created_by != ctx.user_id
    out["lines"] = [{"id": str(x.id), "employee_id": str(x.employee_id),
                     "employee": emps[x.employee_id].full_name if x.employee_id in emps else None,
                     "employee_no": emps[x.employee_id].employee_no if x.employee_id in emps else None,
                     "paid_days": x.paid_days, "period_days": x.period_days,
                     "gross_minor": x.gross_minor, "deductions_minor": x.deductions_minor, "net_minor": x.net_minor,
                     "exception": x.exception, "held": x.held, "detail": x.detail}
                    for x in ctx.db.scalars(select(PayrollLine).where(PayrollLine.run_id == r.id))]
    return out


class HoldIn(BaseModel):
    held: bool
    reason: str = Field(min_length=5, max_length=500)


@router.post("/payroll-runs/{run_id}/lines/{line_id}/hold")
def hold_line(run_id: uuid.UUID, line_id: uuid.UUID, body: HoldIn, ctx: Ctx = access("people.payroll", "people.payroll.run")):
    r = _run(ctx, run_id, lock=True)
    if r.status not in ("draft", "validated"):
        raise Conflict("Run is no longer editable", code="run_not_editable")
    line = ctx.db.get(PayrollLine, line_id)
    if line is None or line.run_id != r.id:
        raise NotFound("Line not found")
    line.held = body.held
    r.status = "draft"
    service.recompute_totals(ctx.db, r)
    ctx.audit("payroll.line_hold", "payroll_line", line.id, after={"held": body.held}, reason=body.reason)
    return {"held": line.held}


@router.post("/payroll-runs/{run_id}/validate")
def validate_run(run_id: uuid.UUID, ctx: Ctx = access("people.payroll", "people.payroll.run")):
    r = _run(ctx, run_id, lock=True)
    if r.status != "draft":
        raise Conflict("Only draft runs can be validated", code="invalid_transition")
    bad = [str(x.employee_id) for x in ctx.db.scalars(select(PayrollLine).where(
        PayrollLine.run_id == r.id, PayrollLine.exception.isnot(None), PayrollLine.held.is_(False)))]
    if bad:
        raise Unprocessable("Resolve or hold exception lines before validation", code="unresolved_exceptions", details=bad)
    r.status = "validated"
    return run_out(r)


@router.post("/payroll-runs/{run_id}/approve")
def approve_run(run_id: uuid.UUID, ctx: Ctx = access("people.payroll", "people.payroll.approve")):
    r = _run(ctx, run_id, lock=True)
    if r.status != "validated":
        raise Conflict("Only validated runs can be approved", code="invalid_transition")
    if r.created_by == ctx.user_id:
        raise Forbidden("The preparer cannot approve the payroll run", code="self_approval_forbidden")
    r.status, r.approved_by = "approved", ctx.user_id
    ctx.audit("payroll.approved", "payroll_run", r.id, after={"net_minor": r.net_minor, "warnings": r.warnings})
    return run_out(r)


@router.post("/payroll-runs/{run_id}/lock")
def lock_run(run_id: uuid.UUID, ctx: Ctx = access("people.payroll", "people.payroll.lock")):
    r = _run(ctx, run_id, lock=True)
    if r.status != "approved":
        raise Conflict("Only approved runs can be locked", code="invalid_transition")
    r.status, r.locked_at = "locked", datetime.now(UTC)
    lines = list(ctx.db.scalars(select(PayrollLine).where(PayrollLine.run_id == r.id, PayrollLine.held.is_(False))))
    for x in lines:
        emit(ctx.db, "documents.issue_requested", f"payslip:{x.id}",
             {"doc_type": "payslip", "subject_type": "employee", "subject_id": str(x.employee_id),
              "source_key": f"payslip:{x.id}", "requested_by": str(ctx.user_id), "auto_issue": True,
              "data": {"period": r.period, "payroll_run_id": str(r.id), "payroll_line_id": str(x.id),
                       "gross_minor": x.gross_minor, "deductions_minor": x.deductions_minor, "net_minor": x.net_minor}})
    gross, ded, net = r.gross_minor, r.deductions_minor, r.net_minor
    posting = [{"account_code": "SALARY_EXPENSE", "debit_minor": gross, "credit_minor": 0},
               {"account_code": "STATUTORY_AND_DEDUCTIONS_PAYABLE", "debit_minor": 0, "credit_minor": ded},
               {"account_code": "SALARY_PAYABLE", "debit_minor": 0, "credit_minor": net}]
    emit(ctx.db, "finance.payroll_posting_requested", f"payroll:{r.id}",
         {"payroll_run_id": str(r.id), "period": r.period, "currency": r.currency, "lines": posting})
    ctx.audit("payroll.locked", "payroll_run", r.id, after={"payslips": len(lines)})
    return run_out(r)


@router.get("/payroll-runs/{run_id}/bank-export")
def bank_export(run_id: uuid.UUID, ctx: Ctx = access("people.payroll", "people.payroll.approve", history=True)):
    r = _run(ctx, run_id)
    if r.status != "locked":
        raise Conflict("Bank file only for locked runs", code="run_not_locked")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["employee_no", "name", "account_last4", "net_minor", "currency", "period"])
    for x, e in ctx.db.execute(select(PayrollLine, Employee).join(Employee, Employee.id == PayrollLine.employee_id)
                               .where(PayrollLine.run_id == r.id, PayrollLine.held.is_(False))):
        w.writerow([csv_safe(e.employee_no), csv_safe(e.full_name), csv_safe(e.bank_account_last4), x.net_minor, r.currency, r.period])
    r.bank_export_generated = True  # generated != paid; confirmation is a separate step
    service.log_access(ctx.db, ctx.tenant_id, ctx.user_id, "bank_export", r.id)
    ctx.audit("payroll.bank_export", "payroll_run", r.id)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="payroll-{r.period}.csv"'})


class ConfirmIn(BaseModel):
    bank_reference: str = Field(min_length=3, max_length=80)


@router.post("/payroll-runs/{run_id}/confirm-payment")
def confirm_payment(run_id: uuid.UUID, body: ConfirmIn, ctx: Ctx = access("people.payroll", "people.payroll.approve")):
    r = _run(ctx, run_id, lock=True)
    if r.status != "locked" or not r.bank_export_generated:
        raise Conflict("Run must be locked and exported first", code="invalid_transition")
    r.payment_confirmed = True
    ctx.audit("payroll.payment_confirmed", "payroll_run", r.id, after={"bank_reference": body.bank_reference})
    return {"payment_confirmed": True}


# ---------------- Self service ----------------

@router.get("/me")
def me(optional: bool = False, ctx: Ctx = access(HR, "people.self.read")):
    """Own staff record. With optional=true, a user with no linked record gets {"linked": false} instead of 404."""
    if optional and ctx.db.scalar(select(Employee.id).where(Employee.user_id == ctx.user_id)) is None:
        return {"linked": False}
    e = my_employee(ctx)
    out = emp_out(e) | {"linked": True}
    out["leave_balances"] = [{"leave_type": b.leave_type, "year": b.year, "days": b.balance_half_days / 2}
                             for b in ctx.db.scalars(select(LeaveBalance).where(LeaveBalance.employee_id == e.id))]
    return out


@router.get("/me/payslips")
def my_payslips(ctx: Ctx = access("people.payroll", "people.self.read", history=True)):
    """Own approved historical payslips remain available even if payroll is later disabled."""
    e = my_employee(ctx)
    rows = ctx.db.execute(select(PayrollLine, PayrollRun).join(PayrollRun, PayrollRun.id == PayrollLine.run_id).where(
        PayrollLine.employee_id == e.id, PayrollRun.status == "locked", PayrollLine.held.is_(False)))
    return [{"period": run.period, "gross_minor": x.gross_minor, "deductions_minor": x.deductions_minor, "net_minor": x.net_minor,
             "detail": x.detail} for x, run in rows]


class ExpenseIn(BaseModel):
    category: str = Field(pattern=r"^(travel|supplies|training|other)$")
    amount_minor: int = Field(gt=0, le=10_000_000)
    description: str = Field(min_length=3, max_length=1000)
    evidence_file_id: uuid.UUID | None = None


@router.post("/expenses", status_code=201)
def submit_expense(body: ExpenseIn, ctx: Ctx = access(HR, "people.expense.create")):
    e = my_employee(ctx)
    c = ExpenseClaim(tenant_id=ctx.tenant_id, employee_id=e.id, category=body.category, amount_minor=body.amount_minor,
                     description=clean_plain(body.description), evidence_file_id=body.evidence_file_id, created_by=ctx.user_id)
    ctx.db.add(c)
    ctx.db.flush()
    return {"id": str(c.id), "status": "submitted"}


@router.post("/expenses/{claim_id}/decide")
def decide_expense(claim_id: uuid.UUID, body: DecisionIn, ctx: Ctx = access(HR, "people.expense.approve")):
    c = ctx.db.get(ExpenseClaim, claim_id, with_for_update=True)
    if c is None or c.status != "submitted":
        raise NotFound("Pending claim not found")
    if c.created_by == ctx.user_id:
        raise Forbidden("You cannot approve your own claim", code="self_approval_forbidden")
    c.status, c.decided_by = ("approved" if body.approve else "rejected"), ctx.user_id
    if body.approve:
        emit(ctx.db, "finance.payable_requested", f"expense:{c.id}", {"source": "expense_claim", "source_id": str(c.id),
             "amount_minor": c.amount_minor, "currency": c.currency})
    ctx.audit("expense.decided", "expense_claim", c.id, after={"status": c.status}, reason=body.reason)
    return {"status": c.status}


class AppraisalIn(BaseModel):
    employee_id: uuid.UUID
    cycle: str = Field(pattern=r"^\d{4}(-H[12])?$")
    goals: list[str] = Field(default_factory=list, max_length=20)


@router.post("/appraisals", status_code=201)
def open_appraisal(body: AppraisalIn, ctx: Ctx = access(HR, "people.appraisal.administer")):
    e = get_emp(ctx, body.employee_id)
    a = Appraisal(tenant_id=ctx.tenant_id, employee_id=e.id, cycle=body.cycle, goals=[clean_plain(g) for g in body.goals])
    ctx.db.add(a)
    ctx.db.flush()
    return {"id": str(a.id)}
