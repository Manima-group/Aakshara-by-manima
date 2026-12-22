from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from ...config import get_settings
from ...core.access import Ctx, authenticated, new_token, public, token_hash
from ...core.audit import record
from ...core.errors import Forbidden, Unauthenticated, Unprocessable
from ...db import apply_context
from ...registry.features import BY_KEY
from ...registry.permissions import PRIVILEGED_TENANT_ROLES
from ...security import mfa, ratelimit
from ...security.passwords import hash_password, verify_password
from ..entitlements.resolver import resolve_for_member
from ..tenancy.models import Membership, Tenant
from .models import AuthSession, PasswordResetToken, User

router = APIRouter(prefix="/api/v1", tags=["identity"])
GENERIC_LOGIN_ERROR = "Email or password is incorrect"


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    portal: Literal["institution", "platform"] = "institution"
    tenant_slug: str | None = Field(default=None, max_length=60)
    client: Literal["web", "mobile"] = "web"


class LoginOut(BaseModel):
    mfa_required: bool
    mfa_enrolment_required: bool
    csrf_token: str
    tenant: dict | None = None
    memberships: list[dict] = []
    token: str | None = None  # only for client=mobile (bearer); web uses HttpOnly cookie


def _set_cookie(response: Response, token: str, ttl_min: int) -> None:
    s = get_settings()
    response.set_cookie(s.cookie_name, token, max_age=ttl_min * 60, httponly=True, secure=s.https_only,
                        samesite="lax", path="/")


def _memberships(ctx: Ctx, user_id: uuid.UUID) -> list[tuple[Membership, Tenant]]:
    apply_context(ctx.db, user_id=user_id)
    rows = ctx.db.execute(select(Membership, Tenant).join(Tenant, Tenant.id == Membership.tenant_id).where(
        Membership.user_id == user_id, Membership.status == "active", Tenant.lifecycle != "archived")).all()
    return [(m, t) for m, t in rows]


@router.post("/auth/login", response_model=LoginOut)
def login(body: LoginIn, response: Response, ctx: Ctx = public("sign-in", rate=ratelimit.LOGIN_IP)):
    email = body.email.lower()
    ratelimit.check(ratelimit.LOGIN_ACCOUNT, email)
    user = ctx.db.scalar(select(User).where(User.email == email))
    now = datetime.now(UTC)
    if user and user.locked_until and user.locked_until.replace(tzinfo=UTC) > now:
        raise Unauthenticated(GENERIC_LOGIN_ERROR, code="invalid_credentials")
    if not verify_password(user.password_hash if user else None, body.password) or user is None or user.status != "active":
        if user:
            user.failed_logins += 1
            if user.failed_logins >= 10:
                user.locked_until = now + timedelta(minutes=15)
            record(ctx.db, action="auth.login", target_type="user", target_id=user.id, outcome="failure",
                   request_id=ctx.request_id, ip=ctx.ip, actor_user_id=user.id)
            ctx.db.commit()
        raise Unauthenticated(GENERIC_LOGIN_ERROR, code="invalid_credentials")
    user.failed_logins = 0
    tenant_info, membership_id, privileged = None, None, False
    ms = []
    if body.portal == "platform":
        if not user.platform_roles:
            raise Unauthenticated(GENERIC_LOGIN_ERROR, code="invalid_credentials")
        privileged = True
    else:
        ms = _memberships(ctx, user.id)
        if body.tenant_slug:
            ms_sel = [x for x in ms if x[1].slug == body.tenant_slug]
        else:
            ms_sel = ms
        if not ms_sel:
            raise Unauthenticated(GENERIC_LOGIN_ERROR, code="invalid_credentials")
        m, t = ms_sel[0]
        membership_id = m.id
        privileged = bool(set(m.roles) & PRIVILEGED_TENANT_ROLES)
        tenant_info = {"slug": t.slug, "name": t.name, "edition": t.edition}
    token = new_token()
    ttl = get_settings().privileged_session_ttl_minutes if privileged else get_settings().session_ttl_minutes
    csrf = secrets.token_urlsafe(24)
    ctx.db.add(AuthSession(user_id=user.id, token_hash=token_hash(token), membership_id=membership_id,
                           is_platform=body.portal == "platform", mfa_verified=not privileged,
                           expires_at=now + timedelta(minutes=ttl), csrf_token=csrf,
                           user_agent=(ctx.request.headers.get("user-agent") or "")[:300], ip=ctx.ip))
    record(ctx.db, action="auth.login", target_type="user", target_id=user.id, request_id=ctx.request_id, ip=ctx.ip,
           actor_user_id=user.id, actor_label=user.email, tenant_id=None)
    _set_cookie(response, token, ttl)
    return LoginOut(
        mfa_required=privileged, mfa_enrolment_required=privileged and not user.mfa_enabled, csrf_token=csrf,
        tenant=tenant_info,
        memberships=[{"tenant_slug": t.slug, "tenant_name": t.name, "edition": t.edition, "roles": m.roles} for m, t in ms],
        token=token if body.client == "mobile" else None,
    )


