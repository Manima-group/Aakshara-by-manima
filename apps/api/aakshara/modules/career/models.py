"""Aakshara Career: employers, placements, internships, alumni, research, accreditation evidence (V4-18)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class Employer(TenantModel):
    __tablename__ = "employer"
    name: Mapped[str] = mapped_column(String(200))
    sector: Mapped[str | None] = mapped_column(String(80))
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    notes: Mapped[str | None] = mapped_column(Text)


class PlacementDrive(TenantModel):
    __tablename__ = "placement_drive"
    employer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employer.id"))
    role_title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    eligible_program_codes: Mapped[list] = mapped_column(JSON, default=list)
    min_semester: Mapped[int | None]
    ctc_minor: Mapped[int | None]
    drive_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|closed|completed


class ProfileShareConsent(TenantModel):
    __tablename__ = "career_profile_consent"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    granted_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    resume_file_id: Mapped[uuid.UUID | None]
    headline: Mapped[str | None] = mapped_column(String(200))
    __table_args__ = (Index("uq_career_consent_active", "tenant_id", "student_id", unique=True,
                            postgresql_where=text("revoked_at IS NULL")),)


class PlacementApplication(TenantModel):
    __tablename__ = "placement_application"
    drive_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("placement_drive.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    stage: Mapped[str] = mapped_column(String(20), default="applied")  # applied|shortlisted|interview|offered|rejected|withdrawn
    __table_args__ = (UniqueConstraint("tenant_id", "drive_id", "student_id"),)


class PlacementOffer(TenantModel):
    __tablename__ = "placement_offer"
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("placement_application.id"))
    ctc_minor: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20), default="offered")  # offered|accepted|declined|revoked
    accepted_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "application_id"),)


class Internship(TenantModel):
    __tablename__ = "internship"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    organisation: Mapped[str] = mapped_column(String(200))
    mentor_name: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="ongoing")  # ongoing|completed|cancelled
    employer_feedback: Mapped[str | None] = mapped_column(Text)
    log: Mapped[list] = mapped_column(JSON, default=list)


class AlumniProfile(TenantModel):
    __tablename__ = "alumni_profile"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    opt_in_directory: Mapped[bool] = mapped_column(Boolean, default=False)
    graduation_year: Mapped[int | None]
    headline: Mapped[str | None] = mapped_column(String(200))
    mentor_available: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("tenant_id", "student_id"),)


class ResearchProject(TenantModel):
    __tablename__ = "research_project"
    title: Mapped[str] = mapped_column(String(300))
    pi_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    member_user_ids: Mapped[list] = mapped_column(JSON, default=list)
    funding_agency: Mapped[str | None] = mapped_column(String(200))
    grant_minor: Mapped[int | None]
    ethics_status: Mapped[str] = mapped_column(String(20), default="not_required")  # not_required|pending|approved|rejected
    restricted: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    milestones: Mapped[list] = mapped_column(JSON, default=list)
    publications: Mapped[list] = mapped_column(JSON, default=list)


class AccreditationEvidence(TenantModel):
    """Evidence repository only. Stores no accreditation scores or certification claims."""

    __tablename__ = "accreditation_evidence"
    framework: Mapped[str] = mapped_column(String(20))  # IQAC|NAAC|NBA|NIRF|AISHE
    criterion: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    period: Mapped[str] = mapped_column(String(20))
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    source_lineage: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|reviewed|approved
    reviewer_user_id: Mapped[uuid.UUID | None]
