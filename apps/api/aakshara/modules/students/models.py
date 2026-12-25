"""Student identity, guardians, pickup authorisation, consent (V4-07, V4-27)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class Student(TenantModel):
    __tablename__ = "student"
    campus_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus.id"))
    admission_no: Mapped[str] = mapped_column(String(40))
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100), default="")
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    gender: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|withdrawn|graduated|alumni|transferred|deferred
    is_adult: Mapped[bool] = mapped_column(Boolean, default=False)
    guardian_visibility: Mapped[str] = mapped_column(String(20), default="full")  # full|summary|none (adult policy)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    house: Mapped[str | None] = mapped_column(String(40))
    blood_group: Mapped[str | None] = mapped_column(String(5))  # restricted field
    address: Mapped[str | None] = mapped_column(Text)  # restricted field
    custom: Mapped[dict] = mapped_column(JSON, default=dict)  # validated by Custom Fields Studio
    source_application_id: Mapped[uuid.UUID | None]
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        UniqueConstraint("tenant_id", "admission_no"),
        # at most one student created from an application (duplicate conversion guard, V4-06)
        Index("uq_student_source_application", "tenant_id", "source_application_id", unique=True,
              postgresql_where=text("source_application_id IS NOT NULL")),
        # trigram search indexes (migration 0011; pg_trgm)
        *(Index(f"ix_student_{c}_trgm", c, postgresql_using="gin", postgresql_ops={c: "gin_trgm_ops"})
          for c in ("first_name", "last_name", "admission_no")),
        Index("ix_student_scope", "tenant_id", "campus_id", "status"),
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class Guardian(TenantModel):
    __tablename__ = "guardian"
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(254))
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    preferred_language: Mapped[str] = mapped_column(String(10), default="en")
    __table_args__ = (Index("ix_guardian_user", "tenant_id", "user_id"),)


class GuardianStudent(TenantModel):
    """Many-to-many with effective dates and explicit access grants (V4-27)."""

    __tablename__ = "guardian_student"
    guardian_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("guardian.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    relationship: Mapped[str] = mapped_column(String(30))
    can_view: Mapped[bool] = mapped_column(Boolean, default=True)
    can_pay: Mapped[bool] = mapped_column(Boolean, default=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    __table_args__ = (UniqueConstraint("tenant_id", "guardian_id", "student_id"),)


class AuthorizedPickup(TenantModel):
    __tablename__ = "authorized_pickup"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    relation: Mapped[str] = mapped_column(String(40))
    phone_last4: Mapped[str | None] = mapped_column(String(4))  # minimised identity evidence
    valid_to: Mapped[date | None] = mapped_column(Date)
    revoked_at: Mapped[datetime | None]
    revoked_reason: Mapped[str | None] = mapped_column(Text)
    pass_code_hash: Mapped[str | None] = mapped_column(String(64))
    # When the pickup person is one of the child's guardians, their link is re-checked at the gate (V4-15.02.02).
    guardian_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guardian.id"))


class StudentAchievement(TenantModel):
    """Portfolio entry (V4-07.04.02, D-PORT-01). Families see it only once a staff member other than the one who
    recorded it has verified it; house points, if any, are added to the student's house at verification."""

    __tablename__ = "student_achievement"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(20))  # academic|sports|arts|service|leadership|other
    level: Mapped[str] = mapped_column(String(20))  # class|school|inter_school|district|state|national|international
    awarded_on: Mapped[date] = mapped_column(Date)
    description: Mapped[str | None] = mapped_column(Text)
    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    house_points: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted|verified|rejected
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    verified_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(300))


class StudentExternalId(TenantModel):
    """External identifiers (UDISE+, APAAR, ABC) kept separate from internal UUID (V4-19)."""

    __tablename__ = "student_external_id"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    scheme: Mapped[str] = mapped_column(String(20))
    value: Mapped[str] = mapped_column(String(64))
    consent_ref: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "scheme", "value"),)


class Consent(TenantModel):
    __tablename__ = "consent"
    subject_type: Mapped[str] = mapped_column(String(20))  # guardian|student|employee
    subject_id: Mapped[uuid.UUID]
    purpose: Mapped[str] = mapped_column(String(60))  # transactional_messages|marketing|photo_publication|ai_processing|data_sharing
    channel: Mapped[str | None] = mapped_column(String(20))
    granted: Mapped[bool] = mapped_column(Boolean)
    evidence: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (Index("ix_consent_subject", "tenant_id", "subject_type", "subject_id", "purpose"),)


class StudentDocument(TenantModel):
    __tablename__ = "student_document"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    doc_type: Mapped[str] = mapped_column(String(40))
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_file.id"))
    verified_by: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(20), default="pending")


class StudentEvent(TenantModel):
    """Lifecycle timeline (readmission, transfer, withdrawal, graduation) without erasing history."""

    __tablename__ = "student_event"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str | None] = mapped_column(Text)


class DisciplineIncident(TenantModel):
    """Restricted record (V4-07.04.03): readable in full only by the principal; reporters see their own reports' status."""

    __tablename__ = "discipline_incident"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    occurred_on: Mapped[date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|closed
    action_taken: Mapped[str | None] = mapped_column(Text)
    family_informed: Mapped[bool] = mapped_column(Boolean, default=False)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    closed_at: Mapped[datetime | None]


class CampusTransferRequest(TenantModel):
    """Campus transfer within an institution (V4-07.03.05): asked by origin staff, decided by a different person who
    can act for the destination campus."""

    __tablename__ = "campus_transfer_request"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    from_campus_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus.id"))
    to_campus_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus.id"))
    to_section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))
