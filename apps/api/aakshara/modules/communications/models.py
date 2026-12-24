"""Aakshara Connect (V4-23, V4-17): templates, preferences, deliveries, bulk sends, notices, helpdesk, polls."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class MessageTemplate(TenantModel):
    __tablename__ = "message_template"
    key: Mapped[str] = mapped_column(String(60))
    channel: Mapped[str] = mapped_column(String(20))  # email|sms|whatsapp|inapp|push
    language: Mapped[str] = mapped_column(String(10), default="en")
    version_no: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|approved|retired
    purpose: Mapped[str] = mapped_column(String(20), default="transactional")  # transactional|marketing|emergency
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)  # {{placeholder}} substitution only, no code
    approved_by: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "key", "channel", "language", "version_no"),)


class NotificationPreference(TenantModel):
    __tablename__ = "notification_preference"
    subject_type: Mapped[str] = mapped_column(String(20))  # guardian|student|user
    subject_id: Mapped[uuid.UUID]
    channel: Mapped[str] = mapped_column(String(20))
    event: Mapped[str] = mapped_column(String(60), default="*")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    language: Mapped[str] = mapped_column(String(10), default="en")
    quiet_start_hour: Mapped[int | None]
    quiet_end_hour: Mapped[int | None]
    __table_args__ = (UniqueConstraint("tenant_id", "subject_type", "subject_id", "channel", "event"),)


class MessageDelivery(TenantModel):
    __tablename__ = "message_delivery"
    event: Mapped[str] = mapped_column(String(60))
    recipient_type: Mapped[str] = mapped_column(String(20))
    recipient_id: Mapped[uuid.UUID]
    recipient_masked: Mapped[str | None] = mapped_column(String(60))
    channel: Mapped[str] = mapped_column(String(20))
    template_key: Mapped[str] = mapped_column(String(60))
    template_version: Mapped[int | None]
    purpose: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|sent|delivered|failed|unknown|suppressed|retry_exhausted
    suppressed_reason: Mapped[str | None] = mapped_column(String(60))
    attempts: Mapped[int] = mapped_column(default=0)
    provider: Mapped[str | None] = mapped_column(String(40))
    provider_message_id: Mapped[str | None] = mapped_column(String(120))
    sandbox: Mapped[bool] = mapped_column(Boolean, default=True)
    last_error: Mapped[str | None] = mapped_column(Text)
    rendered: Mapped[str | None] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(String(200))
    bulk_id: Mapped[uuid.UUID | None]
    not_before: Mapped[datetime | None]  # quiet-hours deferral
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key"), Index("ix_delivery_pm", "tenant_id", "provider_message_id"))


class BulkMessage(TenantModel):
    __tablename__ = "bulk_message"
    template_key: Mapped[str] = mapped_column(String(60))
    channel: Mapped[str] = mapped_column(String(20))
    audience: Mapped[dict] = mapped_column(JSON)
    preview: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending_approval")  # pending_approval|approved|rejected|sent
    approved_by: Mapped[uuid.UUID | None]
    reason: Mapped[str | None] = mapped_column(Text)


class MessagingCallbackEvent(TenantModel):
    __tablename__ = "messaging_callback_event"
    provider: Mapped[str] = mapped_column(String(40))
    account_ref: Mapped[str] = mapped_column(String(120))
    event_id: Mapped[str] = mapped_column(String(120))
    payload: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "provider", "account_ref", "event_id"),)


class Notice(TenantModel):
    __tablename__ = "notice"
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(String(20), default="all")  # all|staff|guardians|students
    campus_id: Mapped[uuid.UUID | None]
    publish_at: Mapped[datetime]
    expires_at: Mapped[datetime | None]
    emergency: Mapped[bool] = mapped_column(Boolean, default=False)
    language: Mapped[str] = mapped_column(String(10), default="en")


class Ticket(TenantModel):
    __tablename__ = "ticket"
    category: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|assigned|resolved|closed|reopened
    priority: Mapped[str] = mapped_column(String(10), default="p3")
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    assigned_to: Mapped[uuid.UUID | None]
    sla_due_at: Mapped[datetime]
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    satisfaction: Mapped[int | None]
    student_id: Mapped[uuid.UUID | None]


class TicketMessage(TenantModel):
    __tablename__ = "ticket_message"
    ticket_id: Mapped[uuid.UUID]
    author_user_id: Mapped[uuid.UUID]
    body: Mapped[str] = mapped_column(Text)
    internal: Mapped[bool] = mapped_column(Boolean, default=False)


class Poll(TenantModel):
    __tablename__ = "poll"
    question: Mapped[str] = mapped_column(String(300))
    options: Mapped[list] = mapped_column(JSON)
    audience: Mapped[str] = mapped_column(String(20), default="all")
    closes_at: Mapped[datetime | None]


class PollResponse(TenantModel):
    __tablename__ = "poll_response"
    poll_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    option_index: Mapped[int]
    __table_args__ = (UniqueConstraint("tenant_id", "poll_id", "user_id"),)


class KbArticle(TenantModel):
    """Knowledge base: how-to answers for staff, parents and students (gap build 2026-12-24)."""

    __tablename__ = "kb_article"
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(60), default="General")
    audience: Mapped[str] = mapped_column(String(20), default="all")  # all|staff|guardians|students
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|archived
    tags: Mapped[list] = mapped_column(JSON, default=list)
    helpful: Mapped[int] = mapped_column(default=0)
    not_helpful: Mapped[int] = mapped_column(default=0)
    updated_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(default=1)
