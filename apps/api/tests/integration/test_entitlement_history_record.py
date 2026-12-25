"""Control Centre change record (V4-04.10.04): every committed feature change keeps its reason, who requested it,
who approved it when a second person was needed, and the configuration version it produced. Synthetic tenants only."""
from __future__ import annotations

from sqlalchemy import text


def _tenant(p, slug):
    return next(t for t in p.get("/api/v1/platform/tenants").json() if t["slug"] == slug)


def _me(s):
    return s.get("/api/v1/me").json()["user"]["id"]


def test_history_has_reason_requester_approver_and_version(login, owner_db):
    o = login("owner@manima.example", portal="platform")
    a = login("approver@manima.example", portal="platform")
    t = _tenant(o, "school-b")
    pv = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                json={"changes": [{"feature_key": "finance.pay", "mode": "off"}], "expected_version": t["config_version"]}).json()
    assert o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes",
                  json={"preview_id": pv["preview_id"], "reason": "Record test: pause online pay"}).json()["status"] == "pending_approval"
    # what the approver sees before deciding (V4-04.08.04)
    seen = a.get(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}").json()
    assert seen["tenant_slug"] == "school-b" and seen["tenant"] and seen["status"] == "pending_approval"
    assert seen["before_after"]["finance.pay"]["before"] == "enabled" and seen["before_after"]["finance.pay"]["after"] == "disabled"
    assert seen["scope"] == {"level": "institution", "campus_ids": []} and isinstance(seen["outstanding"], dict)
    assert seen["expected_version"] == t["config_version"] and seen["stale"] is False
    assert any(x["id"] == pv["preview_id"] for x in a.get("/api/v1/platform/entitlement-changes",
                                                          params={"status": "pending_approval"}).json())
    assert a.post(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}/approve").json()["status"] == "committed"
    hist = o.get(f"/api/v1/platform/tenants/{t['id']}/entitlement-history").json()
    top = hist[0]
    assert top["version"] == t["config_version"] + 1 and top["reason"] == "Record test: pause online pay"
    assert top["sensitive"] is True and top["change_request_id"] == pv["preview_id"]
    assert top["requested_by"] == _me(o) and top["approved_by"] == _me(a) and top["requested_by"] != top["approved_by"]
    assert top["diff"]["finance.pay"][1] == "disabled"
    versions = [h["version"] for h in hist]
    assert versions == sorted(versions, reverse=True) and len(set(versions)) == len(versions)
    owner_db.rollback()
    n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'entitlement.change_committed' AND "
                              "reason = 'Record test: pause online pay'")).scalar()
    assert n >= 1

    # a plain change has the requester and no approver; restore the baseline
    t = _tenant(o, "school-b")
    pv = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                json={"changes": [{"feature_key": "finance.pay", "mode": "inherit"}], "expected_version": t["config_version"]}).json()
    o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": "Restore plan baseline"})
    top = o.get(f"/api/v1/platform/tenants/{t['id']}/entitlement-history").json()[0]
    assert top["reason"] == "Restore plan baseline" and top["version"] == t["config_version"] + 1
    assert top["requested_by"] == _me(o)
