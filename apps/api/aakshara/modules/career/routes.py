"""Aakshara Career (V4-18): employers, placement drives, consent-based profiles, applications/offers,
internships, alumni directory, research projects (restricted) and accreditation evidence (no scores)."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import get_student, student_scope
from ...core.text import clean_plain
from ..academics.models import Enrollment, Program, Section
from ..students.models import Student
from .models import (
    AccreditationEvidence,
    AlumniProfile,
    Employer,
    Internship,
    PlacementApplication,
    PlacementDrive,
    PlacementOffer,
    ProfileShareConsent,
    ResearchProject,
)

router = APIRouter(prefix="/api/v1/career", tags=["career"])
PL = "career.placements"


def _now() -> datetime:
    return datetime.now(UTC)


def _sid(v):
    return str(v) if v is not None else None


def _own_student(ctx: Ctx) -> Student:
    s = ctx.db.scalar(select(Student).where(Student.user_id == ctx.user_id))
    if s is None:
        raise Forbidden("Student profile required", code="student_required")
    return s


def _active_consent(ctx: Ctx, student_id: uuid.UUID) -> ProfileShareConsent | None:
    return ctx.db.scalar(select(ProfileShareConsent).where(ProfileShareConsent.student_id == student_id,
                                                           ProfileShareConsent.revoked_at.is_(None)))


# ---------------- Employers ----------------

class EmployerIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    sector: str | None = Field(default=None, max_length=80)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    notes: str | None = Field(default=None, max_length=2000)


@router.get("/employers")
def employers(ctx: Ctx = access(PL, "career.placement.read")):
    return [{"id": str(e.id), "name": e.name, "sector": e.sector, "contact_name": e.contact_name}
            for e in ctx.db.scalars(select(Employer).order_by(Employer.name))]


@router.post("/employers", status_code=201)
def create_employer(body: EmployerIn, ctx: Ctx = access(PL, "career.placement.administer")):
    e = Employer(tenant_id=ctx.tenant_id, name=clean_plain(body.name), sector=body.sector, contact_name=body.contact_name,
                 contact_email=body.contact_email, notes=clean_plain(body.notes) if body.notes else None, created_by=ctx.user_id)
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("career.employer_created", "employer", e.id, after={"name": e.name})
    return {"id": str(e.id)}


# ---------------- Drives ----------------

class DriveIn(BaseModel):
    employer_id: uuid.UUID
    role_title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    eligible_program_codes: list[str] = []
    min_semester: int | None = Field(default=None, ge=1, le=12)
    ctc_minor: int | None = Field(default=None, ge=0)
    drive_date: date | None = None


def _drive_out(d: PlacementDrive) -> dict:
    return {"id": str(d.id), "employer_id": str(d.employer_id), "role_title": d.role_title, "description": d.description,
            "eligible_program_codes": d.eligible_program_codes, "min_semester": d.min_semester, "ctc_minor": d.ctc_minor,
            "drive_date": d.drive_date.isoformat() if d.drive_date else None, "status": d.status}


@router.get("/drives")
def drives(ctx: Ctx = access(PL, "career.placement.read")):
    """Drives with employer names. Staff also get applicant counts; a student gets their own eligibility and stage."""
    rows = list(ctx.db.scalars(select(PlacementDrive).order_by(PlacementDrive.created_at.desc())))
    emp = {e.id: e.name for e in ctx.db.scalars(select(Employer))}
    me = ctx.db.scalar(select(Student).where(Student.user_id == ctx.user_id)) if "student" in ctx.principal.roles else None
    staff = ctx.principal.has("career.placement.administer")
    counts = dict(ctx.db.execute(select(PlacementApplication.drive_id, func.count()).group_by(PlacementApplication.drive_id)).all()) \
        if staff else {}
    mine = {a.drive_id: a.stage for a in ctx.db.scalars(select(PlacementApplication).where(
        PlacementApplication.student_id == me.id))} if me else {}
    out = []
    for d in rows:
        x = {**_drive_out(d), "employer": emp.get(d.employer_id)}
        if staff:
            x["applicants"] = int(counts.get(d.id, 0))
        if me:
            ok, why = _eligible(ctx, d, me.id)
            x.update({"eligible": ok, "eligibility": why, "my_stage": mine.get(d.id)})
        out.append(x)
    return out


class DriveStatusIn(BaseModel):
    status: str = Field(pattern=r"^(open|closed|completed)$")


@router.post("/drives/{drive_id}/status")
def drive_status(drive_id: uuid.UUID, body: DriveStatusIn, ctx: Ctx = access(PL, "career.placement.administer")):
    d = ctx.db.get(PlacementDrive, drive_id, with_for_update=True)
    if d is None:
        raise NotFound("Drive not found")
    d.status = body.status
    ctx.audit("career.drive_status", "placement_drive", d.id, after={"status": d.status})
    return _drive_out(d)


@router.get("/me")
def my_placements(ctx: Ctx = access(PL, "career.placement.apply")):
    """A student's consent, applications and offers."""
    s = _own_student(ctx)
    c = _active_consent(ctx, s.id)
    rows = ctx.db.execute(select(PlacementApplication, PlacementDrive, Employer)
                          .join(PlacementDrive, PlacementDrive.id == PlacementApplication.drive_id)
                          .join(Employer, Employer.id == PlacementDrive.employer_id)
                          .where(PlacementApplication.student_id == s.id)
                          .order_by(PlacementApplication.created_at.desc())).all()
    offers = {o.application_id: o for o in ctx.db.scalars(select(PlacementOffer).where(
        PlacementOffer.application_id.in_([a.id for a, _, _ in rows])))} if rows else {}
    return {"consent": {"active": c is not None, "headline": c.headline if c else None,
                        "granted_at": c.granted_at.isoformat() if c else None},
            "applications": [{"id": str(a.id), "drive_id": str(d.id), "role_title": d.role_title, "employer": e.name,
                              "stage": a.stage, "drive_date": d.drive_date.isoformat() if d.drive_date else None,
                              "offer": ({"id": str(offers[a.id].id), "status": offers[a.id].status,
                                         "ctc_minor": offers[a.id].ctc_minor} if a.id in offers else None)}
                             for a, d, e in rows]}


