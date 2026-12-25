"""Admissions CRM, public application, seats, merit, offers, conversion (V4-06)."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select

from ...core.access import Ctx, access, client_ip, public
from ...core.errors import Conflict, FeatureDenied, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.text import clean_plain
from ...core.uploads import accept_upload, require_clean
from ...db import apply_context
from ...security import ratelimit
from ...security.captcha import verify_captcha
from ..academics.models import AcademicYear
from ..entitlements.resolver import resolve
from ..tenancy.models import Tenant
from . import funnel as funnel_cfg
from . import service as svc
from .models import (
    Application,
    ApplicationDocument,
    AssessmentSlot,
    Campaign,
    Lead,
    LeadActivity,
    MeritList,
    Offer,
    SeatPool,
    SeatReservation,
)

router = APIRouter(prefix="/api/v1", tags=["admissions"])
CRM, PUB, SEATS, ENT = "admissions.crm", "admissions.public", "admissions.seats", "admissions.entrance"
PHONE = re.compile(r"^\+?[0-9 ]{7,20}$")


def _dedupe_key(phone: str | None, email: str | None, student_name: str) -> str:
    contact = re.sub(r"\D", "", phone or "")[-10:] or (email or "").lower()
    return f"{contact}|{re.sub(r'[^a-z]', '', student_name.lower())}"


def _app(ctx: Ctx, app_id: uuid.UUID) -> Application:
    a = ctx.db.get(Application, app_id)
    if a is None:
        raise NotFound("Application not found")
    return a


def app_out(a: Application, *, staff: bool = True) -> dict:
    d = {"id": str(a.id), "application_no": a.application_no, "status": a.status, "student_name":
         f"{a.student_first_name} {a.student_last_name}".strip(), "seat_pool_id": str(a.seat_pool_id), "version": a.version,
         "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None}
    if staff:
        d.update({"contact_email": a.contact_email, "contact_phone": a.contact_phone, "guardian_name": a.guardian_name,
                  "applicant_type": a.applicant_type, "score": a.score, "data": a.data,
                  "student_id": str(a.student_id) if a.student_id else None})
    return d


# ---------------- Leads / CRM ----------------

class LeadIn(BaseModel):
    source: Literal["website", "walk_in", "phone", "referral", "campaign", "messaging"]
    campaign_code: str | None = Field(default=None, max_length=40)
    contact_name: str = Field(min_length=2, max_length=200)
    contact_phone: str | None = Field(default=None, pattern=PHONE.pattern)
    contact_email: EmailStr | None = None
    contact_verified: bool = False
    student_name: str = Field(min_length=2, max_length=200)
    interested_in: str | None = Field(default=None, max_length=100)
    consent_contact: bool = False

    @field_validator("contact_name", "student_name")
    @classmethod
    def _c(cls, v):
        return clean_plain(v)


@router.post("/admissions/leads", status_code=201)
def create_lead(body: LeadIn, ctx: Ctx = access(CRM, "admissions.lead.create")):
    key = _dedupe_key(body.contact_phone, body.contact_email, body.student_name)
    if body.contact_verified:  # dedupe only on verified contacts (never name alone)
        dup = ctx.db.scalar(select(Lead).where(Lead.dedupe_key == key, Lead.contact_verified.is_(True),
                                               Lead.stage.notin_(["lost"])))
        if dup:
            return {"id": str(dup.id), "duplicate": True}
    camp = None
    if body.campaign_code:
        camp = ctx.db.scalar(select(Campaign).where(Campaign.code == body.campaign_code))
    lead = Lead(tenant_id=ctx.tenant_id, source=body.source, campaign_id=camp.id if camp else None,
                contact_name=body.contact_name, contact_phone=body.contact_phone,
                contact_email=body.contact_email.lower() if body.contact_email else None,
                contact_verified=body.contact_verified, student_name=body.student_name,
                interested_in=body.interested_in, consent_contact=body.consent_contact, dedupe_key=key,
                created_by=ctx.user_id)
    ctx.db.add(lead)
    ctx.db.flush()
    ctx.audit("lead.created", "adm_lead", lead.id, after={"source": body.source})
    return {"id": str(lead.id), "duplicate": False}


@router.get("/admissions/leads")
def list_leads(stage: str | None = Query(default=None, max_length=20), ctx: Ctx = access(CRM, "admissions.lead.read")):
    stmt = select(Lead).order_by(Lead.created_at.desc()).limit(500)
    if stage:
        stmt = stmt.where(Lead.stage == stage)
    if ctx.principal.has_role("admission_counsellor") and not ctx.principal.has_role("principal", "institution_owner", "campus_admin"):
        stmt = stmt.where((Lead.counsellor_user_id == ctx.user_id) | (Lead.counsellor_user_id.is_(None)))
    return [{"id": str(x.id), "student_name": x.student_name, "contact_name": x.contact_name, "source": x.source,
             "stage": x.stage, "counsellor_user_id": str(x.counsellor_user_id) if x.counsellor_user_id else None,
             "created_at": x.created_at.isoformat()} for x in ctx.db.scalars(stmt)]


class AssignIn(BaseModel):
    counsellor_user_id: uuid.UUID


def _lead_for_update(ctx: Ctx, lead_id: uuid.UUID) -> Lead:
    """Counsellors may act only on leads assigned to them or not yet assigned (object-level, SEC-09)."""
    lead = ctx.db.get(Lead, lead_id)
    if lead is None:
        raise NotFound("Lead not found")
    if ctx.principal.has_role("admission_counsellor") and not ctx.principal.has_role(
            "principal", "institution_owner", "campus_admin") and lead.counsellor_user_id not in (None, ctx.user_id):
        raise NotFound("Lead not found")
    return lead


@router.post("/admissions/leads/{lead_id}/assign")
def assign_lead(lead_id: uuid.UUID, body: AssignIn, ctx: Ctx = access(CRM, "admissions.lead.update")):
    from ..tenancy.models import Membership

    lead = ctx.db.get(Lead, lead_id)
    if lead is None:
        raise NotFound("Lead not found")
    m = ctx.db.scalar(select(Membership).where(Membership.user_id == body.counsellor_user_id))
    if m is None or "admission_counsellor" not in m.roles:
        raise Unprocessable("User is not an admission counsellor", code="not_counsellor")
    lead.counsellor_user_id = body.counsellor_user_id
    ctx.audit("lead.assigned", "adm_lead", lead.id, after={"counsellor": str(body.counsellor_user_id)})
    return {"ok": True}


class ActivityIn(BaseModel):
    kind: Literal["call", "visit", "interview", "note", "follow_up"]
    note: str | None = Field(default=None, max_length=2000)
    scheduled_at: datetime | None = None
    stage: str | None = Field(default=None, max_length=20)  # one of the institution's funnel stages
    lost_reason: str | None = Field(default=None, max_length=500)  # reason for lost or waitlisted


@router.post("/admissions/leads/{lead_id}/activities", status_code=201)
def lead_activity(lead_id: uuid.UUID, body: ActivityIn, ctx: Ctx = access(CRM, "admissions.lead.update")):
    lead = _lead_for_update(ctx, lead_id)
    reason = clean_plain(body.lost_reason) if body.lost_reason else None
    if body.stage and body.stage != lead.stage:
        if body.stage == "applied":
            raise Unprocessable("A lead becomes Applied when an application is started", code="stage_system_only")
        funnel_cfg.check_move(ctx.db, ctx.tenant_id, body.stage, reason)
    ctx.db.add(LeadActivity(tenant_id=ctx.tenant_id, lead_id=lead.id, kind=body.kind,
                            note=clean_plain(body.note) if body.note else None, scheduled_at=body.scheduled_at,
                            created_by=ctx.user_id))
    if body.kind == "follow_up" and body.scheduled_at:
        lead.next_follow_up = body.scheduled_at
    if body.stage and body.stage != lead.stage:
        before = lead.stage
        lead.stage = body.stage
        lead.lost_reason = reason if body.stage == "lost" else None
        lead.waitlist_reason = reason if body.stage == "waitlisted" else None
        ctx.audit("lead.stage", "adm_lead", lead.id, before={"stage": before}, after={"stage": lead.stage},
                  reason=reason)
    return {"ok": True}


@router.get("/admissions/funnel")
def funnel(ctx: Ctx = access(CRM, "admissions.lead.read")):
    by_stage = dict(ctx.db.execute(select(Lead.stage, func.count()).group_by(Lead.stage)).all())
    by_campaign = [{"campaign": c or "none", "leads": n} for c, n in ctx.db.execute(
        select(Campaign.code, func.count(Lead.id)).select_from(Lead).outerjoin(Campaign, Campaign.id == Lead.campaign_id)
        .group_by(Campaign.code)).all()]
    apps = dict(ctx.db.execute(select(Application.status, func.count()).group_by(Application.status)).all())
    cfg = funnel_cfg.config(ctx.db, ctx.tenant_id)
    lost = [{"reason": r or "not given", "leads": n} for r, n in ctx.db.execute(
        select(Lead.lost_reason, func.count()).where(Lead.stage == "lost").group_by(Lead.lost_reason)).all()]
    waitlisted = [{"reason": r or "not given", "leads": n} for r, n in ctx.db.execute(
        select(Lead.waitlist_reason, func.count()).where(Lead.stage == "waitlisted").group_by(Lead.waitlist_reason)).all()]
    return {"stages": [{**st, "leads": by_stage.get(st["key"], 0)} for st in cfg["stages"]],
            "lost_by_reason": lost, "waitlisted_by_reason": waitlisted, "leads_by_stage": by_stage, "leads_by_campaign": by_campaign, "applications_by_status": apps,
            "definition": "Counts of current records by stage/status; campaign attribution from lead.campaign_id",
            "as_of": datetime.now(UTC).isoformat()}


class FunnelIn(BaseModel):
    stages: list[dict] = Field(min_length=5, max_length=15)
    lost_reasons: list[str] = Field(default_factory=list, max_length=20)
    waitlist_reasons: list[str] = Field(default_factory=list, max_length=20)


@router.get("/admissions/funnel-config")
def get_funnel_config(ctx: Ctx = access(CRM, "admissions.lead.read")):
    return {**funnel_cfg.config(ctx.db, ctx.tenant_id), "system_stages": list(funnel_cfg.SYSTEM)}


@router.put("/admissions/funnel-config")
def put_funnel_config(body: FunnelIn, ctx: Ctx = access(CRM, "admissions.lead.configure")):
    clean = funnel_cfg.validate(ctx.db, ctx.tenant_id, body.model_dump())
    t = ctx.db.get(Tenant, ctx.tenant_id, with_for_update=True)
    before = (t.settings or {}).get("admissions_funnel")
    t.settings = {**(t.settings or {}), "admissions_funnel": clean}
    ctx.audit("admissions.funnel_configured", "tenant", t.id, before={"funnel": before}, after={"funnel": clean})
    return {**clean, "system_stages": list(funnel_cfg.SYSTEM)}


# ---------------- Seat pools ----------------

class PoolIn(BaseModel):
    academic_year_id: uuid.UUID
    campus_id: uuid.UUID
    grade_id: uuid.UUID | None = None
    program_id: uuid.UUID | None = None
    category: str = Field(default="general", pattern=r"^[a-z_]{2,30}$")
    capacity: int = Field(ge=1, le=5000)
    application_fee_minor: int = Field(default=0, ge=0)
    deposit_minor: int = Field(default=0, ge=0)


@router.post("/admissions/seat-pools", status_code=201)
def create_pool(body: PoolIn, ctx: Ctx = access(SEATS, "admissions.seat.administer")):
    if (body.grade_id is None) == (body.program_id is None):
        raise Unprocessable("Provide exactly one of grade_id or program_id", code="grade_xor_program")
    p = SeatPool(tenant_id=ctx.tenant_id, **body.model_dump())
    ctx.db.add(p)
    ctx.db.flush()
    ctx.audit("seat_pool.created", "adm_seat_pool", p.id, after=body.model_dump(mode="json"))
    return {"id": str(p.id)}


class CapacityIn(BaseModel):
    capacity: int = Field(ge=0, le=5000)
    reason: str = Field(min_length=5, max_length=500)


@router.post("/admissions/seat-pools/{pool_id}/capacity")
def change_capacity(pool_id: uuid.UUID, body: CapacityIn, ctx: Ctx = access(SEATS, "admissions.application.approve")):
    """Quota/capacity changes require approver permission and are audited (V4-06)."""
    p = ctx.db.scalar(select(SeatPool).where(SeatPool.id == pool_id).with_for_update())
    if p is None:
        raise NotFound("Seat pool not found")
    if body.capacity < p.reserved + p.filled:
        raise Conflict("Capacity below committed seats", code="capacity_below_committed")
    before = p.capacity
    p.capacity = body.capacity
    p.rules_version += 1
    ctx.audit("seat_pool.capacity", "adm_seat_pool", p.id, before={"capacity": before}, after={"capacity": p.capacity},
              reason=body.reason)
    return {"capacity": p.capacity}


@router.get("/admissions/seat-pools")
def seat_matrix(ctx: Ctx = access(SEATS, "admissions.seat.read")):
    return [{"id": str(p.id), "academic_year_id": str(p.academic_year_id), "campus_id": str(p.campus_id),
             "grade_id": str(p.grade_id) if p.grade_id else None, "program_id": str(p.program_id) if p.program_id else None,
             "category": p.category, "capacity": p.capacity, "reserved": p.reserved, "filled": p.filled,
             "available": p.capacity - p.reserved - p.filled, "application_fee_minor": p.application_fee_minor,
             "deposit_minor": p.deposit_minor}
            for p in ctx.db.scalars(select(SeatPool).order_by(SeatPool.created_at))]


# ---------------- Public application ----------------

class PublicAppIn(BaseModel):
    tenant_slug: str = Field(pattern=r"^[a-z0-9-]{3,60}$")
    token: str | None = Field(default=None, max_length=100)  # resume an existing draft
    seat_pool_id: uuid.UUID
    applicant_type: Literal["guardian", "adult"] = "guardian"
    student_first_name: str = Field(min_length=1, max_length=100)
    student_last_name: str = Field(default="", max_length=100)
    student_dob: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    contact_email: EmailStr
    contact_phone: str | None = Field(default=None, pattern=PHONE.pattern)
    guardian_name: str | None = Field(default=None, max_length=200)
    language: Literal["en", "te", "hi"] = "en"
    data: dict = Field(default_factory=dict)
    submit: bool = False
    campaign_code: str | None = Field(default=None, max_length=40)
    consent: bool
    captcha_token: str = Field(max_length=4096)

    @field_validator("student_first_name", "student_last_name", "guardian_name")
    @classmethod
    def _c(cls, v):
        return clean_plain(v) if v else v

    @field_validator("data")
    @classmethod
    def _d(cls, v):
        if len(str(v)) > 8000 or any(not isinstance(k, str) or len(k) > 60 for k in v):
            raise ValueError("data too large or invalid keys")
        return {k: clean_plain(x) if isinstance(x, str) else x for k, x in v.items()
                if isinstance(x, (str, int, float, bool)) or x is None}


def _public_tenant(ctx: Ctx, slug: str) -> Tenant:
    t = ctx.db.scalar(select(Tenant).where(Tenant.slug == slug))
    if t is None:
        raise NotFound("Institution not found")
    apply_context(ctx.db, tenant_id=t.id)  # verified scope for the rest of this public transaction
    eff = resolve(ctx.db, t.id).get(PUB)
    if eff is None or not eff.enabled:
        raise FeatureDenied("Online applications are not open for this institution", code="feature_not_enabled")
    return t


@router.post("/public/applications", status_code=201)
def public_apply(body: PublicAppIn, ctx: Ctx = public("public admission application", rate=ratelimit.PUBLIC_FORM_IP)):
    if not body.consent:
        raise Unprocessable("Consent is required", code="consent_required")
    if not verify_captcha(body.captcha_token, client_ip(ctx.request)):
        raise Unprocessable("Verification challenge failed, please retry", code="captcha_failed")
    t = _public_tenant(ctx, body.tenant_slug)
    pool = ctx.db.get(SeatPool, body.seat_pool_id)
    if pool is None:
        raise Unprocessable("Unknown class/course", code="seat_pool_unknown")
    fields = dict(applicant_type=body.applicant_type, student_first_name=body.student_first_name,
                  student_last_name=body.student_last_name, student_dob=body.student_dob,
                  contact_email=body.contact_email.lower(), contact_phone=body.contact_phone,
                  guardian_name=body.guardian_name, language=body.language, data=body.data, seat_pool_id=pool.id)
    raw = None
    if body.token:
        a = ctx.db.scalar(select(Application).where(Application.public_token_hash == svc.token_hash(body.token)))
        if a is None:
            raise NotFound("Application not found")
        if a.status != "draft":
            raise Conflict("Submitted applications cannot be edited online", code="not_editable")
        for k, v in fields.items():
            setattr(a, k, v)
        a.version += 1
    else:
        raw, h = svc.new_public_token()
        camp = ctx.db.scalar(select(Campaign).where(Campaign.code == body.campaign_code)) if body.campaign_code else None
        a = Application(tenant_id=t.id, application_no=svc.next_application_no(ctx.db, t.id), public_token_hash=h,
                        campaign_id=camp.id if camp else None, **fields)
        ctx.db.add(a)
        ctx.db.flush()
    if body.submit:
        a.status, a.submitted_at = "submitted", datetime.now(UTC)
        if pool.application_fee_minor:
            _application_fee(ctx.db, a, pool, t.id)
    svc.snapshot(ctx.db, a)
    out = {"application_no": a.application_no, "status": a.status}
    if raw:
        out["token"] = raw
        out["note"] = "Keep this private link token to resume or track your application."
    return out


@router.get("/public/applications/{token}")
def public_status(token: str, ctx: Ctx = public("applicant status by private token", rate=ratelimit.VERIFY_IP)):
    if len(token) > 100:
        raise NotFound("Application not found")
    # Token lookup is tenant-agnostic; RLS requires context, so resolve via a security-definer-free path:
    # the token hash is globally unique, find its tenant by trying each tenant is avoided — we store tenant in token prefix.
    a = _app_by_token(ctx, token)
    return {"application_no": a.application_no, "status": a.status, "student_first_name": a.student_first_name,
            "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None, "updated_version": a.version}


def _app_by_token(ctx: Ctx, token: str) -> Application:
    from sqlalchemy import text

    tid = ctx.db.execute(text("SELECT adm_application_tenant(:h)"), {"h": svc.token_hash(token)}).scalar()
    if tid is None:
        raise NotFound("Application not found")
    apply_context(ctx.db, tenant_id=tid)
    a = ctx.db.scalar(select(Application).where(Application.public_token_hash == svc.token_hash(token)))
    if a is None:
        raise NotFound("Application not found")
    return a


# ---------------- Staff application workflow ----------------

@router.get("/admissions/applications")
def applications(status: str | None = Query(default=None, max_length=20), ctx: Ctx = access(CRM, "admissions.application.read")):
    stmt = select(Application).order_by(Application.created_at.desc()).limit(500)
    if status:
        stmt = stmt.where(Application.status == status)
    return [app_out(a) for a in ctx.db.scalars(stmt)]


@router.get("/admissions/applications/{app_id}")
def application(app_id: uuid.UUID, ctx: Ctx = access(CRM, "admissions.application.read")):
    a = _app(ctx, app_id)
    d = app_out(a)
    d["documents"] = [{"id": str(x.id), "doc_type": x.doc_type, "ocr_status": x.ocr_status, "ocr_suggestions": x.ocr_suggestions,
                       "review_status": x.review_status} for x in ctx.db.scalars(
        select(ApplicationDocument).where(ApplicationDocument.application_id == a.id))]
    d["offers"] = [{"id": str(o.id), "status": o.status, "created_by_me": o.created_by_user == ctx.user_id,
                    "expires_at": o.expires_at.isoformat() if o.expires_at else None}
                   for o in ctx.db.scalars(select(Offer).where(Offer.application_id == a.id).order_by(Offer.created_at))]
    r = ctx.db.scalar(select(SeatReservation).where(SeatReservation.application_id == a.id,
                                                    SeatReservation.status.in_(["held", "confirmed"])))
    d["reservation"] = {"id": str(r.id), "status": r.status, "expires_at": r.expires_at.isoformat()} if r else None
    pool = ctx.db.get(SeatPool, a.seat_pool_id)
    d["seat_pool"] = {"id": str(pool.id), "academic_year_id": str(pool.academic_year_id), "campus_id": str(pool.campus_id),
                      "grade_id": str(pool.grade_id) if pool.grade_id else None,
                      "program_id": str(pool.program_id) if pool.program_id else None, "category": pool.category,
                      "available": pool.capacity - pool.reserved - pool.filled} if pool else None
    d["student_dob"] = a.student_dob
    d["lead_id"] = str(a.lead_id) if a.lead_id else None
    return d


class StaffAppIn(BaseModel):
    seat_pool_id: uuid.UUID
    lead_id: uuid.UUID | None = None
    applicant_type: Literal["guardian", "adult"] = "guardian"
    student_first_name: str = Field(min_length=1, max_length=100)
    student_last_name: str = Field(default="", max_length=100)
    student_dob: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    contact_email: EmailStr
    contact_phone: str | None = Field(default=None, pattern=PHONE.pattern)
    guardian_name: str | None = Field(default=None, max_length=200)
    submit: bool = True


def _application_fee(db, a: Application, pool: SeatPool, tenant_id) -> None:
    """Raise the pool's application fee once per application (finance creates an applicant invoice)."""
    if not pool.application_fee_minor:
        return
    emit(db, "admissions.fee_due", f"appfee:{a.id}", {
        "application_id": str(a.id), "applicant_ref": a.application_no, "source_key": f"appfee:{a.id}",
        "amount_minor": pool.application_fee_minor, "currency": pool.currency, "fee_head_code": "APPLICATION",
        "lines": [{"fee_head": "APPLICATION", "description": "Application fee", "amount_minor": pool.application_fee_minor}]},
        tenant_id=tenant_id)


