"""Knowledge base (gap build 2026-12-24): published how-to articles for staff, parents and students.

Readers see published articles for their audience only. Editors (connect.kb.administer) see drafts and archive.
Text is stored as plain text (SEC-08), rendered as paragraphs by the client.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from ...core.access import Ctx, access
from ...core.errors import Conflict, NotFound
from ...core.text import clean_plain
from ...db import utcnow
from .models import KbArticle

router = APIRouter(prefix="/api/v1/connect/kb", tags=["connect-kb"])
F = "connect.kb"


class ArticleIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=20000)
    category: str = Field(default="General", min_length=2, max_length=60)
    audience: str = Field(default="all", pattern="^(all|staff|guardians|students)$")
    tags: list[str] = Field(default_factory=list, max_length=10)
    status: str = Field(default="draft", pattern="^(draft|published|archived)$")


class ArticleUpdate(ArticleIn):
    version: int = Field(ge=1)


class FeedbackIn(BaseModel):
    helpful: bool


def _audiences(ctx: Ctx) -> list[str]:
    roles = set(ctx.principal.roles)
    out = ["all"]
    if "guardian" in roles:
        out.append("guardians")
    if "student" in roles:
        out.append("students")
    if roles - {"guardian", "student"}:
        out.append("staff")
    return out


def _editor(ctx: Ctx) -> bool:
    return ctx.principal.has("connect.kb.administer")


def _out(a: KbArticle, full: bool = True) -> dict:
    d = {"id": str(a.id), "title": a.title, "category": a.category, "audience": a.audience, "status": a.status,
         "tags": a.tags or [], "helpful": a.helpful, "not_helpful": a.not_helpful, "version": a.version,
         "updated_at": (a.updated_at or a.created_at).isoformat()}
    d["body" if full else "excerpt"] = a.body if full else a.body[:180]
    return d


def _visible(ctx: Ctx, a: KbArticle) -> bool:
    return _editor(ctx) or (a.status == "published" and a.audience in _audiences(ctx))


@router.get("")
def list_articles(q: str | None = None, category: str | None = None, status: str | None = None,
                  ctx: Ctx = access(F, "connect.kb.read")):
    stmt = select(KbArticle)
    if not _editor(ctx):
        stmt = stmt.where(KbArticle.status == "published", KbArticle.audience.in_(_audiences(ctx)))
    elif status:
        stmt = stmt.where(KbArticle.status == status)
    if category:
        stmt = stmt.where(KbArticle.category == category)
    if q:
        like = f"%{q.strip()[:80]}%"
        stmt = stmt.where(or_(KbArticle.title.ilike(like), KbArticle.body.ilike(like)))
    rows = list(ctx.db.scalars(stmt.order_by(KbArticle.category, KbArticle.title).limit(300)))
    cats = sorted({r.category for r in rows})
    return {"categories": cats, "items": [_out(r, full=False) for r in rows]}


@router.get("/{article_id}")
def get_article(article_id: uuid.UUID, ctx: Ctx = access(F, "connect.kb.read")):
    a = ctx.db.get(KbArticle, article_id)
    if a is None or not _visible(ctx, a):
        raise NotFound("Article not found")
    return _out(a)


def _clean_tags(tags: list[str]) -> list[str]:
    return sorted({clean_plain(t)[:30].lower() for t in tags if t and t.strip()})


@router.post("", status_code=201)
def create_article(body: ArticleIn, ctx: Ctx = access(F, "connect.kb.administer")):
    a = KbArticle(tenant_id=ctx.tenant_id, title=clean_plain(body.title), body=clean_plain(body.body),
                  category=clean_plain(body.category), audience=body.audience, tags=_clean_tags(body.tags),
                  status=body.status, created_by=ctx.user_id, updated_at=utcnow())
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("kb.created", "kb_article", a.id, after={"status": a.status})
    return _out(a)


@router.put("/{article_id}")
def update_article(article_id: uuid.UUID, body: ArticleUpdate, ctx: Ctx = access(F, "connect.kb.administer")):
    a = ctx.db.get(KbArticle, article_id)
    if a is None:
        raise NotFound("Article not found")
    if body.version != a.version:
        raise Conflict("Someone else changed this article", code="version_conflict", details={"version": a.version})
    before = a.status
    a.title, a.body, a.category = clean_plain(body.title), clean_plain(body.body), clean_plain(body.category)
    a.audience, a.tags, a.status = body.audience, _clean_tags(body.tags), body.status
    a.updated_at, a.version = utcnow(), a.version + 1
    ctx.audit("kb.updated", "kb_article", a.id, before={"status": before}, after={"status": a.status})
    return _out(a)


@router.post("/{article_id}/feedback")
def feedback(article_id: uuid.UUID, body: FeedbackIn, ctx: Ctx = access(F, "connect.kb.read")):
    a = ctx.db.get(KbArticle, article_id)
    if a is None or not _visible(ctx, a) or a.status != "published":
        raise NotFound("Article not found")
    col = KbArticle.helpful if body.helpful else KbArticle.not_helpful
    ctx.db.execute(KbArticle.__table__.update().where(KbArticle.id == a.id).values({col.key: col + 1}))
    return {"ok": True}


