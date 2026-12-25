from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.audit import record
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.tenant_switch import as_tenant
from ...registry.features import BY_KEY, dependents
from ..tenancy.models import Tenant
from . import resolver
from .models import EntitlementVersion, FeatureChangeRequest, TenantFeatureOverride

# Probes report open obligations (counts only) for features being disabled.
OBLIGATION_PROBES: dict[str, Callable[[Session, uuid.UUID], dict]] = {}


def obligation_probe(feature: str):
    def deco(fn):
        OBLIGATION_PROBES[feature] = fn
        return fn

    return deco


def _snapshot(eff: dict) -> dict:
    return {k: v.state for k, v in eff.items()}


def validate_changes(changes: list[dict]) -> None:
    if not changes:
        raise Unprocessable("No changes supplied", code="no_changes")
    seen = set()
    for c in changes:
        key = c.get("feature_key")
        if key not in BY_KEY:
            raise Unprocessable("Unknown feature key", code="feature_unknown", details={"feature_key": key})
        if key in seen:
            raise Unprocessable("Duplicate feature in change set", code="duplicate_feature")
        seen.add(key)
        if c.get("mode") not in ("inherit", "on", "off"):
            raise Unprocessable("mode must be inherit|on|off", code="invalid_mode")
        if BY_KEY[key].core and c["mode"] == "off":
            raise Unprocessable("Core protected features cannot be disabled", code="core_protected",
                                details={"feature_key": key})
        q = c.get("quota")
        if q is not None and (not isinstance(q, int) or q < 0):
            raise Unprocessable("quota must be a non-negative integer", code="invalid_quota")


def _apply_overrides(db: Session, tenant_id: uuid.UUID, changes: list[dict], *, actor, reason, effective_at, expires_at):
    for c in changes:
        ov = db.scalar(select(TenantFeatureOverride).where(TenantFeatureOverride.tenant_id == tenant_id,
                                                           TenantFeatureOverride.feature_key == c["feature_key"]))
        if c["mode"] == "inherit":
            if ov is not None:
                db.delete(ov)
            continue
        if ov is None:
            ov = TenantFeatureOverride(tenant_id=tenant_id, feature_key=c["feature_key"], mode=c["mode"], reason=reason or "")
            db.add(ov)
        ov.mode = c["mode"]
        ov.quota = c.get("quota")
        ov.effective_at = effective_at or datetime.now(UTC)
        ov.expires_at = expires_at
        ov.reason = reason or ""
        ov.actor_user_id = actor
    db.flush()


def edition_crossing(tenant: Tenant, changes: list[dict]) -> list[str]:
    """Features switched on for a tenant of the other edition (school <-> college). Allowed only as an explicit,
    two-person platform compatibility grant (V4-18: 'hides college-only features unless compatibility explicitly
    granted'); never through an institution's own request."""
    return sorted(c["feature_key"] for c in changes
                  if c.get("mode") == "on" and BY_KEY[c["feature_key"]].edition not in ("both", tenant.edition))


FOUNDATIONS = {"student.master", "academics.structure", "guardian.access"}


def _requires(key: str) -> set[str]:
    out, todo = set(), list(BY_KEY[key].depends)
    while todo:
        d = todo.pop()
        if d not in out:
            out.add(d)
            todo.extend(BY_KEY[d].depends)
    return out


def preview(db: Session, tenant_id: uuid.UUID, changes: list[dict], expected_version: int, actor: uuid.UUID | None,
            origin: str = "platform") -> FeatureChangeRequest:
    validate_changes(changes)
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFound("Tenant not found")
    if tenant.config_version != expected_version:
        raise Conflict("Configuration changed since you loaded it", code="stale_version",
                       details={"current_version": tenant.config_version})
    before = resolver.resolve(db, tenant_id, use_cache=False)
    nested = db.begin_nested()
    try:
        _apply_overrides(db, tenant_id, changes, actor=actor, reason="preview", effective_at=None, expires_at=None)
        after = resolver.resolve(db, tenant_id, use_cache=False)
    finally:
        nested.rollback()
    changed = {k: {"before": before[k].state, "after": after[k].state, "reason": after[k].reason}
               for k in after if before[k].state != after[k].state}
    blocked = [k for k, v in after.items() if v.state == "blocked_dependency" and k in {c["feature_key"] for c in changes}]
    obligations = {}
    disabling = [k for k, v in changed.items() if v["before"] == "enabled" and v["after"] != "enabled"]
    # V4-31.15.02: a foundation cannot be switched off while modules that need it are still on; the operator
    # switches those off first (each with its own impact review). Other features show what they would hide.
    requested_off = {c["feature_key"] for c in changes if c.get("mode") == "off"}
    stranded = sorted(k for k, v in changed.items() if v["before"] == "enabled" and v["after"] == "blocked_dependency"
                      and k not in requested_off)
    for k in sorted(requested_off & FOUNDATIONS):
        needing = [d for d in stranded if k in _requires(d)]
        if needing:
            raise Conflict(f"{k} is still needed by enabled modules", code="dependents_enabled",
                           details={"feature": k, "dependents": needing})
    with as_tenant(db, tenant_id):
        for k in disabling:
            probe = OBLIGATION_PROBES.get(k)
            if probe:
                res = probe(db, tenant_id)
                if any(res.values()):
                    obligations[k] = res
    crossing = edition_crossing(tenant, changes)
    sensitive = bool(obligations) or bool(stranded) or any(k.startswith(("finance.", "documents.receipts", "people.payroll")) for k in disabling) \
        or len(changes) > 5 or bool(crossing)
    impacts = {"changed": changed, "blocked_by_dependency": blocked, "open_obligations": obligations,
               "edition_compatibility_grants": crossing,
               "newly_hidden_dependents": sorted({d for k in disabling for d in dependents(k)} & set(after)),
               "note": "Disabling blocks new actions; records, audit, callbacks, refunds and exports are preserved."}
    req = FeatureChangeRequest(tenant_id=tenant_id, changes=changes, expected_version=expected_version, impacts=impacts,
                               sensitive=sensitive, requested_by=actor, origin=origin,
                               status="previewed" if origin == "platform" else "pending_approval")
    db.add(req)
    db.flush()
    return req


