"""Achievements and portfolio (V4-07.04.02, D-PORT-01). Staff or the student record an achievement with optional
evidence; a different staff member verifies it; families and the student see verified entries only. House points
attached to an achievement are added to the student's house when it is verified, once."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.clock import institution_today
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import StoredFile
from ...core.scope import get_student, student_scope
from ...core.text import clean_plain
from ...core.uploads import accept_upload, require_clean
from .models import StudentAchievement

router = APIRouter(prefix="/api/v1", tags=["students-portfolio"])
F = "student.portfolio"
UPLOAD_OWNER = "portfolio_upload"
SELF_ROLES = {"guardian", "student"}


class AchievementIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    category: str = Field(pattern=r"^(academic|sports|arts|service|leadership|other)$")
    level: str = Field(pattern=r"^(class|school|inter_school|district|state|national|international)$")
    awarded_on: date
    description: str | None = Field(default=None, max_length=2000)
    evidence_file_id: uuid.UUID | None = None
    house_points: int = Field(default=0, ge=0, le=100)


class VerifyIn(BaseModel):
    decision: str = Field(pattern=r"^(verify|reject)$")
    note: str | None = Field(default=None, max_length=300)


def _out(ctx: Ctx, a: StudentAchievement) -> dict:
    return {"id": str(a.id), "student_id": str(a.student_id), "title": a.title, "category": a.category, "level": a.level,
            "awarded_on": a.awarded_on.isoformat(), "description": a.description, "house_points": a.house_points,
            "status": a.status, "has_evidence": a.evidence_file_id is not None, "recorded_by_me": a.created_by == ctx.user_id,
            "verified_at": a.verified_at.isoformat() if a.verified_at else None, "decision_note": a.decision_note}


def _is_self_service(ctx: Ctx) -> bool:
    roles = set(ctx.principal.roles)
    return bool(roles) and roles <= SELF_ROLES


@router.post("/portfolio/uploads", status_code=201)
async def upload_evidence(file: UploadFile = File(...), ctx: Ctx = access(F, "students.portfolio.create")):
    """Certificate or photo for an achievement (PDF/PNG/JPEG). Scanned before it can be attached."""
    data = await file.read()
    sf = accept_upload(ctx.db, ctx.tenant_id, purpose="evidence", filename=file.filename, content_type=file.content_type,
                       data=data, owner_type=UPLOAD_OWNER, owner_id=ctx.user_id)
    require_clean(sf)
    return {"file_id": str(sf.id), "scan_status": sf.scan_status}


@router.post("/students/{student_id}/achievements", status_code=201)
def add_achievement(student_id: uuid.UUID, body: AchievementIn, ctx: Ctx = access(F, "students.portfolio.create")):
    s = get_student(ctx, student_id)  # teachers: own sections; a student: only themself
    if "guardian" in ctx.principal.roles and not ctx.principal.has("students.portfolio.verify"):
        raise Forbidden("Families see achievements; the school records them", code="forbidden")
    if body.awarded_on > institution_today():
        raise Unprocessable("The award date is in the future", code="date_in_future")
    if body.house_points and _is_self_service(ctx):
        raise Forbidden("Only staff can attach house points", code="forbidden")
    a = StudentAchievement(student_id=s.id, title=clean_plain(body.title), category=body.category, level=body.level,
                           awarded_on=body.awarded_on, description=clean_plain(body.description) if body.description else None,
                           house_points=body.house_points, created_by=ctx.user_id)
    if body.evidence_file_id:
        sf = ctx.db.scalar(select(StoredFile).where(StoredFile.id == body.evidence_file_id).with_for_update())
        if sf is None or sf.owner_type != UPLOAD_OWNER or sf.owner_id != ctx.user_id:
            raise Unprocessable("Attach a file you uploaded for this achievement", code="file_invalid")
        require_clean(sf)
        a.evidence_file_id = sf.id
    ctx.db.add(a)
    ctx.db.flush()
    if a.evidence_file_id:
        sf.owner_type, sf.owner_id = "student_achievement", a.id  # bound: cannot be reused elsewhere
    ctx.audit("student.achievement.recorded", "student_achievement", a.id, after={"student_id": str(s.id), "title": a.title})
    return _out(ctx, a)


@router.get("/students/{student_id}/portfolio")
def portfolio(student_id: uuid.UUID, ctx: Ctx = access(F, "students.portfolio.read")):
    s = get_student(ctx, student_id)
    q = select(StudentAchievement).where(StudentAchievement.student_id == s.id)
    if _is_self_service(ctx):
        q = q.where((StudentAchievement.status == "verified") | (StudentAchievement.created_by == ctx.user_id))
    rows = list(ctx.db.scalars(q.order_by(StudentAchievement.awarded_on.desc())))
    verified = [a for a in rows if a.status == "verified"]
    return {"student_id": str(s.id), "items": [_out(ctx, a) for a in rows],
            "summary": {"verified": len(verified), "house_points": sum(a.house_points for a in verified),
                        "by_category": {c: sum(1 for a in verified if a.category == c) for c in {a.category for a in verified}}}}


@router.get("/portfolio/pending")
def pending(ctx: Ctx = access(F, "students.portfolio.verify")):
    rows = ctx.db.scalars(select(StudentAchievement).where(StudentAchievement.status == "submitted",
                                                          StudentAchievement.student_id.in_(student_scope(ctx)))
                          .order_by(StudentAchievement.created_at).limit(200))
    return [_out(ctx, a) for a in rows]


@router.post("/portfolio/achievements/{achievement_id}/decision")
def decide(achievement_id: uuid.UUID, body: VerifyIn, ctx: Ctx = access(F, "students.portfolio.verify")):
    from ..campus.models import Club, ClubMember

    a = ctx.db.scalar(select(StudentAchievement).where(StudentAchievement.id == achievement_id,
                                                      StudentAchievement.student_id.in_(student_scope(ctx))).with_for_update())
    if a is None:
        raise NotFound("Achievement not found")
    if a.status != "submitted":
        raise Conflict("Already decided", code="invalid_state")
    if a.created_by == ctx.user_id:
        raise Forbidden("Someone else must verify an achievement you recorded", code="separation_of_duties")
    a.status = "verified" if body.decision == "verify" else "rejected"
    a.verified_by, a.verified_at = ctx.user_id, datetime.now(UTC)
    a.decision_note = clean_plain(body.note) if body.note else None
    house = None
    if a.status == "verified" and a.house_points:
        house = ctx.db.scalar(select(Club).join(ClubMember, ClubMember.club_id == Club.id).where(
            Club.kind == "house", ClubMember.student_id == a.student_id).with_for_update())
        if house is not None:
            house.points += a.house_points
            ctx.audit("club.points", "club", house.id, after={"delta": a.house_points, "total": house.points},
                      reason=f"Achievement: {a.title}")
    ctx.audit(f"student.achievement.{a.status}", "student_achievement", a.id, after={"note": a.decision_note})
    return {**_out(ctx, a), "house": {"id": str(house.id), "name": house.name, "points": house.points} if house else None}
