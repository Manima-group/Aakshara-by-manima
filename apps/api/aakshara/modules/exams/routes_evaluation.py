"""On-screen evaluation of scanned answer scripts (gap build 2026-12-24, D-EVAL-01).

1. The exam controller opens a batch for one paper and one marks component, with its questions and their maximum
   marks (they must add up to the component maximum).
2. Scanned scripts are uploaded one per registered student (PDF or image, malware-scanned). Each gets a random
   script code.
3. Scripts are given to evaluators: staff whose role may evaluate (faculty, HOD). In a blind batch evaluators see
   the script code only, never the student's name or admission number.
4. Evaluators mark question by question; the total is worked out on the server and cannot exceed any maximum.
5. Release writes every total into marks entry for that component. It needs marks entry to be open, every script
   evaluated, and someone who did not evaluate any script in the batch (second person).
"""
from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import StoredFile
from ...core.storage import storage
from ...core.text import clean_plain
from ...core.uploads import accept_upload, require_clean
from ...registry.permissions import ROLE_PERMISSIONS
from ..academics.models import Subject
from ..identity.models import User
from ..students.models import Student
from ..tenancy.models import Membership
from .models import AnswerScript, EvaluationBatch, ExamPaper, ExamRegistration, MarkEntry
from .routes import _rules, _session

router = APIRouter(prefix="/api/v1", tags=["exams-evaluation"])
FD = "exams.digital_evaluation"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class Question(BaseModel):
    no: str = Field(pattern=r"^[0-9]{1,2}[a-z]?$")
    max: int = Field(ge=1, le=200)


class BatchIn(BaseModel):
    subject_id: uuid.UUID
    component: str = Field(min_length=1, max_length=30)
    questions: list[Question] = Field(min_length=1, max_length=60)
    blind: bool = True

    @field_validator("questions")
    @classmethod
    def _unique(cls, v):
        if len({q.no for q in v}) != len(v):
            raise ValueError("question numbers must be unique")
        return v


class AssignIn(BaseModel):
    evaluator_id: uuid.UUID
    script_ids: list[uuid.UUID] | None = Field(default=None, max_length=1000)  # default: every unassigned script
    limit: int | None = Field(default=None, ge=1, le=1000)


class MarksIn(BaseModel):
    marks: dict[str, int | None]
    remarks: str | None = Field(default=None, max_length=1000)
    version: int
    final: bool = True


def _batch(ctx: Ctx, batch_id: uuid.UUID, *, lock: bool = False) -> EvaluationBatch:
    q = select(EvaluationBatch).where(EvaluationBatch.id == batch_id)
    b = ctx.db.scalar(q.with_for_update() if lock else q)
    if b is None:
        raise NotFound("Evaluation batch not found")
    return b


def _code(ctx: Ctx, batch_id: uuid.UUID) -> str:
    for _ in range(20):
        c = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        if not ctx.db.scalar(select(AnswerScript.id).where(AnswerScript.batch_id == batch_id, AnswerScript.code == c)):
            return c
    raise Conflict("Could not make a script code; try again", code="code_exhausted")


def _can_evaluate(db, user_id: uuid.UUID) -> bool:
    m = db.scalar(select(Membership).where(Membership.user_id == user_id, Membership.status == "active"))
    return bool(m) and any("exams.evaluation.evaluate" in ROLE_PERMISSIONS.get(r, ()) for r in m.roles)


def _batch_out(ctx: Ctx, b: EvaluationBatch) -> dict:
    sub = ctx.db.get(Subject, b.subject_id)
    counts = dict(ctx.db.execute(select(AnswerScript.status, func.count()).where(AnswerScript.batch_id == b.id)
                                 .group_by(AnswerScript.status)).all())
    return {"id": str(b.id), "session_id": str(b.session_id), "subject_id": str(b.subject_id),
            "subject": sub.name if sub else None, "component": b.component, "questions": b.questions,
            "max_total": sum(q["max"] for q in b.questions), "blind": b.blind, "status": b.status,
            "released_at": b.released_at.isoformat() if b.released_at else None,
            "scripts": sum(counts.values()), "uploaded": counts.get("uploaded", 0),
            "assigned": counts.get("assigned", 0), "evaluated": counts.get("evaluated", 0),
            "released": counts.get("released", 0)}