@router.post("/admissions/applications", status_code=201)
def staff_application(body: StaffAppIn, ctx: Ctx = access(CRM, "admissions.application.create")):
    pool = ctx.db.get(SeatPool, body.seat_pool_id)
    if pool is None:
        raise Unprocessable("Unknown seat pool", code="seat_pool_unknown")
    _, h = svc.new_public_token()
    a = Application(tenant_id=ctx.tenant_id, application_no=svc.next_application_no(ctx.db, ctx.tenant_id), public_token_hash=h,
                    lead_id=body.lead_id, seat_pool_id=body.seat_pool_id, applicant_type=body.applicant_type,
                    student_first_name=clean_plain(body.student_first_name), student_last_name=clean_plain(body.student_last_name),
                    student_dob=body.student_dob, contact_email=body.contact_email.lower(), contact_phone=body.contact_phone,
                    guardian_name=body.guardian_name, status="submitted" if body.submit else "draft",
                    submitted_at=datetime.now(UTC) if body.submit else None, created_by=ctx.user_id)
    ctx.db.add(a)
    ctx.db.flush()
    if body.lead_id:
        lead = ctx.db.get(Lead, body.lead_id)
        if lead:
            lead.stage = "applied"
    if body.submit:
        _application_fee(ctx.db, a, pool, ctx.tenant_id)
    svc.snapshot(ctx.db, a)
    ctx.audit("application.created", "adm_application", a.id, after={"application_no": a.application_no})
    return {"id": str(a.id), "application_no": a.application_no}


