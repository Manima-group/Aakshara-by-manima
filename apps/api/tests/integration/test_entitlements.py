"""V4-04 / V3 p27 entitlement control: preview, commit, stale version, approvals, dependencies, audit."""
from aakshara.registry.features import detect_cycle


def _tid(p, slug):
    return next(t for t in p.get("/api/v1/platform/tenants").json() if t["slug"] == slug)


def test_cycle_detection():
    import pytest

    with pytest.raises(ValueError):
        detect_cycle({"a": ["b"], "b": ["c"], "c": ["a"]})


def test_gps_blocked_without_transport_and_core_protected(login):
    p = login("operator@manima.example", portal="platform")
    t = _tid(p, "school-b")
    r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
               json={"changes": [{"feature_key": "campus.gps", "mode": "on"}], "expected_version": t["config_version"]})
    assert r.status_code == 200
    assert "campus.gps" in r.json()["impacts"]["blocked_by_dependency"]
    r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
               json={"changes": [{"feature_key": "core.audit", "mode": "off"}], "expected_version": t["config_version"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "core_protected"
    r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
               json={"changes": [{"feature_key": "made.up", "mode": "on"}], "expected_version": t["config_version"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "feature_unknown"


def test_stale_version_rejected(login):
    p = login("operator@manima.example", portal="platform")
    t = _tid(p, "school-b")
    r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
               json={"changes": [{"feature_key": "academics.diary", "mode": "on"}], "expected_version": t["config_version"] - 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_version"


def test_enable_commit_audit_and_capabilities(login):
    p = login("operator@manima.example", portal="platform")
    t = _tid(p, "school-b")
    pv = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                json={"changes": [{"feature_key": "academics.diary", "mode": "on"}], "expected_version": t["config_version"]}).json()
    assert pv["sensitive"] is False
    r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": "Customer bought diary add-on"})
    assert r.status_code == 200 and r.json()["status"] == "committed"
    s = login("principal@school-b.example")
    caps = s.get("/api/v1/me/capabilities").json()
    assert caps["features"]["academics.diary"]["state"] == "enabled"
    o = login("owner@manima.example", portal="platform")
    ev = o.get("/api/v1/platform/audit-events", params={"action": "entitlement.change_committed"}).json()
    assert any(e["reason"] == "Customer bought diary add-on" for e in ev)
    hist = p.get(f"/api/v1/platform/tenants/{t['id']}/entitlement-history").json()
    assert hist[0]["diff"]["academics.diary"] == ["disabled", "enabled"]


def test_sensitive_change_needs_different_approver(login):
    o = login("owner@manima.example", portal="platform")
    t = _tid(o, "school-b")
    pv = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                json={"changes": [{"feature_key": "finance.pay", "mode": "off"}], "expected_version": t["config_version"]}).json()
    assert pv["requires_second_approval"] is True
    r = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": "Customer paused online pay"})
    assert r.json()["status"] == "pending_approval"
    assert o.post(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}/approve").status_code == 403
    a = login("approver@manima.example", portal="platform")
    r = a.post(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}/approve")
    assert r.status_code == 200 and r.json()["status"] == "committed"
    # restore
    t = _tid(o, "school-b")
    pv = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                json={"changes": [{"feature_key": "finance.pay", "mode": "inherit"}], "expected_version": t["config_version"]}).json()
    o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": "Restore plan baseline"})


def test_tenant_admin_can_request_not_grant(login):
    s = login("owner@school-b.example")
    r = s.post("/api/v1/institution/entitlement-requests", json={"feature_key": "campus.transport", "mode": "on", "reason": "We need buses"})
    assert r.status_code == 202
    caps = s.get("/api/v1/me/capabilities").json()
    assert caps["features"]["campus.transport"]["state"] == "disabled"


def test_edition_compatibility(login):
    s = login("principal@school-a.example")
    caps = s.get("/api/v1/me/capabilities").json()
    assert caps["features"]["academics.credits"]["state"] == "blocked_edition"
    c = login("principal@college-c.example")
    assert c.get("/api/v1/me/capabilities").json()["features"]["academics.credits"]["state"] == "enabled"


def test_edition_guard_on_requests_and_grants(login):
    s = login("owner@school-a.example")
    r = s.post("/api/v1/institution/entitlement-requests",
               json={"feature_key": "academics.credits", "mode": "on", "reason": "We want SGPA for class 11"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "edition_incompatible"


def test_cross_edition_grant_needs_second_platform_approver(login):
    p = login("operator@manima.example", portal="platform")
    t = _tid(p, "school-b")
    r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
               json={"changes": [{"feature_key": "academics.credits", "mode": "on"}], "expected_version": t["config_version"]})
    assert r.status_code == 200
    body = r.json()
    assert body["impacts"]["edition_compatibility_grants"] == ["academics.credits"] and body["requires_second_approval"] is True
    c = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes",
               json={"preview_id": body["preview_id"], "reason": "Pilot: credits for junior college wing"})
    assert c.json()["status"] == "pending_approval"


def test_unknown_feature_keys_and_modes_are_denied(login):
    """V4-04.09.03: the control plane refuses feature keys that are not in the registry, and unknown modes."""
    p = login("operator@manima.example", portal="platform")
    t = _tid(p, "school-b")
    for change in ({"feature_key": "finance.free_money", "mode": "on"}, {"feature_key": "../../admin", "mode": "on"},
                   {"feature_key": "academics.diary", "mode": "maybe"}):
        r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                   json={"changes": [change], "expected_version": t["config_version"]})
        assert r.status_code == 422, (change, r.text)
