"""Synthetic academic-operations data: rooms, 10 school days of attendance, a published timetable for two sections
with shared faculty. Called from admissions/seed.py. Owner session (RLS bypassed), so tenant_id is explicit."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from aakshara.core.clock import institution_today

from ..academics.models import AcademicYear, Enrollment, Section, Subject, TeachingAssignment
from ..identity.models import User
from ..tenancy.models import Campus
from .ops_models import AttendanceRecord, AttendanceSession, Room, TimetableSlot, TimetableVersion
from .timetable_solver import LessonSpec, RoomSpec, solve


def last_school_days(n: int, today: date | None = None) -> list[date]:
    d = (today or institution_today()) - timedelta(days=1)
    out: list[date] = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def seed_ops(db: Session, tid: uuid.UUID, slug: str) -> None:
    year = db.scalar(select(AcademicYear).where(AcademicYear.tenant_id == tid, AcademicYear.status == "active"))
    if year is None or db.scalar(select(Room).where(Room.tenant_id == tid)):
        return
    campus = db.scalar(select(Campus).where(Campus.tenant_id == tid, Campus.code == "MAIN"))
    rooms = [Room(tenant_id=tid, campus_id=campus.id, code=c, capacity=cap, kind=k)
             for c, cap, k in (("R101", 40, "classroom"), ("R102", 40, "classroom"), ("R103", 60, "classroom"),
                               ("LAB1", 40, "lab"), ("HALL", 120, "hall"))]
    db.add_all(rooms)
    db.flush()
    sections = list(db.scalars(select(Section).where(Section.tenant_id == tid, Section.academic_year_id == year.id)
                               .order_by(Section.name)))
    # attendance: daily session for every section on each of the last 10 school days (deterministic pattern)
    for sec in sections:
        studs = list(db.scalars(select(Enrollment.student_id).where(Enrollment.tenant_id == tid, Enrollment.section_id == sec.id,
                                                                   Enrollment.status == "active").order_by(Enrollment.roll_no)))
        for di, d in enumerate(last_school_days(10)):
            s = AttendanceSession(tenant_id=tid, section_id=sec.id, on_date=d, period=0, kind="daily",
                                  taken_by=sec.class_teacher_user_id, status="submitted")
            db.add(s)
            db.flush()
            for si, st in enumerate(studs):
                status = "absent" if (si + di) % 9 == 0 else ("late" if (si * 3 + di) % 13 == 0 else "present")
                db.add(AttendanceRecord(tenant_id=tid, session_id=s.id, student_id=st, status=status, source="manual"))
    # timetable: two sections sharing the class teacher (teacher teaches section 1 plus one subject in section 2)
    tas = list(db.execute(select(TeachingAssignment, Subject).join(Subject, Subject.id == TeachingAssignment.subject_id)
                          .where(TeachingAssignment.tenant_id == tid, TeachingAssignment.academic_year_id == year.id)
                          .order_by(Subject.code)).all())
    teacher = db.scalar(select(User).where(User.email == f"teacher@{slug}.example"))
    if not tas or teacher is None:
        return
    sec1 = next(s for s in sections if s.class_teacher_user_id == teacher.id)
    sec2 = next(s for s in sections if s.id != sec1.id and s.grade_id == sec1.grade_id and s.program_id == sec1.program_id) \
        if any(s.id != sec1.id and s.grade_id == sec1.grade_id and s.program_id == sec1.program_id for s in sections) \
        else next(s for s in sections if s.id != sec1.id)
    other_teacher = next((ta.user_id for ta, _ in tas if ta.user_id != teacher.id), teacher.id)
    lessons = []
    for ta, subj in tas:
        if ta.section_id != sec1.id:
            continue
        lab = subj.kind == "practical"
        lessons.append(LessonSpec(section=str(sec1.id), subject=str(subj.id), teacher=str(teacher.id),
                                  periods_per_week=4, duration=2 if lab else 1, needs_lab=lab, size=8, label=subj.code))
        if sec2.grade_id == sec1.grade_id and sec2.program_id == sec1.program_id:
            shared = subj.code.startswith(("MATH", "CS201"))
            lessons.append(LessonSpec(section=str(sec2.id), subject=str(subj.id),
                                      teacher=str(teacher.id if shared else other_teacher), periods_per_week=4,
                                      duration=2 if lab else 1, needs_lab=lab, size=8, label=subj.code))
    if not any(ls.section == str(sec2.id) for ls in lessons):
        for i, (ta, subj) in enumerate((ta, subj) for ta, subj in tas if ta.section_id == sec2.id):
            lab = subj.kind == "practical"
            lessons.append(LessonSpec(section=str(sec2.id), subject=str(subj.id),
                                      teacher=str(teacher.id if i == 0 else ta.user_id), periods_per_week=4,
                                      duration=2 if lab else 1, needs_lab=lab, size=8, label=subj.code))
    res = solve(lessons, [RoomSpec(id=str(r.id), capacity=r.capacity, kind=r.kind) for r in rooms], days=5, periods=6)
    v = TimetableVersion(tenant_id=tid, academic_year_id=year.id, version_no=1, generator="solver",
                         status="published" if res.ok else "draft", infeasibility=res.infeasible, soft_score=res.soft_score)
    db.add(v)
    db.flush()
    for sl in res.slots:
        db.add(TimetableSlot(tenant_id=tid, version_id=v.id, section_id=uuid.UUID(sl["section"]),
                             subject_id=uuid.UUID(sl["subject"]), user_id=uuid.UUID(sl["teacher"]),
                             room_id=uuid.UUID(sl["room"]), day=sl["day"], period=sl["period"], duration=sl["duration"]))
    db.flush()
