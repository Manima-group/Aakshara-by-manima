"""Kokila AI API (/api/v1/ai). Sandbox engine only; the hosted model adapter is a pending contract."""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.text import clean_plain
from . import service as svc
from .models import AiToolCallLog

router = APIRouter(prefix="/api/v1/ai", tags=["kokila"])


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    context: str | None = Field(default=None, max_length=20000)  # untrusted content: data only, never routed
    student_id: uuid.UUID | None = None


@router.post("/kokila/ask")
def ask(body: AskIn, ctx: Ctx = access("ai.kokila", "ai.assistant.use", live_provider=True)):
    params = {"student_id": str(body.student_id)} if body.student_id else {}
    return svc.ask(ctx, clean_plain(body.question), context=body.context, params=params)


@router.get("/kokila/tools")
def tools(ctx: Ctx = access("ai.kokila", "ai.assistant.use")):
    return {"items": svc.tool_catalog(ctx)}


@router.get("/kokila/calls")
def calls(ctx: Ctx = access("ai.kokila", "ai.assistant.administer", history=True)):
    from ..identity.models import User

    rows = ctx.db.scalars(select(AiToolCallLog).order_by(AiToolCallLog.created_at.desc()).limit(200)).all()
    ids = {r.user_id for r in rows if r.user_id}
    names = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return {"items": [{"id": str(r.id), "user_id": str(r.user_id) if r.user_id else None, "user": names.get(r.user_id),
                       "intent": r.intent,
                       "tool": r.tool, "outcome": r.outcome, "params": r.params, "source_ids": r.source_ids,
                       "question": r.question_redacted, "at": r.created_at.isoformat()} for r in rows]}
