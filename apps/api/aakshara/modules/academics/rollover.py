"""Academic-year rollover (V4-07): preview -> exceptions -> approval -> idempotent execute.

Sections are copied into the next (draft) year; no financial postings are created here.  Outcomes per student:
promoted | retained | withdrawn | completed | backlog (college: promoted carrying backlogs).
"""
from __future__ import annotations

import re
import uuid

from sqlalchemy import select

from ...core.errors import Conflict, Unprocessable
from ..students.models import Student, StudentEvent
from .models import AcademicYear, Enrollment, Grade, Program, Section
from .ops_models import RolloverRun


def student_balance(db, student_id):
    from ..finance.service import student_balance as sb

    return sb(db, student_id)

OUTCOMES = {"promoted", "retained", "withdrawn", "completed", "backlog"}


def _suffix(name: str) -> str:
    m = re.search(r"-([A-Z0-9]+)$", name)
    return m.group(1) if m else ""


def _ensure_section(db, tenant_id, to_year: AcademicYear, like: Section, *, grade_id=None, program_id=None,
                    semester=None, name=None) -> Section:
    grade_id = grade_id if grade_id is not None else like.grade_id
    program_id = program_id if program_id is not None else like.program_id
    semester = semester if semester is not None else like.semester
    name = name or like.name
    q = select(Section).where(Section.academic_year_id == to_year.id, Section.campus_id == like.campus_id,
                              Section.name == name)
    q = q.where(Section.grade_id == grade_id) if grade_id else q.where(Section.grade_id.is_(None))
    q = q.where(Section.program_id == program_id) if program_id else q.where(Section.program_id.is_(None))
    s = db.scalar(q)
    if s is None:
        s = Section(tenant_id=tenant_id, academic_year_id=to_year.id, campus_id=like.campus_id, grade_id=grade_id,
                    program_id=program_id, semester=semester, name=name, capacity=like.capacity,
                    class_teacher_user_id=like.class_teacher_user_id)
        db.add(s)
        db.flush()
    return s


def _backlogs(db, student_id) -> int:
    """Failed subjects in the latest published result (exams module), 0 when exams are not in use."""
    try:
        from ..exams.models import ExamSession, ResultVersion
    except Exception:  # pragma: no cover
        return 0
    rv = db.scalar(select(ResultVersion).join(ExamSession, ExamSession.id == ResultVersion.session_id).where(
        ResultVersion.student_id == student_id, ExamSession.status == "published").order_by(ResultVersion.created_at.desc()))
    if rv is None:
        return 0
    return len((rv.data or {}).get("backlogs", []))