def commit(db: Session, req_id: uuid.UUID, *, actor: uuid.UUID, reason: str, effective_at: datetime | None,
           expires_at: datetime | None, request_id: str | None, ip: str | None, approve: bool = False) -> FeatureChangeRequest:
    req = db.get(FeatureChangeRequest, req_id, with_for_update=True)
    if req is None:
        raise NotFound("Change request not found")
    if not reason or len(reason.strip()) < 5:
        raise Unprocessable("A reason is required", code="reason_required")
    if req.status in ("committed", "rejected", "scheduled"):
        raise Conflict("Change request already finalised", code="already_final")
    if req.sensitive and not approve:
        req.status = "pending_approval"
        req.reason = reason
        req.effective_at = effective_at
        req.expires_at = expires_at
        record(db, action="entitlement.change_requested", target_type="tenant", target_id=req.tenant_id,
               after={"changes": req.changes}, reason=reason, request_id=request_id, ip=ip, actor_user_id=actor,
               tenant_id=None)
        return req
    if approve and req.requested_by == actor:
        raise Forbidden("A different administrator must approve this change", code="self_approval_forbidden")
    tenant = db.get(Tenant, req.tenant_id, with_for_update=True)
    if req.origin == "tenant_request" and edition_crossing(tenant, req.changes):
        raise Unprocessable("This feature belongs to the other edition; an institution request cannot enable it. "
                            "Use a platform compatibility grant instead.", code="edition_incompatible",
                            details=edition_crossing(tenant, req.changes))
    if tenant.config_version != req.expected_version:
        raise Conflict("Configuration changed since preview", code="stale_version",
                       details={"current_version": tenant.config_version})
    before = resolver.resolve(db, tenant.id, use_cache=False)
    eff_at = effective_at or req.effective_at
    _apply_overrides(db, tenant.id, req.changes, actor=actor, reason=reason or req.reason,
                     effective_at=eff_at, expires_at=expires_at or req.expires_at)
    tenant.config_version += 1
    after = resolver.resolve(db, tenant.id, use_cache=False)
    db.add(EntitlementVersion(tenant_id=tenant.id, version_no=tenant.config_version, before=_snapshot(before),
                              after=_snapshot(after), change_request_id=req.id, actor_user_id=actor, reason=reason))
    req.status = "scheduled" if eff_at and eff_at > datetime.now(UTC) else "committed"
    req.committed_version = tenant.config_version
    req.approved_by = actor if approve else None
    req.reason = reason
    record(db, action="entitlement.change_committed", target_type="tenant", target_id=tenant.id,
           before={k: before[k].state for k in (c["feature_key"] for c in req.changes)},
           after={"changes": req.changes, "version": tenant.config_version}, reason=reason, request_id=request_id,
           ip=ip, actor_user_id=actor, tenant_id=None)
    # Also visible in the institution's own audit history
    record(db, action="entitlement.changed_by_manima", target_type="tenant", target_id=tenant.id,
           after={"changes": req.changes, "version": tenant.config_version}, reason=reason, request_id=request_id,
           ip=ip, actor_user_id=actor, tenant_id=tenant.id)
    with as_tenant(db, tenant.id):
        emit(db, "entitlements.changed", f"v{tenant.config_version}", {"version": tenant.config_version,
             "changes": req.changes}, tenant_id=tenant.id)
    resolver.invalidate(tenant.id)
    return req