OCR_FORMATS = {"student_dob": re.compile(r"^\d{4}-\d{2}-\d{2}$"), "student_first_name": re.compile(r"^[^\d<>]{1,100}$"),
               "certificate_no": re.compile(r"^[A-Za-z0-9/-]{3,40}$")}


def sandbox_ocr(doc_type: str, app: Application) -> dict:
    """Labelled sandbox OCR: proposes values with confidence; never auto-applied (human validation required)."""
    return {"_provider": "sandbox-ocr (simulated)",
            "student_first_name": {"value": app.student_first_name.upper(), "confidence": 0.62},
            "student_dob": {"value": (app.student_dob or "").replace("-", "/"), "confidence": 0.55},
            "certificate_no": {"value": "TC/2026/0042", "confidence": 0.91}}


@router.post("/admissions/applications/{app_id}/documents", status_code=201)
async def upload_document(app_id: uuid.UUID, doc_type: str = Form(pattern=r"^[a-z_]{2,40}$"), file: UploadFile = File(...),
                          ctx: Ctx = access(CRM, "admissions.application.update")):
    a = _app(ctx, app_id)
    data = await file.read()
    f = accept_upload(ctx.db, ctx.tenant_id, purpose="admission_document", filename=file.filename,
                      content_type=file.content_type, data=data, owner_type="adm_application", owner_id=a.id)
    require_clean(f)
    d = ApplicationDocument(tenant_id=ctx.tenant_id, application_id=a.id, doc_type=doc_type, file_id=f.id,
                            ocr_suggestions=sandbox_ocr(doc_type, a))
    ctx.db.add(d)
    ctx.db.flush()
    return {"id": str(d.id), "ocr_suggestions": d.ocr_suggestions, "ocr_status": d.ocr_status}


