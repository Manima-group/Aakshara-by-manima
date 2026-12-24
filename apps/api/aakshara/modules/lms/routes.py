"""Aakshara Learn API (/api/v1/lms). Feature keys: lms.core, lms.content, lms.assignments, lms.quiz,
lms.grade_sync, lms.offline, lms.live, lms.interop, lms.virtual_lab, lms.ai_tutor."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.scope import get_student
from ...core.text import clean_plain, clean_rich
from ...core.uploads import accept_upload, require_clean
from ..academics.models import Section, TeachingAssignment
from ..students.models import Student
from . import service as svc
from .models import (
    LmsAccommodation,
    LmsAssignment,
    LmsAttempt,
    LmsAttemptAnswer,
    LmsBookmark,
    LmsCertificate,
    LmsCourse,
    LmsCourseVersion,
    LmsDiscussion,
    LmsEnrollment,
    LmsExtension,
    LmsGrade,
    LmsGradeSync,
    LmsLesson,
    LmsLiveSession,
    LmsOfflineGrant,
    LmsProgress,
    LmsProgressEvent,
    LmsQuestion,
    LmsQuiz,
    LmsSubmission,
    LmsSubmissionSnapshot,
    LmsUnit,
)

router = APIRouter(prefix="/api/v1/lms", tags=["lms"])
CORE = "lms.core"
SUBMIT_GRACE_S = 30


# ---------------- courses & versions ----------------

def course_out(c: LmsCourse) -> dict:
    return {"id": str(c.id), "code": c.code, "title": c.title, "status": c.status, "section_id": str(c.section_id),
            "subject_id": str(c.subject_id) if c.subject_id else None, "description": c.description,
            "published_version_id": str(c.published_version_id) if c.published_version_id else None,
            "completion_rule": c.completion_rule, "category_weights": c.category_weights}


@router.get("/courses")
def list_courses(ctx: Ctx = access(CORE, "lms.course.read")):
    from ...core.scope import student_scope

    p = ctx.principal
    out = []
    secs = {s.id: s.name for s in ctx.db.scalars(select(Section))}
    counts = dict(ctx.db.execute(select(LmsEnrollment.course_id, func.count()).where(
        LmsEnrollment.status.in_(svc.ENROLLED_STATES)).group_by(LmsEnrollment.course_id)).all())
    for c in ctx.db.scalars(select(LmsCourse).order_by(LmsCourse.code)):
        if svc.is_teacher(ctx, c):
            out.append({**course_out(c), "role": "teacher", "section": secs.get(c.section_id),
                        "learners": int(counts.get(c.id, 0)), "mine": c.owner_user_id == p.user_id})
        elif c.status == "published" and p.roles and set(p.roles) & {"student", "guardian"} and ctx.db.scalar(
                select(LmsEnrollment.id).where(LmsEnrollment.course_id == c.id, LmsEnrollment.status.in_(svc.ENROLLED_STATES),
                                               LmsEnrollment.student_id.in_(student_scope(ctx)))):
            out.append({**course_out(c), "role": "learner"})
    return out


class CourseIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{2,40}$")
    title: str = Field(min_length=2, max_length=200)
    section_id: uuid.UUID
    subject_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=5000)
    completion_rule: dict = {"lessons_pct": 100, "min_grade_pct": 40}
    category_weights: dict = {"assignment": 50, "quiz": 50}


@router.post("/courses", status_code=201)
def create_course(body: CourseIn, ctx: Ctx = access(CORE, "lms.course.author")):
    from ..entitlements.quota import reserve

    sec = ctx.db.get(Section, body.section_id)
    if sec is None:
        raise NotFound("Section not found")
    p = ctx.principal
    if not p.has_role(*svc.COURSE_ADMIN_ROLES) and not ctx.db.scalar(select(TeachingAssignment.id).where(
            TeachingAssignment.user_id == p.user_id, TeachingAssignment.section_id == sec.id)):
        raise Forbidden("You are not assigned to this section", code="not_assigned")
    if sum(int(v) for v in body.category_weights.values()) != 100:
        raise Unprocessable("Category weights must total 100", code="weights_invalid")
    reserve(ctx.db, ctx.tenant_id, "lms.core", 1, f"course:{body.code}")
    c = LmsCourse(tenant_id=ctx.tenant_id, code=body.code, title=clean_plain(body.title), section_id=sec.id,
                  academic_year_id=sec.academic_year_id, subject_id=body.subject_id, owner_user_id=p.user_id,
                  description=clean_rich(body.description) if body.description else None,
                  completion_rule=body.completion_rule, category_weights=body.category_weights, created_by=p.user_id)
    ctx.db.add(c)
    ctx.db.flush()
    v = LmsCourseVersion(tenant_id=ctx.tenant_id, course_id=c.id, version_no=1)
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("lms.course_created", "lms_course", c.id, after={"code": c.code})
    return {"id": str(c.id), "version_id": str(v.id)}


def _version(ctx: Ctx, c: LmsCourse, vid: uuid.UUID) -> LmsCourseVersion:
    v = ctx.db.get(LmsCourseVersion, vid)
    if v is None or v.course_id != c.id:
        raise NotFound("Version not found")
    return v


def _outline(ctx: Ctx, vid) -> list:
    units = list(ctx.db.scalars(select(LmsUnit).where(LmsUnit.version_id == vid).order_by(LmsUnit.ordinal)))
    lessons = list(ctx.db.scalars(select(LmsLesson).where(LmsLesson.version_id == vid).order_by(LmsLesson.ordinal)))
    return [{"id": str(u.id), "title": u.title, "outcomes": u.outcomes,
             "lessons": [{"id": str(le.id), "lesson_key": le.lesson_key, "title": le.title, "kind": le.kind, "body": le.body,
                          "external_url": le.external_url, "captions": le.captions, "duration_s": le.duration_s,
                          "prerequisite_key": le.prerequisite_key, "offline_allowed": le.offline_allowed,
                          "resource_file_id": str(le.resource_file_id) if le.resource_file_id else None}
                         for le in lessons if le.unit_id == u.id]} for u in units]


@router.get("/courses/{course_id}")
def get_course(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    out = course_out(c)
    teacher = svc.is_teacher(ctx, c)
    if teacher:
        out["versions"] = [{"id": str(v.id), "version_no": v.version_no, "status": v.status}
                           for v in ctx.db.scalars(select(LmsCourseVersion).where(LmsCourseVersion.course_id == c.id)
                                                   .order_by(LmsCourseVersion.version_no))]
    if c.published_version_id:
        out["outline"] = _outline(ctx, c.published_version_id)
    out["role"] = "teacher" if teacher else "learner"
    return out


@router.get("/courses/{course_id}/versions/{version_id}/outline")
def version_outline(course_id: uuid.UUID, version_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.author")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    v = _version(ctx, c, version_id)
    return {"version_no": v.version_no, "status": v.status, "units": _outline(ctx, v.id)}


@router.post("/courses/{course_id}/versions", status_code=201)
def new_version(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.author")):
    """New draft copied from the published version; published content is never edited in place."""
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    if ctx.db.scalar(select(LmsCourseVersion.id).where(LmsCourseVersion.course_id == c.id,
                                                       LmsCourseVersion.status.in_(["draft", "review"]))):
        raise Conflict("A draft version already exists", code="draft_exists")
    n = ctx.db.scalar(select(func.max(LmsCourseVersion.version_no)).where(LmsCourseVersion.course_id == c.id)) + 1
    v = LmsCourseVersion(tenant_id=ctx.tenant_id, course_id=c.id, version_no=n)
    ctx.db.add(v)
    ctx.db.flush()
    if c.published_version_id:
        umap = {}
        for u in ctx.db.scalars(select(LmsUnit).where(LmsUnit.version_id == c.published_version_id)):
            nu = LmsUnit(tenant_id=ctx.tenant_id, version_id=v.id, title=u.title, ordinal=u.ordinal, outcomes=u.outcomes)
            ctx.db.add(nu)
            ctx.db.flush()
            umap[u.id] = nu.id
        for le in ctx.db.scalars(select(LmsLesson).where(LmsLesson.version_id == c.published_version_id)):
            ctx.db.add(LmsLesson(tenant_id=ctx.tenant_id, version_id=v.id, unit_id=umap[le.unit_id], lesson_key=le.lesson_key,
                                 title=le.title, kind=le.kind, body=le.body, resource_file_id=le.resource_file_id,
                                 external_url=le.external_url, captions=le.captions, duration_s=le.duration_s,
                                 prerequisite_key=le.prerequisite_key, ordinal=le.ordinal, offline_allowed=le.offline_allowed))
    return {"id": str(v.id), "version_no": n}


def _draft(ctx: Ctx, c: LmsCourse, vid: uuid.UUID) -> LmsCourseVersion:
    v = _version(ctx, c, vid)
    if v.status != "draft":
        raise Conflict("Only draft versions can be edited", code="version_not_draft")
    return v


class UnitIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    ordinal: int = 0
    outcomes: list[str] = []


@router.post("/courses/{course_id}/versions/{version_id}/units", status_code=201)
def add_unit(course_id: uuid.UUID, version_id: uuid.UUID, body: UnitIn, ctx: Ctx = access(CORE, "lms.course.author")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    v = _draft(ctx, c, version_id)
    u = LmsUnit(tenant_id=ctx.tenant_id, version_id=v.id, title=clean_plain(body.title), ordinal=body.ordinal,
                outcomes=[clean_plain(o) for o in body.outcomes])
    ctx.db.add(u)
    ctx.db.flush()
    return {"id": str(u.id)}


class LessonIn(BaseModel):
    unit_id: uuid.UUID
    lesson_key: str = Field(pattern=r"^[a-z0-9_-]{1,60}$")
    title: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="text", pattern=r"^(text|pdf|video|audio|link|slides)$")
    body: str | None = Field(default=None, max_length=50000)
    external_url: str | None = Field(default=None, pattern=r"^https://", max_length=500)
    captions: str | None = Field(default=None, max_length=50000)
    duration_s: int = Field(default=0, ge=0, le=36000)
    prerequisite_key: str | None = Field(default=None, max_length=60)
    ordinal: int = 0
    offline_allowed: bool = False
    resource_file_id: uuid.UUID | None = None


@router.post("/courses/{course_id}/versions/{version_id}/lessons", status_code=201)
def add_lesson(course_id: uuid.UUID, version_id: uuid.UUID, body: LessonIn, ctx: Ctx = access(CORE, "lms.course.author")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    v = _draft(ctx, c, version_id)
    if body.kind != "text" or body.resource_file_id:
        ctx.require_feature("lms.content")
    if body.resource_file_id:
        from ...core.models import StoredFile

        sf = ctx.db.get(StoredFile, body.resource_file_id)
        if sf is None or sf.purpose != "lms_resource" or sf.owner_type != "lms_course" or sf.owner_id != c.id:
            raise Unprocessable("Resource file does not belong to this course", code="resource_invalid")
        require_clean(sf)
    unit = ctx.db.get(LmsUnit, body.unit_id)
    if unit is None or unit.version_id != v.id:
        raise Unprocessable("Unit not in this version", code="unit_invalid")
    data = body.model_dump()
    data["title"] = clean_plain(body.title)
    data["body"] = clean_rich(body.body) if body.body else None  # SEC-05: allowlisted rich text
    le = LmsLesson(tenant_id=ctx.tenant_id, version_id=v.id, **data)
    ctx.db.add(le)
    ctx.db.flush()
    return {"id": str(le.id)}


@router.post("/courses/{course_id}/resources", status_code=201)
async def upload_resource(course_id: uuid.UUID, file: UploadFile = File(...),
                          ctx: Ctx = access("lms.content", "lms.course.author")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    data = await file.read()
    f = accept_upload(ctx.db, ctx.tenant_id, purpose="lms_resource", filename=file.filename, content_type=file.content_type,
                      data=data, owner_type="lms_course", owner_id=c.id)
    require_clean(f)
    return {"file_id": str(f.id), "scan_status": f.scan_status}


@router.post("/courses/{course_id}/versions/{version_id}/submit-review")
def submit_review(course_id: uuid.UUID, version_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.author")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    v = _draft(ctx, c, version_id)
    if not ctx.db.scalar(select(LmsLesson.id).where(LmsLesson.version_id == v.id)):
        raise Unprocessable("Add at least one lesson before review", code="version_empty")
    v.status = "review"
    ctx.audit("lms.version_submitted", "lms_course_version", v.id)
    return {"status": "review"}


@router.post("/courses/{course_id}/versions/{version_id}/publish")
def publish_version(course_id: uuid.UUID, version_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.publish")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    v = _version(ctx, c, version_id)
    if v.status != "review":
        raise Conflict("Version must be in review", code="invalid_transition")
    if c.owner_user_id == ctx.user_id and not ctx.principal.has_role("lms_coordinator", "institution_owner"):
        raise Forbidden("Reviewer must be different from the author", code="self_approval_forbidden")
    if c.published_version_id:
        old = ctx.db.get(LmsCourseVersion, c.published_version_id)
        old.status = "archived"
    v.status, v.reviewed_by, v.published_at = "published", ctx.user_id, svc.now()
    c.published_version_id, c.status = v.id, "published"
    roster = svc.sync_roster(ctx.db, c)
    ctx.audit("lms.version_published", "lms_course_version", v.id, after={"version_no": v.version_no, "roster": roster})
    return {"status": "published", "roster": roster}


@router.post("/courses/{course_id}/roster/sync")
def roster_sync(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.enrollment.administer")):
    c = svc.get_course(ctx, course_id)
    return svc.sync_roster(ctx.db, c)


@router.get("/courses/{course_id}/roster")
def roster(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.enrollment.read")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    rows = ctx.db.execute(select(LmsEnrollment, Student).join(Student, Student.id == LmsEnrollment.student_id)
                          .where(LmsEnrollment.course_id == c.id).order_by(Student.admission_no))
    return [{"student_id": str(s.id), "name": s.full_name, "admission_no": s.admission_no, "status": e.status} for e, s in rows]


# ---------------- learner progress ----------------

def _lessons(ctx: Ctx, c: LmsCourse) -> list[LmsLesson]:
    if not c.published_version_id:
        return []
    return list(ctx.db.scalars(select(LmsLesson).where(LmsLesson.version_id == c.published_version_id).order_by(LmsLesson.ordinal)))


@router.get("/courses/{course_id}/resume")
def resume(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    prog = {p.lesson_key: p for p in ctx.db.scalars(select(LmsProgress).where(LmsProgress.course_id == c.id, LmsProgress.student_id == st.id))}
    lessons = _lessons(ctx, c)
    nxt = next((le for le in lessons if not (prog.get(le.lesson_key) and prog[le.lesson_key].completed)), None)
    last = max(prog.values(), key=lambda p: p.created_at if p.version == 1 else p.created_at, default=None)
    target = nxt or (lessons[-1] if lessons else None)
    return {"lesson_key": target.lesson_key if target else None,
            "position_s": prog[target.lesson_key].position_s if target and target.lesson_key in prog else 0,
            "completed_lessons": sum(1 for p in prog.values() if p.completed), "total_lessons": len(lessons),
            "progress": {k: {"position_s": p.position_s, "completed": p.completed, "version": p.version} for k, p in prog.items()},
            "last_activity_lesson": last.lesson_key if last else None}


class ProgressIn(BaseModel):
    lesson_key: str = Field(max_length=60)
    position_s: int = Field(ge=0, le=360000)
    completed: bool = False
    version: int | None = None
    op_id: str | None = Field(default=None, max_length=80)


def _apply_progress(ctx: Ctx, c: LmsCourse, st: Student, body: ProgressIn, kind: str = "position") -> dict:
    lessons = {le.lesson_key: le for le in _lessons(ctx, c)}
    le = lessons.get(body.lesson_key)
    if le is None:
        raise NotFound("Lesson not found")
    if le.prerequisite_key:
        pre = ctx.db.scalar(select(LmsProgress).where(LmsProgress.course_id == c.id, LmsProgress.student_id == st.id,
                                                      LmsProgress.lesson_key == le.prerequisite_key))
        if not (pre and pre.completed):
            raise Conflict("Complete the prerequisite lesson first", code="prerequisite_incomplete")
    if body.op_id:
        res = ctx.db.execute(insert(LmsProgressEvent).values(
            id=uuid.uuid4(), tenant_id=ctx.tenant_id, course_id=c.id, student_id=st.id, lesson_key=le.lesson_key,
            kind=kind, position_s=body.position_s, op_id=body.op_id, created_at=svc.now()
        ).on_conflict_do_nothing().returning(LmsProgressEvent.id))
        if res.first() is None:
            return {"duplicate": True}
    else:
        ctx.db.add(LmsProgressEvent(tenant_id=ctx.tenant_id, course_id=c.id, student_id=st.id, lesson_key=le.lesson_key,
                                    kind="complete" if body.completed else kind, position_s=body.position_s))
    p = ctx.db.scalar(select(LmsProgress).where(LmsProgress.course_id == c.id, LmsProgress.student_id == st.id,
                                                LmsProgress.lesson_key == le.lesson_key).with_for_update())
    if p is None:
        p = LmsProgress(tenant_id=ctx.tenant_id, course_id=c.id, student_id=st.id, lesson_key=le.lesson_key)
        ctx.db.add(p)
    elif body.version is not None and body.version != p.version:
        raise Conflict("Progress changed on another device", code="stale_version", details={"current_version": p.version})
    else:
        p.version += 1
    p.position_s = body.position_s
    p.completed = p.completed or body.completed
    ctx.db.flush()
    return {"lesson_key": le.lesson_key, "position_s": p.position_s, "completed": p.completed, "version": p.version}


@router.post("/courses/{course_id}/progress")
def progress(course_id: uuid.UUID, body: ProgressIn, ctx: Ctx = access(CORE, "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    return _apply_progress(ctx, c, st, body)


class BookmarkIn(BaseModel):
    lesson_key: str = Field(max_length=60)
    position_s: int = Field(ge=0)
    note: str | None = Field(default=None, max_length=500)


@router.post("/courses/{course_id}/bookmarks", status_code=201)
def bookmark(course_id: uuid.UUID, body: BookmarkIn, ctx: Ctx = access(CORE, "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    b = LmsBookmark(tenant_id=ctx.tenant_id, course_id=c.id, student_id=st.id, lesson_key=body.lesson_key,
                    position_s=body.position_s, note=clean_plain(body.note) if body.note else None)
    ctx.db.add(b)
    ctx.db.flush()
    return {"id": str(b.id)}


@router.get("/courses/{course_id}/bookmarks")
def bookmarks(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    st = svc.learner(ctx)
    return [{"lesson_key": b.lesson_key, "position_s": b.position_s, "note": b.note}
            for b in ctx.db.scalars(select(LmsBookmark).where(LmsBookmark.course_id == c.id, LmsBookmark.student_id == st.id))]


# ---------------- assignments ----------------

class AssignmentIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    instructions: str | None = Field(default=None, max_length=20000)
    max_marks: int = Field(ge=1, le=1000)
    due_at: datetime
    late_policy: str = Field(default="penalty", pattern=r"^(reject|accept|penalty)$")
    late_penalty_pct: int = Field(default=10, ge=0, le=100)
    allow_resubmit: bool = True
    rubric: list[dict] = []


@router.post("/courses/{course_id}/assignments", status_code=201)
def create_assignment(course_id: uuid.UUID, body: AssignmentIn, ctx: Ctx = access("lms.assignments", "lms.assignment.create")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    if body.rubric and sum(int(r.get("max", 0)) for r in body.rubric) != body.max_marks:
        raise Unprocessable("Rubric maxima must total max_marks", code="rubric_invalid")
    a = LmsAssignment(tenant_id=ctx.tenant_id, course_id=c.id, title=clean_plain(body.title),
                      instructions=clean_rich(body.instructions) if body.instructions else None, max_marks=body.max_marks,
                      due_at=svc.aware(body.due_at), late_policy=body.late_policy, late_penalty_pct=body.late_penalty_pct,
                      allow_resubmit=body.allow_resubmit, rubric=body.rubric, created_by=ctx.user_id)
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("lms.assignment_created", "lms_assignment", a.id)
    return {"id": str(a.id)}


def _assignment(ctx: Ctx, aid: uuid.UUID) -> tuple[LmsAssignment, LmsCourse]:
    a = ctx.db.get(LmsAssignment, aid)
    if a is None:
        raise NotFound("Assignment not found")
    return a, svc.get_course(ctx, a.course_id)


@router.get("/courses/{course_id}/assignments")
def list_assignments(course_id: uuid.UUID, ctx: Ctx = access("lms.assignments", "lms.assignment.read")):
    c = svc.get_course(ctx, course_id)
    return [{"id": str(a.id), "title": a.title, "instructions": a.instructions, "max_marks": a.max_marks,
             "due_at": a.due_at.isoformat(), "late_policy": a.late_policy, "rubric": a.rubric}
            for a in ctx.db.scalars(select(LmsAssignment).where(LmsAssignment.course_id == c.id).order_by(LmsAssignment.due_at))]


class ExtensionIn(BaseModel):
    student_id: uuid.UUID
    due_at: datetime


@router.post("/assignments/{assignment_id}/extensions", status_code=201)
def extension(assignment_id: uuid.UUID, body: ExtensionIn, ctx: Ctx = access("lms.assignments", "lms.assignment.grade")):
    a, c = _assignment(ctx, assignment_id)
    svc.require_teacher(ctx, c)
    st = get_student(ctx, body.student_id)
    ex = ctx.db.scalar(select(LmsExtension).where(LmsExtension.assignment_id == a.id, LmsExtension.student_id == st.id))
    if ex is None:
        ex = LmsExtension(tenant_id=ctx.tenant_id, assignment_id=a.id, student_id=st.id, due_at=svc.aware(body.due_at))
        ctx.db.add(ex)
    ex.due_at = svc.aware(body.due_at)
    ctx.audit("lms.extension_granted", "lms_assignment", a.id, after={"student_id": str(st.id), "due_at": body.due_at.isoformat()})
    return {"ok": True}


def _current_submission(ctx: Ctx, a: LmsAssignment, st: Student) -> LmsSubmission | None:
    return ctx.db.scalars(select(LmsSubmission).where(LmsSubmission.assignment_id == a.id, LmsSubmission.student_id == st.id)
                          .order_by(LmsSubmission.attempt_no.desc())).first()


class DraftIn(BaseModel):
    text: str | None = Field(default=None, max_length=50000)
    version: int | None = None


def _editable_submission(ctx: Ctx, a: LmsAssignment, st: Student) -> LmsSubmission:
    sub = _current_submission(ctx, a, st)
    if sub is None:
        sub = LmsSubmission(tenant_id=ctx.tenant_id, assignment_id=a.id, student_id=st.id, attempt_no=1)
        ctx.db.add(sub)
        ctx.db.flush()
    elif sub.status == "returned":
        if not a.allow_resubmit:
            raise Conflict("Resubmission not allowed", code="resubmit_not_allowed")
        sub = LmsSubmission(tenant_id=ctx.tenant_id, assignment_id=a.id, student_id=st.id, attempt_no=sub.attempt_no + 1)
        ctx.db.add(sub)
        ctx.db.flush()
    elif sub.status != "draft":
        raise Conflict("Submission already submitted", code="already_submitted")
    return sub


@router.put("/assignments/{assignment_id}/submission")
def save_draft(assignment_id: uuid.UUID, body: DraftIn, ctx: Ctx = access("lms.assignments", "lms.assignment.submit")):
    a, c = _assignment(ctx, assignment_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    sub = _editable_submission(ctx, a, st)
    if body.version is not None and body.version != sub.version:
        raise Conflict("Draft changed elsewhere", code="stale_version", details={"current_version": sub.version})
    sub.text = clean_rich(body.text) if body.text else None
    sub.version += 1
    return {"id": str(sub.id), "status": sub.status, "version": sub.version, "attempt_no": sub.attempt_no}


@router.post("/assignments/{assignment_id}/submission/file")
async def submission_file(assignment_id: uuid.UUID, file: UploadFile = File(...),
                          ctx: Ctx = access("lms.assignments", "lms.assignment.submit")):
    a, c = _assignment(ctx, assignment_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    sub = _editable_submission(ctx, a, st)
    data = await file.read()
    f = accept_upload(ctx.db, ctx.tenant_id, purpose="submission", filename=file.filename, content_type=file.content_type,
                      data=data, owner_type="lms_submission", owner_id=sub.id)
    require_clean(f)
    sub.file_id = f.id
    sub.version += 1
    return {"file_id": str(f.id), "version": sub.version}


@router.post("/assignments/{assignment_id}/submit")
def submit_assignment(assignment_id: uuid.UUID, ctx: Ctx = access("lms.assignments", "lms.assignment.submit")):
    a, c = _assignment(ctx, assignment_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    sub = _current_submission(ctx, a, st)
    if sub is None or sub.status != "draft":
        if sub is not None and sub.status in ("submitted", "late", "resubmitted"):
            return {"id": str(sub.id), "status": sub.status, "duplicate": True}  # idempotent re-submit
        raise Conflict("Nothing to submit", code="no_draft")
    if not (sub.text or sub.file_id):
        raise Unprocessable("Submission is empty", code="submission_empty")
    ex = ctx.db.scalar(select(LmsExtension).where(LmsExtension.assignment_id == a.id, LmsExtension.student_id == st.id))
    due = svc.aware(ex.due_at if ex else a.due_at)
    t = svc.now()
    late = t > due
    if late and a.late_policy == "reject":
        raise Conflict("The deadline has passed", code="deadline_passed")
    sub.is_late = late
    sub.status = "late" if late else ("resubmitted" if sub.attempt_no > 1 else "submitted")
    sub.submitted_at = t
    ctx.db.add(LmsSubmissionSnapshot(tenant_id=ctx.tenant_id, submission_id=sub.id, text=sub.text, file_id=sub.file_id,
                                     submitted_at=t))
    return {"id": str(sub.id), "status": sub.status, "late": late}


@router.get("/assignments/{assignment_id}/submissions")
def submissions(assignment_id: uuid.UUID, ctx: Ctx = access("lms.assignments", "lms.assignment.grade")):
    a, c = _assignment(ctx, assignment_id)
    svc.require_teacher(ctx, c)
    rows = ctx.db.execute(select(LmsSubmission, Student).join(Student, Student.id == LmsSubmission.student_id)
                          .where(LmsSubmission.assignment_id == a.id, LmsSubmission.status != "draft")
                          .order_by(Student.admission_no, LmsSubmission.attempt_no)).all()
    return [{"id": str(s.id), "student_id": str(s.student_id), "student": st.full_name, "admission_no": st.admission_no,
             "attempt_no": s.attempt_no, "status": s.status, "feedback": s.feedback,
             "is_late": s.is_late, "marks": s.marks, "version": s.version, "text": s.text,
             "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None}
            for s, st in rows]


@router.get("/assignments/{assignment_id}/my-submission")
def my_submission(assignment_id: uuid.UUID, ctx: Ctx = access("lms.assignments", "lms.assignment.read")):
    a, c = _assignment(ctx, assignment_id)
    st = svc.learner(ctx)
    sub = _current_submission(ctx, a, st)
    if sub is None:
        return {"status": "not_started"}
    g = ctx.db.scalar(select(LmsGrade).where(LmsGrade.item_type == "assignment", LmsGrade.item_id == a.id,
                                             LmsGrade.student_id == st.id))
    return {"id": str(sub.id), "status": sub.status, "version": sub.version, "attempt_no": sub.attempt_no, "text": sub.text,
            "marks": g.score if g and g.published else None, "feedback": sub.feedback if g and g.published else None}


class GradeIn(BaseModel):
    marks: int = Field(ge=0)
    rubric_scores: dict | None = None
    feedback: str | None = Field(default=None, max_length=5000)
    version: int


def _upsert_grade(ctx: Ctx, course_id, student_id, item_type, item_id, score, max_score):
    g = ctx.db.scalar(select(LmsGrade).where(LmsGrade.item_type == item_type, LmsGrade.item_id == item_id,
                                             LmsGrade.student_id == student_id))
    if g is None:
        g = LmsGrade(tenant_id=ctx.tenant_id, course_id=course_id, student_id=student_id, item_type=item_type,
                     item_id=item_id, score=score, max_score=max_score)
        ctx.db.add(g)
    else:
        g.score, g.max_score = score, max_score
        g.published, g.published_at = False, None  # regrade must be republished
    return g


@router.post("/submissions/{submission_id}/grade")
def grade_submission(submission_id: uuid.UUID, body: GradeIn, ctx: Ctx = access("lms.assignments", "lms.assignment.grade")):
    sub = ctx.db.get(LmsSubmission, submission_id, with_for_update=True)
    if sub is None:
        raise NotFound("Submission not found")
    a, c = _assignment(ctx, sub.assignment_id)
    svc.require_teacher(ctx, c)
    if sub.version != body.version:
        raise Conflict("Another grader changed this submission", code="stale_version", details={"current_version": sub.version})
    if sub.status not in ("submitted", "late", "resubmitted", "graded"):
        raise Conflict("Submission is not ready for grading", code="invalid_transition")
    if body.marks > a.max_marks:
        raise Unprocessable("Marks exceed maximum", code="marks_exceed_max")
    if body.rubric_scores and a.rubric:
        maxima = {r["criterion"]: int(r["max"]) for r in a.rubric}
        if set(body.rubric_scores) != set(maxima) or any(int(v) > maxima[k] for k, v in body.rubric_scores.items()):
            raise Unprocessable("Rubric scores invalid", code="rubric_invalid")
        if sum(int(v) for v in body.rubric_scores.values()) != body.marks:
            raise Unprocessable("Rubric total must equal marks", code="rubric_invalid")
    final = body.marks
    if sub.is_late and a.late_policy == "penalty":
        final = body.marks - (body.marks * a.late_penalty_pct + 50) // 100
    before = sub.marks
    sub.marks, sub.rubric_scores, sub.feedback = final, body.rubric_scores, clean_plain(body.feedback) if body.feedback else None
    sub.status, sub.graded_by = "graded", ctx.user_id
    sub.version += 1
    _upsert_grade(ctx, c.id, sub.student_id, "assignment", a.id, final, a.max_marks)
    ctx.audit("lms.submission_graded", "lms_submission", sub.id, before={"marks": before}, after={"marks": final})
    return {"marks": final, "version": sub.version, "late_penalty_applied": final != body.marks}


@router.post("/submissions/{submission_id}/return")
def return_submission(submission_id: uuid.UUID, ctx: Ctx = access("lms.assignments", "lms.assignment.grade")):
    sub = ctx.db.get(LmsSubmission, submission_id)
    if sub is None:
        raise NotFound("Submission not found")
    a, c = _assignment(ctx, sub.assignment_id)
    svc.require_teacher(ctx, c)
    sub.status = "returned"
    sub.version += 1
    return {"status": "returned"}


# ---------------- quizzes ----------------

class QuestionIn(BaseModel):
    question_key: str = Field(pattern=r"^[a-z0-9_-]{1,60}$")
    kind: str = Field(pattern=r"^(mcq|multi|truefalse|short|numeric|essay)$")
    prompt: str = Field(min_length=1, max_length=5000)
    options: list[str] = []
    answer: dict = {}
    marks: int = Field(default=1, ge=1, le=100)
    tags: list[str] = []
    difficulty: str | None = Field(default=None, pattern=r"^(easy|medium|hard)$")
    outcome: str | None = Field(default=None, max_length=60)


@router.post("/courses/{course_id}/questions", status_code=201)
def add_question(course_id: uuid.UUID, body: QuestionIn, ctx: Ctx = access("lms.quiz", "lms.quiz.create")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    if body.kind in ("mcq", "multi") and len(body.options) < 2:
        raise Unprocessable("Choice questions need options", code="options_required")
    n = (ctx.db.scalar(select(func.max(LmsQuestion.version_no)).where(LmsQuestion.course_id == c.id,
                                                                      LmsQuestion.question_key == body.question_key)) or 0) + 1
    q = LmsQuestion(tenant_id=ctx.tenant_id, course_id=c.id, question_key=body.question_key, version_no=n, kind=body.kind,
                    prompt=clean_rich(body.prompt), options=[clean_plain(o) for o in body.options], answer=body.answer,
                    marks=body.marks, tags=body.tags, difficulty=body.difficulty, outcome=body.outcome)
    ctx.db.add(q)
    ctx.db.flush()
    return {"id": str(q.id), "version_no": n}


@router.get("/courses/{course_id}/questions")
def list_questions(course_id: uuid.UUID, ctx: Ctx = access("lms.quiz", "lms.quiz.create")):
    """Question bank for the quiz builder: the latest version of each question key (teachers only; includes the key)."""
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    latest: dict[str, LmsQuestion] = {}
    for q in ctx.db.scalars(select(LmsQuestion).where(LmsQuestion.course_id == c.id).order_by(LmsQuestion.version_no)):
        latest[q.question_key] = q
    return [{"id": str(q.id), "question_key": q.question_key, "version_no": q.version_no, "kind": q.kind, "prompt": q.prompt,
             "options": q.options, "answer": q.answer, "marks": q.marks, "difficulty": q.difficulty}
            for q in sorted(latest.values(), key=lambda x: x.question_key)]


class QuizIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    question_keys: list[str] = Field(min_length=1, max_length=200)
    time_limit_s: int = Field(default=900, ge=30, le=14400)
    attempts_allowed: int = Field(default=1, ge=1, le=10)
    randomize: bool = True
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    answers_release_at: datetime | None = None


@router.post("/courses/{course_id}/quizzes", status_code=201)
def create_quiz(course_id: uuid.UUID, body: QuizIn, ctx: Ctx = access("lms.quiz", "lms.quiz.create")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    ids = []
    for key in body.question_keys:
        q = ctx.db.scalars(select(LmsQuestion).where(LmsQuestion.course_id == c.id, LmsQuestion.question_key == key)
                           .order_by(LmsQuestion.version_no.desc())).first()
        if q is None:
            raise Unprocessable(f"Unknown question {key}", code="question_unknown")
        ids.append(str(q.id))  # pinned version
    z = LmsQuiz(tenant_id=ctx.tenant_id, course_id=c.id, title=clean_plain(body.title), question_ids=ids,
                time_limit_s=body.time_limit_s, attempts_allowed=body.attempts_allowed, randomize=body.randomize,
                opens_at=svc.aware(body.opens_at), closes_at=svc.aware(body.closes_at),
                answers_release_at=svc.aware(body.answers_release_at))
    ctx.db.add(z)
    ctx.db.flush()
    return {"id": str(z.id)}


def _quiz(ctx: Ctx, qid: uuid.UUID) -> tuple[LmsQuiz, LmsCourse]:
    z = ctx.db.get(LmsQuiz, qid)
    if z is None:
        raise NotFound("Quiz not found")
    return z, svc.get_course(ctx, z.course_id)


@router.get("/courses/{course_id}/quizzes")
def list_quizzes(course_id: uuid.UUID, ctx: Ctx = access("lms.quiz", "lms.quiz.read")):
    c = svc.get_course(ctx, course_id)
    quizzes = list(ctx.db.scalars(select(LmsQuiz).where(LmsQuiz.course_id == c.id).order_by(LmsQuiz.created_at)))
    mine: dict[uuid.UUID, list[dict]] = {}
    if "student" in ctx.principal.roles:
        st = ctx.db.scalar(select(Student).where(Student.user_id == ctx.user_id))
        if st is not None and quizzes:
            for at in ctx.db.scalars(select(LmsAttempt).where(LmsAttempt.student_id == st.id,
                                                              LmsAttempt.quiz_id.in_([z.id for z in quizzes]))
                                     .order_by(LmsAttempt.attempt_no)):
                mine.setdefault(at.quiz_id, []).append({"id": str(at.id), "attempt_no": at.attempt_no, "status": at.status})
    return [{"id": str(z.id), "title": z.title, "time_limit_s": z.time_limit_s, "attempts_allowed": z.attempts_allowed,
             "questions": len(z.question_ids), "opens_at": z.opens_at.isoformat() if z.opens_at else None,
             "closes_at": z.closes_at.isoformat() if z.closes_at else None, "my_attempts": mine.get(z.id, [])}
            for z in quizzes]


def _questions(ctx: Ctx, ids: list[str]) -> dict[str, LmsQuestion]:
    return {str(q.id): q for q in ctx.db.scalars(select(LmsQuestion).where(LmsQuestion.id.in_([uuid.UUID(i) for i in ids])))}


def _attempt_view(ctx: Ctx, at: LmsAttempt, z: LmsQuiz) -> dict:
    qs = _questions(ctx, at.question_order)
    released = z.answers_release_at is not None and svc.aware(z.answers_release_at) <= svc.now() and at.status != "in_progress"
    items = []
    for qid in at.question_order:
        item = svc.learner_question(qs[qid])
        if released:
            item["answer"] = qs[qid].answer
        items.append(item)
    return {"id": str(at.id), "status": at.status, "attempt_no": at.attempt_no, "version": at.version,
            "deadline_at": at.deadline_at.isoformat(), "server_time": svc.now().isoformat(),
            "remaining_s": max(0, int((svc.aware(at.deadline_at) - svc.now()).total_seconds())),
            "questions": items, "draft_answers": at.draft_answers, "answers_released": released}


@router.post("/quizzes/{quiz_id}/attempts", status_code=201)
def start_attempt(quiz_id: uuid.UUID, ctx: Ctx = access("lms.quiz", "lms.quiz.attempt")):
    z, c = _quiz(ctx, quiz_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    t = svc.now()
    if z.opens_at and svc.aware(z.opens_at) > t:
        raise Conflict("Quiz is not open yet", code="quiz_not_open")
    if z.closes_at and svc.aware(z.closes_at) <= t:
        raise Conflict("Quiz has closed", code="quiz_closed")
    open_at = ctx.db.scalar(select(LmsAttempt).where(LmsAttempt.quiz_id == z.id, LmsAttempt.student_id == st.id,
                                                     LmsAttempt.status == "in_progress"))
    if open_at is not None:
        return _attempt_view(ctx, open_at, z)  # resume after network loss
    used = ctx.db.scalar(select(func.count()).select_from(LmsAttempt).where(LmsAttempt.quiz_id == z.id,
                                                                            LmsAttempt.student_id == st.id))
    if used >= z.attempts_allowed:
        raise Conflict("No attempts remaining", code="attempts_exhausted")
    acc = ctx.db.scalar(select(LmsAccommodation).where(LmsAccommodation.student_id == st.id))
    limit = z.time_limit_s * (100 + (acc.extra_time_pct if acc else 0)) // 100
    deadline = t + timedelta(seconds=limit)
    if z.closes_at and svc.aware(z.closes_at) < deadline and not acc:
        deadline = svc.aware(z.closes_at)
    order = svc.question_order(f"{z.id}:{st.id}:{used + 1}", z.question_ids, z.randomize)
    at = LmsAttempt(tenant_id=ctx.tenant_id, quiz_id=z.id, student_id=st.id, attempt_no=used + 1, started_at=t,
                    deadline_at=deadline, question_order=order,
                    max_score=sum(q.marks for q in _questions(ctx, order).values()))
    ctx.db.add(at)
    ctx.db.flush()
    return _attempt_view(ctx, at, z)


def _own_attempt(ctx: Ctx, attempt_id: uuid.UUID, lock: bool = False) -> tuple[LmsAttempt, LmsQuiz, Student]:
    st = svc.learner(ctx)
    at = ctx.db.get(LmsAttempt, attempt_id, with_for_update=lock)
    if at is None or at.student_id != st.id:
        raise NotFound("Attempt not found")
    z, _ = _quiz(ctx, at.quiz_id)
    return at, z, st


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: uuid.UUID, ctx: Ctx = access("lms.quiz", "lms.quiz.attempt")):
    at, z, _ = _own_attempt(ctx, attempt_id)
    out = _attempt_view(ctx, at, z)
    g = ctx.db.scalar(select(LmsGrade).where(LmsGrade.item_type == "quiz", LmsGrade.item_id == at.id))
    out["score"] = g.score if g and g.published else None
    return out


class AutosaveIn(BaseModel):
    answers: dict
    version: int


@router.put("/attempts/{attempt_id}/autosave")
def autosave(attempt_id: uuid.UUID, body: AutosaveIn, ctx: Ctx = access("lms.quiz", "lms.quiz.attempt")):
    at, z, _ = _own_attempt(ctx, attempt_id, lock=True)
    if at.status != "in_progress":
        raise Conflict("Attempt already submitted", code="attempt_submitted")
    if svc.now() > svc.aware(at.deadline_at) + timedelta(seconds=SUBMIT_GRACE_S):
        raise Conflict("Time is up", code="attempt_expired")
    if body.version != at.version:
        raise Conflict("Answers were saved from another tab", code="stale_version", details={"current_version": at.version})
    allowed = set(at.question_order)
    at.draft_answers = {k: v for k, v in body.answers.items() if k in allowed}
    at.version += 1
    return {"version": at.version, "saved_at": svc.now().isoformat()}


class SubmitIn(BaseModel):
    answers: dict | None = None
    version: int


def _finalise(ctx: Ctx, at: LmsAttempt, z: LmsQuiz, answers: dict, late_by: int) -> dict:
    qs = _questions(ctx, at.question_order)
    total, manual = 0, False
    for qid in at.question_order:
        s = svc.score_question(qs[qid], answers.get(qid))
        if s is None:
            manual = True
        else:
            total += s
    t = svc.now()
    at.status = "submitted" if manual else "graded"
    at.submitted_at, at.auto_score = t, total
    at.version += 1
    ctx.db.add(LmsAttemptAnswer(tenant_id=ctx.tenant_id, attempt_id=at.id, answers=answers, submitted_at=t, late_by_s=late_by))
    c = ctx.db.get(LmsCourse, z.course_id)
    if not manual:
        _upsert_grade(ctx, c.id, at.student_id, "quiz", at.id, total, at.max_score)
    return {"status": at.status, "needs_manual_grading": manual}


@router.post("/attempts/{attempt_id}/submit")
def submit_attempt(attempt_id: uuid.UUID, body: SubmitIn, ctx: Ctx = access("lms.quiz", "lms.quiz.attempt")):
    at, z, _ = _own_attempt(ctx, attempt_id, lock=True)
    if at.status != "in_progress":
        return {"status": at.status, "duplicate": True}  # submitted answers are immutable
    if body.version != at.version:
        raise Conflict("Answers changed in another tab", code="stale_version", details={"current_version": at.version})
    t = svc.now()
    deadline = svc.aware(at.deadline_at)
    late_by = max(0, int((t - deadline).total_seconds()))
    allowed = set(at.question_order)
    if late_by > SUBMIT_GRACE_S:
        answers = dict(at.draft_answers)  # server clock: only answers autosaved before the deadline count
    else:
        answers = {k: v for k, v in (body.answers if body.answers is not None else at.draft_answers).items() if k in allowed}
    out = _finalise(ctx, at, z, answers, late_by)
    out["late_by_s"] = late_by
    return out


@router.get("/quizzes/{quiz_id}/attempts")
def quiz_attempts(quiz_id: uuid.UUID, ctx: Ctx = access("lms.quiz", "lms.quiz.grade")):
    z, c = _quiz(ctx, quiz_id)
    svc.require_teacher(ctx, c)
    out = []
    attempts = list(ctx.db.scalars(select(LmsAttempt).where(LmsAttempt.quiz_id == z.id).order_by(LmsAttempt.created_at)))
    sts = {st.id: st for st in ctx.db.scalars(select(Student).where(Student.id.in_({a.student_id for a in attempts})))}
    for at in attempts:
        ans = ctx.db.scalar(select(LmsAttemptAnswer).where(LmsAttemptAnswer.attempt_id == at.id))
        st = sts.get(at.student_id)
        out.append({"id": str(at.id), "student_id": str(at.student_id), "student": st.full_name if st else None,
                    "admission_no": st.admission_no if st else None, "attempt_no": at.attempt_no,
                    "status": at.status, "auto_score": at.auto_score,
                    "manual_score": at.manual_score, "max_score": at.max_score, "answers": ans.answers if ans else None})
    return out


class ManualIn(BaseModel):
    manual_score: int = Field(ge=0)


@router.post("/attempts/{attempt_id}/grade")
def grade_attempt(attempt_id: uuid.UUID, body: ManualIn, ctx: Ctx = access("lms.quiz", "lms.quiz.grade")):
    at = ctx.db.get(LmsAttempt, attempt_id, with_for_update=True)
    if at is None:
        raise NotFound("Attempt not found")
    z, c = _quiz(ctx, at.quiz_id)
    svc.require_teacher(ctx, c)
    if at.status not in ("submitted", "graded"):
        raise Conflict("Attempt not submitted", code="invalid_transition")
    if (at.auto_score or 0) + body.manual_score > at.max_score:
        raise Unprocessable("Score exceeds maximum", code="marks_exceed_max")
    at.manual_score, at.status = body.manual_score, "graded"
    _upsert_grade(ctx, c.id, at.student_id, "quiz", at.id, (at.auto_score or 0) + body.manual_score, at.max_score)
    ctx.audit("lms.attempt_graded", "lms_attempt", at.id, after={"manual_score": body.manual_score})
    return {"score": (at.auto_score or 0) + body.manual_score}


class AccommodationIn(BaseModel):
    student_id: uuid.UUID
    extra_time_pct: int = Field(ge=0, le=200)


@router.put("/accommodations")
def set_accommodation(body: AccommodationIn, ctx: Ctx = access("lms.quiz", "lms.course.administer")):
    st = get_student(ctx, body.student_id)
    a = ctx.db.scalar(select(LmsAccommodation).where(LmsAccommodation.student_id == st.id))
    if a is None:
        a = LmsAccommodation(tenant_id=ctx.tenant_id, student_id=st.id)
        ctx.db.add(a)
    a.extra_time_pct = body.extra_time_pct
    ctx.audit("lms.accommodation_set", "student", st.id, after={"extra_time_pct": body.extra_time_pct})
    return {"ok": True}


# ---------------- gradebook, publish, sync, certificate ----------------

def _weighted(c: LmsCourse, grades: list[LmsGrade]) -> int | None:
    """Weighted percentage x100 by category; categories without grades are excluded and weights renormalised."""
    cats: dict[str, list[LmsGrade]] = {}
    for g in grades:
        cats.setdefault(g.item_type, []).append(g)
    weights = {k: int(v) for k, v in (c.category_weights or {}).items() if k in cats}
    wsum = sum(weights.values())
    if not wsum:
        return None
    total = 0
    for cat, w in weights.items():
        score = sum(g.score for g in cats[cat])
        mx = sum(g.max_score for g in cats[cat]) or 1
        total += score * 10000 * w // mx
    return total // wsum


def _item_titles(ctx: Ctx, c: LmsCourse) -> dict:
    """Gradebook item titles: assignment grades key on the assignment, quiz grades on the attempt (titled by its quiz)."""
    titles = {a.id: a.title for a in ctx.db.scalars(select(LmsAssignment).where(LmsAssignment.course_id == c.id))}
    quizzes = {z.id: z.title for z in ctx.db.scalars(select(LmsQuiz).where(LmsQuiz.course_id == c.id))}
    if quizzes:
        for aid, qid, no in ctx.db.execute(select(LmsAttempt.id, LmsAttempt.quiz_id, LmsAttempt.attempt_no)
                                           .where(LmsAttempt.quiz_id.in_(list(quizzes)))):
            titles[aid] = f"{quizzes[qid]} (try {no})" if no > 1 else quizzes[qid]
    return titles


@router.get("/courses/{course_id}/gradebook")
def gradebook(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.gradebook.read")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    rows: dict[uuid.UUID, list[LmsGrade]] = {}
    for g in ctx.db.scalars(select(LmsGrade).where(LmsGrade.course_id == c.id)):
        rows.setdefault(g.student_id, []).append(g)
    titles = _item_titles(ctx, c)
    sts = {st.id: st for st in ctx.db.scalars(select(Student).where(Student.id.in_(list(rows))))} if rows else {}
    out = [{"student_id": str(sid), "name": sts[sid].full_name if sid in sts else None,
            "admission_no": sts[sid].admission_no if sid in sts else None,
            "items": [{"item_type": g.item_type, "item_id": str(g.item_id), "title": titles.get(g.item_id), "score": g.score,
                       "max_score": g.max_score, "published": g.published} for g in gs],
            "weighted_pct_x100": _weighted(c, gs)} for sid, gs in rows.items()]
    return sorted(out, key=lambda r: r["admission_no"] or "")


@router.post("/courses/{course_id}/grades/publish")
def publish_grades(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.gradebook.publish")):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    n = 0
    for g in ctx.db.scalars(select(LmsGrade).where(LmsGrade.course_id == c.id, LmsGrade.published.is_(False))):
        g.published, g.published_at = True, svc.now()
        n += 1
    ctx.audit("lms.grades_published", "lms_course", c.id, after={"count": n})
    return {"published": n}


@router.get("/courses/{course_id}/my-grades")
def my_grades(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.gradebook.read")):
    c = svc.get_course(ctx, course_id)
    st = svc.learner(ctx)
    gs = list(ctx.db.scalars(select(LmsGrade).where(LmsGrade.course_id == c.id, LmsGrade.student_id == st.id,
                                                    LmsGrade.published.is_(True))))
    titles = _item_titles(ctx, c)
    return {"items": [{"item_type": g.item_type, "item_id": str(g.item_id), "title": titles.get(g.item_id), "score": g.score,
                       "max_score": g.max_score} for g in gs], "weighted_pct_x100": _weighted(c, gs)}


@router.post("/courses/{course_id}/grade-sync")
def grade_sync(course_id: uuid.UUID, ctx: Ctx = access("lms.grade_sync", "lms.gradebook.sync")):
    """Idempotent: one sync record per (course, student, grade fingerprint); exams consume the outbox event."""
    c = svc.get_course(ctx, course_id)
    rows: dict[uuid.UUID, list[LmsGrade]] = {}
    for g in ctx.db.scalars(select(LmsGrade).where(LmsGrade.course_id == c.id, LmsGrade.published.is_(True))):
        rows.setdefault(g.student_id, []).append(g)
    created = 0
    for sid, gs in rows.items():
        pct = _weighted(c, gs)
        if pct is None:
            continue
        fp = hashlib.sha256("|".join(sorted(f"{g.item_id}:{g.score}/{g.max_score}" for g in gs)).encode()).hexdigest()[:16]
        key = f"{c.id}:{sid}:{fp}"
        res = ctx.db.execute(insert(LmsGradeSync).values(
            id=uuid.uuid4(), tenant_id=ctx.tenant_id, course_id=c.id, student_id=sid, sync_key=key, percentage_x100=pct,
            status="queued", created_at=svc.now()).on_conflict_do_nothing(index_elements=["tenant_id", "sync_key"])
            .returning(LmsGradeSync.id))
        if res.first() is not None:
            created += 1
            emit(ctx.db, "lms.grade_sync", key, {"course_id": str(c.id), "subject_id": str(c.subject_id) if c.subject_id else None,
                                                 "student_id": str(sid), "percentage_x100": pct,
                                                 "note": "Requires exam controller mapping/approval; never overwrites official marks"})
    ctx.audit("lms.grade_sync", "lms_course", c.id, after={"created": created})
    return {"queued": created, "unchanged": len(rows) - created}


def _completion(ctx: Ctx, c: LmsCourse, st: Student) -> dict:
    lessons = _lessons(ctx, c)
    done = ctx.db.scalar(select(func.count()).select_from(LmsProgress).where(
        LmsProgress.course_id == c.id, LmsProgress.student_id == st.id, LmsProgress.completed.is_(True),
        LmsProgress.lesson_key.in_([le.lesson_key for le in lessons]))) or 0
    gs = list(ctx.db.scalars(select(LmsGrade).where(LmsGrade.course_id == c.id, LmsGrade.student_id == st.id,
                                                    LmsGrade.published.is_(True))))
    pct = _weighted(c, gs)
    lessons_pct = 100 * done // len(lessons) if lessons else 0
    rule = c.completion_rule or {}
    ok = lessons_pct >= int(rule.get("lessons_pct", 100)) and (pct or 0) >= int(rule.get("min_grade_pct", 0)) * 100
    return {"lessons_pct": lessons_pct, "grade_pct_x100": pct, "complete": ok}


@router.post("/courses/{course_id}/certificate", status_code=202)
def request_certificate(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    st = svc.learner(ctx)
    enr = svc.learner_enrollment(ctx, c, st)
    comp = _completion(ctx, c, st)
    if not comp["complete"]:
        raise Conflict("Completion criteria not met", code="not_complete", details=comp)
    existing = ctx.db.scalar(select(LmsCertificate).where(LmsCertificate.course_id == c.id, LmsCertificate.student_id == st.id))
    if existing:
        return {"status": existing.status, "duplicate": True}
    cert = LmsCertificate(tenant_id=ctx.tenant_id, course_id=c.id, student_id=st.id)
    ctx.db.add(cert)
    enr.status, enr.completed_at = "completed", svc.now()
    ctx.db.flush()
    emit(ctx.db, "documents.issue_requested", f"lms-cert:{c.id}:{st.id}",
         {"doc_type": "course_certificate", "subject_type": "student", "subject_id": str(st.id),
          "source_key": f"lms-cert:{c.id}:{st.id}",
          "data": {"course_code": c.code, "course_title": c.title, "grade_pct_x100": comp["grade_pct_x100"]}})
    return {"status": "requested"}


@router.get("/guardian/students/{student_id}/summary")
def guardian_summary(student_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.gradebook.read")):
    """Authorised progress summary only (no answers, no feedback); adult privacy enforced via student scope."""
    st = get_student(ctx, student_id)
    out = []
    for e, c in ctx.db.execute(select(LmsEnrollment, LmsCourse).join(LmsCourse, LmsCourse.id == LmsEnrollment.course_id)
                               .where(LmsEnrollment.student_id == st.id, LmsCourse.status == "published")):
        comp = _completion(ctx, c, st)
        out.append({"course": c.title, "lessons_pct": comp["lessons_pct"], "published_grade_pct_x100": comp["grade_pct_x100"],
                    "status": e.status})
    return {"student_id": str(st.id), "courses": out,
            "note": "Observed activity and published grades only; not an assessment of learning."}


# ---------------- discussions ----------------

class PostIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    parent_id: uuid.UUID | None = None


@router.get("/courses/{course_id}/discussions")
def discussions(course_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.discussion.read")):
    c = svc.get_course(ctx, course_id)
    teacher = svc.is_teacher(ctx, c)
    stmt = select(LmsDiscussion).where(LmsDiscussion.course_id == c.id).order_by(LmsDiscussion.created_at)
    if not teacher:
        stmt = stmt.where(LmsDiscussion.status != "hidden")
    return [{"id": str(d.id), "parent_id": str(d.parent_id) if d.parent_id else None, "body": d.body, "status": d.status,
             "mine": d.author_user_id == ctx.user_id} for d in ctx.db.scalars(stmt)]


@router.post("/courses/{course_id}/discussions", status_code=201)
def post_discussion(course_id: uuid.UUID, body: PostIn, ctx: Ctx = access(CORE, "lms.discussion.post")):
    c = svc.get_course(ctx, course_id)
    if "guardian" in ctx.principal.roles:
        raise Forbidden("Guardians cannot post in class discussions", code="not_participant")
    d = LmsDiscussion(tenant_id=ctx.tenant_id, course_id=c.id, parent_id=body.parent_id, author_user_id=ctx.user_id,
                      body=clean_rich(body.body))
    ctx.db.add(d)
    ctx.db.flush()
    return {"id": str(d.id)}


@router.post("/discussions/{post_id}/report")
def report_post(post_id: uuid.UUID, ctx: Ctx = access(CORE, "lms.discussion.read")):
    d = ctx.db.get(LmsDiscussion, post_id)
    if d is None:
        raise NotFound("Post not found")
    svc.get_course(ctx, d.course_id)
    if d.status == "visible":
        d.status = "reported"
    return {"status": d.status}


class ModerateIn(BaseModel):
    action: str = Field(pattern=r"^(hide|restore)$")
    reason: str = Field(min_length=3, max_length=500)


@router.post("/discussions/{post_id}/moderate")
def moderate(post_id: uuid.UUID, body: ModerateIn, ctx: Ctx = access(CORE, "lms.discussion.moderate")):
    d = ctx.db.get(LmsDiscussion, post_id)
    if d is None:
        raise NotFound("Post not found")
    c = svc.get_course(ctx, d.course_id)
    svc.require_teacher(ctx, c)
    d.status, d.moderated_by = ("hidden" if body.action == "hide" else "visible"), ctx.user_id
    ctx.audit("lms.discussion_moderated", "lms_discussion", d.id, after={"status": d.status}, reason=body.reason)
    return {"status": d.status}


# ---------------- offline ----------------

class OfflineGrantIn(BaseModel):
    device_id: str = Field(pattern=r"^[A-Za-z0-9_-]{4,80}$")


@router.post("/courses/{course_id}/offline-grants", status_code=201)
def offline_grant(course_id: uuid.UUID, body: OfflineGrantIn, ctx: Ctx = access("lms.offline", "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    st = svc.learner(ctx)
    svc.learner_enrollment(ctx, c, st)
    keys = [le.lesson_key for le in _lessons(ctx, c) if le.offline_allowed]
    g = LmsOfflineGrant(tenant_id=ctx.tenant_id, course_id=c.id, student_id=st.id, device_id=body.device_id, lesson_keys=keys,
                        expires_at=svc.now() + timedelta(days=7))
    ctx.db.add(g)
    ctx.db.flush()
    return {"grant_id": str(g.id), "lesson_keys": keys, "expires_at": g.expires_at.isoformat()}


class OfflineEvent(BaseModel):
    op_id: str = Field(max_length=80)
    lesson_key: str = Field(max_length=60)
    position_s: int = Field(ge=0)
    completed: bool = False


class OfflineSyncIn(BaseModel):
    grant_id: uuid.UUID
    events: list[OfflineEvent] = Field(max_length=500)


@router.post("/offline/sync")
def offline_sync(body: OfflineSyncIn, ctx: Ctx = access("lms.offline", "lms.course.read")):
    """Reconnect: re-check grant expiry/revocation, enrollment and feature; server validates every write."""
    st = svc.learner(ctx)
    g = ctx.db.get(LmsOfflineGrant, body.grant_id)
    if g is None or g.student_id != st.id:
        raise NotFound("Offline grant not found")
    if g.revoked_at or svc.aware(g.expires_at) <= svc.now():
        raise Forbidden("Offline access expired or revoked; purge local content", code="offline_grant_invalid",
                        details={"purge": True})
    c = svc.get_course(ctx, g.course_id)
    svc.learner_enrollment(ctx, c, st)
    results = []
    for ev in body.events:
        try:
            r = _apply_progress(ctx, c, st, ProgressIn(lesson_key=ev.lesson_key, position_s=ev.position_s,
                                                       completed=ev.completed, op_id=ev.op_id), kind="offline_sync")
            results.append({"op_id": ev.op_id, "status": "duplicate" if r.get("duplicate") else "applied"})
        except (Conflict, NotFound) as exc:
            results.append({"op_id": ev.op_id, "status": "conflict", "code": exc.code})
    return {"results": results}


@router.post("/offline-grants/{grant_id}/revoke")
def revoke_offline(grant_id: uuid.UUID, ctx: Ctx = access("lms.offline", "lms.course.administer")):
    g = ctx.db.get(LmsOfflineGrant, grant_id)
    if g is None:
        raise NotFound("Grant not found")
    g.revoked_at = svc.now()
    ctx.audit("lms.offline_revoked", "lms_offline_grant", g.id)
    return {"revoked": True}


# ---------------- provider-gated adapters ----------------

class LiveIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    starts_at: datetime
    recording_consent: bool = False


@router.post("/courses/{course_id}/live-sessions", status_code=201)
def live_session(course_id: uuid.UUID, body: LiveIn, ctx: Ctx = access("lms.live", "lms.course.author", live_provider=True)):
    c = svc.get_course(ctx, course_id)
    svc.require_teacher(ctx, c)
    s = LmsLiveSession(tenant_id=ctx.tenant_id, course_id=c.id, title=clean_plain(body.title), starts_at=svc.aware(body.starts_at),
                       recording_consent=body.recording_consent,
                       provider_ref=f"sandbox-meeting-{uuid.uuid4().hex[:8]}")
    ctx.db.add(s)
    ctx.db.flush()
    eff = ctx.feature("lms.live")
    return {"id": str(s.id), "provider_ref": s.provider_ref, "mode": eff.provider_state,
            "label": "SANDBOX meeting link (no live provider)" if eff.provider_state == "sandbox" else "live"}


@router.get("/courses/{course_id}/interop/launch")
def interop_launch(course_id: uuid.UUID, ctx: Ctx = access("lms.interop", "lms.course.read", live_provider=True)):
    svc.get_course(ctx, course_id)
    return {"status": "sandbox", "note": "SCORM/xAPI/LTI capability contract pending validation; no external launch performed"}


@router.get("/courses/{course_id}/virtual-lab/launch")
def virtual_lab(course_id: uuid.UUID, ctx: Ctx = access("lms.virtual_lab", "lms.course.read", live_provider=True)):
    svc.get_course(ctx, course_id)
    return {"status": "sandbox", "note": "Virtual lab simulation adapter pending authorised provider"}


class TutorIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


@router.post("/courses/{course_id}/ai-tutor")
def ai_tutor(course_id: uuid.UUID, body: TutorIn, ctx: Ctx = access("lms.ai_tutor", "lms.course.read")):
    c = svc.get_course(ctx, course_id)
    ctx.require_feature("ai.kokila", live_provider=True)
    titles = [le.title for le in _lessons(ctx, c)]
    return {"answer": "Sandbox tutor: review the lessons " + ", ".join(titles[:3]) + ". Ask your teacher for graded help.",
            "scope": "curriculum-scoped, monitored, not a replacement for educator review", "sandbox": True}
