"""Synthetic HR + payroll draft for College C (V4-14). Idempotent; runs as owner."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.tenant_switch import as_tenant
from ..identity.models import User
from ..tenancy.models import Campus
from . import service
from .models import (
    ContractVersion,
    Designation,
    Employee,
    LeaveBalance,
    PayrollRun,
    SalaryStructureVersion,
    StatutoryRule,
)

STAFF = [  # (employee_no, user email local part or None, name, designation, basic, hra, join)
    ("GDC-E-001", "principal", "Principal (college-c)", "PRINCIPAL", 9_000_000, 3_600_000, date(2019, 6, 1)),
    ("GDC-E-002", "teacher", "Faculty Member (college-c)", "ASST_PROF", 5_500_000, 2_200_000, date(2021, 7, 1)),
    ("GDC-E-003", "teacher2", "Second Faculty (college-c)", "ASST_PROF", 5_000_000, 2_000_000, date(2022, 7, 1)),
    ("GDC-E-004", "hr", "HR Manager (college-c)", "ADMIN", 4_000_000, 1_600_000, date(2020, 1, 15)),
    ("GDC-E-005", "payroll", "Payroll Officer (college-c)", "ADMIN", 3_800_000, 1_500_000, date(2020, 4, 1)),
    ("GDC-E-006", None, "Lab Assistant (synthetic)", "LAB", 2_200_000, 800_000, date(2026, 11, 16)),  # mid-cycle joiner
]
RULES = [  # configurable, NOT verified legal rules
    ("PF_EMPLOYEE", "basic", 1200, 0, 180_000, None, "Provident fund employee share; requires verification by a qualified payroll owner"),
    ("PT", "gross", 0, 20_000, None, None, "Professional tax (state-specific slab); requires verification"),
]


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    tid = tenants.get("college-c")
    if tid is None or db.scalar(select(Employee.id).where(Employee.tenant_id == tid).limit(1)):
        return
    campus = db.scalar(select(Campus).where(Campus.tenant_id == tid, Campus.code == "MAIN"))
    desig = {}
    for code, name in (("PRINCIPAL", "Principal"), ("ASST_PROF", "Assistant Professor"), ("ADMIN", "Administrative Officer"),
                       ("LAB", "Lab Assistant")):
        d = Designation(tenant_id=tid, code=code, name=name)
        db.add(d)
        desig[code] = d
    db.flush()
    for no, local, name, dcode, basic, hra, join in STAFF:
        u = db.scalar(select(User).where(User.email == f"{local}@college-c.example")) if local else None
        e = Employee(tenant_id=tid, employee_no=no, full_name=name, user_id=u.id if u else None, campus_id=campus.id,
                     designation_id=desig[dcode].id, join_date=join, bank_account_last4=no[-3:].rjust(4, "0"))
        db.add(e)
        db.flush()
        db.add(ContractVersion(tenant_id=tid, employee_id=e.id, version_no=1, start_date=join, terms={"type": "permanent"}))
        for lt, days in (("casual", 12), ("sick", 6)):
            db.add(LeaveBalance(tenant_id=tid, employee_id=e.id, leave_type=lt, year=2026, balance_half_days=days * 2))
        db.add(SalaryStructureVersion(tenant_id=tid, employee_id=e.id, version_no=1, effective_from=min(join, date(2026, 4, 1)),
                                      components=[{"code": "BASIC", "name": "Basic", "kind": "earning", "amount_minor": basic},
                                                  {"code": "HRA", "name": "House rent", "kind": "earning", "amount_minor": hra}]))
    for code, basis, bps, flat, cap, below, notes in RULES:
        db.add(StatutoryRule(tenant_id=tid, code=code, version_no=1, basis=basis, rate_bps=bps, flat_minor=flat, cap_minor=cap,
                             applies_below_gross_minor=below, effective_from=date(2026, 4, 1), verified=False, notes=notes))
    db.flush()
    actor = db.scalar(select(User.id).where(User.email == "payroll@college-c.example"))
    if not db.scalar(select(PayrollRun.id).where(PayrollRun.tenant_id == tid, PayrollRun.period == "2026-11")):
        with as_tenant(db, tid):
            service.build_run(db, tid, "2026-11", actor)  # stays a DRAFT with unverified-rule warnings