class OcrValidateIn(BaseModel):
    fields: dict[str, str]
    corrections_reason: str | None = Field(default=None, max_length=500)


@router.post("/admissions/documents/{doc_id}/ocr-validate")
def ocr_validate(doc_id: uuid.UUID, body: OcrValidateIn, ctx: Ctx = access(CRM, "admissions.application.review")):
    """Reviewer confirms/corrects OCR values. Invalid values are rejected; changed values need a reason."""
    d = ctx.db.get(ApplicationDocument, doc_id)
    if d is None:
        raise NotFound("Document not found")
    errors, corrected = [], False
    for k, v in body.fields.items():
        rx = OCR_FORMATS.get(k)
        if rx is None:
            errors.append({"field": k, "issue": "unknown_field"})
        elif not rx.match(v):
            errors.append({"field": k, "issue": "invalid_format"})
        sug = (d.ocr_suggestions or {}).get(k) or {}
        if sug.get("value") != v:
            corrected = True
    missing = [k for k, s in (d.ocr_suggestions or {}).items() if not k.startswith("_") and s.get("confidence", 0) < 0.8
               and k not in body.fields]
    for k in missing:
        errors.append({"field": k, "issue": "low_confidence_requires_validation"})
    if errors:
        raise Unprocessable("OCR values require correction", code="ocr_correction_required", details=errors)
    if corrected and not body.corrections_reason:
        raise Unprocessable("Reason required for corrected values", code="reason_required")
    d.validated_fields, d.ocr_status, d.reviewed_by = body.fields, "corrected" if corrected else "validated", ctx.user_id
    ctx.audit("application.ocr_validated", "adm_application_document", d.id, after={"fields": list(body.fields)},
              reason=body.corrections_reason)
    return {"ocr_status": d.ocr_status}