@router.post("/drives", status_code=201)
def create_drive(body: DriveIn, ctx: Ctx = access(PL, "career.placement.administer")):
    if ctx.db.get(Employer, body.employer_id) is None:
        raise Unprocessable("Unknown employer", code="employer_unknown")
    d = PlacementDrive(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **{**body.model_dump(),
                       "role_title": clean_plain(body.role_title),
                       "description": clean_plain(body.description) if body.description else None})
    ctx.db.add(d)
    ctx.db.flush()
    ctx.audit("career.drive_created", "placement_drive", d.id, after={"role": d.role_title})
    return {"id": str(d.id)}


def _eligible(ctx: Ctx, drive: PlacementDrive, student_id: uuid.UUID) -> tuple[bool, str]:
    row = ctx.db.execute(select(Section, Program).join(Enrollment, Enrollment.section_id == Section.id)
                         .join(Program, Program.id == Section.program_id, isouter=True)
                         .where(Enrollment.student_id == student_id, Enrollment.status == "active")).first()
    if row is None:
        return False, "no_active_enrollment"
    sec, prog = row
    if drive.eligible_program_codes and (prog is None or prog.code not in drive.eligible_program_codes):
        return False, "program_not_eligible"
    if drive.min_semester and (sec.semester or 0) < drive.min_semester:
        return False, "semester_below_minimum"
    return True, "eligible"


# ---------------- Consent-based profile sharing ----------------

class ConsentIn(BaseModel):
    headline: str | None = Field(default=None, max_length=200)
    resume_file_id: uuid.UUID | None = None