class MfaIn(BaseModel):
    code: str = Field(min_length=6, max_length=8, pattern=r"^\d+$")


@router.post("/auth/mfa/enrol")
def mfa_enrol(ctx: Ctx = authenticated(allow_unverified_mfa=True)):
    p = ctx.principal
    user = ctx.db.get(User, p.user_id)
    if user.mfa_enabled:
        raise Forbidden("MFA already enrolled; reset requires administrator", code="mfa_already_enrolled")
    user.mfa_secret = mfa.new_secret()
    return {"secret": user.mfa_secret, "otpauth_uri": mfa.provisioning_uri(user.mfa_secret, user.email)}


@router.post("/auth/mfa/verify")
def mfa_verify(body: MfaIn, ctx: Ctx = authenticated(allow_unverified_mfa=True)):
    p = ctx.principal
    ratelimit.check(ratelimit.MFA_ACCOUNT, str(p.user_id))
    user = ctx.db.get(User, p.user_id)
    ok = mfa.verify_totp(user.mfa_secret, body.code)
    record(ctx.db, action="auth.mfa_verify", target_type="user", target_id=user.id, outcome="success" if ok else "failure",
           request_id=ctx.request_id, ip=ctx.ip, actor_user_id=user.id)
    if not ok:
        ctx.db.commit()
        raise Unauthenticated("Invalid verification code", code="mfa_invalid")
    user.mfa_enabled = True
    sess = ctx.db.get(AuthSession, p.session_id)
    sess.mfa_verified = True
    return {"mfa_verified": True}


@router.post("/auth/logout")
def logout(response: Response, ctx: Ctx = authenticated(allow_unverified_mfa=True)):
    sess = ctx.db.get(AuthSession, ctx.principal.session_id)
    sess.revoked_at = datetime.now(UTC)
    response.delete_cookie(get_settings().cookie_name, path="/")
    return {"ok": True}


@router.post("/auth/sessions/revoke-all")
def revoke_all(ctx: Ctx = authenticated()):
    for s in ctx.db.scalars(select(AuthSession).where(AuthSession.user_id == ctx.principal.user_id,
                                                       AuthSession.revoked_at.is_(None))):
        s.revoked_at = datetime.now(UTC)
    return {"ok": True}


class SwitchIn(BaseModel):
    tenant_slug: str = Field(max_length=60)


@router.post("/auth/switch")
def switch_membership(body: SwitchIn, ctx: Ctx = authenticated()):
    p = ctx.principal
    if p.is_platform:
        raise Forbidden("Platform sessions cannot switch into institutions", code="platform_session")
    for m, t in _memberships(ctx, p.user_id):
        if t.slug == body.tenant_slug:
            sess = ctx.db.get(AuthSession, p.session_id)
            privileged = bool(set(m.roles) & PRIVILEGED_TENANT_ROLES)
            sess.membership_id = m.id
            if privileged and not p.mfa_verified:
                sess.mfa_verified = False
            return {"tenant": {"slug": t.slug, "name": t.name, "edition": t.edition}, "mfa_required": privileged and not sess.mfa_verified}
    raise Forbidden("No membership for that institution", code="membership_required")


class ForgotIn(BaseModel):
    email: EmailStr


@router.post("/auth/password/forgot", status_code=202)
def forgot(body: ForgotIn, ctx: Ctx = public("password recovery", rate=ratelimit.RESET_IP)):
    ratelimit.check(ratelimit.RESET_ACCOUNT, body.email.lower())
    user = ctx.db.scalar(select(User).where(User.email == body.email.lower()))
    if user and user.status == "active":
        raw = new_token()
        ctx.db.add(PasswordResetToken(user_id=user.id, token_hash=token_hash(raw),
                                      expires_at=datetime.now(UTC) + timedelta(minutes=30)))
        from ...core.outbox import emit

        # Delivered by the email adapter (sandbox in dev). Same response whether or not the account exists.
        emit(ctx.db, "identity.password_reset", str(uuid.uuid4()), {"user_id": str(user.id), "token": raw},
             tenant_id=None)
    return {"status": "If the account exists, a reset link has been sent"}