class ReviewIn(BaseModel):
    decision: Literal["under_review", "shortlisted", "waitlisted", "rejected"]
    reason: str = Field(min_length=3, max_length=1000)
    version: int


@router.post("/admissions/applications/{app_id}/review")
def review(app_id: uuid.UUID, body: ReviewIn, ctx: Ctx = access(CRM, "admissions.application.review")):
    a = ctx.db.scalar(select(Application).where(Application.id == app_id).with_for_update())
    if a is None:
        raise NotFound("Application not found")
    if a.version != body.version:
        raise Conflict("Application changed", code="stale_version", details={"current_version": a.version})
    if a.status not in ("submitted", "under_review", "shortlisted", "waitlisted"):
        raise Conflict(f"Cannot review an application in status {a.status}", code="invalid_transition")
    before = a.status
    a.status = body.decision
    a.version += 1
    svc.snapshot(ctx.db, a)
    ctx.audit("application.reviewed", "adm_application", a.id, before={"status": before}, after={"status": a.status},
              reason=body.reason)
    return {"status": a.status, "version": a.version}


class SlotIn(BaseModel):
    kind: Literal["entrance_test", "interview"]
    scheduled_at: datetime


@router.post("/admissions/applications/{app_id}/assessments", status_code=201)
def schedule_assessment(app_id: uuid.UUID, body: SlotIn, ctx: Ctx = access(ENT, "admissions.application.review")):
    a = _app(ctx, app_id)
    s = AssessmentSlot(tenant_id=ctx.tenant_id, application_id=a.id, kind=body.kind, scheduled_at=body.scheduled_at)
    ctx.db.add(s)
    ctx.db.flush()
    return {"id": str(s.id)}


