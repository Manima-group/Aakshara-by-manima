"""Academic operations: attendance, leave, diary, PTM, rooms, timetable, rollover (V4-07, V4-08)."""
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


class AttendanceSession(TenantModel):
    """One register per section/date/period (period 0 = daily register)."""

    __tablename__ = "attendance_session"
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"))
    on_date: Mapped[date] = mapped_column(Date)
    period: Mapped[int] = mapped_column(default=0)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subject.id"))
    kind: Mapped[str] = mapped_column(String(20), default="daily")  # daily|period|session|live_class
    taken_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="published")  # draft|published
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "section_id", "on_date", "period"),)


class AttendanceRecord(TenantModel):
    __tablename__ = "attendance_record"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attendance_session.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    status: Mapped[str] = mapped_column(String(10))  # present|absent|late|excused|leave
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual|device|offline|leave|correction
    note: Mapped[str | None] = mapped_column(String(300))
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "session_id", "student_id"),
                      CheckConstraint("status IN ('present','absent','late','excused','leave')", name="status"))


class AttendanceEvent(TenantModel):
    """Append-only change log. op_id dedupes offline/device replays (V4-08)."""

    __tablename__ = "attendance_event"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attendance_session.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    from_status: Mapped[str | None] = mapped_column(String(10))
    to_status: Mapped[str] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(Text)
    op_id: Mapped[str | None] = mapped_column(String(80))
    __table_args__ = (Index("uq_attendance_event_op", "tenant_id", "op_id", unique=True,
                            postgresql_where=text("op_id IS NOT NULL")),)


class AttendanceCorrection(TenantModel):
    __tablename__ = "attendance_correction"
    record_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attendance_record.id"))
    requested_status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    base_version: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|approved|rejected
    decided_by: Mapped[uuid.UUID | None]
    decision_reason: Mapped[str | None] = mapped_column(Text)


class DeviceEvent(TenantModel):
    """Authenticated biometric/RFID adapter events; provider-managed identifiers only."""

    __tablename__ = "attendance_device_event"
    device_id: Mapped[str] = mapped_column(String(80))
    external_event_id: Mapped[str] = mapped_column(String(120))
    subject_ref: Mapped[str] = mapped_column(String(80))  # provider identifier mapped to student
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"))
    occurred_at: Mapped[datetime]
    mapped: Mapped[bool] = mapped_column(Boolean, default=False)
    outcome: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (UniqueConstraint("tenant_id", "device_id", "external_event_id"),)


class AttendanceDevice(TenantModel):
    """A registered biometric/RFID reader (V4-08.03.03). Only a SHA-256 of its key is stored; the key is shown once."""

    __tablename__ = "attendance_device"
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120))
    key_hash: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class DeviceSubjectMap(TenantModel):
    __tablename__ = "attendance_device_map"
    subject_ref: Mapped[str] = mapped_column(String(80))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    __table_args__ = (UniqueConstraint("tenant_id", "subject_ref"),)


class LeaveRequest(TenantModel):
    __tablename__ = "student_leave_request"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    from_date: Mapped[date] = mapped_column(Date)
    to_date: Mapped[date] = mapped_column(Date)
    days: Mapped[int]
    reason: Mapped[str] = mapped_column(Text)
    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    requires_principal: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted|teacher_approved|approved|rejected|cancelled
    teacher_decision_by: Mapped[uuid.UUID | None]
    principal_decision_by: Mapped[uuid.UUID | None]
    decision_reason: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)


class DiaryEntry(TenantModel):
    __tablename__ = "diary_entry"
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"), index=True)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subject.id"))
    kind: Mapped[str] = mapped_column(String(20), default="homework")  # homework|note|circular
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    requires_ack: Mapped[bool] = mapped_column(Boolean, default=True)


