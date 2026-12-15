"""Explicitly public routes: health, public site enquiry (CAPTCHA), file blob via signed token."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import text

from ...core.access import Ctx, client_ip, public
from ...core.audit import record
from ...core.errors import NotFound, Unprocessable
from ...core.storage import storage, verify_local_token
from ...core.text import clean_plain
from ...security import ratelimit
from ...security.captcha import verify_captcha
from ..billing.models import CrmLead

router = APIRouter(prefix="/api/v1", tags=["public"])
health_router = APIRouter(tags=["health"])


@health_router.get("/health/live")
def live(ctx: Ctx = public("liveness probe")):
    return {"status": "ok"}


@health_router.get("/health/ready")
def ready(ctx: Ctx = public("readiness probe")):
    ctx.db.execute(text("SELECT 1"))
    return {"status": "ready"}


class DemoEnquiryIn(BaseModel):
    edition: Literal["school", "college"]
    institution_name: str = Field(min_length=2, max_length=200)
    contact_name: str = Field(min_length=2, max_length=200)
    contact_email: EmailStr
    contact_phone: str | None = Field(default=None, pattern=r"^\+?[0-9 ]{7,20}$")
    city: str | None = Field(default=None, max_length=100)
    size_students: int | None = Field(default=None, ge=1, le=200000)
    message: str | None = Field(default=None, max_length=2000)
    consent_contact: bool
    captcha_token: str = Field(max_length=4096)
    website: str | None = Field(default=None, max_length=200)  # honeypot: must be empty

    @field_validator("institution_name", "contact_name", "city", "message")
    @classmethod
    def _plain(cls, v):
        return clean_plain(v) if v is not None else v


@router.post("/public/demo-enquiries", status_code=202)
def demo_enquiry(body: DemoEnquiryIn, ctx: Ctx = public("public demo enquiry form", rate=ratelimit.PUBLIC_FORM_IP)):
    if body.website:
        return {"status": "received"}  # honeypot: silently drop bots
    if not body.consent_contact:
        raise Unprocessable("Consent to be contacted is required", code="consent_required")
    if not verify_captcha(body.captcha_token, client_ip(ctx.request)):
        raise Unprocessable("Verification challenge failed, please retry", code="captcha_failed")
    lead = CrmLead(institution_name=body.institution_name, institution_type=body.edition, size_students=body.size_students,
                   source="website", contact_name=body.contact_name, contact_email=body.contact_email.lower(),
                   contact_phone=body.contact_phone, city=body.city, message=body.message,
                   consent_contact=body.consent_contact)
    ctx.db.add(lead)
    ctx.db.flush()  # assigns lead.id so the visitor gets a real reference
    record(ctx.db, action="public.demo_enquiry", target_type="crm_lead", target_id=lead.id, request_id=ctx.request_id, ip=ctx.ip)
    return {"status": "received", "reference": str(lead.id)[:8].upper()}


@router.get("/files/blob")
def file_blob(t: str = Query(max_length=2000), ctx: Ctx = public("short-lived signed download token")):
    payload = verify_local_token(t)
    if payload is None:
        raise NotFound("Link is invalid or expired", code="link_expired")
    try:
        data = storage().get(payload["k"])
    except (FileNotFoundError, PermissionError) as exc:
        raise NotFound("File not found") from exc
    fname = "".join(c for c in payload.get("f", "file") if c.isalnum() or c in "._-") or "file"
    return Response(content=data, media_type=payload.get("c", "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})