def _script_out(ctx: Ctx, s: AnswerScript, b: EvaluationBatch, *, reveal: bool) -> dict:
    out = {"id": str(s.id), "code": s.code, "status": s.status, "marks": s.marks, "total": s.total,
           "remarks": s.remarks, "pages": s.pages, "version": s.version,
           "evaluated_at": s.evaluated_at.isoformat() if s.evaluated_at else None}
    if reveal:
        st = ctx.db.get(Student, s.student_id)
        ev = ctx.db.get(User, s.evaluator_id) if s.evaluator_id else None
        out.update({"student_id": str(s.student_id), "student": st.full_name if st else None,
                    "admission_no": st.admission_no if st else None,
                    "evaluator_id": str(s.evaluator_id) if s.evaluator_id else None,
                    "evaluator": ev.full_name if ev else None})
    elif not b.blind:
        st = ctx.db.get(Student, s.student_id)
        out.update({"student": st.full_name if st else None, "admission_no": st.admission_no if st else None})
    return out


# ------------------------------------------------------------------------------------------ controller side
@router.get("/exams/sessions/{session_id}/evaluation-batches")
def list_batches(session_id: uuid.UUID, ctx: Ctx = access(FD, "exams.evaluation.read")):
    s = _session(ctx, session_id)
    rows = ctx.db.scalars(select(EvaluationBatch).where(EvaluationBatch.session_id == s.id)
                          .order_by(EvaluationBatch.created_at))
    return {"items": [_batch_out(ctx, b) for b in rows], "session_status": s.status,
            "can_administer": ctx.principal.has("exams.evaluation.administer")}


@router.post("/exams/sessions/{session_id}/evaluation-batches", status_code=201)
def open_batch(session_id: uuid.UUID, body: BatchIn, ctx: Ctx = access(FD, "exams.evaluation.administer")):
    s = _session(ctx, session_id)
    if s.status not in ("registration", "marks_entry"):
        raise Conflict("Open evaluation while registration or marks entry is open", code="invalid_state")
    if not ctx.db.scalar(select(ExamPaper.id).where(ExamPaper.session_id == s.id, ExamPaper.subject_id == body.subject_id)):
        raise Unprocessable("This subject has no paper in the session", code="no_paper")
    comps = {c["key"]: int(c["max"]) for c in _rules(ctx, s)["components"]}
    if body.component not in comps:
        raise Unprocessable("Unknown component", code="invalid_component", details=sorted(comps))
    total = sum(q.max for q in body.questions)
    if total != comps[body.component]:
        raise Unprocessable("Question marks must add up to the component maximum", code="questions_total_mismatch",
                            details={"questions_total": total, "component_max": comps[body.component]})
    if ctx.db.scalar(select(EvaluationBatch.id).where(EvaluationBatch.session_id == s.id,
                                                      EvaluationBatch.subject_id == body.subject_id,
                                                      EvaluationBatch.component == body.component)):
        raise Conflict("A batch for this paper and component already exists", code="batch_exists")
    b = EvaluationBatch(tenant_id=ctx.tenant_id, session_id=s.id, subject_id=body.subject_id, component=body.component,
                        questions=[q.model_dump() for q in body.questions], blind=body.blind, created_by=ctx.user_id)
    ctx.db.add(b)
    ctx.db.flush()
    ctx.audit("evaluation.batch_opened", "evaluation_batch", b.id,
              after={"subject_id": str(body.subject_id), "component": body.component, "blind": body.blind})
    return _batch_out(ctx, b)


@router.get("/exams/evaluation-batches/{batch_id}")
def batch_detail(batch_id: uuid.UUID, ctx: Ctx = access(FD, "exams.evaluation.administer")):
    b = _batch(ctx, batch_id)
    scripts = ctx.db.scalars(select(AnswerScript).where(AnswerScript.batch_id == b.id).order_by(AnswerScript.code))
    regs = ctx.db.execute(select(Student.id, Student.admission_no)
                          .join(ExamRegistration, ExamRegistration.student_id == Student.id)
                          .where(ExamRegistration.session_id == b.session_id, ExamRegistration.eligible.is_(True))
                          .order_by(Student.admission_no)).all()
    have = {s.student_id for s in ctx.db.scalars(select(AnswerScript).where(AnswerScript.batch_id == b.id))}
    evaluators = []
    for m, u in ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                               .where(Membership.status == "active")):
        if any("exams.evaluation.evaluate" in ROLE_PERMISSIONS.get(r, ()) for r in m.roles):
            evaluators.append({"id": str(u.id), "name": u.full_name})
    return {"batch": _batch_out(ctx, b), "scripts": [_script_out(ctx, x, b, reveal=True) for x in scripts],
            "missing": [{"student_id": str(i), "admission_no": a} for i, a in regs if i not in have],
            "evaluators": sorted(evaluators, key=lambda e: e["name"])}


