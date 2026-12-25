"""Scheduled report exports (V4-22.01.06, V4-22.04.02, D-REPSCHED-01): the scheduler runs due schedules on its own,
re-checks each recipient's permissions and the features at every run, pauses a schedule whose author lost rights,
and stops when scheduled exports are switched off. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from aakshara.db import scoped_session
from aakshara.modules.studios.routes import run_due_schedules

from .w4_support import set_features, tenant_id, user_id


def _me(s):
    return s.get("/api/v1/me").json()["user"]["id"]


def _exports(owner_db, sid):
    owner_db.rollback()
    return {(str(u), st) for u, st in owner_db.execute(text(
        "SELECT recipient_user_id, status FROM report_export WHERE schedule_id=:s ORDER BY created_at"), {"s": sid})}


def _run(tid):
    with scoped_session(tenant_id=tid) as db:
        return run_due_schedules(db, tid)


def test_scheduler_rechecks_permissions_and_features_every_run(login, owner_db):
    tid = tenant_id(owner_db, "school-a")
    principal, hod = login("principal@school-a.example"), login("hod@school-a.example")
    teacher = login("teacher@school-a.example")
    me, hod_id, teacher_id = _me(principal), _me(hod), _me(teacher)
    rep = next(d for d in principal.get("/api/v1/reports/definitions").json() if d["key"] == "section_strength")
    sch = principal.post(f"/api/v1/reports/definitions/{rep['id']}/schedules",
                         json={"frequency": "weekly", "recipient_user_ids": [me, hod_id, teacher_id]})
    assert sch.status_code == 201, sch.text
    sid = sch.json()["id"]

    _run(tid)
    first = _exports(owner_db, sid)
    assert first == {(me, "ready"), (hod_id, "ready"), (teacher_id, "denied")}  # teacher has no export right
    _run(tid)
    assert len(_exports(owner_db, sid)) == 3  # not due again within the week

    # links are personal, expire, and can be revoked; every download is audited
    mine = owner_db.execute(text("SELECT id FROM report_export WHERE schedule_id=:s AND recipient_user_id=:u"),
                            {"s": sid, "u": me}).scalar()
    owner_db.rollback()
    assert principal.get(f"/api/v1/reports/exports/{mine}/link").status_code == 200
    assert teacher.get(f"/api/v1/reports/exports/{mine}/link").status_code == 404  # not the recipient
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action='report.export_downloaded' AND target_id=:i"),
                            {"i": str(mine)}).scalar() == 1
    owner_db.rollback()
    assert principal.post(f"/api/v1/reports/exports/{mine}/revoke").status_code == 200
    gone = principal.get(f"/api/v1/reports/exports/{mine}/link")
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "link_expired"
    owner_db.execute(text("UPDATE report_export SET expires_at = now() - interval '1 minute' WHERE schedule_id=:s "
                          "AND recipient_user_id=:u"), {"s": sid, "u": hod_id})
    owner_db.commit()
    old = owner_db.execute(text("SELECT id FROM report_export WHERE schedule_id=:s AND recipient_user_id=:u"),
                           {"s": sid, "u": hod_id}).scalar()
    owner_db.rollback()
    assert hod.get(f"/api/v1/reports/exports/{old}/link").json()["error"]["code"] == "link_expired"

    owner_db.rollback()
    roles = owner_db.execute(text("SELECT roles FROM membership WHERE user_id=:u AND tenant_id=:t"),
                             {"u": hod_id, "t": tid}).scalar()
    hod_export = owner_db.execute(text("SELECT id FROM report_export WHERE schedule_id=:s AND recipient_user_id=:u"),
                                  {"s": sid, "u": hod_id}).scalar()
    try:
        owner_db.execute(text("UPDATE membership SET roles='[\"faculty\"]'::json WHERE user_id=:u AND tenant_id=:t"),
                         {"u": hod_id, "t": tid})
        owner_db.execute(text("UPDATE report_schedule SET last_run_at = now() - interval '8 days' WHERE id=:s"), {"s": sid})
        owner_db.commit()
        _run(tid)
        rows = owner_db.execute(text("SELECT status FROM report_export WHERE schedule_id=:s AND recipient_user_id=:u "
                                     "ORDER BY created_at DESC LIMIT 1"), {"s": sid, "u": hod_id}).scalar()
        assert rows == "denied"  # permission removed since scheduling
        link = login("hod@school-a.example").get(f"/api/v1/reports/exports/{hod_export}/link")
        assert link.status_code in (403, 404), link.text  # an older link no longer opens either
    finally:
        owner_db.rollback()
        owner_db.execute(text("UPDATE membership SET roles=CAST(:r AS json) WHERE user_id=:u AND tenant_id=:t"),
                         {"r": __import__("json").dumps(roles), "u": hod_id, "t": tid})
        owner_db.commit()

    # switching scheduled exports off stops both the scheduler and manual runs
    owner_db.execute(text("UPDATE report_schedule SET last_run_at = now() - interval '8 days' WHERE id=:s"), {"s": sid})
    owner_db.commit()
    before = len(_exports(owner_db, sid))
    set_features(login, "school-a", {"export.scheduled": "off"}, reason="Schedule switch-off test")
    try:
        assert _run(tid) == 0 and len(_exports(owner_db, sid)) == before
        r = principal.post(f"/api/v1/reports/schedules/{sid}/run")
        assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"
    finally:
        set_features(login, "school-a", {"export.scheduled": "inherit"}, reason="Schedule switch-off test done")

    # an author who can no longer author reports: the schedule pauses instead of running with stale rights
    owner_db.execute(text("UPDATE report_schedule SET created_by=:u WHERE id=:s"), {"u": user_id(owner_db, "teacher@school-a.example"), "s": sid})
    owner_db.commit()
    _run(tid)
    owner_db.rollback()
    assert owner_db.execute(text("SELECT active FROM report_schedule WHERE id=:s"), {"s": sid}).scalar() is False
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action='report.schedule_paused' AND target_id=:s"),
                            {"s": sid}).scalar() == 1
