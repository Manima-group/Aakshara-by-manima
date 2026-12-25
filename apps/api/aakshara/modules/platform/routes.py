"""Manima Control Centre APIs (/api/v1/platform/*). All require platform role + MFA (SEC-14)."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from ...core.access import Ctx, platform_access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import AuditEvent
from ...core.tenant_switch import as_tenant
from ...registry.features import BY_KEY, FEATURES
from ..billing import service as billing
from ..billing.models import CrmLead, SaasInvoice, SaasPayment, SupportCase
from ..entitlements import resolver
from ..entitlements import service as ent
from ..entitlements.models import (
    CampusFeaturePolicy,
    EntitlementVersion,
    FeatureChangeRequest,
    Plan,
    PlanFeature,
    PlanVersion,
    PlatformFeatureBlock,
    ProviderReadiness,
    Subscription,
    UsageCounter,
)
from ..identity.models import User
from ..tenancy.models import Campus, Membership, Tenant

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,59}$")


def _tenant(ctx: Ctx, tid: uuid.UUID) -> Tenant:
    t = ctx.db.get(Tenant, tid)
    if t is None:
        raise NotFound("Tenant not found")
    p = ctx.principal
    # Reseller scope: only assigned customers (V4-05)
    if "reseller" in p.platform_roles and set(p.platform_roles) == {"reseller"}:
        u = ctx.db.get(User, p.user_id)
        if t.reseller_id is None or t.reseller_id != u.reseller_id:
            raise NotFound("Tenant not found")
    return t


@router.get("/features")
def list_features(ctx: Ctx = platform_access("platform.feature.read")):
    return [{"key": f.key, "name": f.name, "domain": f.domain, "edition": f.edition, "core": f.core,
             "depends": list(f.depends), "quota_unit": f.quota_unit, "provider": f.provider,
             "history_protected": f.history_protected} for f in FEATURES]


@router.get("/plans")
def list_plans(ctx: Ctx = platform_access("platform.plan.read")):
    out = []
    for plan in ctx.db.scalars(select(Plan).order_by(Plan.code)):
        versions = []
        for pv in ctx.db.scalars(select(PlanVersion).where(PlanVersion.plan_id == plan.id).order_by(PlanVersion.version_no)):
            feats = [pf.feature_key for pf in ctx.db.scalars(select(PlanFeature).where(PlanFeature.plan_version_id == pv.id))]
            versions.append({"id": str(pv.id), "version_no": pv.version_no, "status": pv.status, "price_minor": pv.price_minor,
                             "currency": pv.currency, "billing_unit": pv.billing_unit, "period": pv.period, "features": feats})
        out.append({"id": str(plan.id), "code": plan.code, "name": plan.name, "edition": plan.edition, "versions": versions})
    return out


class PlanVersionIn(BaseModel):
    plan_code: str = Field(pattern=r"^[a-z0-9_-]{2,40}$")
    name: str = Field(max_length=120)
    edition: Literal["both", "school", "college"] = "both"
    price_minor: int = Field(ge=0)
    billing_unit: Literal["flat", "per_student", "per_campus"] = "flat"
    period: Literal["monthly", "annual"] = "annual"
    features: list[str]
    quotas: dict[str, int] = {}


@router.post("/plans/versions", status_code=201)
def create_plan_version(body: PlanVersionIn, ctx: Ctx = platform_access("platform.plan.administer")):
    unknown = [k for k in body.features if k not in BY_KEY]
    if unknown:
        raise Unprocessable("Unknown feature keys", code="feature_unknown", details=unknown)
    plan = ctx.db.scalar(select(Plan).where(Plan.code == body.plan_code))
    if plan is None:
        plan = Plan(code=body.plan_code, name=body.name, edition=body.edition)
        ctx.db.add(plan)
        ctx.db.flush()
    n = (ctx.db.scalar(select(func.max(PlanVersion.version_no)).where(PlanVersion.plan_id == plan.id)) or 0) + 1
    pv = PlanVersion(plan_id=plan.id, version_no=n, price_minor=body.price_minor, billing_unit=body.billing_unit,
                     period=body.period)
    ctx.db.add(pv)
    ctx.db.flush()
    core = [f.key for f in FEATURES if f.core]
    for k in sorted(set(body.features) | set(core)):
        ctx.db.add(PlanFeature(plan_version_id=pv.id, feature_key=k, quota=body.quotas.get(k)))
    ctx.audit("plan.version_created", "plan_version", pv.id, after=body.model_dump(), tenant_scoped=False)
    return {"id": str(pv.id), "version_no": n}


@router.get("/tenants")
def list_tenants(q: str | None = Query(default=None, max_length=60), ctx: Ctx = platform_access("platform.tenant.read")):
    stmt = select(Tenant).order_by(Tenant.name)
    if q:
        stmt = stmt.where(Tenant.name.ilike(f"%{q}%"))  # bound parameter (SEC-06)
    p = ctx.principal
    if set(p.platform_roles) == {"reseller"}:
        u = ctx.db.get(User, p.user_id)
        stmt = stmt.where(Tenant.reseller_id == u.reseller_id)
    return [{"id": str(t.id), "slug": t.slug, "name": t.name, "edition": t.edition, "lifecycle": t.lifecycle,
             "is_demo": t.is_demo, "config_version": t.config_version} for t in ctx.db.scalars(stmt)]


class CampusIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,30}$")
    name: str = Field(min_length=2, max_length=200)
    address: str | None = Field(default=None, max_length=500)


class OnboardIn(BaseModel):
    slug: str
    name: str = Field(min_length=2, max_length=200)
    edition: Literal["school", "college"]
    plan_code: str
    campuses: list[CampusIn] = Field(min_length=1, max_length=50)
    owner_email: EmailStr
    owner_name: str = Field(min_length=2, max_length=200)
    is_demo: bool = False
    trial_days: int = Field(default=30, ge=0, le=180)


@router.post("/tenants", status_code=201)
def onboard_tenant(body: OnboardIn, ctx: Ctx = platform_access("platform.tenant.create")):
    if not SLUG.match(body.slug):
        raise Unprocessable("Invalid slug", code="invalid_slug")
    if ctx.db.scalar(select(Tenant).where(Tenant.slug == body.slug)):
        raise Conflict("Slug already in use", code="slug_taken")
    plan = ctx.db.scalar(select(Plan).where(Plan.code == body.plan_code))
    if plan is None:
        raise Unprocessable("Unknown plan", code="plan_unknown")
    if plan.edition not in ("both", body.edition):
        raise Unprocessable("Plan is not compatible with edition", code="plan_edition_mismatch")
    pv = ctx.db.scalars(select(PlanVersion).where(PlanVersion.plan_id == plan.id, PlanVersion.status == "active")
                        .order_by(PlanVersion.version_no.desc())).first()
    now = datetime.now(UTC)
    t = Tenant(slug=body.slug, name=body.name, edition=body.edition, lifecycle="trial", is_demo=body.is_demo,
               demo_expires_at=now + timedelta(days=body.trial_days) if body.is_demo else None,
               branding={"institution_name": body.name})
    ctx.db.add(t)
    ctx.db.flush()
    ctx.db.add(Subscription(tenant_id=t.id, plan_version_id=pv.id, status="trial", current_period_start=now,
                            current_period_end=now + timedelta(days=365), trial_ends_at=now + timedelta(days=body.trial_days)))
    for prov in ("payments", "email", "sms", "whatsapp", "gps", "kokila", "meetings", "mandates", "lender"):
        ctx.db.add(ProviderReadiness(tenant_id=t.id, provider=prov, adapter="sandbox" if body.is_demo else "unset",
                                     state="sandbox" if body.is_demo else "not_configured"))
    user = ctx.db.scalar(select(User).where(User.email == body.owner_email.lower()))
    if user is None:
        user = User(email=body.owner_email.lower(), full_name=body.owner_name, status="invited")
        ctx.db.add(user)
        ctx.db.flush()
    with as_tenant(ctx.db, t.id):
        for c in body.campuses:
            ctx.db.add(Campus(tenant_id=t.id, code=c.code, name=c.name, address=c.address))
        ctx.db.add(Membership(tenant_id=t.id, user_id=user.id, roles=["institution_owner"]))
        ctx.db.flush()
    ctx.audit("tenant.onboarded", "tenant", t.id, after=body.model_dump(exclude={"owner_email"}), tenant_scoped=False)
    return {"id": str(t.id), "slug": t.slug, "owner_status": user.status,
            "next_steps": ["Owner accepts invitation and sets password", "Configure campuses/calendar",
                           "Provider readiness", "Migration project", "Training and sign-off"]}


@router.get("/tenants/{tenant_id}")
def tenant_detail(tenant_id: uuid.UUID, ctx: Ctx = platform_access("platform.tenant.read")):
    t = _tenant(ctx, tenant_id)
    sub = ctx.db.scalars(select(Subscription).where(Subscription.tenant_id == t.id).order_by(Subscription.created_at.desc())).first()
    with as_tenant(ctx.db, t.id):
        campuses = [{"id": str(c.id), "code": c.code, "name": c.name, "status": c.status}
                    for c in ctx.db.scalars(select(Campus).where(Campus.tenant_id == t.id))]
    usage = [{"unit": u.unit, "used": u.used, "reserved": u.reserved}
             for u in ctx.db.scalars(select(UsageCounter).where(UsageCounter.tenant_id == t.id))]
    readiness = [{"provider": r.provider, "adapter": r.adapter, "state": r.state}
                 for r in ctx.db.scalars(select(ProviderReadiness).where(ProviderReadiness.tenant_id == t.id))]
    return {"id": str(t.id), "slug": t.slug, "name": t.name, "edition": t.edition, "lifecycle": t.lifecycle,
            "is_demo": t.is_demo, "config_version": t.config_version, "campuses": campuses, "usage": usage,
            "provider_readiness": readiness,
            "subscription": None if not sub else {"id": str(sub.id), "status": sub.status,
                                                  "plan_version_id": str(sub.plan_version_id),
                                                  "period_end": sub.current_period_end.isoformat(),
                                                  "trial_ends_at": sub.trial_ends_at.isoformat() if sub.trial_ends_at else None}}


@router.get("/tenants/{tenant_id}/entitlements")
def tenant_entitlements(tenant_id: uuid.UUID, ctx: Ctx = platform_access("platform.feature.read")):
    t = _tenant(ctx, tenant_id)
    eff = resolver.resolve(ctx.db, t.id, use_cache=False)
    rows = []
    for f in FEATURES:
        e = eff[f.key]
        rows.append({"key": f.key, "name": f.name, "domain": f.domain, "edition": f.edition, "core": f.core,
                     "plan_grant": e.plan_grant, "override": e.override, "state": e.state, "reason": e.reason,
                     "depends": list(f.depends), "quota": e.quota, "provider_state": e.provider_state,
                     "scheduled": e.scheduled})
    return {"tenant_id": str(t.id), "config_version": t.config_version, "features": rows}


class ChangeItem(BaseModel):
    feature_key: str = Field(max_length=80)
    mode: Literal["inherit", "on", "off"]
    quota: int | None = Field(default=None, ge=0)


class PreviewIn(BaseModel):
    changes: list[ChangeItem] = Field(min_length=1, max_length=50)
    expected_version: int


@router.post("/tenants/{tenant_id}/entitlement-changes/preview")
def entitlement_preview(tenant_id: uuid.UUID, body: PreviewIn, ctx: Ctx = platform_access("platform.feature.administer")):
    t = _tenant(ctx, tenant_id)
    req = ent.preview(ctx.db, t.id, [c.model_dump() for c in body.changes], body.expected_version, ctx.user_id)
    return {"preview_id": str(req.id), "impacts": req.impacts, "sensitive": req.sensitive,
            "requires_second_approval": req.sensitive}


class CommitIn(BaseModel):
    preview_id: uuid.UUID
    reason: str = Field(min_length=5, max_length=1000)
    effective_at: datetime | None = None
    expires_at: datetime | None = None


@router.post("/tenants/{tenant_id}/entitlement-changes")
def entitlement_commit(tenant_id: uuid.UUID, body: CommitIn, ctx: Ctx = platform_access("platform.feature.administer")):
    req = ctx.db.get(FeatureChangeRequest, body.preview_id)
    if req is None or req.tenant_id != tenant_id:
        raise NotFound("Preview not found")
    req = ent.commit(ctx.db, req.id, actor=ctx.user_id, reason=body.reason, effective_at=body.effective_at,
                     expires_at=body.expires_at, request_id=ctx.request_id, ip=ctx.ip)
    return {"change_id": str(req.id), "status": req.status, "config_version": req.committed_version}


@router.post("/entitlement-changes/{change_id}/approve")
def entitlement_approve(change_id: uuid.UUID, ctx: Ctx = platform_access("platform.feature.approve")):
    req = ctx.db.get(FeatureChangeRequest, change_id)
    if req is None or req.status != "pending_approval":
        raise NotFound("No pending change")
    req = ent.commit(ctx.db, req.id, actor=ctx.user_id, reason=req.reason or "approved", effective_at=req.effective_at,
                     expires_at=req.expires_at, request_id=ctx.request_id, ip=ctx.ip, approve=True)
    return {"change_id": str(req.id), "status": req.status, "config_version": req.committed_version}


@router.get("/entitlement-changes")
def list_changes(status: str | None = Query(default=None, max_length=20),
                 ctx: Ctx = platform_access("platform.feature.read")):
    stmt = select(FeatureChangeRequest).order_by(FeatureChangeRequest.created_at.desc()).limit(200)
    if status:
        stmt = stmt.where(FeatureChangeRequest.status == status)
    return [_change_out(ctx, r) for r in ctx.db.scalars(stmt)]


def _change_out(ctx: Ctx, r: FeatureChangeRequest) -> dict:
    """What an approver needs to decide (V4-04.08.04): each feature's state before and after, the institution and
    campus scope, open work that the change would leave behind, and the version it was previewed against."""
    t = ctx.db.get(Tenant, r.tenant_id)
    impacts = r.impacts or {}
    campuses = sorted({str(c["campus_id"]) for c in r.changes if c.get("campus_id")})
    return {"id": str(r.id), "tenant_id": str(r.tenant_id), "tenant": t.name if t else None, "tenant_slug": t.slug if t else None,
            "status": r.status, "changes": r.changes, "sensitive": r.sensitive, "origin": r.origin, "reason": r.reason,
            "requested_by": str(r.requested_by) if r.requested_by else None, "created_at": r.created_at.isoformat(),
            "scope": {"level": "campus" if campuses else "institution", "campus_ids": campuses},
            "before_after": impacts.get("changed", {}), "outstanding": impacts.get("open_obligations", {}),
            "newly_hidden_dependents": impacts.get("newly_hidden_dependents", []),
            "expected_version": r.expected_version, "current_version": t.config_version if t else None,
            "stale": bool(t and t.config_version != r.expected_version)}


@router.get("/entitlement-changes/{change_id}")
def get_change(change_id: uuid.UUID, ctx: Ctx = platform_access("platform.feature.read")):
    r = ctx.db.get(FeatureChangeRequest, change_id)
    if r is None:
        raise NotFound("Change not found")
    return _change_out(ctx, r)


@router.get("/tenants/{tenant_id}/entitlement-history")
def entitlement_history(tenant_id: uuid.UUID, ctx: Ctx = platform_access("platform.feature.read")):
    """Every committed change with its reason, who requested it, who approved it (sensitive changes) and the
    configuration version it produced (V4-04.10.04)."""
    _tenant(ctx, tenant_id)
    rows = ctx.db.execute(select(EntitlementVersion, FeatureChangeRequest)
                          .outerjoin(FeatureChangeRequest, FeatureChangeRequest.id == EntitlementVersion.change_request_id)
                          .where(EntitlementVersion.tenant_id == tenant_id)
                          .order_by(EntitlementVersion.version_no.desc())).all()
    uid = lambda u: str(u) if u else None  # noqa: E731
    return [{"version": v.version_no, "reason": v.reason, "actor": uid(v.actor_user_id),
             "requested_by": uid(r.requested_by) if r else uid(v.actor_user_id),
             "approved_by": uid(r.approved_by) if r else None, "sensitive": bool(r and r.sensitive),
             "origin": r.origin if r else "platform", "change_request_id": uid(v.change_request_id),
             "at": v.created_at.isoformat(),
             "diff": {k: [v.before.get(k), v.after.get(k)] for k in v.after if v.before.get(k) != v.after.get(k)}}
            for v, r in rows]


class BlockIn(BaseModel):
    feature_key: str
    reason: str = Field(min_length=5, max_length=500)
    active: bool = True


@router.post("/emergency-blocks")
def emergency_block(body: BlockIn, ctx: Ctx = platform_access("platform.feature.approve")):
    if body.feature_key not in BY_KEY or BY_KEY[body.feature_key].core:
        raise Unprocessable("Cannot block this feature", code="block_invalid")
    b = ctx.db.scalar(select(PlatformFeatureBlock).where(PlatformFeatureBlock.feature_key == body.feature_key))
    if b is None:
        b = PlatformFeatureBlock(feature_key=body.feature_key, reason=body.reason)
        ctx.db.add(b)
    b.active, b.reason = body.active, body.reason
    for t in ctx.db.scalars(select(Tenant)):
        t.config_version += 1
    resolver.invalidate()
    ctx.audit("feature.emergency_block", "feature", body.feature_key, after=body.model_dump(), reason=body.reason,
              tenant_scoped=False)
    return {"ok": True}


class CampusPolicyIn(BaseModel):
    campus_id: uuid.UUID
    feature_key: str = Field(max_length=80)
    mode: Literal["off", "inherit"]
    reason: str = Field(min_length=5, max_length=500)


@router.put("/tenants/{tenant_id}/campus-policies")
def set_campus_policy(tenant_id: uuid.UUID, body: CampusPolicyIn, ctx: Ctx = platform_access("platform.feature.administer")):
    """Campus policy narrows a tenant grant for one campus; it has no 'on' mode, so it can never widen (A-24.03.05)."""
    t = _tenant(ctx, tenant_id)
    if body.feature_key not in BY_KEY:
        raise Unprocessable("Unknown feature", code="feature_unknown")
    if BY_KEY[body.feature_key].core:
        raise Unprocessable("Core capabilities cannot be narrowed", code="core_protected")
    with as_tenant(ctx.db, t.id):
        if ctx.db.scalar(select(Campus.id).where(Campus.id == body.campus_id, Campus.tenant_id == t.id)) is None:
            raise NotFound("Campus not found")
    pol = ctx.db.scalar(select(CampusFeaturePolicy).where(CampusFeaturePolicy.tenant_id == t.id,
                                                         CampusFeaturePolicy.campus_id == body.campus_id,
                                                         CampusFeaturePolicy.feature_key == body.feature_key))
    before = pol.mode if pol else "inherit"
    if body.mode == "off" and pol is None:
        ctx.db.add(CampusFeaturePolicy(tenant_id=t.id, campus_id=body.campus_id, feature_key=body.feature_key, mode="off"))
    elif body.mode == "inherit" and pol is not None:
        ctx.db.delete(pol)
    t.config_version += 1
    resolver.invalidate(t.id)
    ctx.audit("feature.campus_policy_changed", "campus", body.campus_id, before={body.feature_key: before},
              after={body.feature_key: body.mode}, reason=body.reason, tenant_scoped=False)
    return {"feature_key": body.feature_key, "campus_id": str(body.campus_id), "mode": body.mode}


class ReadinessIn(BaseModel):
    provider: str = Field(pattern=r"^[a-z_]{2,40}$")
    adapter: str = Field(max_length=60)
    state: Literal["not_configured", "sandbox", "live", "degraded"]
    secret_ref: str | None = Field(default=None, max_length=200)
    account_ref: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)


@router.put("/tenants/{tenant_id}/provider-readiness")
def set_readiness(tenant_id: uuid.UUID, body: ReadinessIn, ctx: Ctx = platform_access("platform.provider.administer")):
    t = _tenant(ctx, tenant_id)
    if body.state == "live" and not body.secret_ref:
        raise Unprocessable("Live state requires a secret reference in the secret manager", code="secret_ref_required")
    r = ctx.db.scalar(select(ProviderReadiness).where(ProviderReadiness.tenant_id == t.id,
                                                      ProviderReadiness.provider == body.provider))
    before = None
    if r is None:
        r = ProviderReadiness(tenant_id=t.id, provider=body.provider, adapter=body.adapter)
        ctx.db.add(r)
    else:
        before = {"state": r.state, "adapter": r.adapter}
    r.adapter, r.state, r.secret_ref, r.account_ref, r.notes = body.adapter, body.state, body.secret_ref, body.account_ref, body.notes
    t.config_version += 1
    resolver.invalidate(t.id)
    ctx.audit("provider.readiness_changed", "tenant", t.id, before=before, after=body.model_dump(), tenant_scoped=False)
    return {"ok": True}


class LifecycleIn(BaseModel):
    lifecycle: Literal["trial", "active", "grace", "suspended", "cancelled", "archived"]
    reason: str = Field(min_length=5, max_length=500)


@router.post("/tenants/{tenant_id}/lifecycle")
def set_lifecycle(tenant_id: uuid.UUID, body: LifecycleIn, ctx: Ctx = platform_access("platform.tenant.administer")):
    t = _tenant(ctx, tenant_id)
    before = t.lifecycle
    t.lifecycle = body.lifecycle
    t.config_version += 1
    resolver.invalidate(t.id)
    ctx.audit("tenant.lifecycle_changed", "tenant", t.id, before={"lifecycle": before}, after={"lifecycle": body.lifecycle},
              reason=body.reason, tenant_scoped=False)
    return {"lifecycle": t.lifecycle}


@router.get("/audit-events")
def audit_events(tenant_id: uuid.UUID | None = None, action: str | None = Query(default=None, max_length=120),
                 limit: int = Query(default=100, le=500), ctx: Ctx = platform_access("platform.audit.read")):
    stmt = select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)
    if tenant_id:
        stmt = stmt.where(AuditEvent.tenant_id == tenant_id)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    return [{"id": str(a.id), "tenant_id": str(a.tenant_id) if a.tenant_id else None, "actor": a.actor_label,
             "action": a.action, "target_type": a.target_type, "target_id": a.target_id, "outcome": a.outcome,
             "reason": a.reason, "before": a.before, "after": a.after, "request_id": a.request_id,
             "at": a.created_at.isoformat()} for a in ctx.db.scalars(stmt)]


# ---------------- Billing ----------------

@router.get("/billing/invoices")
def saas_invoices(tenant_id: uuid.UUID | None = None, ctx: Ctx = platform_access("platform.billing.read")):
    stmt = select(SaasInvoice).order_by(SaasInvoice.created_at.desc()).limit(500)
    if tenant_id:
        stmt = stmt.where(SaasInvoice.tenant_id == tenant_id)
    return [{"id": str(i.id), "number": i.number, "tenant_id": str(i.tenant_id), "kind": i.kind, "status": i.status,
             "currency": i.currency, "total_minor": i.total_minor, "paid_minor": i.paid_minor,
             "credited_minor": i.credited_minor, "due_at": i.due_at.isoformat() if i.due_at else None}
            for i in ctx.db.scalars(stmt)]


@router.post("/tenants/{tenant_id}/invoices", status_code=201)
def saas_issue_invoice(tenant_id: uuid.UUID, ctx: Ctx = platform_access("platform.billing.create")):
    t = _tenant(ctx, tenant_id)
    sub = ctx.db.scalars(select(Subscription).where(Subscription.tenant_id == t.id).order_by(Subscription.created_at.desc())).first()
    if sub is None:
        raise Unprocessable("Tenant has no subscription", code="no_subscription")
    inv = billing.issue_invoice(ctx.db, sub)
    ctx.audit("saas.invoice_issued", "saas_invoice", inv.id, after={"number": inv.number, "total": inv.total_minor},
              tenant_scoped=False)
    return {"number": inv.number, "total_minor": inv.total_minor}


class CreditIn(BaseModel):
    amount_minor: int = Field(gt=0)
    reason: str = Field(min_length=5, max_length=500)


@router.post("/billing/invoices/{number}/credit-notes", status_code=201)
def saas_credit(number: str, body: CreditIn, ctx: Ctx = platform_access("platform.billing.reverse")):
    inv = billing.get_invoice(ctx.db, number)
    cn = billing.credit_note(ctx.db, inv, body.amount_minor, body.reason, ctx.user_id)
    ctx.audit("saas.credit_note", "saas_invoice", inv.id, after={"credit_note": cn.number, "amount": body.amount_minor},
              reason=body.reason, tenant_scoped=False)
    return {"number": cn.number}


class PlanChangeIn(BaseModel):
    plan_version_id: uuid.UUID
    confirm_net_minor: int | None = None


@router.post("/tenants/{tenant_id}/subscription/plan-change")
def plan_change(tenant_id: uuid.UUID, body: PlanChangeIn, ctx: Ctx = platform_access("platform.billing.administer")):
    t = _tenant(ctx, tenant_id)
    sub = ctx.db.scalars(select(Subscription).where(Subscription.tenant_id == t.id).order_by(Subscription.created_at.desc())).first()
    pv = ctx.db.get(PlanVersion, body.plan_version_id)
    if sub is None or pv is None:
        raise NotFound("Subscription or plan not found")
    if body.confirm_net_minor is None:
        return {"preview": billing.proration_preview(ctx.db, sub, pv)}
    out = billing.change_plan(ctx.db, sub, pv, confirm_net_minor=body.confirm_net_minor)
    resolver.invalidate(t.id)
    ctx.audit("saas.plan_changed", "subscription", sub.id, after={"plan_version_id": str(pv.id), **out}, tenant_scoped=False)
    return out


class CancelIn(BaseModel):
    at_period_end: bool = True
    reason: str = Field(min_length=5, max_length=500)


@router.post("/tenants/{tenant_id}/subscription/cancel")
def cancel_subscription(tenant_id: uuid.UUID, body: CancelIn, ctx: Ctx = platform_access("platform.billing.administer")):
    """Schedule cancellation (default: at period end). Issued invoices keep their numbers and stay payable;
    the daily lifecycle job moves the subscription and tenant to cancelled when cancel_at passes."""
    t = _tenant(ctx, tenant_id)
    sub = ctx.db.scalars(select(Subscription).where(Subscription.tenant_id == t.id).order_by(Subscription.created_at.desc())).first()
    if sub is None:
        raise NotFound("Subscription not found")
    if sub.status == "cancelled":
        raise Conflict("Subscription is already cancelled", code="already_cancelled")
    before = {"status": sub.status, "cancel_at": sub.cancel_at.isoformat() if sub.cancel_at else None}
    sub.cancel_at = sub.current_period_end if body.at_period_end else datetime.now(UTC)
    ctx.audit("saas.subscription_cancel_scheduled", "subscription", sub.id, before=before,
              after={"cancel_at": sub.cancel_at.isoformat()}, reason=body.reason, tenant_scoped=False)
    return {"cancel_at": sub.cancel_at.isoformat(), "status": sub.status}


@router.post("/billing/run-lifecycle")
def run_lifecycle(ctx: Ctx = platform_access("platform.billing.administer")):
    out = billing.run_lifecycle(ctx.db)
    resolver.invalidate()
    ctx.audit("saas.lifecycle_run", "platform", None, after=out, tenant_scoped=False)
    return out


@router.get("/billing/metrics")
def billing_metrics(ctx: Ctx = platform_access("platform.billing.read")):
    """Definitions: MRR = sum of active subscription annualised price / 12; outstanding = issued - paid - credited."""
    mrr = 0
    for sub, pv in ctx.db.execute(select(Subscription, PlanVersion).join(PlanVersion, PlanVersion.id == Subscription.plan_version_id)
                                  .where(Subscription.status == "active")):
        amt = billing.amount_for(pv, sub.quantity)
        mrr += amt // 12 if pv.period == "annual" else amt
    outstanding = ctx.db.scalar(select(func.coalesce(func.sum(SaasInvoice.total_minor - SaasInvoice.paid_minor - SaasInvoice.credited_minor), 0))
                                .where(SaasInvoice.status.in_(["issued", "partially_paid"])))
    collected = ctx.db.scalar(select(func.coalesce(func.sum(SaasPayment.amount_minor), 0)).where(SaasPayment.status == "captured"))
    churned = ctx.db.scalar(select(func.count()).select_from(Subscription).where(Subscription.status == "cancelled"))
    return {"currency": "INR", "mrr_minor": mrr, "arr_minor": mrr * 12, "outstanding_minor": outstanding,
            "collected_minor": collected, "cancelled_subscriptions": churned,
            "definitions": {"mrr": "Active subscriptions; annual plans divided by 12", "outstanding": "Issued minus paid minus credited",
                            "collected": "Captured verified payments (not settlement)"}}


# ---------------- CRM, resellers, support ----------------

@router.get("/crm/leads")
def crm_leads(ctx: Ctx = platform_access("platform.crm.read")):
    stmt = select(CrmLead).order_by(CrmLead.created_at.desc()).limit(500)
    p = ctx.principal
    if set(p.platform_roles) == {"reseller"}:
        u = ctx.db.get(User, p.user_id)
        stmt = stmt.where(CrmLead.reseller_id == u.reseller_id)
    return [{"id": str(lead.id), "institution_name": lead.institution_name, "type": lead.institution_type, "stage": lead.stage,
             "source": lead.source, "city": lead.city, "verified": lead.verified, "created_at": lead.created_at.isoformat()}
            for lead in ctx.db.scalars(stmt)]


class LeadStageIn(BaseModel):
    stage: Literal["new", "contacted", "demo", "quotation", "proposal", "won", "lost"]
    note: str | None = Field(default=None, max_length=1000)
    lost_reason: str | None = Field(default=None, max_length=500)


@router.post("/crm/leads/{lead_id}/stage")
def crm_stage(lead_id: uuid.UUID, body: LeadStageIn, ctx: Ctx = platform_access("platform.crm.update")):
    lead = ctx.db.get(CrmLead, lead_id)
    if lead is None:
        raise NotFound("Lead not found")
    p = ctx.principal
    if set(p.platform_roles) == {"reseller"} and lead.reseller_id != ctx.db.get(User, p.user_id).reseller_id:
        raise NotFound("Lead not found")
    if body.stage == "lost" and not body.lost_reason:
        raise Unprocessable("Lost reason required", code="lost_reason_required")
    lead.activities = [*lead.activities, {"at": datetime.now(UTC).isoformat(), "by": str(ctx.user_id),
                                          "stage": body.stage, "note": body.note}]
    lead.stage, lead.lost_reason = body.stage, body.lost_reason
    ctx.audit("crm.lead_stage", "crm_lead", lead.id, after={"stage": body.stage}, tenant_scoped=False)
    return {"ok": True}


@router.get("/support/cases")
def support_cases(ctx: Ctx = platform_access("platform.support.read")):
    return [{"id": str(c.id), "tenant_id": str(c.tenant_id), "subject": c.subject, "status": c.status,
             "priority": c.priority, "sla_due_at": c.sla_due_at.isoformat() if c.sla_due_at else None}
            for c in ctx.db.scalars(select(SupportCase).order_by(SupportCase.created_at.desc()).limit(500))]


@router.get("/health/summary")
def platform_health(ctx: Ctx = platform_access("platform.tenant.read")):
    from ...core.outbox import pending_tenants

    return {"tenants": ctx.db.scalar(select(func.count()).select_from(Tenant)),
            "tenants_with_pending_outbox": len(pending_tenants()),
            "users": ctx.db.scalar(select(func.count()).select_from(User))}


def _forbid_self(ctx: Ctx, uid):
    if uid == ctx.user_id:
        raise Forbidden("Self-approval is not permitted", code="self_approval_forbidden")


# ---------------------------------------------------------------- queue operations (T-12: queue failure recovery)
@router.get("/outbox/dead")
def dead_letters(ctx: Ctx = platform_access("platform.queue.read")):
    """Dead-lettered events across tenants: ids, topic, attempts and error class only (never payloads)."""
    from sqlalchemy import text as sql_text

    rows = ctx.db.execute(sql_text("SELECT * FROM outbox_dead_summary(200)")).mappings().all()
    return {"items": [{**dict(r), "id": str(r["id"]), "tenant_id": str(r["tenant_id"]) if r["tenant_id"] else None,
                       "created_at": r["created_at"].isoformat() if r["created_at"] else None} for r in rows]}


class ReplayIn(BaseModel):
    tenant_id: uuid.UUID | None = None
    reason: str = Field(min_length=5, max_length=500)


@router.post("/outbox/{event_id}/replay")
def replay_dead_letter(event_id: uuid.UUID, body: ReplayIn, ctx: Ctx = platform_access("platform.queue.administer")):
    """Re-queue one dead event under its own tenant's RLS context; handlers are idempotent, so replay is safe."""
    from ...core.models import OutboxEvent
    from ...core.outbox import replay_dead

    def _do() -> str | None:
        ev = ctx.db.get(OutboxEvent, event_id)
        if ev is None:
            return None
        before = ev.status
        replay_dead(ctx.db, event_id)
        return before

    if body.tenant_id is not None:
        with as_tenant(ctx.db, body.tenant_id):
            before = _do()
    else:
        before = _do()
    if before is None:
        raise NotFound("Event not found")
    if before != "dead":
        raise Conflict("Only dead-lettered events can be replayed", code="not_dead")
    ctx.audit("platform.outbox.replay", "outbox_event", event_id, reason=body.reason,
              after={"tenant_id": str(body.tenant_id) if body.tenant_id else None})
    return {"id": str(event_id), "status": "pending"}
