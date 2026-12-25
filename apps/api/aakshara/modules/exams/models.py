"""Examination Controller workspace, OBE and regulatory exports (V4-09, V4-18, V4-19)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class ExamSchemeVersion(TenantModel):
    """Immutable assessment scheme per cohort (components, weights, pass rule, grade bands, rounding)."""

    __tablename__ = "exam_scheme_version"
    code: Mapped[str] = mapped_column(String(40))
    version_no: Mapped[int]
    rules: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "code", "version_no"),)


class ExamSession(TenantModel):
    __tablename__ = "exam_session"
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    name: Mapped[str] = mapped_column(String(120))
    exam_type: Mapped[str] = mapped_column(String(30), default="term")  # term|semester|supplementary|unit
    scheme_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_scheme_version.id"))
    section_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # draft|registration|marks_entry|moderation|approved|published
    publish_at: Mapped[datetime | None]
    approved_by: Mapped[uuid.UUID | None]
    min_attendance_pct: Mapped[int] = mapped_column(default=0)


class ExamPaper(TenantModel):
    __tablename__ = "exam_paper"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_session.id"), index=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    on_date: Mapped[date] = mapped_column(Date)
    start_period: Mapped[int] = mapped_column(default=1)
    duration_min: Mapped[int] = mapped_column(default=120)
    desk_closed_at: Mapped[datetime | None]
    desk_closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    __table_args__ = (UniqueConstraint("tenant_id", "session_id", "subject_id"),)


class ExamRegistration(TenantModel):
    __tablename__ = "exam_registration"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_session.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    eligible: Mapped[bool] = mapped_column(Boolean)
    eligibility_snapshot: Mapped[dict] = mapped_column(JSON)
    exception_reason: Mapped[str | None] = mapped_column(Text)
    accommodations: Mapped[dict] = mapped_column(JSON, default=dict)  # {"extra_time_min": 30} — no sensitive reason
    hall_ticket_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("tenant_id", "session_id", "student_id"),)


class Seating(TenantModel):
    __tablename__ = "exam_seating"
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_paper.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("room.id"))
    seat_no: Mapped[int]
    __table_args__ = (UniqueConstraint("tenant_id", "paper_id", "student_id"),
                      UniqueConstraint("tenant_id", "paper_id", "room_id", "seat_no"))


class InvigilatorAssignment(TenantModel):
    __tablename__ = "exam_invigilator"
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_paper.id"))
    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("room.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    __table_args__ = (UniqueConstraint("tenant_id", "paper_id", "user_id"),)


class ExamIncident(TenantModel):
    __tablename__ = "exam_incident"
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_paper.id"))
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"))
    kind: Mapped[str] = mapped_column(String(30))  # malpractice|booklet|disruption
    detail: Mapped[str] = mapped_column(Text)


class ExamDeskMovement(TenantModel):
    """Exam desk ledger (V4-09.01.05): question papers and answer booklets into stock, out to rooms, back, or spoiled.
    Append-only; balances are always computed from the movements (D-EXDESK-01)."""

    __tablename__ = "exam_desk_movement"
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_paper.id"), index=True)
    room_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("room.id"))
    item: Mapped[str] = mapped_column(String(20))  # question_paper|answer_booklet
    action: Mapped[str] = mapped_column(String(20))  # stock_in|issue|return_used|return_unused|spoiled
    quantity: Mapped[int]
    handed_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))  # invigilator receiving / returning
    serial_from: Mapped[str | None] = mapped_column(String(40))
    serial_to: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(300))
    __table_args__ = (CheckConstraint("quantity > 0", name="desk_quantity_positive"),)


class VaultQuestion(TenantModel):
    __tablename__ = "vault_question"
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    topic: Mapped[str] = mapped_column(String(120))
    outcome_code: Mapped[str | None] = mapped_column(String(20))
    difficulty: Mapped[str] = mapped_column(String(10), default="medium")
    marks: Mapped[int]
    qtype: Mapped[str] = mapped_column(String(20), default="descriptive")
    body_enc: Mapped[str] = mapped_column(Text)  # encrypted at rest (Fernet-like HMAC stream, see vault.py)
    answer_key_enc: Mapped[str | None] = mapped_column(Text)
    author_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|reviewed|rejected


class PaperVersion(TenantModel):
    __tablename__ = "vault_paper_version"
    paper_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_paper.id"))
    version_no: Mapped[int]
    question_ids: Mapped[list] = mapped_column(JSON)
    blueprint: Mapped[dict] = mapped_column(JSON, default=dict)
    author_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    reviewer_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|approved|released
    release_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "paper_id", "version_no"),)


class VaultAccessLog(TenantModel):
    """Append-only access log for confidential artefacts."""

    __tablename__ = "vault_access_log"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    object_type: Mapped[str] = mapped_column(String(30))
    object_id: Mapped[uuid.UUID]
    action: Mapped[str] = mapped_column(String(20))
    outcome: Mapped[str] = mapped_column(String(10))


class MarkEntry(TenantModel):
    __tablename__ = "exam_mark_entry"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_session.id"), index=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    component: Mapped[str] = mapped_column(String(30))
    marks: Mapped[int | None]  # integer marks (x1); absent/malpractice via code
    code: Mapped[str | None] = mapped_column(String(4))  # AB|MP|EX
    entered_by: Mapped[uuid.UUID | None]
    moderated: Mapped[bool] = mapped_column(Boolean, default=False)
    moderation_delta: Mapped[int] = mapped_column(default=0)
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "session_id", "subject_id", "student_id", "component"),)


class ResultVersion(TenantModel):
    """Published results are immutable; amendments create a new version (append-only table)."""

    __tablename__ = "exam_result_version"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_session.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    version_no: Mapped[int]
    data: Mapped[dict] = mapped_column(JSON)  # subjects, totals, grades, sgpa, rank, inputs
    reason: Mapped[str] = mapped_column(String(200), default="initial publication")
    supersedes: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "session_id", "student_id", "version_no"),)


class Revaluation(TenantModel):
    __tablename__ = "exam_revaluation"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_session.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|upheld|amended|rejected
    fee_minor: Mapped[int] = mapped_column(default=0)
    requested_by: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    new_marks: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (Index("uq_reval_open", "tenant_id", "session_id", "student_id", "subject_id", unique=True,
                            postgresql_where=text("status = 'requested'")),)


class Outcome(TenantModel):
    """OBE: PO/PSO per program and CO per subject, versioned."""

    __tablename__ = "obe_outcome"
    kind: Mapped[str] = mapped_column(String(4))  # PO|PSO|CO
    code: Mapped[str] = mapped_column(String(20))
    version_no: Mapped[int] = mapped_column(default=1)
    program_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("program.id"))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subject.id"))
    statement: Mapped[str] = mapped_column(Text)
    target_pct: Mapped[int] = mapped_column(default=60)  # % students achieving threshold
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "code", "version_no", "program_id", "subject_id"),)


class CoMapping(TenantModel):
    """CO -> assessment component mapping and CO -> PO correlation (1..3)."""

    __tablename__ = "obe_mapping"
    co_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("obe_outcome.id"))
    component: Mapped[str | None] = mapped_column(String(30))
    po_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("obe_outcome.id"))
    weight: Mapped[int] = mapped_column(default=1)


class AttainmentRun(TenantModel):
    __tablename__ = "obe_attainment_run"
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_session.id"))
    formula_version: Mapped[str] = mapped_column(String(20))
    inputs: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="computed")  # computed|approved
    approved_by: Mapped[uuid.UUID | None]


class RegulatoryTemplate(TenantModel):
    __tablename__ = "regulatory_template"
    scheme: Mapped[str] = mapped_column(String(20))  # UDISE|APAAR|AISHE
    version_no: Mapped[int]
    mapping: Mapped[list] = mapped_column(JSON)  # [{field, source, required}]
    approved_by_institution: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("tenant_id", "scheme", "version_no"),)


class RegulatoryExport(TenantModel):
    __tablename__ = "regulatory_export"
    template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("regulatory_template.id"))
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    row_count: Mapped[int]
    missing: Mapped[list] = mapped_column(JSON)
    lineage: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="generated")  # generated (never auto-submitted)


# ---------------------------------------------------------------- digital evaluation (gap build 2026-12-24)
class EvaluationBatch(TenantModel):
    """Scanned answer scripts for one paper and one marks component, marked on screen question by question.

    questions: [{"no": "1a", "max": 5}, ...]; their maxima add up to the component maximum. Evaluators see a script
    code, never the student's name, while blind is set. Release writes the totals into marks entry."""

    __tablename__ = "evaluation_batch"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_session.id"), index=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    component: Mapped[str] = mapped_column(String(30))
    questions: Mapped[list] = mapped_column(JSON)
    blind: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|released
    released_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    released_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "session_id", "subject_id", "component"),)


class AnswerScript(TenantModel):
    __tablename__ = "answer_script"
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluation_batch.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    code: Mapped[str] = mapped_column(String(12))
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_file.id"))
    pages: Mapped[int | None]
    evaluator_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="uploaded")  # uploaded|assigned|evaluated|released
    marks: Mapped[dict] = mapped_column(JSON, default=dict)  # {"1a": 4, "2": null (not attempted)}
    total: Mapped[int | None]
    remarks: Mapped[str | None] = mapped_column(String(1000))
    evaluated_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "batch_id", "student_id"), UniqueConstraint("tenant_id", "batch_id", "code"))