class ResetIn(BaseModel):
    token: str = Field(max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/auth/password/reset")
def reset(body: ResetIn, ctx: Ctx = public("password reset", rate=ratelimit.RESET_IP)):
    rec = ctx.db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash(body.token)))
    now = datetime.now(UTC)
    if not rec or rec.used_at or rec.expires_at.replace(tzinfo=UTC) < now:
        raise Unprocessable("Reset link is invalid or expired", code="reset_invalid")
    user = ctx.db.get(User, rec.user_id)
    user.password_hash = hash_password(body.new_password)
    rec.used_at = now
    for s in ctx.db.scalars(select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))):
        s.revoked_at = now
    record(ctx.db, action="auth.password_reset", target_type="user", target_id=user.id, request_id=ctx.request_id,
           ip=ctx.ip, actor_user_id=user.id)
    return {"ok": True}


class ActivateIn(BaseModel):
    tenant_slug: str = Field(pattern=r"^[a-z0-9-]{3,60}$")
    token: str = Field(max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/auth/activate")
def activate(body: ActivateIn, ctx: Ctx = public("guardian account activation", rate=ratelimit.RESET_IP)):
    """One-time guardian activation: set a password, activate the account and verify the guardian's student links."""
    from ..students.models import Guardian, GuardianStudent

    rec = ctx.db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash(body.token)))
    now = datetime.now(UTC)
    if not rec or rec.used_at or rec.expires_at.replace(tzinfo=UTC) < now:
        raise Unprocessable("Activation link is invalid or expired. Ask the school to send a new one.", code="activation_invalid")
    t = ctx.db.scalar(select(Tenant).where(Tenant.slug == body.tenant_slug))
    if t is None:
        raise Unprocessable("Activation link is invalid or expired. Ask the school to send a new one.", code="activation_invalid")
    apply_context(ctx.db, tenant_id=t.id)
    user = ctx.db.get(User, rec.user_id)
    if not ctx.db.scalar(select(Membership.id).where(Membership.tenant_id == t.id, Membership.user_id == user.id)):
        raise Unprocessable("Activation link is invalid or expired. Ask the school to send a new one.", code="activation_invalid")
    user.password_hash = hash_password(body.new_password)
    user.status = "active"
    rec.used_at = now
    verified = 0
    for g in ctx.db.scalars(select(Guardian).where(Guardian.user_id == user.id)):
        for link in ctx.db.scalars(select(GuardianStudent).where(GuardianStudent.guardian_id == g.id,
                                                                 GuardianStudent.verified.is_(False))):
            link.verified = True
            verified += 1
    record(ctx.db, action="auth.guardian_activated", target_type="user", target_id=user.id, request_id=ctx.request_id,
           ip=ctx.ip, actor_user_id=user.id, tenant_id=t.id, after={"links_verified": verified})
    return {"ok": True, "email": user.email, "links_verified": verified}


@router.get("/me")
def me(ctx: Ctx = authenticated(allow_unverified_mfa=True)):
    p = ctx.principal
    out = {"user": {"id": str(p.user_id), "email": p.email, "name": p.name}, "is_platform": p.is_platform,
           "platform_roles": p.platform_roles, "mfa_verified": p.mfa_verified, "mfa_enabled": p.mfa_enabled,
           "privileged": p.privileged, "roles": p.roles, "csrf_token": p.csrf_token, "tenant": None}
    if p.tenant_id:
        t = ctx.db.get(Tenant, p.tenant_id)
        out["tenant"] = {"id": str(t.id), "slug": t.slug, "name": t.name, "edition": t.edition,
                         "lifecycle": t.lifecycle, "branding": t.branding, "is_demo": t.is_demo}
    out["memberships"] = [] if p.is_platform else [
        {"tenant_slug": t.slug, "tenant_name": t.name, "edition": t.edition, "roles": m.roles}
        for m, t in _memberships(ctx, p.user_id)]
    return out


@router.get("/me/capabilities")
def capabilities(ctx: Ctx = authenticated(allow_unverified_mfa=True)):
    """V4-29: config_version, effective features with reasons, permitted actions (UI hint, not authority)."""
    p = ctx.principal
    if p.is_platform or not p.tenant_id:
        return {"config_version": None, "features": {}, "permissions": sorted(p.permissions)}
    t = ctx.db.get(Tenant, p.tenant_id)
    eff = resolve_for_member(ctx.db, p.tenant_id, p.campus_ids)
    return {
        "config_version": t.config_version,
        "edition": t.edition,
        "features": {k: {"state": v.state, "reason": v.reason, "provider_state": v.provider_state,
                         "name": BY_KEY[k].name, "domain": BY_KEY[k].domain} for k, v in eff.items()},
        "permissions": sorted(p.permissions),
        "roles": p.roles,
    }
