"""Entitlement cache (V4-04.09.05): results are cached by configuration version, but a scheduled change takes
effect at its time without anyone clearing the cache, and changes that do not bump the version (an emergency block
recorded by another API process) are picked up within the cache lifetime. Synthetic tenants only."""
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from aakshara.modules.entitlements import resolver
from aakshara.modules.entitlements.models import PlatformFeatureBlock, TenantFeatureOverride
from aakshara.registry.features import BY_KEY

from .w4_support import tenant_id


def _free_feature(db, tid):
    eff = resolver.resolve(db, tid, use_cache=False)
    return next(k for k, f in BY_KEY.items() if not f.core and not f.depends and f.edition == "both" and not f.provider
                and eff[k].state == "disabled" and eff[k].reason == "not_in_plan"
                and db.scalar(select(TenantFeatureOverride.id).where(TenantFeatureOverride.tenant_id == tid,
                                                                     TenantFeatureOverride.feature_key == k)) is None)


def test_scheduled_override_takes_effect_while_cached(owner_db):
    tid = tenant_id(owner_db, "school-b")
    key = _free_feature(owner_db, tid)
    resolver.invalidate(tid)
    owner_db.add(TenantFeatureOverride(tenant_id=tid, feature_key=key, mode="on", reason="cache test (synthetic)",
                                       effective_at=datetime.now(UTC) + timedelta(seconds=1.5),
                                       expires_at=datetime.now(UTC) + timedelta(seconds=3.5)))
    owner_db.commit()
    try:
        first = resolver.resolve(owner_db, tid)[key]
        assert first.state == "disabled" and first.scheduled is not None
        assert resolver.resolve(owner_db, tid)[key] is first  # served from cache
        time.sleep(1.8)
        assert resolver.resolve(owner_db, tid)[key].state == "enabled"  # no invalidate, no version bump
        time.sleep(2.0)
        assert resolver.resolve(owner_db, tid)[key].state == "disabled"  # expiry also ends the cached grant
    finally:
        owner_db.execute(delete(TenantFeatureOverride).where(TenantFeatureOverride.tenant_id == tid,
                                                             TenantFeatureOverride.feature_key == key))
        owner_db.commit()
        resolver.invalidate(tid)


def test_change_made_elsewhere_reaches_this_process_within_the_ttl(owner_db, monkeypatch):
    tid = tenant_id(owner_db, "school-a")
    eff = resolver.resolve(owner_db, tid, use_cache=False)
    key = next(k for k, f in BY_KEY.items() if not f.core and eff[k].enabled
               and owner_db.scalar(select(PlatformFeatureBlock.id).where(PlatformFeatureBlock.feature_key == k)) is None)
    monkeypatch.setattr(resolver, "CACHE_TTL_SECONDS", 1)
    resolver.invalidate(tid)
    assert resolver.resolve(owner_db, tid)[key].enabled
    owner_db.add(PlatformFeatureBlock(feature_key=key, reason="cache test (synthetic)", active=True))
    owner_db.commit()  # as if another process recorded it: this process's cache is not cleared
    try:
        assert resolver.resolve(owner_db, tid)[key].enabled  # still cached
        time.sleep(1.2)
        assert resolver.resolve(owner_db, tid)[key].state == "emergency_blocked"
    finally:
        owner_db.execute(delete(PlatformFeatureBlock).where(PlatformFeatureBlock.feature_key == key))
        owner_db.commit()
        resolver.invalidate()


def test_results_for_an_explicit_time_are_not_cached(owner_db):
    tid = tenant_id(owner_db, "school-b")
    resolver.invalidate(tid)
    resolver.resolve(owner_db, tid, now=datetime.now(UTC) + timedelta(days=400))
    assert not [k for k in resolver._CACHE if k[0] == tid]
