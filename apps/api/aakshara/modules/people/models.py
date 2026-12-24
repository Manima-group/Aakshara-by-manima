"""Aakshara People: recruitment, employees, attendance/leave, payroll, expenses, appraisal, exit (V4-14)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class Designation(TenantModel):
    __tablename__ = "designation"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Vacancy(TenantModel):
    __tablename__ = "vacancy"
    title: Mapped[str] = mapped_column(String(200))
    department_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("department.id"))
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    description: Mapped[str | None] = mapped_column(Text)
    openings: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(20), default="open")  # draft|open|closed|filled


class Applicant(TenantModel):
    __tablename__ = "job_applicant"
    vacancy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vacancy.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(32))
    resume_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    stage: Mapped[str] = mapped_column(String(20), default="applied")  # applied|screening|interview|offered|hired|rejected|withdrawn
    offer_ctc_minor: Mapped[int | None]
    employee_id: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "vacancy_id", "email"),)


class Interview(TenantModel):
    __tablename__ = "job_interview"
    applicant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_applicant.id"), index=True)
    scheduled_at: Mapped[datetime]
    panel_user_ids: Mapped[list] = mapped_column(JSON, default=list)
    feedback: Mapped[str | None] = mapped_column(Text)
    score: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20), default="scheduled")


class Employee(TenantModel):
    __tablename__ = "employee"
    employee_no: Mapped[str] = mapped_column(String(30))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    full_name: Mapped[str] = mapped_column(String(200))
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    department_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("department.id"))
    designation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("designation.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")  # onboarding|active|notice|exited
    join_date: Mapped[date] = mapped_column(Date)
    date_of_birth: Mapped[date | None] = mapped_column(Date)  # optional; only day and month are ever shown to colleagues
    exit_date: Mapped[date | None] = mapped_column(Date)
    bank_account_last4: Mapped[str | None] = mapped_column(String(4))
    qualifications: Mapped[list] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("tenant_id", "employee_no"), Index("ix_employee_user", "tenant_id", "user_id"))


class ContractVersion(TenantModel):
    __tablename__ = "employee_contract_version"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"))
    version_no: Mapped[int]
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    terms: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "version_no"),)


class OnboardingTask(TenantModel):
    __tablename__ = "onboarding_task"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="onboarding")  # onboarding|offboarding
    done: Mapped[bool] = mapped_column(Boolean, default=False)


class Shift(TenantModel):
    __tablename__ = "staff_shift"
    name: Mapped[str] = mapped_column(String(60))
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))


class StaffAttendance(TenantModel):
    __tablename__ = "staff_attendance"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"))
    day: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # present|absent|half_day|leave|holiday
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual|device|correction
    overtime_minutes: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "day"),)


class LeaveBalance(TenantModel):
    __tablename__ = "staff_leave_balance"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"))
    leave_type: Mapped[str] = mapped_column(String(20))
    year: Mapped[int]
    balance_half_days: Mapped[int] = mapped_column(default=0)  # half-day units avoid floats
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "leave_type", "year"),)


class StaffLeaveRequest(TenantModel):
    __tablename__ = "staff_leave_request"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"), index=True)
    leave_type: Mapped[str] = mapped_column(String(20))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    half_days: Mapped[int]
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected|cancelled
    decided_by: Mapped[uuid.UUID | None]


class SalaryStructureVersion(TenantModel):
    """components: [{code, name, kind: earning|deduction, amount_minor, basis?: 'basic'}]"""

    __tablename__ = "salary_structure_version"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"), index=True)
    version_no: Mapped[int]
    effective_from: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    components: Mapped[list] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "version_no"),)


class StatutoryRule(TenantModel):
    """Configurable, versioned statutory components. NOT verified legal rules until a qualified owner signs off."""

    __tablename__ = "statutory_rule"
    code: Mapped[str] = mapped_column(String(20))  # e.g. PF_EMPLOYEE, ESI_EMPLOYEE, PT
    version_no: Mapped[int]
    basis: Mapped[str] = mapped_column(String(20), default="basic")  # basic|gross
    rate_bps: Mapped[int] = mapped_column(default=0)
    flat_minor: Mapped[int] = mapped_column(default=0)
    cap_minor: Mapped[int | None]
    applies_below_gross_minor: Mapped[int | None]
    effective_from: Mapped[date] = mapped_column(Date)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_by: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("tenant_id", "code", "version_no"),)


class PayrollRun(TenantModel):
    __tablename__ = "payroll_run"
    period: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|validated|approved|locked|cancelled
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    gross_minor: Mapped[int] = mapped_column(default=0)
    deductions_minor: Mapped[int] = mapped_column(default=0)
    net_minor: Mapped[int] = mapped_column(default=0)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    approved_by: Mapped[uuid.UUID | None]
    locked_at: Mapped[datetime | None]
    bank_export_generated: Mapped[bool] = mapped_column(Boolean, default=False)
    payment_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # never inferred from file generation
    __table_args__ = (Index("uq_payroll_run_period", "tenant_id", "period", unique=True,
                            postgresql_where=text("status <> 'cancelled'")),)


class PayrollLine(TenantModel):
    __tablename__ = "payroll_line"
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payroll_run.id"), index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"))
    structure_version_id: Mapped[uuid.UUID | None]
    paid_days: Mapped[int]
    period_days: Mapped[int]
    gross_minor: Mapped[int]
    deductions_minor: Mapped[int]
    net_minor: Mapped[int]
    detail: Mapped[list] = mapped_column(JSON, default=list)
    exception: Mapped[str | None] = mapped_column(String(40))
    held: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("tenant_id", "run_id", "employee_id"),)


class PayrollAccessLog(TenantModel):
    """Append-only log of every salary/payroll read (confidentiality)."""

    __tablename__ = "payroll_access_log"
    actor_user_id: Mapped[uuid.UUID]
    resource: Mapped[str] = mapped_column(String(40))
    resource_id: Mapped[str | None] = mapped_column(String(80))


class ExpenseClaim(TenantModel):
    __tablename__ = "expense_claim"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"), index=True)
    category: Mapped[str] = mapped_column(String(30))
    amount_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    description: Mapped[str] = mapped_column(Text)
    evidence_file_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted|approved|rejected|paid
    decided_by: Mapped[uuid.UUID | None]


class Appraisal(TenantModel):
    __tablename__ = "appraisal"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"), index=True)
    cycle: Mapped[str] = mapped_column(String(20))
    goals: Mapped[list] = mapped_column(JSON, default=list)
    self_review: Mapped[str | None] = mapped_column(Text)
    manager_review: Mapped[str | None] = mapped_column(Text)
    rating: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20), default="open")
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "cycle"),)


class BankChangeRequest(TenantModel):
    """Salary bank account change, maker-checker (V4-12.02.02). Only the last four digits and bank name are kept here;
    the full account number is entered on the payroll provider's side, never stored in this app."""

    __tablename__ = "bank_change_request"
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employee.id"), index=True)
    old_last4: Mapped[str | None] = mapped_column(String(4))
    new_last4: Mapped[str] = mapped_column(String(4))
    bank_name: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))
