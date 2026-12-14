"""Payroll computation and HR helpers. Money in integer minor units; proration floors to minor unit."""
from __future__ import annotations

import calendar
import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.errors import Unprocessable
from .models import (
    Employee,
    PayrollAccessLog,
    PayrollLine,
    PayrollRun,
    SalaryStructureVersion,
    StaffAttendance,
    StatutoryRule,
)


def period_bounds(period: str) -> tuple[date, date, int]:
    try:
        y, m = (int(x) for x in period.split("-"))
        days = calendar.monthrange(y, m)[1]
    except (ValueError, calendar.IllegalMonthError) as exc:
        raise Unprocessable("Period must be YYYY-MM", code="invalid_period") from exc
    return date(y, m, 1), date(y, m, days), days


def log_access(db: Session, tenant_id, actor, resource: str, resource_id) -> None:
    db.add(PayrollAccessLog(tenant_id=tenant_id, actor_user_id=actor, resource=resource,
                            resource_id=str(resource_id) if resource_id else None))


def current_structure(db: Session, employee_id: uuid.UUID, on: date) -> SalaryStructureVersion | None:
    return db.scalars(select(SalaryStructureVersion).where(
        SalaryStructureVersion.employee_id == employee_id, SalaryStructureVersion.effective_from <= on)
        .order_by(SalaryStructureVersion.effective_from.desc(), SalaryStructureVersion.version_no.desc())).first()


def active_rules(db: Session, on: date, tenant_id: uuid.UUID) -> list[StatutoryRule]:
    out: dict[str, StatutoryRule] = {}
    for r in db.scalars(select(StatutoryRule).where(StatutoryRule.tenant_id == tenant_id, StatutoryRule.active.is_(True),
                                                    StatutoryRule.effective_from <= on)
                        .order_by(StatutoryRule.code, StatutoryRule.version_no)):
        out[r.code] = r  # latest version wins
    return list(out.values())


def compute_line(db: Session, emp: Employee, start: date, end: date, period_days: int, rules: list[StatutoryRule]) -> dict:
    eff_start = max(start, emp.join_date)
    eff_end = min(end, emp.exit_date) if emp.exit_date else end
    paid_days = max(0, (eff_end - eff_start).days + 1)
    lop = db.scalar(select(func.count()).select_from(StaffAttendance).where(
        StaffAttendance.employee_id == emp.id, StaffAttendance.day >= eff_start, StaffAttendance.day <= eff_end,
        StaffAttendance.status == "absent")) or 0
    paid_days = max(0, paid_days - lop)
    st = current_structure(db, emp.id, end)
    if st is None:
        return {"paid_days": paid_days, "gross": 0, "ded": 0, "net": 0, "detail": [], "exception": "no_salary_structure",
                "structure_id": None}
    detail, gross, ded, basic = [], 0, 0, 0
    for c in st.components:
        amt = int(c["amount_minor"])
        if c["kind"] == "earning":
            pr = amt * paid_days // period_days
            gross += pr
            if c["code"] == "BASIC":
                basic = pr
            detail.append({"code": c["code"], "kind": "earning", "amount_minor": pr, "full_minor": amt})
        else:
            ded += amt
            detail.append({"code": c["code"], "kind": "deduction", "amount_minor": amt})
    for r in rules:
        if r.applies_below_gross_minor is not None and gross > r.applies_below_gross_minor:
            continue
        base = basic if r.basis == "basic" else gross
        amt = base * r.rate_bps // 10000 + r.flat_minor
        if r.cap_minor is not None:
            amt = min(amt, r.cap_minor)
        if amt:
            ded += amt
            detail.append({"code": r.code, "kind": "statutory", "amount_minor": amt, "rule_version": r.version_no,
                           "unverified": not r.verified})
    net = gross - ded
    return {"paid_days": paid_days, "gross": gross, "ded": ded, "net": net, "detail": detail,
            "exception": "negative_net" if net < 0 else None, "structure_id": st.id}


def build_run(db: Session, tenant_id: uuid.UUID, period: str, actor: uuid.UUID) -> PayrollRun:
    start, end, days = period_bounds(period)
    run = PayrollRun(tenant_id=tenant_id, period=period, created_by=actor, status="draft")
    db.add(run)
    db.flush()  # partial unique index rejects a second non-cancelled run for the period
    rules = active_rules(db, end, tenant_id)
    warnings = sorted({f"statutory_rule_unverified:{r.code}" for r in rules if not r.verified})
    emps = db.scalars(select(Employee).where(Employee.tenant_id == tenant_id, Employee.join_date <= end,
                                             (Employee.exit_date.is_(None)) | (Employee.exit_date >= start),
                                             Employee.status != "onboarding"))
    for emp in emps:
        c = compute_line(db, emp, start, end, days, rules)
        db.add(PayrollLine(tenant_id=tenant_id, run_id=run.id, employee_id=emp.id, structure_version_id=c["structure_id"],
                           paid_days=c["paid_days"], period_days=days, gross_minor=c["gross"], deductions_minor=c["ded"],
                           net_minor=c["net"], detail=c["detail"], exception=c["exception"]))
    run.warnings = warnings
    db.flush()
    recompute_totals(db, run)
    return run


def recompute_totals(db: Session, run: PayrollRun) -> None:
    lines = list(db.scalars(select(PayrollLine).where(PayrollLine.run_id == run.id, PayrollLine.held.is_(False))))
    run.gross_minor = sum(x.gross_minor for x in lines)
    run.deductions_minor = sum(x.deductions_minor for x in lines)
    run.net_minor = sum(x.net_minor for x in lines)
