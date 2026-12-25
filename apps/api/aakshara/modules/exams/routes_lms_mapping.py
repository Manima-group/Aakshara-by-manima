"""LMS grade mapping into official marks (V4-10.01.06). An LMS grade sync only queues percentages; nothing reaches
official marks until the exam controller maps a course to one component of an exam session that is open for marks.
Mapping converts the latest synced percentage to marks out of that component's maximum, never replaces a mark that
already exists, and is idempotent: synced records are marked "mapped" so a second run adds nothing. The marks then
go through the session's normal moderation and second-person publish."""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ..lms.models import LmsCourse, LmsGradeSync
from .models import ExamPaper, MarkEntry
from .routes import FE, MarkIn, MarksIn, _rules, _session, enter_marks

router = APIRouter(prefix="/api/v1/exams", tags=["exams-lms"])
PENDING = ("queued", "awaiting_mapping")


class MapIn(BaseModel):
    course_id: uuid.UUID
    component: str = Field(min_length=1, max_length=30)


def _plan(ctx: Ctx, session_id: uuid.UUID, body: MapIn):
    if "exam_controller" not in ctx.principal.roles:
        raise Forbidden("Only the exam controller maps LMS grades into marks", code="exam_controller_only")
    s = _session(ctx, session_id)
    c = ctx.db.get(LmsCourse, body.course_id)
    if c is None:
        raise NotFound("Course not found")
    if c.subject_id is None or str(c.section_id) not in [str(x) for x in s.section_ids]:
        raise Unprocessable("This course's subject or section is not part of the exam session", code="course_not_in_session")
    if ctx.db.scalar(select(ExamPaper.id).where(ExamPaper.session_id == s.id, ExamPaper.subject_id == c.subject_id)) is None:
        raise Unprocessable("The exam session has no paper for this course's subject", code="course_not_in_session")
    comps = {x["key"]: int(x["max"]) for x in _rules(ctx, s)["components"]}
    if body.component not in comps:
        raise Unprocessable("Unknown component", code="invalid_component", details=sorted(comps))
    latest: dict[uuid.UUID, LmsGradeSync] = {}
    pending: dict[uuid.UUID, list[LmsGradeSync]] = {}
    for r in ctx.db.scalars(select(LmsGradeSync).where(LmsGradeSync.course_id == c.id, LmsGradeSync.status.in_(PENDING))
                            .order_by(LmsGradeSync.created_at)):
        latest[r.student_id] = r
        pending.setdefault(r.student_id, []).append(r)
    rows = []
    for sid, r in latest.items():
        have = ctx.db.scalar(select(MarkEntry).where(MarkEntry.session_id == s.id, MarkEntry.subject_id == c.subject_id,
                                                     MarkEntry.student_id == sid, MarkEntry.component == body.component))
        marks = (r.percentage_x100 * comps[body.component] + 5000) // 10000  # half-up to whole marks
        rows.append({"student_id": str(sid), "percentage_x100": r.percentage_x100, "proposed_marks": marks,
                     "existing_marks": have.marks if have else None, "action": "skip_existing" if have else "enter"})
    return s, c, comps[body.component], rows, pending


@router.post("/sessions/{session_id}/lms-mapping/preview")
def preview(session_id: uuid.UUID, body: MapIn, ctx: Ctx = access(FE, "exams.marks.enter")):
    _, _, mx, rows, _ = _plan(ctx, session_id, body)
    return {"component_max": mx, "rows": rows}


@router.post("/sessions/{session_id}/lms-mapping/apply")
def apply(session_id: uuid.UUID, body: MapIn, ctx: Ctx = access(FE, "exams.marks.enter")):
    s, c, mx, rows, pending = _plan(ctx, session_id, body)
    if s.status != "marks_entry":
        raise Conflict("Marks entry is closed", code="marks_entry_closed")
    entries = [MarkIn(student_id=uuid.UUID(r["student_id"]), component=body.component, marks=r["proposed_marks"])
               for r in rows if r["action"] == "enter"]
    for i in range(0, len(entries), 500):
        enter_marks(session_id, MarksIn(subject_id=c.subject_id, entries=entries[i:i + 500]), ctx)
    for recs in pending.values():
        for r in recs:
            r.status = "mapped"
    ctx.db.flush()
    out = {"entered": len(entries), "skipped_existing": sum(r["action"] == "skip_existing" for r in rows),
           "component": body.component, "component_max": mx}
    ctx.audit("exam.lms_grades_mapped", "exam_session", s.id, after={"course_id": str(c.id), **out})
    return out


@router.get("/sessions/{session_id}/lms-courses")
def lms_courses(session_id: uuid.UUID, subject_id: uuid.UUID, ctx: Ctx = access(FE, "exams.marks.enter")):
    """Courses in this session's sections for the subject, with how many synced grades wait for mapping."""
    s = _session(ctx, session_id)
    secs = [uuid.UUID(str(x)) for x in s.section_ids]
    out = []
    for c in ctx.db.scalars(select(LmsCourse).where(LmsCourse.subject_id == subject_id, LmsCourse.section_id.in_(secs))
                            .order_by(LmsCourse.code)):
        n = len(set(ctx.db.scalars(select(LmsGradeSync.student_id).where(LmsGradeSync.course_id == c.id,
                                                                          LmsGradeSync.status.in_(PENDING)))))
        out.append({"id": str(c.id), "code": c.code, "title": c.title, "pending_students": n})
    return {"items": out}