def build_preview(db, tenant_id, from_year: AcademicYear, to_year: AcademicYear) -> tuple[dict, dict]:
    if to_year.status not in ("draft",):
        raise Unprocessable("Target year must be a draft year", code="target_not_draft")
    if to_year.start_date <= from_year.start_date:
        raise Unprocessable("Target year must follow the source year", code="target_not_next")
    grades = {g.id: g for g in db.scalars(select(Grade))}
    by_ordinal = {g.ordinal: g for g in grades.values()}
    programs = {p.id: p for p in db.scalars(select(Program))}
    section_map: dict[str, dict] = {}
    sections = list(db.scalars(select(Section).where(Section.academic_year_id == from_year.id).order_by(Section.name)))
    for s in sections:
        same = _ensure_section(db, tenant_id, to_year, s)  # copy for retained students / next intake
        nxt = None
        if s.grade_id and s.grade_id in grades:
            ng = by_ordinal.get(grades[s.grade_id].ordinal + 1)
            if ng is not None:
                name = f"{ng.name}-{_suffix(s.name)}" if _suffix(s.name) else ng.name
                like = db.scalar(select(Section).where(Section.academic_year_id == from_year.id,
                                                       Section.grade_id == ng.id, Section.name == name)) or s
                nxt = _ensure_section(db, tenant_id, to_year, like, grade_id=ng.id, name=name)
        elif s.program_id and s.semester:
            prog = programs.get(s.program_id)
            nsem = s.semester + 2
            if prog and nsem <= prog.semesters:
                name = re.sub(r"Sem \d+", f"Sem {nsem}", s.name) if "Sem" in s.name else f"{s.name} Sem {nsem}"
                nxt = _ensure_section(db, tenant_id, to_year, s, semester=nsem, name=name)
        section_map[str(s.id)] = {"same": str(same.id), "next": str(nxt.id) if nxt else None}
    rows = []
    counts = {k: 0 for k in OUTCOMES}
    enrollments = db.execute(select(Enrollment, Student).join(Student, Student.id == Enrollment.student_id).where(
        Enrollment.academic_year_id == from_year.id,
        Enrollment.status.in_(("active", "promoted", "retained", "completed", "withdrawn")))).all()
    for e, st in enrollments:
        sm = section_map.get(str(e.section_id), {})
        if st.status != "active" or e.status == "withdrawn":
            outcome, target = "withdrawn", None
        else:
            bl = _backlogs(db, st.id)
            if sm.get("next") is None:
                outcome, target = ("completed", None) if bl == 0 else ("retained", sm.get("same"))
            elif bl and e.section_id and _is_school(db, e.section_id):
                outcome, target = "retained", sm.get("same")
            elif bl:
                outcome, target = "backlog", sm.get("next")
            else:
                outcome, target = "promoted", sm.get("next")
        counts[outcome] += 1
        due = student_balance(db, st.id)["due_minor"]
        rows.append({"student_id": str(st.id), "admission_no": st.admission_no, "from_section_id": str(e.section_id),
                     "outcome": outcome, "target_section_id": target, "dues_minor": due})
    # capacity of each target section against the students the preview would place there (V4-07.02.02)
    placed: dict[str, int] = {}
    for r in rows:
        if r["target_section_id"] and r["outcome"] in ("promoted", "backlog", "retained"):
            placed[r["target_section_id"]] = placed.get(r["target_section_id"], 0) + 1
    capacity = []
    for sid, n in sorted(placed.items()):
        sec = db.get(Section, uuid.UUID(sid))
        capacity.append({"section_id": sid, "name": sec.name, "capacity": sec.capacity, "placed": n,
                         "over_capacity": n > sec.capacity})
    dues = [r for r in rows if r["dues_minor"] > 0]
    # Dues stay on the original invoices, which remain payable: rollover never re-raises or copies invoices
    # (V4-07.02.04). A carry-forward journal waits for an approved accounting policy (blocked-on-Manima C13).
    return {"rows": rows, "counts": counts, "capacity": capacity,
            "dues": {"students": len(dues), "total_minor": sum(r["dues_minor"] for r in dues)}}, section_map


def _is_school(db, section_id) -> bool:
    s = db.get(Section, section_id)
    return bool(s and s.grade_id)


def effective_rows(run: RolloverRun) -> list[dict]:
    exc = run.exceptions or {}
    out = []
    for r in run.preview.get("rows", []):
        x = exc.get(r["student_id"])
        if x:
            r = {**r, "outcome": x["outcome"], "target_section_id": x.get("target_section_id", r["target_section_id"]),
                 "exception_reason": x["reason"]}
        out.append(r)
    return out


def execute(db, tenant_id, run: RolloverRun, actor_user_id) -> int:
    """Idempotent: re-running never duplicates enrollments (uq_enrollment_active + existence checks)."""
    if run.status not in ("approved", "executed"):
        raise Conflict("Rollover must be approved before execution", code="rollover_not_approved")
    created = 0
    for r in effective_rows(run):
        sid = uuid.UUID(r["student_id"])
        old = db.scalar(select(Enrollment).where(Enrollment.student_id == sid,
                                                 Enrollment.academic_year_id == run.from_year_id,
                                                 Enrollment.section_id == uuid.UUID(r["from_section_id"])))
        outcome = r["outcome"]
        if old is not None and old.outcome is None:
            old.outcome = outcome
            old.status = {"promoted": "promoted", "backlog": "promoted", "retained": "retained",
                          "completed": "completed", "withdrawn": "withdrawn"}[outcome]
        target = r.get("target_section_id")
        if target and outcome in ("promoted", "backlog", "retained"):
            exists = db.scalar(select(Enrollment.id).where(Enrollment.student_id == sid,
                                                           Enrollment.academic_year_id == run.to_year_id))
            if exists is None:
                db.add(Enrollment(tenant_id=tenant_id, student_id=sid, academic_year_id=run.to_year_id,
                                  section_id=uuid.UUID(target), status="active", source="rollover",
                                  rollover_run_id=run.id, created_by=actor_user_id))
                db.add(StudentEvent(tenant_id=tenant_id, student_id=sid, kind=f"rollover_{outcome}",
                                    detail={"run_id": str(run.id)}, reason=r.get("exception_reason")))
                created += 1
    db.flush()
    run.status = "executed"
    run.executed_count = (run.executed_count or 0) + created
    return created