@router.post("/profile-consent", status_code=201)
def grant_consent(body: ConsentIn, ctx: Ctx = access(PL, "career.placement.apply")):
    s = _own_student(ctx)
    if _active_consent(ctx, s.id):
        raise Conflict("Consent already active", code="consent_active")
    c = ProfileShareConsent(tenant_id=ctx.tenant_id, student_id=s.id, granted_at=_now(), resume_file_id=body.resume_file_id,
                            headline=clean_plain(body.headline) if body.headline else None)
    ctx.db.add(c)
    ctx.db.flush()
    ctx.audit("career.consent_granted", "student", s.id)
    return {"id": str(c.id)}


@router.post("/profile-consent/revoke")
def revoke_consent(ctx: Ctx = access(PL, "career.placement.apply")):
    s = _own_student(ctx)
    c = _active_consent(ctx, s.id)
    if c is None:
        raise NotFound("No active consent")
    c.revoked_at = _now()
    ctx.audit("career.consent_revoked", "student", s.id)
    return {"revoked": True}


@router.post("/drives/{drive_id}/apply", status_code=201)
def apply(drive_id: uuid.UUID, ctx: Ctx = access(PL, "career.placement.apply")):
    s = _own_student(ctx)
    d = ctx.db.get(PlacementDrive, drive_id)
    if d is None or d.status != "open":
        raise NotFound("Open drive not found")
    if _active_consent(ctx, s.id) is None:
        raise Unprocessable("Grant profile-sharing consent before applying", code="consent_required")
    ok, why = _eligible(ctx, d, s.id)
    if not ok:
        raise Unprocessable("Not eligible for this drive", code="not_eligible", details={"reason": why})
    if ctx.db.scalar(select(PlacementApplication).where(PlacementApplication.drive_id == d.id,
                                                       PlacementApplication.student_id == s.id)):
        raise Conflict("Already applied", code="already_applied")
    a = PlacementApplication(tenant_id=ctx.tenant_id, drive_id=d.id, student_id=s.id, created_by=ctx.user_id)
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("career.applied", "placement_application", a.id)
    return {"id": str(a.id), "stage": a.stage}


@router.get("/drives/{drive_id}/applicants")
def applicants(drive_id: uuid.UUID, ctx: Ctx = access(PL, "career.placement.administer")):
    """Employer-facing view: only applicants with ACTIVE consent; minimal authorised fields."""
    d = ctx.db.get(PlacementDrive, drive_id)
    if d is None:
        raise NotFound("Drive not found")
    out = []
    for a, s in ctx.db.execute(select(PlacementApplication, Student).join(Student, Student.id == PlacementApplication.student_id)
                               .where(PlacementApplication.drive_id == d.id)):
        c = _active_consent(ctx, s.id)
        if c is None:
            out.append({"application_id": str(a.id), "stage": a.stage, "profile": "withdrawn_consent"})
            continue
        o = ctx.db.scalar(select(PlacementOffer).where(PlacementOffer.application_id == a.id))
        out.append({"application_id": str(a.id), "stage": a.stage, "name": s.full_name, "headline": c.headline,
                    "resume_file_id": _sid(c.resume_file_id),
                    "offer": {"id": str(o.id), "status": o.status, "ctc_minor": o.ctc_minor} if o else None})
    return out


class StageIn(BaseModel):
    stage: str = Field(pattern=r"^(shortlisted|interview|rejected|withdrawn)$")


@router.post("/applications/{app_id}/stage")
def set_stage(app_id: uuid.UUID, body: StageIn, ctx: Ctx = access(PL, "career.placement.administer")):
    a = ctx.db.get(PlacementApplication, app_id, with_for_update=True)
    if a is None:
        raise NotFound("Application not found")
    if a.stage == "offered":
        raise Conflict("Application already has an offer", code="already_offered")
    a.stage = body.stage
    ctx.audit("career.stage", "placement_application", a.id, after={"stage": body.stage})
    return {"stage": a.stage}


