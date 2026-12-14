"""Synthetic exam session with published results for School A and College C, plus OBE outcomes and an
AISHE/UDISE+ template. Owner session; tenant_id explicit. Results are computed with the same rule engine as the API."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..academics.models import AcademicYear, Enrollment, Program, Section, Subject, TeachingAssignment
from ..identity.models import User
from . import rules as R
from .models import (
    ExamPaper,
    ExamRegistration,
    ExamSchemeVersion,
    ExamSession,
    MarkEntry,
    Outcome,
    RegulatoryTemplate,
    ResultVersion,
)
from .routes import compute_student

UDISE_MAPPING = [{"field": "student_name", "source": "student.first_name", "required": True},
                 {"field": "dob", "source": "student.date_of_birth", "required": True},
                 {"field": "gender", "source": "student.gender", "required": True},
                 {"field": "apaar_id", "source": "external_id.APAAR", "required": False},
                 {"field": "class", "source": "enrollment.section", "required": True}]


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, tid in tenants.items():
        if slug not in ("school-a", "college-c") or db.scalar(select(ExamSchemeVersion).where(ExamSchemeVersion.tenant_id == tid)):
            continue
        _session(db, tid, slug)
    db.flush()


def _session(db: Session, tid: uuid.UUID, slug: str) -> None:
    year = db.scalar(select(AcademicYear).where(AcademicYear.tenant_id == tid, AcademicYear.status == "active"))
    teacher = db.scalar(select(User).where(User.email == f"teacher@{slug}.example"))
    exams = db.scalar(select(User).where(User.email == f"exams@{slug}.example"))
    sec = db.scalar(select(Section).where(Section.tenant_id == tid, Section.class_teacher_user_id == teacher.id))
    scheme = ExamSchemeVersion(tenant_id=tid, code="TERM" if slug.startswith("school") else "SEM", version_no=1,
                               rules=dict(R.DEFAULT_RULES))
    db.add(scheme)
    db.flush()
    s = ExamSession(tenant_id=tid, academic_year_id=year.id, name="Term 1 2026" if slug.startswith("school") else "Semester 3 (2026)",
                    exam_type="term" if slug.startswith("school") else "semester", scheme_version_id=scheme.id,
                    section_ids=[str(sec.id)], status="draft", min_attendance_pct=0)
    db.add(s)
    db.flush()
    subjects = list(db.scalars(select(Subject).join(TeachingAssignment, TeachingAssignment.subject_id == Subject.id)
                               .where(TeachingAssignment.tenant_id == tid, TeachingAssignment.section_id == sec.id)
                               .order_by(Subject.code)))
    for i, subj in enumerate(subjects):
        db.add(ExamPaper(tenant_id=tid, session_id=s.id, subject_id=subj.id, on_date=date(2026, 9, 14) + timedelta(days=i)))
    students = list(db.scalars(select(Enrollment.student_id).where(Enrollment.tenant_id == tid, Enrollment.section_id == sec.id)
                               .order_by(Enrollment.roll_no)))
    for si, st in enumerate(students):
        db.add(ExamRegistration(tenant_id=tid, session_id=s.id, student_id=st, eligible=True,
                                eligibility_snapshot={"attendance_pct": None, "rule": "seed"}))
        for j, subj in enumerate(subjects):
            internal = 22 + (si * 7 + j * 3) % 18
            external = 25 + (si * 11 + j * 5) % 35
            db.add(MarkEntry(tenant_id=tid, session_id=s.id, subject_id=subj.id, student_id=st, component="internal",
                             marks=internal, entered_by=teacher.id))
            db.add(MarkEntry(tenant_id=tid, session_id=s.id, subject_id=subj.id, student_id=st, component="external",
                             marks=external, entered_by=teacher.id))
    db.flush()
    data = {str(st): compute_student(db, s, scheme.rules, st) for st in students}
    ranks = R.competition_rank({k: v["total"] for k, v in data.items() if not v["withheld"]})
    for sid, d in data.items():
        d.update(rank=ranks.get(sid), rules_version=str(scheme.id), rounding="ROUND_HALF_UP 2dp",
                 ranking="competition (1,2,2,4) on total")
        db.add(ResultVersion(tenant_id=tid, session_id=s.id, student_id=uuid.UUID(sid), version_no=1, data=d,
                             reason="initial publication", created_by=exams.id if exams else None))
    s.status, s.publish_at, s.approved_by = "published", datetime.now(UTC) - timedelta(days=1), exams.id if exams else None
    if not slug.startswith("school"):
        cs201 = next((x for x in subjects if x.code == "CS201"), None)
        prog = db.scalar(select(Program).where(Program.tenant_id == tid, Program.code == "BSC-CS"))
        po = Outcome(tenant_id=tid, kind="PO", code="PO1", program_id=prog.id if prog else None, statement="Apply computing knowledge to solve problems", target_pct=60)
        db.add(po)
        if cs201:
            db.add(Outcome(tenant_id=tid, kind="CO", code="CS201-CO1", subject_id=cs201.id,
                           statement="Implement linear data structures", target_pct=60))
    db.add(RegulatoryTemplate(tenant_id=tid, scheme="UDISE" if slug.startswith("school") else "AISHE", version_no=1,
                              mapping=UDISE_MAPPING, approved_by_institution=False))
    db.flush()
