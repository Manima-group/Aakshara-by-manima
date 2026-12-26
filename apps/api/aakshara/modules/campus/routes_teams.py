"""Teams: training schedule, fixtures and competitions, attendance, travel consent for away fixtures, and results that
become achievements (V4-17.02.01, D-TEAM-01). The coach (club.coach_user_id) or a sports administrator runs a team;
guardians decide travel for their own child; achievements from a result go to the portfolio for a second person to
verify (D-PORT-01)."""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import get_student, student_scope
from ...core.text import clean_plain
from .common import aware, get_or_404, now
from .models import Club, ClubMember, TeamSession, TeamSessionMember

router = APIRouter(prefix="/api/v1/campus", tags=["campus-teams"])
F = "campus.sports"


class SessionIn(BaseModel):
    kind: str = Field(pattern="^(training|fixture)$")
    title: str = Field(min_length=2, max_length=200)
    starts_at: datetime
    venue: str = Field(min_length=2, max_length=200)
    opponent: str | None = Field(default=None, max_length=200)
    competition: str | None = Field(default=None, max_length=200)
    away: bool = False


class Mark(BaseModel):
    student_id: uuid.UUID
    status: str = Field(pattern="^(present|absent|excused)$")


class AttendanceIn(BaseModel):
    marks: list[Mark] = Field(min_length=1, max_length=200)


class ConsentIn(BaseModel):
    student_id: uuid.UUID
    decision: str = Field(pattern="^(give|decline)$")


class Award(BaseModel):
    student_id: uuid.UUID
    title: str = Field(min_length=3, max_length=200)
    level: str = Field(pattern=r"^(class|school|inter_school|district|state|national|international)$")


class ResultIn(BaseModel):
    result: str = Field(min_length=2, max_length=300)
    achievements: list[Award] = Field(default_factory=list, max_length=50)


def _runs(ctx: Ctx, c: Club) -> None:
    if not (ctx.principal.has("campus.event.administer") or c.coach_user_id == ctx.user_id):
        raise Forbidden("Only the coach or a sports administrator can do this", code="not_team_coach")


def _session(ctx: Ctx, session_id) -> tuple[TeamSession, Club]:
    s = get_or_404(ctx, TeamSession, session_id, "Session", lock=True)
    return s, ctx.db.get(Club, s.club_id)


def _members(ctx: Ctx, c: Club) -> list[uuid.UUID]:
    return list(ctx.db.scalars(select(ClubMember.student_id).where(ClubMember.club_id == c.id)))


def _out(s: TeamSession, rows: list[TeamSessionMember] | None = None) -> dict:
    out = {"id": str(s.id), "club_id": str(s.club_id), "kind": s.kind, "title": s.title, "starts_at": s.starts_at.isoformat(),
           "venue": s.venue, "opponent": s.opponent, "competition": s.competition, "away": s.away, "status": s.status,
           "result": s.result}
    if rows is not None:
        out["members"] = [{"student_id": str(m.student_id), "attendance": m.attendance, "travel_consent": m.travel_consent}
                          for m in rows]
    return out


@router.post("/clubs/{club_id}/sessions", status_code=201)
def add_session(club_id: uuid.UUID, body: SessionIn, ctx: Ctx = access(F, "campus.event.read")):
    c = get_or_404(ctx, Club, club_id, "Club")
    _runs(ctx, c)
    if c.kind == "house":
        raise Unprocessable("Schedule sessions for a team or club, not a house", code="not_a_team")
    if body.away and body.kind != "fixture":
        raise Unprocessable("Only fixtures can be away", code="away_training")
    s = TeamSession(club_id=c.id, kind=body.kind, title=clean_plain(body.title), starts_at=aware(body.starts_at),
                    venue=clean_plain(body.venue), opponent=clean_plain(body.opponent) if body.opponent else None,
                    competition=clean_plain(body.competition) if body.competition else None, away=body.away)
    ctx.db.add(s)
    ctx.db.flush()
    rows = [TeamSessionMember(session_id=s.id, student_id=sid, travel_consent="pending" if s.away else "not_needed")
            for sid in _members(ctx, c)]
    ctx.db.add_all(rows)
    ctx.audit("team.session_scheduled", "team_session", s.id, after={"kind": s.kind, "away": s.away, "members": len(rows)})
    return _out(s, rows)


@router.get("/clubs/{club_id}/sessions")
def list_sessions(club_id: uuid.UUID, ctx: Ctx = access(F, "campus.event.read")):
    c = get_or_404(ctx, Club, club_id, "Club")
    return [_out(s) for s in ctx.db.scalars(select(TeamSession).where(TeamSession.club_id == c.id)
                                             .order_by(TeamSession.starts_at))]


