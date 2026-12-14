"""Synthetic LMS content: one published course per LMS-enabled tenant (School A, College C)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..academics.models import Section, TeachingAssignment
from ..identity.models import User
from .models import LmsAssignment, LmsCourse, LmsCourseVersion, LmsLesson, LmsQuestion, LmsQuiz, LmsUnit
from .service import sync_roster

COURSES = {
    "school-a": ("C8A-MATH-LEARN", "Class 8 Mathematics: Rational Numbers", "Class 8-A"),
    "college-c": ("CS201-LEARN", "Data Structures: Foundations", "BSC-CS Sem 3"),
}


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, (code, title, section_name) in COURSES.items():
        tid = tenants.get(slug)
        if tid is None or db.scalar(select(LmsCourse.id).where(LmsCourse.tenant_id == tid, LmsCourse.code == code)):
            continue
        sec = db.scalar(select(Section).where(Section.tenant_id == tid, Section.name == section_name))
        teacher = db.scalar(select(User).where(User.email == f"teacher@{slug}.example"))
        if sec is None or teacher is None:
            continue
        ta = db.scalar(select(TeachingAssignment).where(TeachingAssignment.tenant_id == tid,
                                                        TeachingAssignment.section_id == sec.id,
                                                        TeachingAssignment.user_id == teacher.id))
        now = datetime.now(UTC)
        c = LmsCourse(tenant_id=tid, code=code, title=title, description="Synthetic demo course",
                      academic_year_id=sec.academic_year_id, section_id=sec.id, subject_id=ta.subject_id if ta else None,
                      owner_user_id=teacher.id, status="published",
                      completion_rule={"lessons_pct": 100, "min_grade_pct": 40},
                      category_weights={"assignment": 40, "quiz": 60})
        db.add(c)
        db.flush()
        v = LmsCourseVersion(tenant_id=tid, course_id=c.id, version_no=1, status="published", published_at=now)
        db.add(v)
        db.flush()
        c.published_version_id = v.id
        u = LmsUnit(tenant_id=tid, version_id=v.id, title="Unit 1", ordinal=1, outcomes=["Understand the basics"])
        db.add(u)
        db.flush()
        db.add_all([
            LmsLesson(tenant_id=tid, version_id=v.id, unit_id=u.id, lesson_key="L1", title="Introduction", kind="text",
                      body="<p>Welcome to the course. Read carefully.</p>", ordinal=1, duration_s=300, offline_allowed=True),
            LmsLesson(tenant_id=tid, version_id=v.id, unit_id=u.id, lesson_key="L2", title="Worked examples", kind="text",
                      body="<p>Examples with step-by-step solutions.</p>", ordinal=2, duration_s=600, prerequisite_key="L1"),
        ])
        db.add(LmsAssignment(tenant_id=tid, course_id=c.id, title="Practice set 1", instructions="<p>Solve all problems.</p>",
                             max_marks=10, due_at=now + timedelta(days=14), late_policy="penalty", late_penalty_pct=10,
                             rubric=[{"criterion": "accuracy", "max": 6}, {"criterion": "working", "max": 4}]))
        qs = [
            LmsQuestion(tenant_id=tid, course_id=c.id, question_key="Q1", kind="mcq", prompt="Pick the correct option",
                        options=["a", "b", "c"], answer={"value": "b"}, marks=2),
            LmsQuestion(tenant_id=tid, course_id=c.id, question_key="Q2", kind="truefalse", prompt="True or false?",
                        options=["true", "false"], answer={"value": "true"}, marks=1),
            LmsQuestion(tenant_id=tid, course_id=c.id, question_key="Q3", kind="numeric", prompt="Compute 3 x 4",
                        answer={"value": 12, "tolerance": 0}, marks=2),
        ]
        db.add_all(qs)
        db.flush()
        db.add(LmsQuiz(tenant_id=tid, course_id=c.id, title="Quick check", question_ids=[str(q.id) for q in qs],
                       time_limit_s=900, attempts_allowed=2, randomize=True,
                       answers_release_at=now + timedelta(days=30)))
        db.flush()
        sync_roster(db, c)
