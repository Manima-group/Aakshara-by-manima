"""Default-deny access policy (SEC-02, SEC-03, SEC-14).

Every route MUST depend on exactly one of: access(...), platform_access(...), public(...), webhook(...).
create_app() refuses to start if a route lacks a declared policy, and tests/security/test_route_policy.py
runs the same check in CI.

Tenant, campus and roles are derived only from the verified server-side session + membership; no
client-supplied tenant header is ever read.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import apply_context, scoped_session
from ..registry.features import BY_KEY
from ..registry.permissions import (
    PERMISSION_SET,
    PRIVILEGED_PLATFORM_ROLES,
    PRIVILEGED_TENANT_ROLES,
    SELF_SERVICE_ROLES,
    permissions_for,
)
from ..security import ratelimit
from .errors import FeatureDenied, Forbidden, ProviderUnavailable, Unauthenticated

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass
class Principal:
    user_id: uuid.UUID
    email: str
    name: str
    session_id: uuid.UUID
    is_platform: bool
    platform_roles: list[str]
    mfa_verified: bool
    mfa_enabled: bool
    tenant_id: uuid.UUID | None = None
    membership_id: uuid.UUID | None = None
    roles: list[str] = field(default_factory=list)
    campus_ids: list[uuid.UUID] = field(default_factory=list)
    department_ids: list[uuid.UUID] = field(default_factory=list)
    edition: str | None = None
    permissions: frozenset[str] = frozenset()
    via_cookie: bool = False
    csrf_token: str = ""

    @property
    def privileged(self) -> bool:
        if self.is_platform:
            return bool(set(self.platform_roles) & PRIVILEGED_PLATFORM_ROLES)
        return bool(set(self.roles) & PRIVILEGED_TENANT_ROLES)

    def has(self, perm: str) -> bool:
        return perm in self.permissions

    def has_role(self, *roles: str) -> bool:
        return bool(set(self.roles) & set(roles))


@dataclass
class Ctx:
    principal: Principal | None
    db: Session
    request_id: str
    ip: str | None
    request: Request

    @property
    def tenant_id(self) -> uuid.UUID:
        assert self.principal and self.principal.tenant_id
        return self.principal.tenant_id

    @property
    def user_id(self) -> uuid.UUID | None:
        return self.principal.user_id if self.principal else None

    def require(self, perm: str) -> None:
        if not self.principal or perm not in self.principal.permissions:
            raise Forbidden("You do not have permission for this action", code="permission_denied")

    def feature(self, key: str):
        from ..modules.entitlements.resolver import resolve

        return resolve(self.db, self.tenant_id).get(key)

    def require_feature(self, key: str, *, history: bool = False, live_provider: bool = False) -> None:
        _check_feature(self.db, self.principal, key, history=history, live_provider=live_provider)

    def audit(self, action: str, target_type: str, target_id=None, *, before=None, after=None, reason=None,
              outcome: str = "success", tenant_scoped: bool = True) -> None:
        from .audit import record

        record(self.db, action=action, target_type=target_type, target_id=target_id, before=before, after=after,
               reason=reason, outcome=outcome, request_id=self.request_id, ip=self.ip,
               actor_user_id=self.user_id, actor_label=self.principal.email if self.principal else None,
               tenant_id=(self.principal.tenant_id if (self.principal and tenant_scoped) else None))


def client_ip(request: Request) -> str:
    # Only trust X-Forwarded-For when behind the configured proxy (compose/infra sets this header).
    fwd = request.headers.get("x-forwarded-for")
    if fwd and get_settings().env != "development":
        return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _read_token(request: Request) -> tuple[str | None, bool]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None, False
    tok = request.cookies.get(get_settings().cookie_name)
    return tok, True


def load_principal(request: Request) -> Principal | None:
    from ..modules.identity.models import AuthSession, User
    from ..modules.tenancy.models import Membership, Tenant

    if hasattr(request.state, "principal"):
        return request.state.principal
    token, via_cookie = _read_token(request)
    principal = None
    if token and len(token) < 200:
        with scoped_session() as db:
            sess = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash(token)))
            now = datetime.now(UTC)
            if sess and sess.revoked_at is None and sess.expires_at.replace(tzinfo=sess.expires_at.tzinfo or UTC) > now:
                user = db.get(User, sess.user_id)
                if user and user.status == "active":
                    principal = Principal(
                        user_id=user.id, email=user.email, name=user.full_name, session_id=sess.id,
                        is_platform=sess.is_platform, platform_roles=list(user.platform_roles or []),
                        mfa_verified=sess.mfa_verified, mfa_enabled=user.mfa_enabled, via_cookie=via_cookie,
                        csrf_token=sess.csrf_token,
                    )
                    if sess.is_platform:
                        principal.permissions = permissions_for(principal.platform_roles)
                    elif sess.membership_id:
                        apply_context(db, user_id=user.id)
                        m = db.get(Membership, sess.membership_id)
                        if m and m.user_id == user.id and m.status == "active" and (
                            m.valid_until is None or m.valid_until.replace(tzinfo=m.valid_until.tzinfo or UTC) > now
                        ):
                            t = db.get(Tenant, m.tenant_id)
                            if t is not None and t.lifecycle != "archived":
                                principal.tenant_id = m.tenant_id
                                principal.membership_id = m.id
                                principal.roles = list(m.roles or [])
                                principal.campus_ids = [uuid.UUID(str(c)) for c in (m.campus_ids or [])]
                                principal.department_ids = [uuid.UUID(str(c)) for c in (m.department_ids or [])]
                                principal.edition = t.edition
                                principal.permissions = permissions_for(principal.roles)
    request.state.principal = principal
    return principal


def _check_csrf(request: Request, p: Principal) -> None:
    if p.via_cookie and request.method not in SAFE_METHODS:
        sent = request.headers.get("x-csrf-token", "")
        if not sent or not secrets.compare_digest(sent, p.csrf_token):
            raise Forbidden("CSRF token missing or invalid", code="csrf_failed")


def _check_feature(db: Session, p: Principal | None, key: str, *, history: bool, live_provider: bool) -> None:
    from ..modules.entitlements.resolver import resolve_for_member

    if key not in BY_KEY:
        raise FeatureDenied("Unknown feature", code="feature_unknown")
    assert p and p.tenant_id
    eff = resolve_for_member(db, p.tenant_id, p.campus_ids).get(key)
    if eff is None:
        raise FeatureDenied(code="feature_unknown")
    if eff.enabled:
        if live_provider and eff.provider_state not in ("sandbox", "live"):
            raise ProviderUnavailable("Provider is not configured for this institution", code="provider_not_ready")
        return
    # Explicit, narrowly scoped historical-obligation exception (V4-04): authorised history, refunds,
    # reconciliation remain available when a history-protected feature is disabled/suspended.
    if history and BY_KEY[key].history_protected and eff.state in ("disabled", "suspended", "blocked_dependency"):
        return
    raise FeatureDenied("This feature is not enabled for your institution", code="feature_not_enabled",
                        details={"feature": key, "state": eff.state, "reason": eff.reason})


def _ctx_from(request: Request, principal: Principal | None, db: Session) -> Ctx:
    return Ctx(principal=principal, db=db, request_id=getattr(request.state, "request_id", "-"),
               ip=client_ip(request), request=request)


def access(feature: str | None, permission: str, *, history: bool = False, live_provider: bool = False,
           self_service_ok: bool = True, rate: ratelimit.Limit | None = None):
    """Tenant route policy: authenticated membership + feature grant + permission (+ MFA if privileged)."""
    if permission not in PERMISSION_SET:
        raise ValueError(f"unregistered permission {permission}")
    if feature is not None and feature not in BY_KEY:
        raise ValueError(f"unregistered feature {feature}")

    def dep(request: Request) -> Iterator[Ctx]:
        p = load_principal(request)
        if p is None:
            raise Unauthenticated("Sign in required")
        if p.is_platform or p.tenant_id is None:
            raise Forbidden("Institution membership required", code="membership_required")
        _check_csrf(request, p)
        if p.privileged and not p.mfa_verified:
            raise Forbidden("Multi-factor verification required", code="mfa_required")
        if permission not in p.permissions:
            raise Forbidden("You do not have permission for this action", code="permission_denied")
        if not self_service_ok and p.roles and set(p.roles) <= SELF_SERVICE_ROLES:
            raise Forbidden("Staff access required", code="permission_denied")
        if rate is not None:
            ratelimit.check(rate, f"{p.tenant_id}")
        ratelimit.check(ratelimit.API_USER, str(p.user_id))
        with scoped_session(tenant_id=p.tenant_id, user_id=p.user_id, campus_ids=p.campus_ids) as db:
            if feature is not None:
                _check_feature(db, p, feature, history=history, live_provider=live_provider)
            yield _ctx_from(request, p, db)

    dep.__aakshara_policy__ = {"kind": "tenant", "feature": feature, "permission": permission, "history": history}
    return Depends(dep, scope="function")


def platform_access(permission: str):
    """Manima Control Centre route policy: platform session + role permission + verified MFA (SEC-14)."""
    if permission not in PERMISSION_SET:
        raise ValueError(f"unregistered permission {permission}")

    def dep(request: Request) -> Iterator[Ctx]:
        p = load_principal(request)
        if p is None:
            raise Unauthenticated("Sign in required")
        if not p.is_platform:
            raise Forbidden("Manima Control Centre access required", code="platform_required")
        _check_csrf(request, p)
        if not p.mfa_verified:
            raise Forbidden("Multi-factor verification required", code="mfa_required")
        if permission not in p.permissions:
            raise Forbidden("You do not have permission for this action", code="permission_denied")
        ratelimit.check(ratelimit.API_USER, str(p.user_id))
        with scoped_session(user_id=p.user_id, platform=True) as db:
            yield _ctx_from(request, p, db)

    dep.__aakshara_policy__ = {"kind": "platform", "permission": permission}
    return Depends(dep, scope="function")


def authenticated(*, allow_unverified_mfa: bool = False):
    """Any signed-in session (e.g. /me, logout, MFA enrolment). No tenant data access beyond own membership."""

    def dep(request: Request) -> Iterator[Ctx]:
        p = load_principal(request)
        if p is None:
            raise Unauthenticated("Sign in required")
        _check_csrf(request, p)
        if p.privileged and not p.mfa_verified and not allow_unverified_mfa:
            raise Forbidden("Multi-factor verification required", code="mfa_required")
        with scoped_session(tenant_id=p.tenant_id, user_id=p.user_id, campus_ids=p.campus_ids) as db:
            yield _ctx_from(request, p, db)

    dep.__aakshara_policy__ = {"kind": "authenticated"}
    return Depends(dep, scope="function")


def public(reason: str, *, rate: ratelimit.Limit | None = None, tenant_from_slug: bool = False):
    """Explicitly declared public route. Opens a context-free session (RLS returns no tenant rows)."""

    def dep(request: Request) -> Iterator[Ctx]:
        if rate is not None:
            ratelimit.check(rate, client_ip(request))
        with scoped_session() as db:
            yield _ctx_from(request, None, db)

    dep.__aakshara_policy__ = {"kind": "public", "reason": reason}
    return Depends(dep, scope="function")


def webhook(provider_kind: str):
    """Provider callback. Authentication is the provider signature verified on the raw body (SEC-19)."""

    def dep(request: Request) -> Iterator[Ctx]:
        ratelimit.check(ratelimit.WEBHOOK_IP, client_ip(request))
        with scoped_session() as db:
            yield _ctx_from(request, None, db)

    dep.__aakshara_policy__ = {"kind": "webhook", "provider": provider_kind}
    return Depends(dep, scope="function")


def route_policy(route) -> dict | None:
    dependant = getattr(route, "dependant", None)
    if dependant is None:
        return None
    stack = list(dependant.dependencies)
    while stack:
        d = stack.pop()
        pol = getattr(d.call, "__aakshara_policy__", None)
        if pol:
            return pol
        stack.extend(d.dependencies)
    return None
