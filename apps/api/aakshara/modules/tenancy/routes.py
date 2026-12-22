"""Institution administration: campuses, members/roles, branding, entitlement requests, audit history."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from ...core.access import Ctx, access, new_token, token_hash
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import AuditEvent
from ...core.outbox import emit
from ...registry.features import BY_KEY
from ...registry.permissions import PLATFORM_ROLES, TENANT_ROLES
from ...security import ratelimit
from ..entitlements.models import FeatureChangeRequest
from ..identity.models import PasswordResetToken, User
from .models import BrandingVersion, Campus, Membership, Tenant

router = APIRouter(prefix="/api/v1/institution", tags=["institution"])


@router.get("/campuses")
def campuses(ctx: Ctx = access(None, "tenancy.campus.read")):
    rows = ctx.db.scalars(select(Campus).order_by(Campus.code))
    p = ctx.principal
    return [{"id": str(c.id), "code": c.code, "name": c.name, "status": c.status} for c in rows
            if not p.campus_ids or c.id in p.campus_ids]


class CampusIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,30}$")
    name: str = Field(min_length=2, max_length=200)
    address: str | None = Field(default=None, max_length=500)


@router.post("/campuses", status_code=201)
def create_campus(body: CampusIn, ctx: Ctx = access(None, "tenancy.campus.create")):
    from ..entitlements.models import UsageCounter  # campus quota is metered

    c = Campus(tenant_id=ctx.tenant_id, code=body.code, name=body.name, address=body.address, created_by=ctx.user_id)
    ctx.db.add(c)
    ctx.db.flush()
    ctx.audit("campus.created", "campus", c.id, after=body.model_dump())
    _ = UsageCounter
    return {"id": str(c.id)}


@router.get("/members")
def members(ctx: Ctx = access(None, "tenancy.member.read")):
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                          .where(Membership.tenant_id == ctx.tenant_id).order_by(User.full_name))
    return [{"id": str(m.id), "user_id": str(u.id), "name": u.full_name, "email": u.email, "roles": m.roles, "status": m.status,
             "campus_ids": m.campus_ids} for m, u in rows]


ASSIGNABLE = set(TENANT_ROLES) - {"institution_owner"}


class InviteIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    roles: list[str] = Field(min_length=1, max_length=10)
    campus_ids: list[uuid.UUID] = []


@router.post("/members", status_code=201)
def invite_member(body: InviteIn, ctx: Ctx = access(None, "tenancy.member.create")):
    bad = [r for r in body.roles if r not in ASSIGNABLE or r in PLATFORM_ROLES]
    if bad:
        raise Unprocessable("Role cannot be assigned", code="role_not_assignable", details=bad)
    for cid in body.campus_ids:
        if ctx.db.get(Campus, cid) is None:
            raise Unprocessable("Unknown campus", code="campus_unknown")
    user = ctx.db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        user = User(email=body.email.lower(), full_name=body.full_name, status="invited")
        ctx.db.add(user)
        ctx.db.flush()
    if ctx.db.scalar(select(Membership).where(Membership.user_id == user.id)):
        raise Conflict("User is already a member", code="already_member")
    m = Membership(tenant_id=ctx.tenant_id, user_id=user.id, roles=body.roles,
                   campus_ids=[str(c) for c in body.campus_ids], created_by=ctx.user_id)
    ctx.db.add(m)
    raw = new_token()
    ctx.db.add(PasswordResetToken(user_id=user.id, token_hash=token_hash(raw), expires_at=datetime.now(UTC) + timedelta(days=3)))
    emit(ctx.db, "identity.invitation", str(m.id), {"user_id": str(user.id), "token": raw})
    ctx.audit("member.invited", "membership", m.id, after={"roles": body.roles, "campus_ids": [str(c) for c in body.campus_ids]})
    return {"membership_id": str(m.id)}


class RolesIn(BaseModel):
    roles: list[str] = Field(min_length=1, max_length=10)
    reason: str = Field(min_length=5, max_length=500)


@router.put("/members/{membership_id}/roles")
def set_roles(membership_id: uuid.UUID, body: RolesIn, ctx: Ctx = access(None, "tenancy.member.administer")):
    m = ctx.db.get(Membership, membership_id)
    if m is None or m.tenant_id != ctx.tenant_id:
        raise NotFound("Member not found")
    if m.user_id == ctx.user_id:
        raise Forbidden("You cannot change your own roles", code="self_role_change")
    bad = [r for r in body.roles if r not in ASSIGNABLE]
    if bad:
        raise Unprocessable("Role cannot be assigned", code="role_not_assignable", details=bad)
    before = list(m.roles)
    m.roles = body.roles
    ctx.audit("member.roles_changed", "membership", m.id, before={"roles": before}, after={"roles": body.roles},
              reason=body.reason)
    return {"ok": True}


class EntReqIn(BaseModel):
    feature_key: str
    mode: Literal["on", "off"]
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/entitlement-requests", status_code=202)
def request_entitlement(body: EntReqIn, ctx: Ctx = access(None, "tenancy.entitlement.request")):
    """Institution admins can request, never grant (V4-04)."""
    if body.feature_key not in BY_KEY:
        raise Unprocessable("Unknown feature", code="feature_unknown")
    t = ctx.db.get(Tenant, ctx.tenant_id)
    f = BY_KEY[body.feature_key]
    if body.mode == "on" and f.edition not in ("both", t.edition):
        raise Unprocessable(f"This feature is part of the {f.edition} edition and is not available to a {t.edition}.",
                            code="edition_incompatible")
    req = FeatureChangeRequest(tenant_id=ctx.tenant_id, changes=[{"feature_key": body.feature_key, "mode": body.mode}],
                               expected_version=t.config_version, status="pending_approval", reason=body.reason,
                               requested_by=ctx.user_id, origin="tenant_request", sensitive=True)
    ctx.db.add(req)
    ctx.audit("entitlement.requested", "feature", body.feature_key, after=body.model_dump())
    return {"request_id": str(req.id), "status": "pending_approval"}


@router.get("/audit-events")
def tenant_audit(limit: int = Query(default=100, le=500), action: str | None = Query(default=None, max_length=120),
                 ctx: Ctx = access("core.audit", "audit.event.read")):
    stmt = select(AuditEvent).where(AuditEvent.tenant_id == ctx.tenant_id).order_by(AuditEvent.created_at.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    return [{"id": str(a.id), "actor": a.actor_label, "action": a.action, "target_type": a.target_type,
             "target_id": a.target_id, "outcome": a.outcome, "reason": a.reason, "before": a.before, "after": a.after,
             "request_id": a.request_id, "at": a.created_at.isoformat()} for a in ctx.db.scalars(stmt)]


class BrandingIn(BaseModel):
    institution_name: str = Field(min_length=2, max_length=200)
    primary_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    logo_file_id: uuid.UUID | None = None
    receipt_footer: str | None = Field(default=None, max_length=300)


def _contrast_ok(hex_color: str) -> bool:
    """WCAG contrast of colour against white >= 4.5 for text use."""
    def lum(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    L = 0.2126 * lum(r) + 0.7152 * lum(g) + 0.0722 * lum(b)
    return (1.05) / (L + 0.05) >= 4.5


@router.post("/branding/drafts", status_code=201)
def branding_draft(body: BrandingIn, ctx: Ctx = access("documents.whitelabel", "tenancy.branding.update")):
    if not _contrast_ok(body.primary_color):
        raise Unprocessable("Primary colour fails accessible contrast against white", code="contrast_insufficient")
    n = (ctx.db.scalar(select(func.max(BrandingVersion.version_no))) or 0) + 1
    v = BrandingVersion(tenant_id=ctx.tenant_id, version_no=n, theme=body.model_dump(mode="json"), created_by=ctx.user_id)
    ctx.db.add(v)
    ctx.audit("branding.drafted", "branding_version", n, after=body.model_dump(mode="json"))
    return {"version_no": n, "status": "draft"}


@router.post("/branding/{version_no}/publish")
def branding_publish(version_no: int, ctx: Ctx = access("documents.whitelabel", "tenancy.branding.publish")):
    v = ctx.db.scalar(select(BrandingVersion).where(BrandingVersion.version_no == version_no))
    if v is None:
        raise NotFound("Branding version not found")
    for other in ctx.db.scalars(select(BrandingVersion).where(BrandingVersion.status == "published")):
        other.status = "retired"
    v.status, v.published_at = "published", datetime.now(UTC)
    t = ctx.db.get(Tenant, ctx.tenant_id)
    t.branding = v.theme
    ctx.audit("branding.published", "branding_version", version_no, after=v.theme)
    return {"ok": True}


# ---------------- Subscription (customer view) and controlled data export ----------------

ISSUER = "Manima AI-Tech Solutions"


@router.get("/subscription")
def my_subscription(ctx: Ctx = access("saas.subscription", "tenancy.settings.read")):
    """The institution's own Manima subscription and Manima invoices (V4-05.05.03). Core: stays available
    while the tenant is in grace, suspended or cancelled so it can see and settle what it owes."""
    from ..billing.models import SaasCreditNote, SaasInvoice, SaasInvoiceLine, SaasPayment
    from ..entitlements.models import Plan, PlanVersion, Subscription

    t = ctx.db.get(Tenant, ctx.tenant_id)
    sub = ctx.db.scalars(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id)
                         .order_by(Subscription.created_at.desc())).first()
    plan = None
    if sub is not None:
        pv = ctx.db.get(PlanVersion, sub.plan_version_id)
        p = ctx.db.get(Plan, pv.plan_id) if pv else None
        plan = {"code": p.code if p else None, "name": p.name if p else None, "version_no": pv.version_no if pv else None}
    invoices = []
    for inv in ctx.db.scalars(select(SaasInvoice).where(SaasInvoice.tenant_id == ctx.tenant_id)
                              .order_by(SaasInvoice.created_at.desc()).limit(200)):
        invoices.append({
            "number": inv.number, "issuer": ISSUER, "kind": inv.kind, "status": inv.status, "currency": inv.currency,
            "total_minor": inv.total_minor, "paid_minor": inv.paid_minor, "credited_minor": inv.credited_minor,
            "outstanding_minor": inv.total_minor - inv.paid_minor - inv.credited_minor,
            "due_at": inv.due_at.isoformat() if inv.due_at else None,
            "lines": [{"description": ln.description, "quantity": ln.quantity, "amount_minor": ln.amount_minor}
                      for ln in ctx.db.scalars(select(SaasInvoiceLine).where(SaasInvoiceLine.invoice_id == inv.id))],
            "receipts": [{"number": pm.receipt_number, "amount_minor": pm.amount_minor, "status": pm.status}
                         for pm in ctx.db.scalars(select(SaasPayment).where(SaasPayment.invoice_id == inv.id))],
            "credit_notes": [{"number": cn.number, "amount_minor": cn.amount_minor}
                             for cn in ctx.db.scalars(select(SaasCreditNote).where(SaasCreditNote.invoice_id == inv.id))],
        })
    return {"lifecycle": t.lifecycle, "plan": plan,
            "subscription": None if sub is None else {
                "status": sub.status, "period_start": sub.current_period_start.isoformat(),
                "period_end": sub.current_period_end.isoformat(),
                "trial_ends_at": sub.trial_ends_at.isoformat() if sub.trial_ends_at else None,
                "grace_ends_at": sub.grace_ends_at.isoformat() if sub.grace_ends_at else None,
                "scheduled_change_at": sub.scheduled_change_at.isoformat() if sub.scheduled_change_at else None,
                "cancel_at": sub.cancel_at.isoformat() if sub.cancel_at else None},
            "invoices": invoices}


# Tables in the controlled export, in dependency order. Bearer secrets are left out.
EXPORT_TABLES = ("campus", "student", "guardian", "guardian_student", "enrollment", "fee_invoice", "fee_invoice_line",
                 "payment", "payment_allocation", "receipt", "saas_invoice")
EXPORT_EXCLUDE = {"verification_token", "token_hash", "password_hash", "secret", "secret_ref"}
EXPORT_ROW_CAP = 100_000


@router.get("/data-export")
def data_export(ctx: Ctx = access("core.export", "tenancy.data.export", rate=ratelimit.EXPENSIVE_TENANT)):
    """Controlled export of the institution's own records (A-02.03.04, A-13.05.03). Core capability, so it
    stays available while the tenant is suspended or cancelled; row-level security scopes every query."""
    import csv
    import io
    import json
    import zipfile

    from fastapi.responses import Response
    from sqlalchemy import text

    buf = io.BytesIO()
    manifest = {"tenant_id": str(ctx.tenant_id), "generated_at": datetime.now(UTC).isoformat(), "tables": {}}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for table in EXPORT_TABLES:
            res = ctx.db.execute(text(f'SELECT * FROM "{table}" ORDER BY created_at, id LIMIT :n'), {"n": EXPORT_ROW_CAP + 1})  # noqa: S608 (fixed table list)
            cols = [c for c in res.keys() if c not in EXPORT_EXCLUDE]
            rows = res.mappings().all()
            out = io.StringIO()
            w = csv.writer(out)
            w.writerow(cols)
            for r in rows[:EXPORT_ROW_CAP]:
                w.writerow([json.dumps(v, default=str) if isinstance(v, dict | list) else ("" if v is None else v)
                            for v in (r[c] for c in cols)])
            zf.writestr(f"{table}.csv", out.getvalue())
            manifest["tables"][table] = {"rows": min(len(rows), EXPORT_ROW_CAP), "truncated": len(rows) > EXPORT_ROW_CAP}
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
    ctx.audit("tenant.data_exported", "tenant", ctx.tenant_id, after={"tables": manifest["tables"]})
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="institution-export.zip"', "Cache-Control": "no-store"})
