"""Synthetic students, guardians and academic structure for School A, School B, College C."""
from __future__ import annotations

import random
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...seed import DEMO_PASSWORD, ensure_user
from ..academics.models import (
    AcademicYear,
    Department,
    Enrollment,
    Grade,
    Program,
    Section,
    Subject,
    TeachingAssignment,
)
from ..tenancy.models import Campus, Membership
from .models import AuthorizedPickup, Guardian, GuardianStudent, Student

FIRST = ["Aarav", "Diya", "Ishaan", "Meera", "Kabir", "Ananya", "Rohan", "Saanvi", "Vihaan", "Kavya", "Arjun", "Riya",
         "Aditya", "Nisha", "Karthik", "Lakshmi", "Pranav", "Sneha", "Rahul", "Tara"]
LAST = ["Rao", "Reddy", "Sharma", "Iyer", "Naidu", "Verma", "Kumar", "Das", "Patel", "Menon"]


def _ensure_member(db, tenant_id, user, role):
    if not db.scalar(select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user.id)):
        db.add(Membership(tenant_id=tenant_id, user_id=user.id, roles=[role]))


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    rnd = random.Random(42)  # noqa: S311 - deterministic synthetic seed data, not security-relevant
    for slug, tid in tenants.items():
        if db.scalar(select(AcademicYear).where(AcademicYear.tenant_id == tid)):
            continue
        campus = db.scalar(select(Campus).where(Campus.tenant_id == tid, Campus.code == "MAIN"))
        year = AcademicYear(tenant_id=tid, code="2026-27", start_date=date(2026, 6, 1), end_date=date(2027, 3, 31), status="active")
        prev = AcademicYear(tenant_id=tid, code="2025-26", start_date=date(2025, 6, 1), end_date=date(2026, 3, 31), status="locked")
        db.add_all([year, prev])
        db.flush()
        teacher = ensure_user(db, f"teacher@{slug}.example", "Faculty Member", mfa=True)
        teacher2 = ensure_user(db, f"teacher2@{slug}.example", "Second Faculty", mfa=False)
        _ensure_member(db, tid, teacher2, "faculty")
        sections: list[Section] = []
        subjects: list[Subject] = []
        if slug.startswith("school"):
            for i, (code, name) in enumerate([("C7", "Class 7"), ("C8", "Class 8")]):
                g = Grade(tenant_id=tid, code=code, name=name, ordinal=7 + i, board="CBSE")
                db.add(g)
                db.flush()
                for sn in ("A", "B"):
                    sec = Section(tenant_id=tid, academic_year_id=year.id, campus_id=campus.id, grade_id=g.id, name=f"{name}-{sn}",
                                  capacity=40, class_teacher_user_id=teacher.id if (code, sn) == ("C8", "A") else None)
                    db.add(sec)
                    sections.append(sec)
                for scode, sname in (("MATH", "Mathematics"), ("SCI", "Science"), ("ENG", "English"), ("TEL", "Telugu")):
                    sub = Subject(tenant_id=tid, code=f"{scode}{7 + i}", name=f"{sname} {7 + i}", grade_id=g.id,
                                  kind="practical" if scode == "SCI" else "theory")
                    db.add(sub)
                    subjects.append(sub)
        else:
            d = Department(tenant_id=tid, code="CSE", name="Computer Science", campus_id=campus.id)
            d2 = Department(tenant_id=tid, code="COM", name="Commerce", campus_id=campus.id)
            db.add_all([d, d2])
            db.flush()
            p = Program(tenant_id=tid, department_id=d.id, code="BSC-CS", name="B.Sc Computer Science", degree="B.Sc",
                        semesters=6, credits_required=120)
            p2 = Program(tenant_id=tid, department_id=d2.id, code="BCOM", name="B.Com", degree="B.Com", semesters=6,
                         credits_required=120)
            db.add_all([p, p2])
            db.flush()
            for prog in (p, p2):
                sec = Section(tenant_id=tid, academic_year_id=year.id, campus_id=campus.id, program_id=prog.id, semester=3,
                              name=f"{prog.code} Sem 3", capacity=60, class_teacher_user_id=teacher.id if prog is p else None)
                db.add(sec)
                sections.append(sec)
            for code, name, cr, prereq, prog in (("CS201", "Data Structures", 4, [], p), ("CS202", "Databases", 4, ["CS201"], p),
                                                 ("CS203", "Discrete Mathematics", 3, [], p), ("CSE301", "Machine Learning (elective)", 3, ["CS201"], p),
                                                 ("CM201", "Financial Accounting", 4, [], p2), ("CM202", "Business Law", 3, [], p2)):
                sub = Subject(tenant_id=tid, code=code, name=name, program_id=prog.id, semester=3 if code != "CSE301" else 5,
                              credits=cr, prerequisites=prereq, kind="elective" if "elective" in name else "theory",
                              elective_capacity=2 if "elective" in name else None)
                db.add(sub)
                subjects.append(sub)
        db.flush()
        # teaching assignments: teacher teaches first section's subjects, teacher2 the second section
        first_sec = sections[2] if slug.startswith("school") else sections[0]  # Class 8-A / CS Sem 3
        for sub in subjects:
            if (slug.startswith("school") and sub.grade_id == first_sec.grade_id) or (not slug.startswith("school") and sub.program_id == first_sec.program_id):
                db.add(TeachingAssignment(tenant_id=tid, academic_year_id=year.id, user_id=teacher.id, section_id=first_sec.id, subject_id=sub.id))
        other = sections[0] if slug.startswith("school") else sections[1]
        for sub in subjects:
            if (sub.grade_id and sub.grade_id == other.grade_id) or (sub.program_id and sub.program_id == other.program_id):
                db.add(TeachingAssignment(tenant_id=tid, academic_year_id=year.id, user_id=teacher2.id, section_id=other.id, subject_id=sub.id))
        # students
        n = 0
        prefix = {"school-a": "SVA", "school-b": "GVB", "college-c": "GDC"}[slug]
        created = []
        for sec in sections:
            for _ in range(8):
                n += 1
                st = Student(tenant_id=tid, campus_id=campus.id, admission_no=f"{prefix}-2026-{n:04d}",
                             first_name=rnd.choice(FIRST), last_name=rnd.choice(LAST),
                             date_of_birth=date(2013 if slug.startswith("school") else 2006, rnd.randint(1, 12), rnd.randint(1, 28)),
                             gender=rnd.choice(["female", "male"]), is_adult=not slug.startswith("school"),
                             guardian_visibility="summary" if not slug.startswith("school") else "full")
                db.add(st)
                db.flush()
                db.add(Enrollment(tenant_id=tid, student_id=st.id, academic_year_id=year.id, section_id=sec.id, roll_no=str(n), source="manual"))
                created.append((st, sec))
        db.flush()
        # guardian account linked to the first two students in the teacher's section (siblings)
        guser = ensure_user(db, f"parent@{slug}.example", "Demo Parent")
        _ensure_member(db, tid, guser, "guardian")
        g = Guardian(tenant_id=tid, user_id=guser.id, full_name="Demo Parent", phone="+919000000001",
                     email=f"parent@{slug}.example", phone_verified=True)
        db.add(g)
        db.flush()
        mine = [s for s, sec in created if sec.id == first_sec.id][:2]
        for i, st in enumerate(mine):
            db.add(GuardianStudent(tenant_id=tid, guardian_id=g.id, student_id=st.id, relationship="mother", is_primary=i == 0))
            db.add(AuthorizedPickup(tenant_id=tid, student_id=st.id, full_name="Demo Grandparent", relation="grandparent",
                                    phone_last4="4321"))
        # second parent with an unrelated child (for isolation tests)
        guser2 = ensure_user(db, f"parent2@{slug}.example", "Other Parent")
        _ensure_member(db, tid, guser2, "guardian")
        g2 = Guardian(tenant_id=tid, user_id=guser2.id, full_name="Other Parent", phone_verified=True)
        db.add(g2)
        db.flush()
        other_child = [s for s, sec in created if sec.id == other.id][0]
        db.add(GuardianStudent(tenant_id=tid, guardian_id=g2.id, student_id=other_child.id, relationship="father", is_primary=True))
        # student login for first student
        suser = ensure_user(db, f"student@{slug}.example", mine[0].full_name)
        _ensure_member(db, tid, suser, "student")
        mine[0].user_id = suser.id
        db.flush()
    _ = DEMO_PASSWORD
