"""Discipline incidents (V4-07.04.03). Restricted beyond RBAC, like clinic and counselling records: teachers who teach
the student can report an incident and see the status of their own reports; only the principal reads the detail and
closes it, and never on a report they wrote. Owner/auditor wildcard reads do not open these records (D-DISC-01).
Nothing here is exposed to reports, search or the AI assistant."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import get_student, student_scope
from ...core.text import clean_plain
from .models import DisciplineIncident, Student

router = APIRouter(prefix="/api/v1/discipline", tags=["students-discipline"])
FD = "student.discipline"
Category = Literal["conduct", "bullying", "property", "academic_integrity", "safety", "attendance", "other"]


def _principal_only(ctx: Ctx) -> None:
    if "principal" not in ctx.principal.roles:
        raise Forbidden("Discipline records are restricted to the principal", code="restricted_record")


class IncidentIn(BaseModel):
    student_id: uuid.UUID
    occurred_on: date
    category: Category
    description: str = Field(min_length=10, max_length=4000)


class CloseIn(BaseModel):
    action_taken: str = Field(min_length=5, max_length=2000)
    family_informed: bool


def _summary(i: DisciplineIncident, st: Student) -> dict:
    return {"id": str(i.id), "student_id": str(i.student_id), "full_name": st.full_name, "admission_no": st.admission_no,
            "occurred_on": i.occurred_on.isoformat(), "category": i.category, "status": i.status}


def _detail(i: DisciplineIncident, st: Student) -> dict:
    return {**_summary(i, st), "description": i.description, "action_taken": i.action_taken,
            "family_informed": i.family_informed, "reported_by": str(i.created_by) if i.created_by else None,
            "closed_at": i.closed_at.isoformat() if i.closed_at else None}


@router.post("", status_code=201)
def report(body: IncidentIn, ctx: Ctx = access(FD, "students.discipline.create")):
    st = get_student(ctx, body.student_id)
    if body.occurred_on > institution_today():
        raise Unprocessable("Incident date is in the future", code="invalid_date")
    i = DisciplineIncident(tenant_id=ctx.tenant_id, student_id=st.id, occurred_on=body.occurred_on,
                           category=body.category, description=clean_plain(body.description), created_by=ctx.user_id)
    ctx.db.add(i)
    ctx.db.flush()
    ctx.audit("discipline.reported", "student", st.id, after={"incident": str(i.id), "category": i.category})
    return _summary(i, st)


@router.get("/mine")
def my_reports(ctx: Ctx = access(FD, "students.discipline.create")):
    """The reporter's own reports: status only, never the action taken. can_review tells the screen whether to show
    the principal's register."""
    rows = ctx.db.execute(select(DisciplineIncident, Student).join(Student, Student.id == DisciplineIncident.student_id)
                          .where(DisciplineIncident.created_by == ctx.user_id)
                          .order_by(DisciplineIncident.created_at.desc()).limit(200)).all()
    return {"items": [_summary(i, st) for i, st in rows], "can_review": "principal" in ctx.principal.roles}


@router.get("")
def list_incidents(status: Literal["open", "closed"] | None = None, student_id: uuid.UUID | None = None,
                   ctx: Ctx = access(FD, "students.discipline.read")):
    _principal_only(ctx)
    q = (select(DisciplineIncident, Student).join(Student, Student.id == DisciplineIncident.student_id)
         .where(DisciplineIncident.student_id.in_(student_scope(ctx))))
    if status:
        q = q.where(DisciplineIncident.status == status)
    if student_id:
        q = q.where(DisciplineIncident.student_id == student_id)
    rows = ctx.db.execute(q.order_by(DisciplineIncident.occurred_on.desc()).limit(300)).all()
    ctx.audit("discipline.viewed", "student", student_id, after={"count": len(rows), "status": status})
    return [_detail(i, st) for i, st in rows]


@router.post("/{incident_id}/close")
def close(incident_id: uuid.UUID, body: CloseIn, ctx: Ctx = access(FD, "students.discipline.administer")):
    _principal_only(ctx)
    i = ctx.db.scalar(select(DisciplineIncident).where(DisciplineIncident.id == incident_id,
                                                       DisciplineIncident.student_id.in_(student_scope(ctx)))
                      .with_for_update())
    if i is None:
        raise NotFound("Incident not found")
    if i.created_by == ctx.user_id:
        raise Forbidden("A different person must close an incident you reported", code="separation_of_duties")
    if i.status != "open":
        raise Conflict("Incident already closed", code="invalid_state")
    i.status, i.action_taken, i.family_informed = "closed", clean_plain(body.action_taken), body.family_informed
    i.closed_by, i.closed_at = ctx.user_id, datetime.now(UTC)
    ctx.audit("discipline.closed", "student", i.student_id, after={"incident": str(i.id)})
    st = ctx.db.get(Student, i.student_id)
    return _detail(i, st)
