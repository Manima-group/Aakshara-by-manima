"""LMS domain services: visibility, roster sync, grading and quiz scoring."""
from __future__ import annotations

import hashlib
import random
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from ...core.access import Ctx
from ...core.errors import Forbidden, NotFound
from ..academics.models import Enrollment, TeachingAssignment
from ..students.models import Student
from .models import LmsCourse, LmsEnrollment, LmsQuestion

COURSE_ADMIN_ROLES = {"lms_coordinator", "institution_owner", "principal", "hod", "exam_controller"}
ENROLLED_STATES = ("active", "completed")  # completed learners keep read access to their course


def now() -> datetime:
    return datetime.now(UTC)


def aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=UTC) if d is not None and d.tzinfo is None else d


def is_teacher(ctx: Ctx, course: LmsCourse) -> bool:
    p = ctx.principal
    if p.has_role(*COURSE_ADMIN_ROLES) or course.owner_user_id == p.user_id:
        return True
    if "faculty" in p.roles:
        return ctx.db.scalar(select(TeachingAssignment.id).where(
            TeachingAssignment.user_id == p.user_id, TeachingAssignment.section_id == course.section_id)) is not None
    return False


def learner(ctx: Ctx) -> Student:
    if "student" not in ctx.principal.roles:
        raise Forbidden("Only enrolled learners can do this", code="learner_required")
    s = ctx.db.scalar(select(Student).where(Student.user_id == ctx.principal.user_id))
    if s is None:
        raise Forbidden("No learner profile", code="learner_required")
    return s


def learner_enrollment(ctx: Ctx, course: LmsCourse, student: Student) -> LmsEnrollment:
    e = ctx.db.scalar(select(LmsEnrollment).where(LmsEnrollment.course_id == course.id, LmsEnrollment.student_id == student.id,
                                                  LmsEnrollment.status.in_(ENROLLED_STATES)))
    if e is None:
        raise NotFound("Course not found")
    return e


def get_course(ctx: Ctx, course_id: uuid.UUID) -> LmsCourse:
    """Object-level visibility: teachers of the section, admins, enrolled learners, linked guardians."""
    from ...core.scope import student_scope

    c = ctx.db.get(LmsCourse, course_id)
    if c is None:
        raise NotFound("Course not found")
    if is_teacher(ctx, c):
        return c
    roles = set(ctx.principal.roles)
    if roles & {"student", "guardian"} and c.status == "published":
        visible = ctx.db.scalar(select(LmsEnrollment.id).where(
            LmsEnrollment.course_id == c.id, LmsEnrollment.status.in_(ENROLLED_STATES),
            LmsEnrollment.student_id.in_(student_scope(ctx))))
        if visible:
            return c
    raise NotFound("Course not found")


def require_teacher(ctx: Ctx, course: LmsCourse) -> None:
    if not is_teacher(ctx, course):
        raise NotFound("Course not found")


def sync_roster(db, course: LmsCourse) -> dict:
    """Authoritative roster: active academics enrollments of the course's section."""
    active = {e.student_id: e for e in db.scalars(select(Enrollment).where(
        Enrollment.section_id == course.section_id, Enrollment.status == "active"))}
    existing = {e.student_id: e for e in db.scalars(select(LmsEnrollment).where(LmsEnrollment.course_id == course.id))}
    added = withdrawn = 0
    for sid, enr in active.items():
        le = existing.get(sid)
        if le is None:
            db.add(LmsEnrollment(tenant_id=course.tenant_id, course_id=course.id, student_id=sid, enrollment_id=enr.id))
            added += 1
        elif le.status == "withdrawn":
            le.status, le.enrollment_id = "active", enr.id
            added += 1
    for sid, le in existing.items():
        if sid not in active and le.status == "active":
            le.status = "withdrawn"  # attempts/completion history preserved
            withdrawn += 1
    db.flush()
    return {"added": added, "withdrawn": withdrawn, "active": len(active)}


def question_order(attempt_seed: str, ids: list[str], randomize: bool) -> list[str]:
    ids = list(ids)
    if randomize:
        random.Random(int(hashlib.sha256(attempt_seed.encode()).hexdigest()[:12], 16)).shuffle(ids)  # noqa: S311 - ordering, not secrecy
    return ids


def learner_question(q: LmsQuestion) -> dict:
    """Never includes the answer key."""
    return {"id": str(q.id), "kind": q.kind, "prompt": q.prompt, "options": q.options, "marks": q.marks}


def _norm(v):
    return v.strip().lower() if isinstance(v, str) else v


def score_question(q: LmsQuestion, given) -> int | None:
    """Objective scoring; returns None for manually graded kinds."""
    key = q.answer or {}
    if q.kind in ("essay",):
        return None
    if given is None:
        return 0
    if q.kind in ("mcq", "truefalse"):
        return q.marks if _norm(given) == _norm(key.get("value")) else 0
    if q.kind == "multi":
        return q.marks if isinstance(given, list) and sorted(map(_norm, given)) == sorted(map(_norm, key.get("values", []))) else 0
    if q.kind == "numeric":
        try:
            return q.marks if abs(float(given) - float(key["value"])) <= float(key.get("tolerance", 0)) else 0
        except (TypeError, ValueError, KeyError):
            return 0
    if q.kind == "short":
        accepted = [_norm(a) for a in key.get("accepted", [])]
        return q.marks if _norm(given) in accepted else (None if not accepted else 0)
    return 0