class DiaryAck(TenantModel):
    __tablename__ = "diary_ack"
    entry_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("diary_entry.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    __table_args__ = (UniqueConstraint("tenant_id", "entry_id", "student_id", "user_id"),)


class PtmSlot(TenantModel):
    __tablename__ = "ptm_slot"
    teacher_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"))
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    booked_student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"))
    booked_by: Mapped[uuid.UUID | None]
    confidential_notes: Mapped[str | None] = mapped_column(Text)  # visible to teacher/principal only
    version: Mapped[int] = mapped_column(default=1)


class Room(TenantModel):
    __tablename__ = "room"
    campus_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus.id"))
    code: Mapped[str] = mapped_column(String(20))
    capacity: Mapped[int] = mapped_column(default=40)
    kind: Mapped[str] = mapped_column(String(20), default="classroom")  # classroom|lab|hall
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class FacultyBlock(TenantModel):
    """Unavailable faculty time (hard constraint)."""

    __tablename__ = "faculty_block"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    day: Mapped[int]
    period: Mapped[int]
    reason: Mapped[str | None] = mapped_column(String(200))


class TimetableVersion(TenantModel):
    __tablename__ = "timetable_version"
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    version_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|superseded
    days: Mapped[int] = mapped_column(default=5)
    periods_per_day: Mapped[int] = mapped_column(default=6)
    generator: Mapped[str] = mapped_column(String(20), default="manual")  # manual|solver
    infeasibility: Mapped[list] = mapped_column(JSON, default=list)
    soft_score: Mapped[int | None]
    published_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "academic_year_id", "version_no"),)


class TimetableSlot(TenantModel):
    __tablename__ = "timetable_slot"
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("timetable_version.id"), index=True)
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"))
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    room_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("room.id"))
    day: Mapped[int]
    period: Mapped[int]
    duration: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        UniqueConstraint("tenant_id", "version_id", "section_id", "day", "period"),
        UniqueConstraint("tenant_id", "version_id", "user_id", "day", "period"),
    )


class SubstitutionRequest(TenantModel):
    __tablename__ = "substitution_request"
    slot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("timetable_slot.id"))
    on_date: Mapped[date] = mapped_column(Date)
    absent_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    substitute_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    candidates: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|approved|rejected
    approved_by: Mapped[uuid.UUID | None]


class RolloverRun(TenantModel):
    __tablename__ = "rollover_run"
    from_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    to_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    status: Mapped[str] = mapped_column(String(20), default="previewed")  # previewed|approved|executed
    preview: Mapped[dict] = mapped_column(JSON, default=dict)
    exceptions: Mapped[dict] = mapped_column(JSON, default=dict)  # student_id -> outcome override
    section_map: Mapped[dict] = mapped_column(JSON, default=dict)  # old section -> new section
    approved_by: Mapped[uuid.UUID | None]
    executed_count: Mapped[int] = mapped_column(default=0)


# ---------------- Lesson planner and QR attendance (gap build 2026-12-24) ----------------


class LessonPlan(TenantModel):
    """A teacher's plan for one lesson. Submitted plans are reviewed by a different person (HOD/principal)."""

    __tablename__ = "lesson_plan"
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"), index=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    teacher_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), index=True)
    plan_date: Mapped[date] = mapped_column(Date)
    period: Mapped[int] = mapped_column(default=0)
    topic: Mapped[str] = mapped_column(String(200))
    objectives: Mapped[str] = mapped_column(Text)
    activities: Mapped[str] = mapped_column(Text)
    resources: Mapped[str | None] = mapped_column(Text)
    homework: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|submitted|approved|returned|delivered
    reviewer_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    review_note: Mapped[str | None] = mapped_column(String(1000))
    reviewed_at: Mapped[datetime | None]
    delivered_note: Mapped[str | None] = mapped_column(String(1000))
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (CheckConstraint("status IN ('draft','submitted','approved','returned','delivered')", name="status"),)


class QrAttendanceWindow(TenantModel):
    """A short check-in window a teacher opens on the classroom screen. The code shown rotates; the secret
    that signs it never leaves the server."""

    __tablename__ = "qr_attendance_window"
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"), index=True)
    on_date: Mapped[date] = mapped_column(Date)
    period: Mapped[int] = mapped_column(default=0)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subject.id"))
    opened_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    closes_at: Mapped[datetime]
    secret: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="open")  # open|closed
