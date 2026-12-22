"""Clinic and counselling (V4-15). Restricted beyond RBAC: broad roles that hold students.* or *.*.read
(owner, principal, auditor) do not see medical or counselling detail; only the clinic / counsellor role does."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Forbidden
from ...core.outbox import emit
from ...core.scope import get_student, student_scope
from ...core.text import clean_plain
from ..students.models import Student
from .models import Allergy, ClinicVisit, CounsellingNote, MedicationAuthorization

router = APIRouter(prefix="/api/v1/campus/clinic", tags=["campus-clinic"])
HEALTH = "student.health"
COUNSEL = "student.counselling"


def _clinic_only(ctx: Ctx) -> None:
    if "clinic" not in ctx.principal.roles:
        raise Forbidden("Medical records are restricted to clinic staff", code="restricted_record")


def _counsellor_only(ctx: Ctx) -> None:
    if "counsellor" not in ctx.principal.roles:
        raise Forbidden("Counselling notes are restricted to counsellors", code="restricted_record")


class VisitIn(BaseModel):
    student_id: uuid.UUID
    complaint: str = Field(min_length=2, max_length=2000)
    first_aid: str | None = Field(default=None, max_length=2000)
    referral: str | None = Field(default=None, max_length=2000)
    notify_guardian: bool = False
    follow_up_on: date | None = None


class AllergyIn(BaseModel):
    allergen: str = Field(min_length=2, max_length=120)
    severity: str = Field(pattern="^(mild|moderate|severe)$")


class MedicationIn(BaseModel):
    medication: str = Field(min_length=2, max_length=200)
    dosage: str = Field(min_length=1, max_length=200)
    consent_by: str = Field(min_length=2, max_length=200)
    consent_evidence_file_id: uuid.UUID | None = None
    valid_to: date


class NoteIn(BaseModel):
    student_id: uuid.UUID
    note: str = Field(min_length=2, max_length=10000)
    follow_up_on: date | None = None


@router.post("/visits", status_code=201)
def record_visit(body: VisitIn, ctx: Ctx = access(HEALTH, "students.health.create")):
    _clinic_only(ctx)
    s = get_student(ctx, body.student_id)
    v = ClinicVisit(student_id=s.id, complaint=clean_plain(body.complaint),
                    first_aid=clean_plain(body.first_aid) if body.first_aid else None,
                    referral=clean_plain(body.referral) if body.referral else None,
                    guardian_notified=body.notify_guardian, follow_up_on=body.follow_up_on)
    ctx.db.add(v)
    ctx.db.flush()
    if body.notify_guardian:
        # Notification carries no clinical detail; the guardian sees detail in their own portal.
        emit(ctx.db, "connect.notification_requested", f"clinic-visit:{v.id}",
             {"template": "clinic_visit_notice", "student_id": str(s.id), "audience": "guardians"})
    ctx.audit("clinic.visit.recorded", "student", s.id)  # no clinical content in audit
    return {"id": str(v.id)}


@router.get("/students/{student_id}")
def student_health(student_id: uuid.UUID, ctx: Ctx = access(HEALTH, "students.health.read")):
    _clinic_only(ctx)
    s = get_student(ctx, student_id)
    ctx.audit("clinic.record.viewed", "student", s.id)
    today = institution_today()
    return {
        "student_id": str(s.id),
        "allergies": [{"id": str(a.id), "allergen": a.allergen, "severity": a.severity}
                      for a in ctx.db.scalars(select(Allergy).where(Allergy.student_id == s.id))],
        "medications": [{"id": str(m.id), "medication": m.medication, "dosage": m.dosage, "valid_to": m.valid_to.isoformat()}
                        for m in ctx.db.scalars(select(MedicationAuthorization).where(
                            MedicationAuthorization.student_id == s.id, MedicationAuthorization.revoked.is_(False)))
                        if m.valid_to >= today],
        "visits": [{"id": str(v.id), "complaint": v.complaint, "first_aid": v.first_aid, "referral": v.referral,
                    "at": v.created_at.isoformat()}
                   for v in ctx.db.scalars(select(ClinicVisit).where(ClinicVisit.student_id == s.id)
                                           .order_by(ClinicVisit.created_at.desc()).limit(50))],
    }


@router.post("/students/{student_id}/allergies", status_code=201)
def add_allergy(student_id: uuid.UUID, body: AllergyIn, ctx: Ctx = access(HEALTH, "students.health.update")):
    _clinic_only(ctx)
    s = get_student(ctx, student_id)
    a = Allergy(student_id=s.id, allergen=clean_plain(body.allergen), severity=body.severity)
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("clinic.allergy.added", "student", s.id)
    return {"id": str(a.id)}


@router.post("/students/{student_id}/medications", status_code=201)
def add_medication(student_id: uuid.UUID, body: MedicationIn, ctx: Ctx = access(HEALTH, "students.health.update")):
    _clinic_only(ctx)
    s = get_student(ctx, student_id)
    m = MedicationAuthorization(student_id=s.id, medication=clean_plain(body.medication), dosage=clean_plain(body.dosage),
                                consent_by=clean_plain(body.consent_by),
                                consent_evidence_file_id=body.consent_evidence_file_id, valid_to=body.valid_to)
    ctx.db.add(m)
    ctx.db.flush()
    ctx.audit("clinic.medication.authorised", "student", s.id)
    return {"id": str(m.id)}


@router.post("/counselling/notes", status_code=201)
def add_note(body: NoteIn, ctx: Ctx = access(COUNSEL, "students.counselling.create")):
    _counsellor_only(ctx)
    s = get_student(ctx, body.student_id)
    n = CounsellingNote(student_id=s.id, counsellor_user_id=ctx.user_id, note=body.note, follow_up_on=body.follow_up_on)
    ctx.db.add(n)
    ctx.db.flush()
    ctx.audit("counselling.note.added", "student", s.id)
    return {"id": str(n.id)}


@router.get("/counselling/students/{student_id}/notes")
def list_notes(student_id: uuid.UUID, ctx: Ctx = access(COUNSEL, "students.counselling.read")):
    """Counsellors see only their own notes."""
    _counsellor_only(ctx)
    s = get_student(ctx, student_id)
    rows = ctx.db.scalars(select(CounsellingNote).where(CounsellingNote.student_id == s.id,
                                                        CounsellingNote.counsellor_user_id == ctx.user_id))
    out = [{"id": str(n.id), "note": n.note, "at": n.created_at.isoformat()} for n in rows]
    ctx.audit("counselling.notes.viewed", "student", s.id)
    return out


@router.get("/visits")
def visits_on(on_date: date | None = None, ctx: Ctx = access(HEALTH, "students.health.read")):
    """Clinic day book: visits on a date and follow-ups due that day. Clinic staff only."""
    _clinic_only(ctx)
    from datetime import UTC, datetime, time, timedelta
    d = on_date or institution_today()
    start = datetime.combine(d, time.min, tzinfo=UTC) - timedelta(hours=5, minutes=30)  # IST day
    end = start + timedelta(days=1)
    scope = student_scope(ctx)
    rows = ctx.db.execute(select(ClinicVisit, Student).join(Student, Student.id == ClinicVisit.student_id).where(
        ClinicVisit.student_id.in_(scope), ClinicVisit.created_at >= start, ClinicVisit.created_at < end)
        .order_by(ClinicVisit.created_at.desc())).all()
    due = ctx.db.execute(select(ClinicVisit, Student).join(Student, Student.id == ClinicVisit.student_id).where(
        ClinicVisit.student_id.in_(scope), ClinicVisit.follow_up_on == d)).all()
    out = lambda v, s: {"id": str(v.id), "student_id": str(s.id), "student": s.full_name, "admission_no": s.admission_no,  # noqa: E731
                        "complaint": v.complaint, "first_aid": v.first_aid, "referral": v.referral,
                        "guardian_notified": v.guardian_notified, "at": v.created_at.isoformat(),
                        "follow_up_on": v.follow_up_on.isoformat() if v.follow_up_on else None}
    ctx.audit("clinic.daybook.viewed", "clinic", None, after={"date": d.isoformat()})
    return {"on_date": d.isoformat(), "visits": [out(v, s) for v, s in rows], "follow_ups": [out(v, s) for v, s in due]}
