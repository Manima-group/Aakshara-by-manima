"""Control hierarchy (A-24.03, A-24.05, V4-04.09): emergency block, campus narrowing, scheduled and expiring overrides."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from aakshara.db import scoped_session
from aakshara.modules.entitlements import resolver


def _tenant(p, slug):
    return next(t for t in p.get("/api/v1/platform/tenants").json() if t["slug"] == slug)


def _change(p, tid, key, mode, reason, **commit):
    t = next(x for x in p.get("/api/v1/platform/tenants").json() if x["id"] == tid)
    pv = p.post(f"/api/v1/platform/tenants/{tid}/entitlement-changes/preview",
                json={"changes": [{"feature_key": key, "mode": mode}], "expected_version": t["config_version"]})
    assert pv.status_code == 200, pv.text
    r = p.post(f"/api/v1/platform/tenants/{tid}/entitlement-changes",
               json={"preview_id": pv.json()["preview_id"], "reason": reason, **commit})
    assert r.status_code == 200, r.text
    return r.json()


def test_emergency_block_overrides_plan_and_explicit_override(login):
    o = login("owner@manima.example", portal="platform")
    tid = _tenant(o, "school-a")["id"]
    owner = login("owner@school-a.example")
    assert owner.get("/api/v1/lms/courses").status_code == 200
    assert o.post("/api/v1/platform/emergency-blocks", json={"feature_key": "core.audit", "reason": "try core"}).status_code == 422
    op = login("operator@manima.example", portal="platform")
    assert op.post("/api/v1/platform/emergency-blocks", json={"feature_key": "lms.core", "reason": "operator"}).status_code == 403
    r = o.post("/api/v1/platform/emergency-blocks", json={"feature_key": "lms.core", "reason": "Incident drill: LMS"})
    assert r.status_code == 200
    try:
        _change(o, tid, "lms.core", "on", "Explicit override during block")
        denied = owner.get("/api/v1/lms/courses")
        assert denied.status_code == 403 and denied.json()["error"]["details"]["state"] == "emergency_blocked"
        caps = owner.get("/api/v1/me/capabilities").json()["features"]
        assert caps["lms.core"]["state"] == "emergency_blocked" and caps["lms.core"]["reason"] == "platform_emergency_block"
        # Dependants are blocked by dependency, with the reason shown.
        dependants = [k for k, v in caps.items() if v["state"] == "blocked_dependency" and "lms.core" in v["reason"]]
        assert dependants
    finally:
        o.post("/api/v1/platform/emergency-blocks", json={"feature_key": "lms.core", "reason": "Drill over", "active": False})
        _change(o, tid, "lms.core", "inherit", "Back to plan baseline")
    assert owner.get("/api/v1/lms/courses").status_code == 200
    ev = o.get("/api/v1/platform/audit-events", params={"action": "feature.emergency_block"}).json()
    assert {e["reason"] for e in ev} >= {"Incident drill: LMS", "Drill over"}


def test_campus_policy_narrows_but_never_widens(login, owner_db):
    from tests.integration.w4_support import add_member

    o = login("owner@manima.example", portal="platform")
    tid = _tenant(o, "school-a")["id"]
    campuses = owner_db.execute(text("SELECT id FROM campus WHERE tenant_id = :t ORDER BY code"), {"t": tid}).scalars().all()
    assert len(campuses) >= 2
    c1, c2 = str(campuses[0]), str(campuses[1])
    email = f"campus-teacher-{uuid.uuid4().hex[:6]}@school-a.example"
    uid = add_member(owner_db, "school-a", email, "faculty")
    owner_db.execute(text("UPDATE membership SET campus_ids = CAST(:c AS json) WHERE user_id = :u"), {"c": f'["{c1}"]', "u": uid})
    owner_db.commit()
    url = f"/api/v1/platform/tenants/{tid}/campus-policies"
    # There is no 'on' mode: a campus cannot widen what the tenant has.
    assert o.put(url, json={"campus_id": c1, "feature_key": "lms.core", "mode": "on", "reason": "widen"}).status_code == 422
    assert o.put(url, json={"campus_id": c1, "feature_key": "core.audit", "mode": "off", "reason": "core narrowing"}).json()["error"]["code"] == "core_protected"
    other = str(owner_db.execute(text("SELECT id FROM campus WHERE tenant_id <> :t LIMIT 1"), {"t": tid}).scalar())
    assert o.put(url, json={"campus_id": other, "feature_key": "lms.core", "mode": "off", "reason": "foreign"}).status_code == 404
    t = login(email, mfa=False)
    tenant_wide = login("owner@school-a.example")
    assert t.get("/api/v1/lms/courses").status_code == 200
    try:
        assert o.put(url, json={"campus_id": c1, "feature_key": "lms.core", "mode": "off", "reason": "Campus 1 not on LMS"}).status_code == 200
        denied = t.get("/api/v1/lms/courses")
        assert denied.status_code == 403 and denied.json()["error"]["details"]["state"] == "campus_disabled"
        assert t.get("/api/v1/me/capabilities").json()["features"]["lms.core"]["state"] == "campus_disabled"
        assert tenant_wide.get("/api/v1/lms/courses").status_code == 200, "tenant-wide members keep the tenant grant"
        # A member on two campuses keeps the feature while one of them still has it.
        owner_db.execute(text("UPDATE membership SET campus_ids = CAST(:c AS json) WHERE user_id = :u"),
                         {"c": f'["{c1}", "{c2}"]', "u": uid})
        owner_db.commit()
        assert login(email, mfa=False).get("/api/v1/lms/courses").status_code == 200
        # Narrowing a feature the tenant does not have changes nothing: still not in plan.
        with scoped_session(platform=True) as db:
            eff = resolver.resolve(db, uuid.UUID(tid), uuid.UUID(c1), use_cache=False)
        assert eff["lms.core"].state == "campus_disabled" and eff["core.audit"].enabled
    finally:
        o.put(url, json={"campus_id": c1, "feature_key": "lms.core", "mode": "inherit", "reason": "Restore campus"})
    assert login(email, mfa=False).get("/api/v1/lms/courses").status_code == 200
    ev = o.get("/api/v1/platform/audit-events", params={"action": "feature.campus_policy_changed"}).json()
    assert any(e["reason"] == "Campus 1 not on LMS" for e in ev)


def test_scheduled_and_expiring_overrides_resolve_by_time(login):
    o = login("owner@manima.example", portal="platform")
    tid = _tenant(o, "school-b")["id"]
    before = {e["key"]: e for e in o.get(f"/api/v1/platform/tenants/{tid}/entitlements").json()["features"]}
    key = next(k for k, e in before.items() if e["state"] == "disabled" and e["reason"] == "not_in_plan" and not e["depends"]
               and not e["provider_state"])
    start = datetime.now(UTC) + timedelta(days=2)
    _change(o, tid, key, "on", "Scheduled pilot", effective_at=start.isoformat(), expires_at=(start + timedelta(days=5)).isoformat())
    try:
        now_view = {e["key"]: e for e in o.get(f"/api/v1/platform/tenants/{tid}/entitlements").json()["features"]}[key]
        assert now_view["state"] == "disabled" and now_view["scheduled"]["mode"] == "on"
        with scoped_session(platform=True) as db:
            during = resolver.resolve(db, uuid.UUID(tid), now=start + timedelta(days=1))[key]
            after = resolver.resolve(db, uuid.UUID(tid), now=start + timedelta(days=6))[key]
        assert during.state == "enabled" and during.reason == "override_on"
        assert after.state == "disabled" and after.reason == "not_in_plan"
    finally:
        _change(o, tid, key, "inherit", "End pilot test")