@router.post("/exams/evaluation-batches/{batch_id}/scripts", status_code=201)
async def upload_script(batch_id: uuid.UUID, student_id: uuid.UUID = Form(...), pages: int | None = Form(None),
                        file: UploadFile = File(...), ctx: Ctx = access(FD, "exams.evaluation.administer")):
    b = _batch(ctx, batch_id, lock=True)
    if b.status != "open":
        raise Conflict("This batch has been released", code="batch_released")
    reg = ctx.db.scalar(select(ExamRegistration).where(ExamRegistration.session_id == b.session_id,
                                                       ExamRegistration.student_id == student_id))
    if reg is None:
        raise Unprocessable("This student is not registered for the exam", code="not_registered")
    cur = ctx.db.scalar(select(AnswerScript).where(AnswerScript.batch_id == b.id, AnswerScript.student_id == student_id))
    if cur is not None and cur.status in ("evaluated", "released"):
        raise Conflict("This script has already been marked; it cannot be replaced", code="script_marked")
    data = await file.read()
    f = accept_upload(ctx.db, ctx.tenant_id, purpose="answer_script", filename=file.filename,
                      content_type=file.content_type, data=data, owner_type="answer_script", owner_id=b.id)
    require_clean(f)
    if cur is None:
        cur = AnswerScript(tenant_id=ctx.tenant_id, batch_id=b.id, student_id=student_id, code=_code(ctx, b.id),
                           file_id=f.id, pages=pages, created_by=ctx.user_id)
        ctx.db.add(cur)
    else:
        cur.file_id, cur.pages, cur.version = f.id, pages, cur.version + 1
    ctx.db.flush()
    ctx.audit("evaluation.script_uploaded", "answer_script", cur.id, after={"batch_id": str(b.id), "code": cur.code})
    return _script_out(ctx, cur, b, reveal=True)


@router.post("/exams/evaluation-batches/{batch_id}/assign")
def assign(batch_id: uuid.UUID, body: AssignIn, ctx: Ctx = access(FD, "exams.evaluation.administer")):
    b = _batch(ctx, batch_id, lock=True)
    if b.status != "open":
        raise Conflict("This batch has been released", code="batch_released")
    if not _can_evaluate(ctx.db, body.evaluator_id):
        raise Unprocessable("This person cannot evaluate scripts", code="not_an_evaluator")
    q = select(AnswerScript).where(AnswerScript.batch_id == b.id)
    if body.script_ids:
        q = q.where(AnswerScript.id.in_(body.script_ids), AnswerScript.status.in_(("uploaded", "assigned")))
    else:
        q = q.where(AnswerScript.status == "uploaded")
    rows = list(ctx.db.scalars(q.order_by(AnswerScript.code).limit(body.limit or 1000)))
    for s in rows:
        s.evaluator_id, s.status, s.version = body.evaluator_id, "assigned", s.version + 1
    ctx.audit("evaluation.assigned", "evaluation_batch", b.id,
              after={"evaluator_id": str(body.evaluator_id), "count": len(rows)})
    return {"assigned": len(rows), "batch": _batch_out(ctx, b)}


@router.post("/exams/evaluation-batches/{batch_id}/release")
def release(batch_id: uuid.UUID, ctx: Ctx = access(FD, "exams.evaluation.administer")):
    b = _batch(ctx, batch_id, lock=True)
    if b.status != "open":
        raise Conflict("Already released", code="batch_released")
    s = _session(ctx, b.session_id)
    if s.status != "marks_entry":
        raise Conflict("Marks entry is not open for this session", code="marks_entry_closed")
    scripts = list(ctx.db.scalars(select(AnswerScript).where(AnswerScript.batch_id == b.id)))
    if not scripts:
        raise Conflict("No scripts in this batch", code="batch_empty")
    pending = [x.code for x in scripts if x.status != "evaluated"]
    if pending:
        raise Conflict("Some scripts are not marked yet", code="scripts_pending", details={"codes": pending[:50]})
    if ctx.user_id in {x.evaluator_id for x in scripts}:
        raise Forbidden("Someone who did not mark scripts in this batch must release it", code="second_person_required")
    max_c = sum(q["max"] for q in b.questions)
    written = 0
    for x in scripts:
        total = min(int(x.total or 0), max_c)
        cur = ctx.db.scalar(select(MarkEntry).where(MarkEntry.session_id == s.id, MarkEntry.subject_id == b.subject_id,
                                                    MarkEntry.student_id == x.student_id,
                                                    MarkEntry.component == b.component).with_for_update())
        if cur is None:
            ctx.db.add(MarkEntry(tenant_id=ctx.tenant_id, session_id=s.id, subject_id=b.subject_id,
                                 student_id=x.student_id, component=b.component, marks=total, code=None,
                                 entered_by=x.evaluator_id, version=1, created_by=ctx.user_id))
        else:
            ctx.db.execute(update(MarkEntry).where(MarkEntry.id == cur.id).values(
                marks=total, code=None, entered_by=x.evaluator_id, version=MarkEntry.version + 1))
        x.status, x.version = "released", x.version + 1
        written += 1
    b.status, b.released_by, b.released_at = "released", ctx.user_id, datetime.now(UTC)
    ctx.audit("evaluation.released", "evaluation_batch", b.id, after={"marks_written": written})
    return {"marks_written": written, "batch": _batch_out(ctx, b)}