class ScoreIn(BaseModel):
    rubric: dict[str, int]


@router.post("/admissions/assessments/{slot_id}/score")
def score_assessment(slot_id: uuid.UUID, body: ScoreIn, ctx: Ctx = access(ENT, "admissions.application.review")):
    s = ctx.db.get(AssessmentSlot, slot_id)
    if s is None:
        raise NotFound("Assessment not found")
    if any(v < 0 or v > 100 for v in body.rubric.values()) or not body.rubric:
        raise Unprocessable("Rubric scores must be 0..100", code="invalid_rubric")
    s.rubric, s.score, s.assessed_by = body.rubric, sum(body.rubric.values()), ctx.user_id
    a = ctx.db.get(Application, s.application_id)
    a.score = ctx.db.scalar(select(func.sum(AssessmentSlot.score)).where(AssessmentSlot.application_id == a.id))
    return {"score": s.score, "application_score": a.score}


@router.post("/admissions/seat-pools/{pool_id}/merit-lists", status_code=201)
def build_merit(pool_id: uuid.UUID, ctx: Ctx = access(SEATS, "admissions.application.review")):
    """Versioned deterministic rule: score desc, then submitted_at asc, then application_no."""
    pool = ctx.db.get(SeatPool, pool_id)
    if pool is None:
        raise NotFound("Seat pool not found")
    apps = list(ctx.db.scalars(select(Application).where(Application.seat_pool_id == pool.id,
                                                         Application.status.in_(["shortlisted", "waitlisted"]))))
    apps.sort(key=lambda a: (-(a.score or 0), a.submitted_at or datetime.max.replace(tzinfo=UTC), a.application_no))
    free = pool.capacity - pool.reserved - pool.filled
    ranking = [{"application_id": str(a.id), "application_no": a.application_no, "score": a.score or 0, "rank": i + 1,
                "status": "within_capacity" if i < free else "waitlist"} for i, a in enumerate(apps)]
    n = (ctx.db.scalar(select(func.max(MeritList.version_no)).where(MeritList.seat_pool_id == pool.id)) or 0) + 1
    ml = MeritList(tenant_id=ctx.tenant_id, seat_pool_id=pool.id, version_no=n, ranking=ranking, created_by=ctx.user_id,
                   rules={"order": ["score desc", "submitted_at asc", "application_no asc"], "rules_version": pool.rules_version})
    ctx.db.add(ml)
    ctx.db.flush()
    return {"id": str(ml.id), "version_no": n, "ranking": ranking}


