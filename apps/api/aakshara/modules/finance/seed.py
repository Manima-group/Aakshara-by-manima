"""Synthetic finance data (fee heads, templates, invoices, verified sandbox payments, receipts) for demo tenants.

Runs inside the owner seed transaction. The owner role bypasses RLS, but finance services query by tenant
context, so the touched tables are temporarily FORCEd to row-level security and the tenant GUC is applied:
the seed then sees exactly what the runtime sees.
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, date, datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ...core.models import NumberingSequence
from ...db import apply_context
from ..academics.models import AcademicYear
from ..identity.models import User
from ..students.models import Guardian, GuardianStudent, Student
from . import ops
from . import service as S
from .models import FeeHead, FeeTemplate, FeeTemplateVersion, FiscalPeriod, Payment, ProviderAccount

HEADS = [("TUITION", "Tuition fee", "tuition", "4100", False, 10), ("ADMISSION", "Admission fee", "admission", "4110", False, 20),
         ("TRANSPORT", "Transport fee", "transport", "4120", False, 30), ("EXAM", "Examination fee", "exam", "4140", False, 40),
         ("DEPOSIT", "Caution deposit (refundable)", "deposit", "2300", True, 50), ("MISC", "Other charges", "other", "4150", False, 60),
         ("LATE", "Late fee", "late_fee", "4200", False, 900)]
SCHOOL_LINES = [{"fee_head": "TUITION", "description": "Tuition - Term 1", "amount_minor": 2500000, "due_date": "2026-06-15"},
                {"fee_head": "EXAM", "description": "Examination fee", "amount_minor": 200000, "due_date": "2026-09-01"},
                {"fee_head": "TUITION", "description": "Tuition - Term 2", "amount_minor": 2500000, "due_date": "2027-01-15"}]
COLLEGE_LINES = [{"fee_head": "TUITION", "description": "Tuition - Semester 1", "amount_minor": 6000000, "due_date": "2026-07-01"},
                 {"fee_head": "EXAM", "description": "University examination fee", "amount_minor": 300000, "due_date": "2026-10-01"},
                 {"fee_head": "TUITION", "description": "Tuition - Semester 2", "amount_minor": 6000000, "due_date": "2027-01-01"}]


def _rls_tables() -> list[str]:
    from ..documents import models as dm
    from . import models as fm

    names = {NumberingSequence.__table__.name}
    for mod in (fm, dm):
        for obj in vars(mod).values():
            t = getattr(obj, "__table__", None)
            if t is not None and getattr(obj, "__rls__", None) == "tenant":
                names.add(t.name)
    return sorted(names)


@contextmanager
def tenant_rls(db: Session, tenant_id: uuid.UUID):
    tables = _rls_tables()
    for t in tables:
        db.execute(text(f'ALTER TABLE "{t}" FORCE ROW LEVEL SECURITY'))
    apply_context(db, tenant_id=tenant_id)
    try:
        yield
    finally:
        db.flush()
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))  # fire deferred balance checks before un-forcing
        db.execute(text("SET CONSTRAINTS journal_line_balanced DEFERRED"))
        apply_context(db)
        for t in tables:
            db.execute(text(f'ALTER TABLE "{t}" NO FORCE ROW LEVEL SECURITY'))


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, tid in tenants.items():
        with tenant_rls(db, tid):
            if db.scalar(select(FeeHead.id)):
                continue
            _seed_tenant(db, slug, tid)


def _seed_tenant(db: Session, slug: str, tid: uuid.UUID) -> None:
    S.ensure_chart(db, tid)
    if not db.scalar(select(ProviderAccount.id).where(ProviderAccount.provider == "sandbox",
                                                      ProviderAccount.account_ref == f"sandbox-{slug}")):
        db.add(ProviderAccount(tenant_id=tid, provider="sandbox", account_ref=f"sandbox-{slug}", mode="sandbox",
                               secret_ref=None, currency="INR", active=True))
    db.add(FiscalPeriod(tenant_id=tid, code="FY2026-27", start_date=date(2026, 4, 1), end_date=date(2027, 3, 31)))
    db.add(FiscalPeriod(tenant_id=tid, code="FY2025-26", start_date=date(2025, 4, 1), end_date=date(2026, 3, 31),
                        status="locked"))
    for code, name, cat, acct, refundable, prio in HEADS:
        db.add(FeeHead(tenant_id=tid, code=code, name=name, category=cat, income_account=acct, refundable=refundable,
                       priority=prio))
    db.flush()
    year = db.scalar(select(AcademicYear).where(AcademicYear.tenant_id == tid, AcademicYear.status == "active"))
    tpl = FeeTemplate(tenant_id=tid, code="ANNUAL-2026", name="Annual fees 2026-27", academic_year_id=year.id)
    db.add(tpl)
    db.flush()
    v = FeeTemplateVersion(tenant_id=tid, template_id=tpl.id, version_no=1, status="draft", currency="INR",
                           lines=SCHOOL_LINES if slug.startswith("school") else COLLEGE_LINES)
    db.add(v)
    db.flush()
    ops.publish_fee_version(db, v)
    students = db.scalars(select(Student).where(Student.tenant_id == tid).order_by(Student.admission_no)).all()
    ops.assess(db, v, [s.id for s in students], None)
    # verified sandbox payments: the demo guardian's first child and two more students pay the first instalment
    guardian_kids = db.scalars(select(GuardianStudent.student_id).join(Guardian, Guardian.id == GuardianStudent.guardian_id)
                               .join(User, User.id == Guardian.user_id).where(User.email == f"parent@{slug}.example")
                               .order_by(GuardianStudent.student_id)).all()
    payers = list(dict.fromkeys([*guardian_kids[:1], *[s.id for s in students[-2:]]]))
    first = (SCHOOL_LINES if slug.startswith("school") else COLLEGE_LINES)[0]["amount_minor"]
    by_id = {s.id: s for s in students}
    for i, sid in enumerate(payers):
        pay = Payment(tenant_id=tid, student_id=sid, campus_id=by_id[sid].campus_id, mode="online", status="captured",
                      amount_minor=first, currency="INR", provider="sandbox", provider_account=f"sandbox-{slug}",
                      provider_payment_id=f"sbx_seed_{slug}_{i}", reference=f"sbx_seed_{slug}_{i}",
                      captured_at=datetime.now(UTC))
        db.add(pay)
        db.flush()
        S.post_payment(db, pay, None)
