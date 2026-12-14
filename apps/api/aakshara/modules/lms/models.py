"""Aakshara Learn LMS (V4-10, Appendix A pp28-30).

Roster is never duplicated: LmsEnrollment rows always reference the authoritative academics Enrollment.
Published course versions, submitted assignment/quiz snapshots and progress events are immutable.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class LmsCourse(TenantModel):
    __tablename__ = "lms_course"
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    section_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("section.id"))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subject.id"))
    owner_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|archived
    published_version_id: Mapped[uuid.UUID | None]
    completion_rule: Mapped[dict] = mapped_column(JSON, default=dict)  # {"lessons_pct":100,"min_grade_pct":40}
    category_weights: Mapped[dict] = mapped_column(JSON, default=dict)  # {"assignment":40,"quiz":60}
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class LmsCourseVersion(TenantModel):
    __tablename__ = "lms_course_version"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"), index=True)
    version_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|review|published|archived
    reviewed_by: Mapped[uuid.UUID | None]
    published_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "course_id", "version_no"),)


class LmsUnit(TenantModel):
    __tablename__ = "lms_unit"
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course_version.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    ordinal: Mapped[int] = mapped_column(default=0)
    outcomes: Mapped[list] = mapped_column(JSON, default=list)


class LmsLesson(TenantModel):
    __tablename__ = "lms_lesson"
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course_version.id"), index=True)
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_unit.id"))
    lesson_key: Mapped[str] = mapped_column(String(60))  # stable across versions (progress carries over)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="text")  # text|pdf|video|audio|link|slides
    body: Mapped[str | None] = mapped_column(Text)  # sanitised rich text
    resource_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    external_url: Mapped[str | None] = mapped_column(String(500))
    captions: Mapped[str | None] = mapped_column(Text)
    duration_s: Mapped[int] = mapped_column(default=0)
    prerequisite_key: Mapped[str | None] = mapped_column(String(60))
    ordinal: Mapped[int] = mapped_column(default=0)
    offline_allowed: Mapped[bool] = mapped_column(Boolean, default=False)


class LmsEnrollment(TenantModel):
    """roster_link: always derived from academics Enrollment (authoritative roster)."""

    __tablename__ = "lms_enrollment"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    enrollment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("enrollment.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|withdrawn|completed
    completed_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "course_id", "student_id"),)


class LmsProgress(TenantModel):
    __tablename__ = "lms_progress"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    lesson_key: Mapped[str] = mapped_column(String(60))
    position_s: Mapped[int] = mapped_column(default=0)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "course_id", "student_id", "lesson_key"),)


class LmsProgressEvent(TenantModel):
    """Append-only observed activity (distinguished from inferred learning in reports)."""

    __tablename__ = "lms_progress_event"
    course_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    lesson_key: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(20))  # open|position|complete|offline_sync
    position_s: Mapped[int] = mapped_column(default=0)
    op_id: Mapped[str | None] = mapped_column(String(80))
    __table_args__ = (Index("uq_lms_progress_event_op", "tenant_id", "student_id", "op_id", unique=True,
                            postgresql_where=text("op_id IS NOT NULL")),)


class LmsBookmark(TenantModel):
    __tablename__ = "lms_bookmark"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    lesson_key: Mapped[str] = mapped_column(String(60))
    position_s: Mapped[int] = mapped_column(default=0)
    note: Mapped[str | None] = mapped_column(String(500))


class LmsAssignment(TenantModel):
    __tablename__ = "lms_assignment"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    instructions: Mapped[str | None] = mapped_column(Text)
    max_marks: Mapped[int] = mapped_column(default=10)
    due_at: Mapped[datetime]
    late_policy: Mapped[str] = mapped_column(String(20), default="penalty")  # reject|accept|penalty
    late_penalty_pct: Mapped[int] = mapped_column(default=10)
    allow_resubmit: Mapped[bool] = mapped_column(Boolean, default=True)
    rubric: Mapped[list] = mapped_column(JSON, default=list)  # [{"criterion","max"}]
    status: Mapped[str] = mapped_column(String(20), default="published")
    group_work: Mapped[bool] = mapped_column(Boolean, default=False)


class LmsExtension(TenantModel):
    __tablename__ = "lms_extension"
    assignment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_assignment.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    due_at: Mapped[datetime]
    __table_args__ = (UniqueConstraint("tenant_id", "assignment_id", "student_id"),)


class LmsSubmission(TenantModel):
    __tablename__ = "lms_submission"
    assignment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_assignment.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    attempt_no: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|submitted|late|returned|resubmitted|graded
    text: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    submitted_at: Mapped[datetime | None]
    is_late: Mapped[bool] = mapped_column(Boolean, default=False)
    marks: Mapped[int | None]
    rubric_scores: Mapped[dict | None] = mapped_column(JSON)
    feedback: Mapped[str | None] = mapped_column(Text)
    graded_by: Mapped[uuid.UUID | None]
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "assignment_id", "student_id", "attempt_no"),)


class LmsSubmissionSnapshot(TenantModel):
    """Immutable copy taken at submit time (append-only)."""

    __tablename__ = "lms_submission_snapshot"
    submission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_submission.id"))
    text: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[uuid.UUID | None]
    submitted_at: Mapped[datetime]
    __table_args__ = (UniqueConstraint("tenant_id", "submission_id"),)


class LmsQuestion(TenantModel):
    __tablename__ = "lms_question"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"), index=True)
    question_key: Mapped[str] = mapped_column(String(60))
    version_no: Mapped[int] = mapped_column(default=1)
    kind: Mapped[str] = mapped_column(String(20))  # mcq|multi|truefalse|short|numeric|essay
    prompt: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON, default=list)
    answer: Mapped[dict] = mapped_column(JSON, default=dict)  # never returned to learners before release
    marks: Mapped[int] = mapped_column(default=1)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    difficulty: Mapped[str | None] = mapped_column(String(10))
    outcome: Mapped[str | None] = mapped_column(String(60))
    __table_args__ = (UniqueConstraint("tenant_id", "course_id", "question_key", "version_no"),)


class LmsQuiz(TenantModel):
    __tablename__ = "lms_quiz"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    question_ids: Mapped[list] = mapped_column(JSON, default=list)  # pinned question version ids
    time_limit_s: Mapped[int] = mapped_column(default=900)
    attempts_allowed: Mapped[int] = mapped_column(default=1)
    randomize: Mapped[bool] = mapped_column(Boolean, default=True)
    opens_at: Mapped[datetime | None]
    closes_at: Mapped[datetime | None]
    answers_release_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(20), default="published")


class LmsAccommodation(TenantModel):
    """Extra time without exposing the sensitive reason."""

    __tablename__ = "lms_accommodation"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    extra_time_pct: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "student_id"),)


class LmsAttempt(TenantModel):
    __tablename__ = "lms_attempt"
    quiz_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_quiz.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    attempt_no: Mapped[int]
    started_at: Mapped[datetime]
    deadline_at: Mapped[datetime]  # authoritative server clock
    question_order: Mapped[list] = mapped_column(JSON, default=list)
    draft_answers: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="in_progress")  # in_progress|submitted|graded
    submitted_at: Mapped[datetime | None]
    auto_score: Mapped[int | None]
    manual_score: Mapped[int | None]
    max_score: Mapped[int] = mapped_column(default=0)
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "quiz_id", "student_id", "attempt_no"),)


class LmsAttemptAnswer(TenantModel):
    """Immutable submitted answers (append-only)."""

    __tablename__ = "lms_attempt_answer"
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_attempt.id"))
    answers: Mapped[dict] = mapped_column(JSON)
    submitted_at: Mapped[datetime]
    late_by_s: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "attempt_id"),)


class LmsGrade(TenantModel):
    __tablename__ = "lms_grade"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    item_type: Mapped[str] = mapped_column(String(20))  # assignment|quiz
    item_id: Mapped[uuid.UUID]
    score: Mapped[int]
    max_score: Mapped[int]
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    published_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "item_type", "item_id", "student_id"),)


class LmsGradeSync(TenantModel):
    """Idempotent sync record; the exams module consumes the outbox event (never written directly)."""

    __tablename__ = "lms_grade_sync"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    sync_key: Mapped[str] = mapped_column(String(200))
    percentage_x100: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="queued")
    __table_args__ = (UniqueConstraint("tenant_id", "sync_key"),)


class LmsCertificate(TenantModel):
    __tablename__ = "lms_certificate"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    status: Mapped[str] = mapped_column(String(20), default="requested")
    __table_args__ = (UniqueConstraint("tenant_id", "course_id", "student_id"),)


class LmsDiscussion(TenantModel):
    __tablename__ = "lms_discussion"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"), index=True)
    parent_id: Mapped[uuid.UUID | None]
    author_user_id: Mapped[uuid.UUID]
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="visible")  # visible|reported|hidden
    moderated_by: Mapped[uuid.UUID | None]


class LmsOfflineGrant(TenantModel):
    __tablename__ = "lms_offline_grant"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    device_id: Mapped[str] = mapped_column(String(80))
    lesson_keys: Mapped[list] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class LmsLiveSession(TenantModel):
    __tablename__ = "lms_live_session"
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lms_course.id"))
    title: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime]
    provider_ref: Mapped[str | None] = mapped_column(String(120))
    recording_consent: Mapped[bool] = mapped_column(Boolean, default=False)