class OfferIn(BaseModel):
    ctc_minor: int | None = Field(default=None, ge=0)


@router.post("/applications/{app_id}/offer", status_code=201)
def make_offer(app_id: uuid.UUID, body: OfferIn, ctx: Ctx = access(PL, "career.placement.administer")):
    a = ctx.db.get(PlacementApplication, app_id, with_for_update=True)
    if a is None:
        raise NotFound("Application not found")
    existing = ctx.db.scalar(select(PlacementOffer).where(PlacementOffer.application_id == a.id))
    if existing:
        return {"id": str(existing.id), "status": existing.status, "duplicate": True}
    o = PlacementOffer(tenant_id=ctx.tenant_id, application_id=a.id, ctc_minor=body.ctc_minor, created_by=ctx.user_id)
    ctx.db.add(o)
    a.stage = "offered"
    ctx.db.flush()
    ctx.audit("career.offer", "placement_offer", o.id, after={"ctc_minor": body.ctc_minor})
    return {"id": str(o.id), "status": o.status, "duplicate": False}


class OfferDecisionIn(BaseModel):
    accept: bool


@router.post("/offers/{offer_id}/decision")
def offer_decision(offer_id: uuid.UUID, body: OfferDecisionIn, ctx: Ctx = access(PL, "career.placement.apply")):
    s = _own_student(ctx)
    o = ctx.db.get(PlacementOffer, offer_id, with_for_update=True)
    a = ctx.db.get(PlacementApplication, o.application_id) if o else None
    if o is None or a.student_id != s.id:
        raise NotFound("Offer not found")
    if o.status != "offered":
        raise Conflict("Offer already decided", code="already_decided")
    o.status = "accepted" if body.accept else "declined"
    o.accepted_at = _now() if body.accept else None
    ctx.audit("career.offer_decision", "placement_offer", o.id, after={"status": o.status})
    return {"status": o.status}


@router.get("/reports/placements")
def placement_report(ctx: Ctx = access(PL, "career.placement.read")):
    """Placed = distinct students with an accepted offer (one student counts once)."""
    rows = ctx.db.execute(select(PlacementApplication.student_id, PlacementOffer.status)
                          .join(PlacementOffer, PlacementOffer.application_id == PlacementApplication.id)).all()
    placed = {sid for sid, st in rows if st == "accepted"}
    return {"offers": len(rows), "accepted_offers": sum(1 for _, st in rows if st == "accepted"),
            "students_placed": len(placed),
            "definitions": {"students_placed": "Distinct students with at least one accepted offer"}}


# ---------------- Internships ----------------

class InternshipIn(BaseModel):
    student_id: uuid.UUID
    organisation: str = Field(min_length=2, max_length=200)
    mentor_name: str | None = Field(default=None, max_length=200)
    start_date: date
    end_date: date


@router.get("/internships")
def internships(ctx: Ctx = access("career.internships", "career.internship.read")):
    stmt = select(Internship).where(Internship.student_id.in_(student_scope(ctx))).order_by(Internship.start_date.desc())
    rows = list(ctx.db.scalars(stmt))
    sts = {st.id: st for st in ctx.db.scalars(select(Student).where(Student.id.in_({i.student_id for i in rows})))}
    return [{"id": str(i.id), "student_id": str(i.student_id), "organisation": i.organisation, "status": i.status,
             "full_name": sts[i.student_id].full_name if i.student_id in sts else None,
             "admission_no": sts[i.student_id].admission_no if i.student_id in sts else None,
             "mentor_name": i.mentor_name, "start_date": i.start_date.isoformat(), "end_date": i.end_date.isoformat()}
            for i in rows]