# ------------------------------------------------------------------------------------------- evaluator side
@router.get("/exams/my-scripts")
def my_scripts(ctx: Ctx = access(FD, "exams.evaluation.evaluate")):
    rows = ctx.db.execute(select(AnswerScript, EvaluationBatch).join(EvaluationBatch, EvaluationBatch.id == AnswerScript.batch_id)
                          .where(AnswerScript.evaluator_id == ctx.user_id, EvaluationBatch.status == "open")
                          .order_by(EvaluationBatch.created_at, AnswerScript.code)).all()
    batches: dict = {}
    for sc, b in rows:
        if b.id not in batches:
            batches[b.id] = {**_batch_out(ctx, b), "my_scripts": []}
        batches[b.id]["my_scripts"].append(_script_out(ctx, sc, b, reveal=False))
    return {"items": list(batches.values())}


def _mine(ctx: Ctx, script_id: uuid.UUID) -> tuple[AnswerScript, EvaluationBatch]:
    sc = ctx.db.get(AnswerScript, script_id)
    if sc is None or sc.evaluator_id != ctx.user_id:
        raise NotFound("Script not found")
    return sc, ctx.db.get(EvaluationBatch, sc.batch_id)


@router.get("/exams/my-scripts/{script_id}/file")
def script_file(script_id: uuid.UUID, ctx: Ctx = access(FD, "exams.evaluation.evaluate")):
    sc, b = _mine(ctx, script_id)
    if b.status != "open":
        raise Conflict("This batch has been released", code="batch_released")
    f = ctx.db.get(StoredFile, sc.file_id)
    require_clean(f)
    ctx.audit("evaluation.script_viewed", "answer_script", sc.id)
    return {"url": storage().signed_url(f.object_key, 300, f"script-{sc.code}", f.content_type),
            "content_type": f.content_type, "expires_in": 300}


@router.put("/exams/my-scripts/{script_id}")
def mark_script(script_id: uuid.UUID, body: MarksIn, ctx: Ctx = access(FD, "exams.evaluation.evaluate")):
    sc, b = _mine(ctx, script_id)
    if b.status != "open" or sc.status == "released":
        raise Conflict("This batch has been released", code="batch_released")
    if body.version != sc.version:
        raise Conflict("This script changed since you opened it", code="version_conflict",
                       details={"current_version": sc.version})
    maxes = {q["no"]: q["max"] for q in b.questions}
    unknown = sorted(set(body.marks) - set(maxes))
    if unknown:
        raise Unprocessable("Unknown question numbers", code="invalid_question", details=unknown)
    over = [{"no": k, "max": maxes[k]} for k, v in body.marks.items() if v is not None and not 0 <= v <= maxes[k]]
    if over:
        raise Unprocessable("Marks are outside the question maximum", code="marks_exceed_max", details=over)
    missing = sorted(set(maxes) - set(body.marks))
    if body.final and missing:
        raise Unprocessable("Give marks (or leave blank for not attempted) for every question",
                            code="questions_missing", details=missing)
    sc.marks = {k: body.marks.get(k) for k in maxes if k in body.marks}
    sc.total = sum(v for v in sc.marks.values() if v is not None)
    sc.remarks = clean_plain(body.remarks) if body.remarks else None
    if body.final:
        sc.status, sc.evaluated_at = "evaluated", datetime.now(UTC)
    sc.version += 1
    ctx.db.flush()
    ctx.audit("evaluation.marked", "answer_script", sc.id, after={"total": sc.total, "final": body.final})
    return _script_out(ctx, sc, b, reveal=False)
