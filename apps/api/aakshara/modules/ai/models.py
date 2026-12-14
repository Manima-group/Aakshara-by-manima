"""Kokila AI tool-call audit log (append-only, redacted)."""
from __future__ import annotations

import uuid

from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class AiToolCallLog(TenantModel):
    __tablename__ = "ai_tool_call_log"
    user_id: Mapped[uuid.UUID | None]
    intent: Mapped[str] = mapped_column(String(60))
    tool: Mapped[str | None] = mapped_column(String(60))
    outcome: Mapped[str] = mapped_column(String(20))  # answered|refused|denied|unavailable
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    source_ids: Mapped[list] = mapped_column(JSON, default=list)
    question_redacted: Mapped[str | None] = mapped_column(Text)
