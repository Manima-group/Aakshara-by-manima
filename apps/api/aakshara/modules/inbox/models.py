"""Role-addressed work inbox: cross-module requests that need a person (refund reviews, payables, studio tasks)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class WorkItem(TenantModel):
    __tablename__ = "work_item"
    kind: Mapped[str] = mapped_column(String(40))  # refund_review|payable|studio_task|report_export|notice
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str | None] = mapped_column(Text)
    assignee_role: Mapped[str | None] = mapped_column(String(40))
    assignee_user_id: Mapped[uuid.UUID | None]
    source_topic: Mapped[str] = mapped_column(String(80))
    source_key: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    amount_minor: Mapped[int | None]
    currency: Mapped[str | None] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|done|dismissed
    closed_by: Mapped[uuid.UUID | None]
    closed_at: Mapped[datetime | None]
    resolution: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (Index("uq_work_item_source", "tenant_id", "source_topic", "source_key", unique=True),
                      Index("ix_work_item_role_status", "tenant_id", "assignee_role", "status"))
