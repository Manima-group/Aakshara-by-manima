"""Control Centre audit (V4-32.16.03): every entitlement and campus-policy change leaves an immutable record with
before/after, actor, tenant, campus (for campus policies), reason and request id."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .w4_support import tenant


def test_changes_leave_complete_immutable_audit_records(login, owner_db):
    op = login("operator@manima.example", portal="platform")
    t = tenant(op, "school-b")
    rid = f"req-{uuid.uuid4().hex[:12]}"
    pv = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                 json={"changes": [{"feature_key": "academics.diary", "mode": "on"}], "expected_version": t["config_version"]}).json()
    r = op.c.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes",
                  json={"preview_id": pv["preview_id"], "reason": "Audit record check: diary add-on"},
                  headers={"X-CSRF-Token": op.csrf, "X-Request-ID": rid})
    assert r.status_code == 200 and r.json()["status"] == "committed", r.text
    owner_db.rollback()
    ev = owner_db.execute(text("SELECT actor_user_id, target_id, before, after, reason, request_id, tenant_id FROM audit_event "
                               "WHERE action='entitlement.change_committed' AND reason='Audit record check: diary add-on' "
                               "ORDER BY created_at DESC LIMIT 1")).one()
    me = op.get("/api/v1/me").json()["user"]["id"]
    assert str(ev.actor_user_id) == me and ev.target_id == t["id"] and ev.request_id
    assert "academics.diary" in ev.before and ev.after["changes"][0]["feature_key"] == "academics.diary"
    inst = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action='entitlement.changed_by_manima' AND "
                                 "tenant_id=:t AND reason='Audit record check: diary add-on'"), {"t": t["id"]}).scalar()
    assert inst == 1  # the institution sees the same change in its own history

    campus = str(owner_db.execute(text("SELECT id FROM campus WHERE tenant_id=:t LIMIT 1"), {"t": t["id"]}).scalar())
    owner_db.rollback()
    url = f"/api/v1/platform/tenants/{t['id']}/campus-policies"
    try:
        assert op.put(url, json={"campus_id": campus, "feature_key": "academics.diary", "mode": "off",
                                 "reason": "Audit record check: campus narrowing"}).status_code == 200
        owner_db.rollback()
        cp = owner_db.execute(text("SELECT target_id, before, after, reason, request_id, actor_user_id FROM audit_event "
                                   "WHERE action='feature.campus_policy_changed' AND reason='Audit record check: campus narrowing' "
                                   "ORDER BY created_at DESC LIMIT 1")).one()
        assert cp.target_id == campus and cp.request_id and str(cp.actor_user_id) == me
        assert cp.before is not None and cp.after is not None
    finally:
        op.put(url, json={"campus_id": campus, "feature_key": "academics.diary", "mode": "inherit", "reason": "Restore campus"})
        pv = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                     json={"changes": [{"feature_key": "academics.diary", "mode": "inherit"}],
                           "expected_version": tenant(op, "school-b")["config_version"]}).json()
        op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": "Restore"})
    # records cannot be changed or removed
    owner_db.rollback()
    for sql in ("UPDATE audit_event SET reason='x' WHERE action='entitlement.change_committed'",
                "DELETE FROM audit_event WHERE action='entitlement.change_committed'"):
        try:
            owner_db.execute(text(sql))
            owner_db.commit()
            raise AssertionError("audit record changed: " + sql)
        except AssertionError:
            raise
        except Exception:  # noqa: BLE001
            owner_db.rollback()