@router.post("/internships", status_code=201)
def create_internship(body: InternshipIn, ctx: Ctx = access("career.internships", "career.internship.administer")):
    s = get_student(ctx, body.student_id)
    if body.end_date < body.start_date:
        raise Unprocessable("End before start", code="invalid_dates")
    i = Internship(tenant_id=ctx.tenant_id, student_id=s.id, organisation=clean_plain(body.organisation),
                   mentor_name=body.mentor_name, start_date=body.start_date, end_date=body.end_date, created_by=ctx.user_id)
    ctx.db.add(i)
    ctx.db.flush()
    return {"id": str(i.id)}


class CompleteIn(BaseModel):
    employer_feedback: str | None = Field(default=None, max_length=2000)


@router.post("/internships/{iid}/complete")
def complete_internship(iid: uuid.UUID, body: CompleteIn, ctx: Ctx = access("career.internships", "career.internship.administer")):
    i = ctx.db.get(Internship, iid)
    if i is None:
        raise NotFound("Internship not found")
    get_student(ctx, i.student_id)
    if i.status != "ongoing":
        raise Conflict("Internship not ongoing", code="invalid_transition")
    i.status, i.employer_feedback = "completed", clean_plain(body.employer_feedback) if body.employer_feedback else None
    from ...core.outbox import emit

    emit(ctx.db, "documents.issue_requested", f"internship:{i.id}", {"doc_type": "internship_certificate",
         "subject_type": "student", "subject_id": str(i.student_id), "source_key": f"internship:{i.id}",
         "requested_by": str(ctx.user_id), "data": {"organisation": i.organisation,
         "start_date": i.start_date.isoformat(), "end_date": i.end_date.isoformat()}})
    ctx.audit("career.internship_completed", "internship", i.id)
    return {"status": i.status, "certificate": "requested"}


# ---------------- Alumni ----------------

class AlumniIn(BaseModel):
    opt_in_directory: bool
    headline: str | None = Field(default=None, max_length=200)
    mentor_available: bool = False


@router.get("/alumni/me")
def alumni_me_get(ctx: Ctx = access("career.alumni", "career.alumni.read")):
    s = _own_student(ctx)
    p = ctx.db.scalar(select(AlumniProfile).where(AlumniProfile.student_id == s.id))
    return {"opt_in_directory": bool(p and p.opt_in_directory), "headline": p.headline if p else None,
            "mentor_available": bool(p and p.mentor_available), "graduation_year": p.graduation_year if p else None}


@router.put("/alumni/me")
def alumni_me(body: AlumniIn, ctx: Ctx = access("career.alumni", "career.alumni.read")):
    s = _own_student(ctx)
    p = ctx.db.scalar(select(AlumniProfile).where(AlumniProfile.student_id == s.id))
    if p is None:
        p = AlumniProfile(tenant_id=ctx.tenant_id, student_id=s.id)
        ctx.db.add(p)
    p.opt_in_directory, p.mentor_available = body.opt_in_directory, body.mentor_available
    p.headline = clean_plain(body.headline) if body.headline else None
    ctx.audit("career.alumni_profile", "student", s.id, after={"opt_in": body.opt_in_directory})
    return {"opt_in_directory": p.opt_in_directory}


@router.get("/alumni/directory")
def alumni_directory(ctx: Ctx = access("career.alumni", "career.alumni.read")):
    """Only opted-in profiles; name + headline only."""
    rows = ctx.db.execute(select(AlumniProfile, Student).join(Student, Student.id == AlumniProfile.student_id)
                          .where(AlumniProfile.opt_in_directory.is_(True)))
    return [{"name": s.full_name, "headline": p.headline, "graduation_year": p.graduation_year,
             "mentor_available": p.mentor_available} for p, s in rows]


# ---------------- Research (restricted) ----------------

class ResearchIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    member_user_ids: list[uuid.UUID] = []
    funding_agency: str | None = Field(default=None, max_length=200)
    grant_minor: int | None = Field(default=None, ge=0)
    ethics_required: bool = False


