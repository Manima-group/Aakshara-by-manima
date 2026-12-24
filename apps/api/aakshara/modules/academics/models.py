"""Academic structure shared by both editions (V4-07, V4-08, V4-18, V4-27)."""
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


class AcademicYear(TenantModel):
    __tablename__ = "academic_year"
    code: Mapped[str] = mapped_column(String(20))  # e.g. 2026-27
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|active|closing|locked|archived
    reopen_until: Mapped[date | None] = mapped_column(Date)
    reopen_reason: Mapped[str | None] = mapped_column(Text)
    reopen_scope: Mapped[list | None] = mapped_column(JSON)  # areas a reopen allows, e.g. ["attendance"]
    __table_args__ = (UniqueConstraint("tenant_id", "code"), CheckConstraint("end_date > start_date", name="dates"))


class YearReopenRequest(TenantModel):
    """Exceptional reopen of a locked year (V4-07.03.03): scoped, reasoned, time-bound, approved by a second person."""

    __tablename__ = "year_reopen_request"
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"), index=True)
    scope: Mapped[list] = mapped_column(JSON)
    days: Mapped[int]
    reason: Mapped[str] = mapped_column(Text)
    approver_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected
    decided_at: Mapped[datetime | None]
    reopen_until: Mapped[date | None] = mapped_column(Date)


class Term(TenantModel):
    __tablename__ = "term"
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    name: Mapped[str] = mapped_column(String(40))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)


class Department(TenantModel):
    __tablename__ = "department"
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Program(TenantModel):
    """College program (B.Sc, B.Tech...). Credits and scheme are cohort-versioned via scheme_version."""

    __tablename__ = "program"
    department_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("department.id"))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    degree: Mapped[str] = mapped_column(String(40))
    semesters: Mapped[int] = mapped_column(default=6)
    credits_required: Mapped[int] = mapped_column(default=120)
    scheme_version: Mapped[str] = mapped_column(String(20), default="2026")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Grade(TenantModel):
    """School class level (Nursery..Class 12)."""

    __tablename__ = "grade"
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(60))
    ordinal: Mapped[int]
    board: Mapped[str | None] = mapped_column(String(20))  # CBSE|ICSE|STATE
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Section(TenantModel):
    __tablename__ = "section"
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    campus_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus.id"))
    grade_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("grade.id"))
    program_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("program.id"))
    semester: Mapped[int | None]
    name: Mapped[str] = mapped_column(String(40))
    capacity: Mapped[int] = mapped_column(default=40)
    class_teacher_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    __table_args__ = (
        UniqueConstraint("tenant_id", "academic_year_id", "campus_id", "grade_id", "program_id", "semester", "name"),
        CheckConstraint("(grade_id IS NOT NULL) <> (program_id IS NOT NULL)", name="grade_xor_program"),
    )


class Subject(TenantModel):
    __tablename__ = "subject"
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    grade_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("grade.id"))
    program_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("program.id"))
    semester: Mapped[int | None]
    credits: Mapped[int] = mapped_column(default=0)
    kind: Mapped[str] = mapped_column(String(20), default="theory")  # theory|practical|elective
    elective_capacity: Mapped[int | None]
    prerequisites: Mapped[list] = mapped_column(JSON, default=list)  # subject codes
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Enrollment(TenantModel):
    """Versioned roster: one active enrollment per student per academic year (V4-27)."""

    __tablename__ = "enrollment"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"), index=True)
    roll_no: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|promoted|retained|withdrawn|completed|transferred
    outcome: Mapped[str | None] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(30), default="manual")  # manual|admission|rollover|migration
    rollover_run_id: Mapped[uuid.UUID | None]
    __table_args__ = (
        Index("uq_enrollment_active", "tenant_id", "student_id", "academic_year_id", unique=True,
              postgresql_where=text("status IN ('active','promoted','retained','completed')")),
    )


class TeachingAssignment(TenantModel):
    __tablename__ = "teaching_assignment"
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), index=True)
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"))
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    periods_per_week: Mapped[int] = mapped_column(default=4)
    __table_args__ = (UniqueConstraint("tenant_id", "section_id", "subject_id", "user_id"),)


class CourseRegistration(TenantModel):
    """College course registration / add-drop with prerequisite & capacity checks (V4-18)."""

    __tablename__ = "course_registration"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subject.id"))
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    semester: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="registered")  # registered|dropped|completed|failed
    attempt: Mapped[int] = mapped_column(default=1)
    __table_args__ = (Index("uq_course_reg_active", "tenant_id", "student_id", "subject_id", "academic_year_id", unique=True,
                            postgresql_where=text("status = 'registered'")),)


class CreditTransfer(TenantModel):
    __tablename__ = "credit_transfer"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    source_institution: Mapped[str] = mapped_column(String(200))
    source_course: Mapped[str] = mapped_column(String(200))
    equivalent_subject_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subject.id"))
    credits: Mapped[int]
    evidence_file_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|approved|rejected
    decided_by: Mapped[uuid.UUID | None]


# ---------------- University affiliation (Kalashala, gap build 2026-12-24) ----------------


class AffiliatingUniversity(TenantModel):
    __tablename__ = "affiliating_university"
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    affiliation_no: Mapped[str | None] = mapped_column(String(80))
    affiliated_since: Mapped[date | None] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)
    contact: Mapped[str | None] = mapped_column(String(200))
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class ProgramAffiliation(TenantModel):
    """Which university approves a programme, for how many seats, until when."""

    __tablename__ = "program_affiliation"
    program_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("program.id"), index=True)
    university_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("affiliating_university.id"))
    approved_intake: Mapped[int]
    approval_ref: Mapped[str | None] = mapped_column(String(120))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="approved")  # approved|provisional|withdrawn
    __table_args__ = (UniqueConstraint("tenant_id", "program_id", "university_id", "valid_from"),
                      CheckConstraint("valid_until > valid_from", name="dates"),
                      CheckConstraint("approved_intake >= 0", name="intake"))


class UniversityRegistration(TenantModel):
    """A student's registration / enrolment number at the affiliating university."""

    __tablename__ = "university_registration"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    university_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("affiliating_university.id"))
    registration_no: Mapped[str] = mapped_column(String(40))
    registered_on: Mapped[date | None] = mapped_column(Date)
    __table_args__ = (UniqueConstraint("tenant_id", "university_id", "registration_no"),
                      UniqueConstraint("tenant_id", "university_id", "student_id"))
