"""Cross-cutting tables: audit, outbox, idempotency, stored files, numbering."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base, TenantModel, utcnow


class AuditEvent(Base):
    """Append-only (UPDATE/DELETE blocked by trigger). tenant_id NULL = platform event (SEC-12)."""

    __tablename__ = "audit_event"
    __rls__ = "audit"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    campus_id: Mapped[uuid.UUID | None]
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_label: Mapped[str | None] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(120), index=True)
    target_type: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[str | None] = mapped_column(String(80))
    outcome: Mapped[str] = mapped_column(String(20), default="success")
    reason: Mapped[str | None] = mapped_column(Text)
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    request_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class OutboxEvent(TenantModel):
    """Transactional outbox: written in the same transaction as the domain change, dispatched after commit."""

    __tablename__ = "outbox_event"
    __rls__ = "outbox"
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(  # NULL = platform-level event
        index=True, server_default=text("nullif(current_setting('app.tenant_id', true), '')::uuid"))
    topic: Mapped[str] = mapped_column(String(120), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending|done|failed|dead
    attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    available_at: Mapped[datetime] = mapped_column(default=utcnow)
    processed_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "topic", "dedupe_key"),)


class IdempotencyRecord(TenantModel):
    __tablename__ = "idempotency_record"
    actor_user_id: Mapped[uuid.UUID | None]
    operation: Mapped[str] = mapped_column(String(120))
    key: Mapped[str] = mapped_column(String(200))
    fingerprint: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(default=200)
    response: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "operation", "key"),)


class StoredFile(TenantModel):
    """Private object metadata. Object key is tenant scoped; client filename is display-only (SEC-13/16)."""

    __tablename__ = "stored_file"
    campus_id: Mapped[uuid.UUID | None]
    object_key: Mapped[str] = mapped_column(String(400), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    scan_status: Mapped[str] = mapped_column(String(20), default="quarantined")  # quarantined|clean|infected|error
    purpose: Mapped[str] = mapped_column(String(60))
    owner_type: Mapped[str | None] = mapped_column(String(60))
    owner_id: Mapped[uuid.UUID | None]
    __table_args__ = (Index("ix_stored_file_owner", "tenant_id", "owner_type", "owner_id"),)


class NumberingSequence(TenantModel):
    """Gap-free tenant/campus numbering allocated under row lock inside the posting transaction."""

    __tablename__ = "numbering_sequence"
    campus_id: Mapped[uuid.UUID | None]
    series: Mapped[str] = mapped_column(String(60))
    period: Mapped[str] = mapped_column(String(20))
    prefix: Mapped[str] = mapped_column(String(40))
    next_value: Mapped[int] = mapped_column(default=1)
    padding: Mapped[int] = mapped_column(default=6)
    __table_args__ = (UniqueConstraint("tenant_id", "campus_id", "series", "period"),)


class Job(TenantModel):
    """Async job tracking (202 + job_id contract)."""

    __tablename__ = "job"
    kind: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|succeeded|failed|cancelled
    progress: Mapped[int] = mapped_column(default=0)
    total: Mapped[int] = mapped_column(default=0)
    result: Mapped[dict | None] = mapped_column(JSON)
    error_summary: Mapped[str | None] = mapped_column(Text)
    params: Mapped[dict | None] = mapped_column(JSON)