@router.post("/admissions/merit-lists/{ml_id}/approve")
def approve_merit(ml_id: uuid.UUID, ctx: Ctx = access(SEATS, "admissions.application.approve")):
    ml = ctx.db.get(MeritList, ml_id)
    if ml is None or ml.status != "draft":
        raise NotFound("Draft merit list not found")
    if ml.created_by == ctx.user_id:
        raise Forbidden("Merit list must be approved by someone else", code="self_approval_forbidden")
    ml.status, ml.approved_by = "approved", ctx.user_id
    for row in ml.ranking:
        if row["status"] == "waitlist":
            a = ctx.db.get(Application, uuid.UUID(row["application_id"]))
            if a.status == "shortlisted":
                a.status = "waitlisted"
    ctx.audit("merit_list.approved", "adm_merit_list", ml.id)
    return {"status": "approved"}


@router.post("/admissions/applications/{app_id}/reserve")
def reserve(app_id: uuid.UUID, ctx: Ctx = access(SEATS, "admissions.seat.reserve")):
    a = _app(ctx, app_id)
    if a.status not in ("shortlisted", "waitlisted", "under_review", "submitted"):
        raise Conflict(f"Cannot reserve for status {a.status}", code="invalid_transition")
    r = svc.reserve_seat(ctx.db, a)
    ctx.audit("seat.reserved", "adm_seat_reservation", r.id, after={"application_id": str(a.id)})
    return {"reservation_id": str(r.id), "status": r.status, "expires_at": r.expires_at.isoformat()}


@router.post("/admissions/applications/{app_id}/offers", status_code=201)
def create_offer(app_id: uuid.UUID, ctx: Ctx = access(SEATS, "admissions.offer.create")):
    a = _app(ctx, app_id)
    r = ctx.db.scalar(select(SeatReservation).where(SeatReservation.application_id == a.id, SeatReservation.status == "held"))
    if r is None:
        raise Conflict("A held seat reservation is required", code="reservation_required")
    o = Offer(tenant_id=ctx.tenant_id, application_id=a.id, reservation_id=r.id, created_by_user=ctx.user_id,
              expires_at=r.expires_at)
    ctx.db.add(o)
    ctx.db.flush()
    return {"id": str(o.id), "status": o.status}


@router.post("/admissions/offers/{offer_id}/approve")
def approve_offer(offer_id: uuid.UUID, ctx: Ctx = access(SEATS, "admissions.offer.approve")):
    o = ctx.db.scalar(select(Offer).where(Offer.id == offer_id).with_for_update())
    if o is None or o.status != "pending_approval":
        raise NotFound("Pending offer not found")
    if o.created_by_user == ctx.user_id:
        raise Forbidden("Offer must be approved by a different person", code="self_approval_forbidden")
    o.status, o.approved_by = "issued", ctx.user_id
    a = ctx.db.get(Application, o.application_id)
    a.status = "offered"
    a.version += 1
    svc.snapshot(ctx.db, a)
    ctx.audit("offer.approved", "adm_offer", o.id)
    return {"status": o.status}


class RespondIn(BaseModel):
    accept: bool
    reason: str | None = Field(default=None, max_length=500)


@router.post("/admissions/offers/{offer_id}/respond")
def respond_offer(offer_id: uuid.UUID, body: RespondIn, ctx: Ctx = access(SEATS, "admissions.application.update")):
    o = ctx.db.scalar(select(Offer).where(Offer.id == offer_id).with_for_update())
    if o is None or o.status != "issued":
        raise NotFound("Issued offer not found")
    a = ctx.db.get(Application, o.application_id)
    if body.accept:
        o.status, a.status = "accepted", "accepted"
        pool = ctx.db.get(SeatPool, a.seat_pool_id)
        if pool is not None and pool.deposit_minor:
            emit(ctx.db, "admissions.fee_due", f"deposit:{o.id}", {
                "application_id": str(a.id), "applicant_ref": a.application_no, "source_key": f"deposit:{o.id}",
                "amount_minor": pool.deposit_minor, "currency": pool.currency, "fee_head_code": "DEPOSIT",
                "lines": [{"fee_head": "DEPOSIT", "description": "Seat deposit", "amount_minor": pool.deposit_minor}]})
    else:
        o.status, a.status = "declined", "declined"
        svc.release_seat(ctx.db, ctx.db.get(SeatReservation, o.reservation_id))
    a.version += 1
    svc.snapshot(ctx.db, a)
    ctx.audit("offer.responded", "adm_offer", o.id, after={"accept": body.accept}, reason=body.reason)
    return {"status": o.status}


class CancelIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/admissions/applications/{app_id}/cancel")
def cancel_application(app_id: uuid.UUID, body: CancelIn, ctx: Ctx = access(CRM, "admissions.application.update")):
    a = _app(ctx, app_id)
    if a.status in ("enrolled", "cancelled"):
        raise Conflict("Application cannot be cancelled", code="invalid_transition")
    for r in ctx.db.scalars(select(SeatReservation).where(SeatReservation.application_id == a.id,
                                                          SeatReservation.status.in_(["held", "confirmed"]))):
        svc.release_seat(ctx.db, r)
    for o in ctx.db.scalars(select(Offer).where(Offer.application_id == a.id, Offer.status.in_(["pending_approval", "issued", "accepted"]))):
        o.status = "cancelled"
    a.status = "cancelled"
    a.version += 1
    svc.snapshot(ctx.db, a)
    # Refund of any paid application fee/deposit follows the finance refund workflow (never silent): the review item
    # names each admission invoice, what was paid and what is still unpaid, so finance refunds or cancels it.
    fees = svc.admission_fees(ctx.db, a)
    paid = sum(f["paid_minor"] for f in fees)
    emit(ctx.db, "admissions.refund_requested", f"cancel:{a.id}", {
        "application_id": str(a.id), "application_no": a.application_no, "reason": body.reason, "invoices": fees,
        "amount_minor": paid, "unpaid_minor": sum(f["unpaid_minor"] for f in fees), "currency": "INR"})
    ctx.audit("application.cancelled", "adm_application", a.id, reason=body.reason, after={"paid_minor": paid})
    held = sum(1 for d in ctx.db.scalars(select(ApplicationDocument).where(ApplicationDocument.application_id == a.id))
               if d.review_status != "returned")
    return {"status": a.status, "refund": "requested via finance workflow if any amount was paid",
            "paid_minor": paid, "documents_to_return": held}


CLOSED = ("cancelled", "rejected", "declined")


class ReturnDocIn(BaseModel):
    note: str = Field(min_length=3, max_length=300)  # e.g. "Original TC handed to father, signed receipt"


@router.post("/admissions/documents/{doc_id}/return")
def return_document(doc_id: uuid.UUID, body: ReturnDocIn, ctx: Ctx = access(CRM, "admissions.application.update")):
    """Record that an original document was handed back to a family whose application did not go ahead."""
    d = ctx.db.get(ApplicationDocument, doc_id)
    if d is None:
        raise NotFound("Document not found")
    a = _app(ctx, d.application_id)
    if a.status not in CLOSED:
        raise Conflict("Documents are returned only after an application is cancelled, rejected or declined",
                       code="application_open")
    if d.review_status == "returned":
        return {"id": str(d.id), "review_status": d.review_status, "duplicate": True}
    before, d.review_status = d.review_status, "returned"
    ctx.audit("application.document_returned", "adm_application_document", d.id,
              before={"review_status": before}, after={"doc_type": d.doc_type, "application_id": str(a.id)},
              reason=clean_plain(body.note))
    return {"id": str(d.id), "review_status": d.review_status}


class ConvertIn(BaseModel):
    section_id: uuid.UUID
    admission_no: str = Field(pattern=r"^[A-Za-z0-9/_-]{1,40}$")
    fee_template_version_id: uuid.UUID | None = None  # assess the student's fees in the same transaction


@router.post("/admissions/applications/{app_id}/convert")
def convert(app_id: uuid.UUID, body: ConvertIn, ctx: Ctx = access(CRM, "admissions.enrollment.create")):
    a = _app(ctx, app_id)
    if body.fee_template_version_id and not ctx.principal.has("finance.invoice.create"):
        raise Forbidden("Fee assessment needs the finance invoice permission", code="fee_permission_required")
    st, created = svc.convert(ctx.db, a, section_id=body.section_id, admission_no=body.admission_no, actor=ctx.user_id)
    fees = None
    if created and body.fee_template_version_id:
        from ..finance import ops as fin_ops
        from ..finance.models import FeeTemplateVersion

        v = ctx.db.get(FeeTemplateVersion, body.fee_template_version_id)
        if v is None:
            raise NotFound("Fee template version not found")
        fees = fin_ops.assess(ctx.db, v, [st.id], ctx.user_id)
    if created:
        ctx.audit("application.converted", "adm_application", a.id,
                  after={"student_id": str(st.id), "fee_template_version_id": str(body.fee_template_version_id or "")})
    out = {"student_id": str(st.id), "created": created}
    if body.fee_template_version_id:
        out["fees"] = fees
    return out


_ = AcademicYear
