"""Synthetic admissions funnel for School A and College C, then academic-operations seed for every tenant."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...seed import ensure_user
from ..academics.models import AcademicYear, Grade, Program
from ..academics.seed_ops import seed_ops
from ..tenancy.models import Campus
from .models import Application, ApplicationVersion, Campaign, Lead, LeadActivity, SeatPool
from .service import new_public_token

LEADS = [("Lakshmi Rao", "Ira Rao", "website", "new"), ("Suresh Naidu", "Dev Naidu", "walk_in", "contacted"),
         ("Farah Khan", "Zoya Khan", "referral", "visit"), ("Mohan Das", "Anika Das", "campaign", "applied"),
         ("Priya Iyer", "Neel Iyer", "phone", "applied"), ("Ravi Kumar", "Tanvi Kumar", "website", "lost")]


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, tid in tenants.items():
        if slug in ("school-a", "college-c") and not db.scalar(select(SeatPool).where(SeatPool.tenant_id == tid)):
            _admissions(db, tid, slug)
        seed_ops(db, tid, slug)
    db.flush()


def _admissions(db: Session, tid: uuid.UUID, slug: str) -> None:
    year = db.scalar(select(AcademicYear).where(AcademicYear.tenant_id == tid, AcademicYear.status == "active"))
    campus = db.scalar(select(Campus).where(Campus.tenant_id == tid, Campus.code == "MAIN"))
    counsellor = ensure_user(db, f"admissions@{slug}.example", "Admissions Counsellor")
    camp = Campaign(tenant_id=tid, code="OPEN-2026", name="Open admissions 2026", channel="web")
    db.add(camp)
    db.flush()
    if slug.startswith("school"):
        g = db.scalar(select(Grade).where(Grade.tenant_id == tid, Grade.code == "C7"))
        pools = [SeatPool(tenant_id=tid, academic_year_id=year.id, campus_id=campus.id, grade_id=g.id, category="general",
                          capacity=10, application_fee_minor=50000)]
        interested = "Class 7"
    else:
        p = db.scalar(select(Program).where(Program.tenant_id == tid, Program.code == "BSC-CS"))
        pools = [SeatPool(tenant_id=tid, academic_year_id=year.id, campus_id=campus.id, program_id=p.id, category=c,
                          capacity=cap, application_fee_minor=100000) for c, cap in (("general", 20), ("management", 5))]
        interested = "B.Sc Computer Science"
    db.add_all(pools)
    db.flush()
    now = datetime.now(UTC)
    for i, (parent, child, source, stage) in enumerate(LEADS):
        email = f"lead{i + 1}@{slug}.example"
        lead = Lead(tenant_id=tid, campus_id=campus.id, source=source, campaign_id=camp.id, contact_name=parent,
                    contact_email=email, contact_phone=f"+9190000{i:05d}", student_name=child, interested_in=interested,
                    counsellor_user_id=counsellor.id, stage=stage, consent_contact=True,
                    dedupe_key=f"email:{email}", next_follow_up=now + timedelta(days=i + 1),
                    lost_reason="chose another institution" if stage == "lost" else None)
        db.add(lead)
        db.flush()
        db.add(LeadActivity(tenant_id=tid, lead_id=lead.id, kind="call", note="Introductory call (synthetic)",
                            created_by=counsellor.id))
        if stage == "applied":
            first, last = child.split(" ")
            _, th = new_public_token()
            app = Application(tenant_id=tid, application_no=f"APP-SEED-{i + 1:03d}", public_token_hash=th, lead_id=lead.id,
                              seat_pool_id=pools[0].id, campaign_id=camp.id,
                              applicant_type="adult" if slug.startswith("college") else "guardian",
                              student_first_name=first, student_last_name=last, student_dob=f"2013-05-0{i + 1}",
                              contact_email=email, guardian_name=parent, status="submitted", submitted_at=now,
                              data={"previous_school": "Synthetic Public School"})
            db.add(app)
            db.flush()
            db.add(ApplicationVersion(tenant_id=tid, application_id=app.id, version_no=1,
                                      snapshot={"status": "submitted", "student_first_name": first}))