@router.get("/sessions/{session_id}")
def get_session(session_id: uuid.UUID, ctx: Ctx = access(F, "campus.event.read")):
    s = get_or_404(ctx, TeamSession, session_id, "Session")
    rows = list(ctx.db.scalars(select(TeamSessionMember).where(TeamSessionMember.session_id == s.id,
                                                               TeamSessionMember.student_id.in_(student_scope(ctx)))))
    return _out(s, rows)  # families and students see only their own child's line


@router.post("/sessions/{session_id}/travel-consent")
def travel_consent(session_id: uuid.UUID, body: ConsentIn, ctx: Ctx = access(F, "campus.event.register")):
    from .routes_facilities import _is_own_guardian

    s, _ = _session(ctx, session_id)
    stu = get_student(ctx, body.student_id)
    if not _is_own_guardian(ctx, stu.id):
        raise Forbidden("Only the child's verified guardian can decide travel", code="not_guardian")
    m = ctx.db.scalar(select(TeamSessionMember).where(TeamSessionMember.session_id == s.id,
                                                      TeamSessionMember.student_id == stu.id).with_for_update())
    if m is None or m.travel_consent == "not_needed":
        raise NotFound("No travel decision is needed for this child")
    if s.status != "scheduled" or aware(s.starts_at) <= now():
        raise Conflict("This fixture has already started or finished", code="session_closed")
    m.travel_consent = "given" if body.decision == "give" else "declined"
    m.consent_by, m.consent_at = ctx.user_id, now()
    ctx.audit("team.travel_consent", "team_session", s.id, after={"student_id": str(stu.id), "decision": m.travel_consent})
    return {"student_id": str(stu.id), "travel_consent": m.travel_consent}


@router.post("/sessions/{session_id}/attendance")
def mark_attendance(session_id: uuid.UUID, body: AttendanceIn, ctx: Ctx = access(F, "campus.event.read")):
    s, c = _session(ctx, session_id)
    _runs(ctx, c)
    if s.status == "cancelled":
        raise Conflict("Session was cancelled", code="session_closed")
    rows = {m.student_id: m for m in ctx.db.scalars(select(TeamSessionMember).where(TeamSessionMember.session_id == s.id))}
    for mk in body.marks:
        m = rows.get(mk.student_id)
        if m is None:
            raise Unprocessable("Not on this team's list", code="not_team_member", details={"student_id": str(mk.student_id)})
        if mk.status == "present" and s.away and m.travel_consent != "given":
            raise Unprocessable("A student cannot travel to an away fixture without guardian consent",
                                code="travel_consent_missing", details={"student_id": str(mk.student_id)})
        m.attendance = mk.status
    ctx.audit("team.attendance", "team_session", s.id, after={"marked": len(body.marks)})
    return _out(s, list(rows.values()))


@router.post("/sessions/{session_id}/result")
def record_result(session_id: uuid.UUID, body: ResultIn, ctx: Ctx = access(F, "campus.event.read")):
    """Record the result; each award becomes a portfolio achievement waiting for a second person to verify."""
    from ..students.models import StudentAchievement

    s, c = _session(ctx, session_id)
    _runs(ctx, c)
    if s.kind != "fixture" or s.status != "scheduled":
        raise Conflict("Results are recorded once, for fixtures", code="invalid_state")
    present = {m.student_id for m in ctx.db.scalars(select(TeamSessionMember).where(
        TeamSessionMember.session_id == s.id, TeamSessionMember.attendance == "present"))}
    made = []
    for a in body.achievements:
        if a.student_id not in present:
            raise Unprocessable("Awards go to students who took part", code="not_present",
                                details={"student_id": str(a.student_id)})
        ach = StudentAchievement(student_id=a.student_id, title=clean_plain(a.title), category="sports", level=a.level,
                                 awarded_on=s.starts_at.date(), description=f"{s.title}: {clean_plain(body.result)}"[:2000],
                                 created_by=ctx.user_id)
        ctx.db.add(ach)
        ctx.db.flush()
        made.append(str(ach.id))
    s.status, s.result = "completed", clean_plain(body.result)
    ctx.audit("team.result", "team_session", s.id, after={"result": s.result, "achievements": len(made)})
    return {**_out(s), "achievements": made}


@router.get("/sessions/for-student/{student_id}")
def sessions_for_student(student_id: uuid.UUID, ctx: Ctx = access(F, "campus.event.read")):
    """Upcoming training and fixtures for one child, with the travel decision still needed (family view)."""
    stu = get_student(ctx, student_id)
    rows = ctx.db.execute(select(TeamSession, TeamSessionMember, Club).join(
        TeamSessionMember, TeamSessionMember.session_id == TeamSession.id).join(Club, Club.id == TeamSession.club_id).where(
        TeamSessionMember.student_id == stu.id, TeamSession.status == "scheduled", TeamSession.starts_at > now())
        .order_by(TeamSession.starts_at).limit(50)).all()
    return [{**_out(s), "team": c.name, "travel_consent": m.travel_consent} for s, m, c in rows]
