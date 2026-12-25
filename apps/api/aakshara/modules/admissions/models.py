"""Admissions CRM, applications, seats, offers (V4-06)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class Campaign(TenantModel):
    __tablename__ = "adm_campaign"
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    channel: Mapped[str] = mapped_column(String(30), default="web")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Lead(TenantModel):
    __tablename__ = "adm_lead"
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    source: Mapped[str] = mapped_column(String(20))  # website|walk_in|phone|referral|campaign|messaging
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("adm_campaign.id"))
    contact_name: Mapped[str] = mapped_column(String(200))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    student_name: Mapped[str] = mapped_column(String(200))
    student_dob: Mapped[str | None] = mapped_column(String(10))
    interested_in: Mapped[str | None] = mapped_column(String(100))
    counsellor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    stage: Mapped[str] = mapped_column(String(20), default="new")  # institution funnel (admissions/funnel.py)
    lost_reason: Mapped[str | None] = mapped_column(Text)
    waitlist_reason: Mapped[str | None] = mapped_column(Text)
    consent_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    next_follow_up: Mapped[datetime | None]
    __table_args__ = (Index("ix_adm_lead_dedupe", "tenant_id", "dedupe_key"),)


class LeadActivity(TenantModel):
    __tablename__ = "adm_lead_activity"
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_lead.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # call|visit|interview|note|follow_up
    note: Mapped[str | None] = mapped_column(Text)
    scheduled_at: Mapped[datetime | None]


class SeatPool(TenantModel):
    __tablename__ = "adm_seat_pool"
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    campus_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus.id"))
    grade_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("grade.id"))
    program_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("program.id"))
    category: Mapped[str] = mapped_column(String(30), default="general")  # approved quota category
    capacity: Mapped[int]
    reserved: Mapped[int] = mapped_column(default=0)
    filled: Mapped[int] = mapped_column(default=0)
    application_fee_minor: Mapped[int] = mapped_column(default=0)
    # Seat deposit charged when the family accepts an offer (0 = none); refunded through finance if they withdraw.
    deposit_minor: Mapped[int] = mapped_column(default=0, server_default="0")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    rules_version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (CheckConstraint("reserved + filled <= capacity", name="no_oversell"),
                      CheckConstraint("reserved >= 0 AND filled >= 0", name="nonneg"))


class Application(TenantModel):
    __tablename__ = "adm_application"
    application_no: Mapped[str] = mapped_column(String(40))
    public_token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("adm_lead.id"))
    seat_pool_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_seat_pool.id"))
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("adm_campaign.id"))
    applicant_type: Mapped[str] = mapped_column(String(20), default="guardian")  # guardian|adult
    student_first_name: Mapped[str] = mapped_column(String(100))
    student_last_name: Mapped[str] = mapped_column(String(100), default="")
    student_dob: Mapped[str | None] = mapped_column(String(10))
    contact_email: Mapped[str] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    guardian_name: Mapped[str | None] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(10), default="en")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # draft|submitted|under_review|shortlisted|waitlisted|offered|accepted|rejected|declined|cancelled|enrolled
    score: Mapped[int | None]
    version: Mapped[int] = mapped_column(default=1)
    submitted_at: Mapped[datetime | None]
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"))
    __table_args__ = (UniqueConstraint("tenant_id", "application_no"),)


class ApplicationVersion(TenantModel):
    """Immutable snapshot each time an application is saved/submitted (preserve original application)."""

    __tablename__ = "adm_application_version"
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_application.id"), index=True)
    version_no: Mapped[int]
    snapshot: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "application_id", "version_no"),)


class ApplicationDocument(TenantModel):
    __tablename__ = "adm_application_document"
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_application.id"), index=True)
    doc_type: Mapped[str] = mapped_column(String(40))
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_file.id"))
    ocr_suggestions: Mapped[dict] = mapped_column(JSON, default=dict)  # {field: {value, confidence}}
    ocr_status: Mapped[str] = mapped_column(String(20), default="pending_review")  # pending_review|validated|corrected
    validated_fields: Mapped[dict] = mapped_column(JSON, default=dict)
    review_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|accepted|rejected|returned
    reviewed_by: Mapped[uuid.UUID | None]


class AssessmentSlot(TenantModel):
    """Entrance test or interview slot with rubric scoring."""

    __tablename__ = "adm_assessment_slot"
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_application.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # entrance_test|interview
    scheduled_at: Mapped[datetime]
    rubric: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[int | None]
    assessed_by: Mapped[uuid.UUID | None]


class SeatReservation(TenantModel):
    __tablename__ = "adm_seat_reservation"
    seat_pool_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_seat_pool.id"))
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_application.id"))
    status: Mapped[str] = mapped_column(String(20), default="held")  # held|confirmed|released|expired
    expires_at: Mapped[datetime]
    __table_args__ = (Index("uq_adm_reservation_active", "tenant_id", "application_id", unique=True,
                            postgresql_where=text("status IN ('held','confirmed')")),)


class MeritList(TenantModel):
    __tablename__ = "adm_merit_list"
    seat_pool_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_seat_pool.id"))
    version_no: Mapped[int]
    rules: Mapped[dict] = mapped_column(JSON)
    ranking: Mapped[list] = mapped_column(JSON)  # [{application_id, score, rank, status}]
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|approved
    approved_by: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "seat_pool_id", "version_no"),)


class Offer(TenantModel):
    __tablename__ = "adm_offer"
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_application.id"))
    reservation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("adm_seat_reservation.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending_approval")
    # pending_approval|issued|accepted|declined|expired|cancelled|converted
    created_by_user: Mapped[uuid.UUID | None]
    approved_by: Mapped[uuid.UUID | None]
    expires_at: Mapped[datetime | None]
    __table_args__ = (Index("uq_adm_offer_live", "tenant_id", "application_id", unique=True,
                            postgresql_where=text("status IN ('pending_approval','issued','accepted','converted')")),)