def _can_see_research(ctx: Ctx, r: ResearchProject) -> bool:
    if not r.restricted or ctx.principal.has_role("institution_owner", "research_coordinator", "auditor"):
        return True
    return ctx.user_id == r.pi_user_id or str(ctx.user_id) in (r.member_user_ids or [])


def _names(ctx: Ctx, ids) -> dict:
    from ..identity.models import User

    ids = {uuid.UUID(str(i)) for i in ids if i}
    return {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


@router.get("/research")
def research(ctx: Ctx = access("career.research", "career.research.read")):
    rows = [r for r in ctx.db.scalars(select(ResearchProject).order_by(ResearchProject.created_at.desc())) if _can_see_research(ctx, r)]
    names = _names(ctx, [r.pi_user_id for r in rows])
    return [{"id": str(r.id), "title": r.title, "status": r.status, "ethics_status": r.ethics_status,
             "funding_agency": r.funding_agency, "restricted": r.restricted, "pi": names.get(r.pi_user_id),
             "is_pi": r.pi_user_id == ctx.user_id, "members": len(r.member_user_ids or []),
             "milestones": len(r.milestones or []), "publications": len(r.publications or []),
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]


@router.get("/research/people")
def research_people(ctx: Ctx = access("career.research", "career.research.administer")):
    """Active staff who can be added to a project team."""
    from ..identity.models import User
    from ..tenancy.models import Membership

    rows = ctx.db.execute(select(User.id, User.full_name, Membership.roles).join(Membership, Membership.user_id == User.id)
                          .where(Membership.status == "active").order_by(User.full_name)).all()
    return [{"id": str(uid), "name": n} for uid, n, roles in rows
            if not set(roles or []) <= {"student", "guardian", "alumni"}]


@router.post("/research", status_code=201)
def create_research(body: ResearchIn, ctx: Ctx = access("career.research", "career.research.administer")):
    r = ResearchProject(tenant_id=ctx.tenant_id, title=clean_plain(body.title), pi_user_id=ctx.user_id,
                        member_user_ids=[str(u) for u in body.member_user_ids], funding_agency=body.funding_agency,
                        grant_minor=body.grant_minor, ethics_status="pending" if body.ethics_required else "not_required",
                        created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("career.research_created", "research_project", r.id, after={"title": r.title})
    return {"id": str(r.id)}


@router.get("/research/{rid}")
def research_detail(rid: uuid.UUID, ctx: Ctx = access("career.research", "career.research.read")):
    r = ctx.db.get(ResearchProject, rid)
    if r is None or not _can_see_research(ctx, r):
        raise NotFound("Project not found")
    names = _names(ctx, [r.pi_user_id, *(r.member_user_ids or [])])
    team = r.pi_user_id == ctx.user_id or str(ctx.user_id) in (r.member_user_ids or [])
    return {"id": str(r.id), "title": r.title, "milestones": r.milestones, "publications": r.publications,
            "ethics_status": r.ethics_status, "grant_minor": r.grant_minor, "funding_agency": r.funding_agency,
            "status": r.status, "pi": names.get(r.pi_user_id), "is_pi": r.pi_user_id == ctx.user_id,
            "members": [names.get(uuid.UUID(m)) or "Former member" for m in (r.member_user_ids or [])],
            "can_update": team, "can_decide_ethics": r.ethics_status == "pending" and r.pi_user_id != ctx.user_id
            and ctx.principal.has("career.research.administer")}


class ResearchUpdateIn(BaseModel):
    kind: str = Field(pattern=r"^(milestone|publication)$")
    title: str = Field(min_length=3, max_length=300)
    on: date | None = None
    detail: str | None = Field(default=None, max_length=500)


@router.post("/research/{rid}/updates", status_code=201)
def research_update(rid: uuid.UUID, body: ResearchUpdateIn, ctx: Ctx = access("career.research", "career.research.read")):
    """Project team adds a milestone or publication (append-only, audited)."""
    r = ctx.db.get(ResearchProject, rid)
    if r is None or not _can_see_research(ctx, r):
        raise NotFound("Project not found")
    if r.pi_user_id != ctx.user_id and str(ctx.user_id) not in (r.member_user_ids or []):
        raise Forbidden("Only the project team can add updates", code="not_project_member")
    item = {"title": clean_plain(body.title), "on": body.on.isoformat() if body.on else None,
            "detail": clean_plain(body.detail) if body.detail else None, "by": str(ctx.user_id),
            "at": datetime.now(UTC).isoformat()}
    if body.kind == "milestone":
        r.milestones = [*(r.milestones or []), item]
    else:
        r.publications = [*(r.publications or []), item]
    ctx.audit(f"career.research_{body.kind}_added", "research_project", r.id, after={"title": item["title"]})
    return item


class EthicsIn(BaseModel):
    approve: bool
    reason: str = Field(min_length=3, max_length=500)


@router.post("/research/{rid}/ethics")
def ethics_decision(rid: uuid.UUID, body: EthicsIn, ctx: Ctx = access("career.research", "career.research.administer")):
    r = ctx.db.get(ResearchProject, rid)
    if r is None:
        raise NotFound("Project not found")
    if r.pi_user_id == ctx.user_id:
        raise Forbidden("Principal investigator cannot approve own ethics review", code="self_approval_forbidden")
    if r.ethics_status != "pending":
        raise Conflict("No pending ethics review", code="invalid_transition")
    r.ethics_status = "approved" if body.approve else "rejected"
    ctx.audit("career.ethics_decided", "research_project", r.id, after={"status": r.ethics_status}, reason=body.reason)
    return {"ethics_status": r.ethics_status}


# ---------------- Accreditation evidence (no scores) ----------------

class EvidenceIn(BaseModel):
    framework: str = Field(pattern=r"^(IQAC|NAAC|NBA|NIRF|AISHE)$")
    criterion: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=3, max_length=300)
    period: str = Field(pattern=r"^\d{4}(-\d{2})?$")
    file_id: uuid.UUID | None = None
    source_lineage: str | None = Field(default=None, max_length=2000)


@router.get("/accreditation/evidence")
def evidence(framework: str | None = None, ctx: Ctx = access("career.accreditation", "career.accreditation.read")):
    stmt = select(AccreditationEvidence).order_by(AccreditationEvidence.criterion)
    if framework:
        stmt = stmt.where(AccreditationEvidence.framework == framework)
    return {"items": [{"id": str(e.id), "framework": e.framework, "criterion": e.criterion, "title": e.title,
                       "period": e.period, "status": e.status, "source_lineage": e.source_lineage}
                      for e in ctx.db.scalars(stmt)],
            "notice": "Evidence repository only. Aakshara does not compute or claim accreditation scores or certification."}


@router.post("/accreditation/evidence", status_code=201)
def add_evidence(body: EvidenceIn, ctx: Ctx = access("career.accreditation", "career.accreditation.administer")):
    e = AccreditationEvidence(tenant_id=ctx.tenant_id, created_by=ctx.user_id, **{**body.model_dump(),
                              "title": clean_plain(body.title)})
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("accreditation.evidence_added", "accreditation_evidence", e.id, after={"framework": e.framework})
    return {"id": str(e.id)}


@router.post("/accreditation/evidence/{eid}/review")
def review_evidence(eid: uuid.UUID, ctx: Ctx = access("career.accreditation", "career.accreditation.administer")):
    e = ctx.db.get(AccreditationEvidence, eid)
    if e is None:
        raise NotFound("Evidence not found")
    if e.created_by == ctx.user_id:
        raise Forbidden("Reviewer must differ from author", code="self_approval_forbidden")
    e.status, e.reviewer_user_id = "reviewed", ctx.user_id
    ctx.audit("accreditation.reviewed", "accreditation_evidence", e.id)
    return {"status": e.status}
