"""Marks import from CSV (gap build 2026-12-24): one row per student, one column per exam component.

Goes through the same rules as screen entry (enter_marks): marks entry must be open, the teacher must be assigned
to the subject, students must be in their sections and marks cannot exceed the component maximum. Existing marks
are only replaced when overwrite is set, with the version the importer saw, so nobody else's change is lost."""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.csvimport import CsvIn, read_rows, result
from ...core.errors import Conflict, Forbidden
from ..academics.models import Enrollment
from ..students.models import Student
from .models import MarkEntry
from .routes import FE, MarkIn, MarksIn, _can_enter, _rules, _session, enter_marks

router = APIRouter(prefix="/api/v1", tags=["exams-imports"])
CODES = {"AB", "MP", "EX"}


class MarksCsvIn(CsvIn):
    subject_id: uuid.UUID
    overwrite: bool = False
    csv: str = Field(min_length=3, max_length=500_000)


@router.post("/exams/sessions/{session_id}/marks/import")
def import_marks(session_id: uuid.UUID, body: MarksCsvIn, ctx: Ctx = access(FE, "exams.marks.enter")):
    s = _session(ctx, session_id)
    if s.status != "marks_entry":
        raise Conflict("Marks entry is closed", code="marks_entry_closed")
    secs = _can_enter(ctx, s, body.subject_id)
    if not secs:
        raise Forbidden("You are not assigned to this subject", code="not_assigned")
    comps = {c["key"]: int(c["max"]) for c in _rules(ctx, s)["components"]}
    rows = read_rows(body.csv, {"admission_no"})
    roster = {st.admission_no.upper(): st for st in ctx.db.scalars(
        select(Student).join(Enrollment, Enrollment.student_id == Student.id)
        .where(Enrollment.section_id.in_(secs), Enrollment.status == "active"))}
    current = {(m.student_id, m.component): m for m in ctx.db.scalars(select(MarkEntry).where(
        MarkEntry.session_id == s.id, MarkEntry.subject_id == body.subject_id))}
    cols = [c for c in rows[0][1] if c in comps]
    errors, entries, seen, kept = [], [], set(), 0
    if not cols:
        errors.append({"line": 1, "field": "header", "message": f"no component columns; expected one of {sorted(comps)}"})
    for line, r in rows:
        adm = r.get("admission_no", "").strip().upper()
        st = roster.get(adm)
        if st is None:
            errors.append({"line": line, "field": "admission_no", "message": f"'{r.get('admission_no')}' is not in your classes"})
            continue
        if adm in seen:
            errors.append({"line": line, "field": "admission_no", "message": "appears twice in this file"})
            continue
        seen.add(adm)
        for c in cols:
            v = r.get(c, "").strip().upper()
            if not v:
                continue
            marks = code = None
            if v in CODES:
                code = v
            elif v.isdigit():
                marks = int(v)
                if marks > comps[c]:
                    errors.append({"line": line, "field": c, "message": f"{marks} is more than the maximum {comps[c]}"})
                    continue
            else:
                errors.append({"line": line, "field": c, "message": f"'{v}' is not a whole number or AB/MP/EX"})
                continue
            cur = current.get((st.id, c))
            if cur is not None:
                if cur.marks == marks and cur.code == code:
                    kept += 1
                    continue
                if not body.overwrite:
                    errors.append({"line": line, "field": c, "message": "already entered; tick replace to overwrite"})
                    continue
            entries.append(MarkIn(student_id=st.id, component=c, marks=marks, code=code,
                                  version=cur.version if cur is not None else None))
    apply = not body.dry_run and not errors and bool(entries)
    if apply:
        for i in range(0, len(entries), 500):
            enter_marks(session_id, MarksIn(subject_id=body.subject_id, entries=entries[i:i + 500]), ctx)
        ctx.audit("exam.marks_imported", "exam_session", s.id, after={"subject_id": str(body.subject_id), "entries": len(entries)})
    return result(len(rows), errors, apply, entries=len(entries), unchanged=kept, components=cols)
