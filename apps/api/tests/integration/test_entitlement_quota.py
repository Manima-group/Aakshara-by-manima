"""Entitlement quotas (V4-32.16.02/06): a quota set through the Control Centre is enforced atomically when records are
created; concurrent requests at the limit let exactly one through; a retried request is not counted twice; raising the
quota (a new committed change) takes effect without a restart. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .w4_support import race, tenant


def _commit(login, slug, change):
    op = login("operator@manima.example", portal="platform")
    t = tenant(op, slug)
    pv = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                 json={"changes": [change], "expected_version": t["config_version"]})
    assert pv.status_code == 200, pv.text
    r = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes",
                json={"preview_id": pv.json()["preview_id"], "reason": "Quota test for synthetic tenant"})
    if r.json().get("status") == "pending_approval":
        r = login("approver@manima.example", portal="platform").post(
            f"/api/v1/platform/entitlement-changes/{pv.json()['preview_id']}/approve")
    assert r.json()["status"] == "committed", r.text
    return t


def test_student_quota_is_enforced_atomically_and_raised_live(login, owner_db):
    p = login("principal@school-b.example")
    t = tenant(login("operator@manima.example", portal="platform"), "school-b")
    owner_db.rollback()
    used = owner_db.execute(text("SELECT coalesce(max(used), 0) FROM usage_counter WHERE tenant_id=:t AND unit='student.master' "
                                 "AND period='current'"), {"t": t["id"]}).scalar()
    campus = str(owner_db.execute(text("SELECT id FROM campus WHERE tenant_id=:t LIMIT 1"), {"t": t["id"]}).scalar())
    owner_db.rollback()
    try:
        _commit(login, "school-b", {"feature_key": "student.master", "mode": "on", "quota": used + 1})
        caps = p.get("/api/v1/me/capabilities").json()["features"]["student.master"]
        assert caps["state"] == "enabled"

        def new(adm):
            return lambda: p.post("/api/v1/students", json={"campus_id": campus, "admission_no": adm, "first_name": "Quota",
                                                          "last_name": "Synthetic"})
        a, b = f"Q-{uuid.uuid4().hex[:8]}", f"Q-{uuid.uuid4().hex[:8]}"
        res = race([new(a), new(b)])
        codes = sorted(r.status_code for r in res)
        assert codes == [201, 429], [r.text for r in res]
        refused = next(r for r in res if r.status_code == 429).json()["error"]
        assert refused["code"] == "quota_exhausted" and refused["details"]["limit"] == used + 1
        owner_db.rollback()
        assert owner_db.execute(text("SELECT used FROM usage_counter WHERE tenant_id=:t AND unit='student.master' AND "
                                     "period='current'"), {"t": t["id"]}).scalar() == used + 1

        # raising the quota takes effect at once (no restart, no stale cache)
        _commit(login, "school-b", {"feature_key": "student.master", "mode": "on", "quota": used + 5})
        loser = [a, b][[r.status_code for r in res].index(429)]
        again = new(loser)()
        assert again.status_code == 201, again.text
    finally:
        _commit(login, "school-b", {"feature_key": "student.master", "mode": "inherit"})
