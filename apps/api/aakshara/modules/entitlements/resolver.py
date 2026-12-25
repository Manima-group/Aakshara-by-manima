"""Single effective-entitlement resolver (V4-04, V4-32, V3 p27).

Precedence: unknown key deny > core protected > global emergency block > edition compatibility >
tenant lifecycle > Manima override or plan baseline > dependencies > campus narrowing >
provider readiness (live actions only) > quota (checked at reservation) > RBAC/object access (caller).
Cached by (tenant, config_version, campus); any committed change bumps config_version.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...registry.features import BY_KEY, FEATURES
from ..tenancy.models import Tenant
from .models import (
    CampusFeaturePolicy,
    PlanFeature,
    PlatformFeatureBlock,
    ProviderReadiness,
    Subscription,
    TenantFeatureOverride,
)

ENABLED = "enabled"
INACTIVE_LIFECYCLES = {"suspended", "cancelled", "archived"}


@dataclass
class Effective:
    key: str
    state: str  # enabled|disabled|blocked_edition|blocked_dependency|emergency_blocked|suspended|campus_disabled
    reason: str
    plan_grant: bool
    override: str  # inherit|on|off
    quota: int | None
    provider_state: str | None  # None if no provider needed; else not_configured|sandbox|live|degraded
    scheduled: dict | None = None

    @property
    def enabled(self) -> bool:
        return self.state == ENABLED

    def as_dict(self) -> dict:
        return asdict(self)


# Cache by configuration version (V4-04.09.05). An entry also expires at the next scheduled start or end of an
# override (otherwise a scheduled change would never take effect while cached) and after CACHE_TTL_SECONDS, so
# changes that do not bump the tenant's version (platform emergency blocks, campus policies, provider readiness)
# reach every API process, not only the one that called invalidate().
CACHE_TTL_SECONDS = 30
_CACHE: dict[tuple, tuple[dict[str, Effective], datetime]] = {}


def _topo() -> list[str]:
    order: list[str] = []
    seen: set[str] = set()

    def visit(k: str) -> None:
        if k in seen:
            return
        seen.add(k)
        for d in BY_KEY[k].depends:
            visit(d)
        order.append(k)

    for f in FEATURES:
        visit(f.key)
    return order


TOPO = _topo()


def resolve(db: Session, tenant_id: uuid.UUID, campus_id: uuid.UUID | None = None, *, now: datetime | None = None,
            use_cache: bool = True) -> dict[str, Effective]:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        return {}
    cache_key = (tenant_id, tenant.config_version, campus_id, tenant.lifecycle)
    if use_cache and now is None and cache_key in _CACHE:
        hit, until = _CACHE[cache_key]
        if datetime.now(UTC) < until:
            return hit
        _CACHE.pop(cache_key, None)
    cacheable = use_cache and now is None
    now = now or datetime.now(UTC)
    until = now + timedelta(seconds=CACHE_TTL_SECONDS)

    sub = db.scalars(
        select(Subscription).where(Subscription.tenant_id == tenant_id).order_by(Subscription.created_at.desc())
    ).first()
    plan: dict[str, PlanFeature] = {}
    if sub is not None:
        plan = {pf.feature_key: pf for pf in db.scalars(select(PlanFeature).where(PlanFeature.plan_version_id == sub.plan_version_id))}
    overrides = {o.feature_key: o for o in db.scalars(select(TenantFeatureOverride).where(TenantFeatureOverride.tenant_id == tenant_id))}
    blocks = {b.feature_key for b in db.scalars(select(PlatformFeatureBlock).where(PlatformFeatureBlock.active.is_(True)))}
    readiness = {r.provider: r.state for r in db.scalars(select(ProviderReadiness).where(ProviderReadiness.tenant_id == tenant_id))}
    campus_off: set[str] = set()
    if campus_id is not None:
        campus_off = {
            p.feature_key
            for p in db.scalars(select(CampusFeaturePolicy).where(
                CampusFeaturePolicy.tenant_id == tenant_id, CampusFeaturePolicy.campus_id == campus_id))
            if p.mode == "off"
        }

    out: dict[str, Effective] = {}
    for key in TOPO:
        f = BY_KEY[key]
        pf = plan.get(key)
        ov = overrides.get(key)
        ov_mode, scheduled = "inherit", None
        if ov is not None:
            eff_at = ov.effective_at if ov.effective_at.tzinfo else ov.effective_at.replace(tzinfo=UTC)
            exp = ov.expires_at.replace(tzinfo=UTC) if ov.expires_at and not ov.expires_at.tzinfo else ov.expires_at
            if eff_at > now:
                scheduled = {"mode": ov.mode, "effective_at": eff_at.isoformat()}
                until = min(until, eff_at)
            elif exp is None or exp > now:
                ov_mode = ov.mode
                if exp is not None:
                    until = min(until, exp)
        quota = (ov.quota if ov is not None and ov.quota is not None and ov_mode != "inherit" else None) or (pf.quota if pf else None)
        prov = readiness.get(f.provider, "not_configured") if f.provider else None

        def mk(state: str, reason: str) -> Effective:
            # called only within this loop iteration, so the late binding is intended
            return Effective(key, state, reason, pf is not None, ov_mode, quota, prov, scheduled)  # noqa: B023

        if f.core:
            out[key] = mk(ENABLED, "core_protected")
            continue
        if key in blocks:
            out[key] = mk("emergency_blocked", "platform_emergency_block")
            continue
        if f.edition != "both" and f.edition != tenant.edition and ov_mode != "on":
            out[key] = mk("blocked_edition", f"requires_{f.edition}_edition")
            continue
        if tenant.lifecycle in INACTIVE_LIFECYCLES:
            out[key] = mk("suspended", f"tenant_{tenant.lifecycle}")
            continue
        granted = (ov_mode == "on") or (ov_mode == "inherit" and pf is not None)
        if not granted:
            out[key] = mk("disabled", "override_off" if ov_mode == "off" else "not_in_plan")
            continue
        missing = [d for d in f.depends if not out[d].enabled]
        if missing:
            out[key] = mk("blocked_dependency", "requires:" + ",".join(missing))
            continue
        if key in campus_off:
            out[key] = mk("campus_disabled", "campus_policy_off")
            continue
        out[key] = mk(ENABLED, "override_on" if ov_mode == "on" else "plan")
    if cacheable:
        if len(_CACHE) > 5000:
            _CACHE.clear()
        _CACHE[cache_key] = (out, until)
    return out


def resolve_for_member(db: Session, tenant_id: uuid.UUID, campus_ids: list[uuid.UUID] | None) -> dict[str, Effective]:
    """Effective features for one member (A-24.03.05, D-CAMPUS-01). A tenant-wide member (no campus list) gets
    the tenant result. A campus-scoped member gets a feature only where at least one of their campuses still
    has it, so a campus policy can narrow a tenant grant but never widen it."""
    if not campus_ids:
        return resolve(db, tenant_id)
    per = [resolve(db, tenant_id, c) for c in campus_ids]
    return {k: next((m[k] for m in per if m[k].enabled), per[0][k]) for k in per[0]}


def invalidate(tenant_id: uuid.UUID | None = None) -> None:
    if tenant_id is None:
        _CACHE.clear()
        return
    for k in [k for k in _CACHE if k[0] == tenant_id]:
        _CACHE.pop(k, None)
