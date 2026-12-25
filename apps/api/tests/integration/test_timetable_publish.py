"""Timetable publish and substitution (V4-08.02.05/06): publishing a new version notifies only the teachers and
students whose periods changed; substitutes who teach the subject are listed first, a substitution is assigned once,
and the substitute is told in-app. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today

from .test_w2_academic_ops import A, _tid, _year


def test_publish_notifies_only_affected_and_substitutes_are_qualified_first(login, owner_db):
    p = login("principal@school-a.example")
    o = login("owner@school-a.example")
    tid = _tid(owner_db, "school-a")
    year = _year(owner_db, "school-a", "2026-27")
    cur = owner_db.execute(text("SELECT id, days, periods_per_day FROM timetable_version WHERE tenant_id=:t AND "
                                "academic_year_id=:y AND status='published'"), {"t": tid, "y": year}).one()
    owner_db.rollback()
    v = p.post(f"{A}/timetable/versions", json={"academic_year_id": year, "mode": "manual", "days": cur[1],
                                                "periods_per_day": cur[2]})
    assert v.status_code == 201, v.text
    vid = v.json()["id"]
    campus = owner_db.execute(text("SELECT id FROM campus WHERE tenant_id=:t AND code='MAIN'"), {"t": tid}).scalar()
    room = o.post(f"{A}/rooms", json={"campus_id": str(campus), "code": f"TTN-{uuid.uuid4().hex[:4]}", "capacity": 45,
                                      "kind": "classroom"}).json()["id"]
    owner_db.execute(text("""INSERT INTO timetable_slot (id, tenant_id, created_at, version_id, section_id, subject_id,
        user_id, room_id, day, period, duration) SELECT gen_random_uuid(), tenant_id, now(), :v, section_id, subject_id,
        user_id, room_id, day, period, duration FROM timetable_slot WHERE version_id = :c"""), {"v": vid, "c": cur[0]})
    moved = owner_db.execute(text("SELECT id, user_id, section_id FROM timetable_slot WHERE version_id = :v ORDER BY day, "
                                  "period, section_id LIMIT 1"), {"v": vid}).one()
    owner_db.execute(text("UPDATE timetable_slot SET room_id = :r WHERE id = :s"), {"r": room, "s": moved[0]})
    owner_db.commit()
    assert login("teacher@school-a.example").post(f"{A}/timetable/versions/{vid}/publish").status_code == 403
    pub = p.post(f"{A}/timetable/versions/{vid}/publish")
    assert pub.status_code == 200, pub.text
    assert pub.json()["notified_teachers"] == 1
    enrolled = owner_db.execute(text("SELECT count(*) FROM enrollment WHERE section_id = :s AND status = 'active'"),
                                {"s": moved[2]}).scalar()
    assert pub.json()["notified_students"] == enrolled
    got = owner_db.execute(text("SELECT recipient_type, recipient_id FROM message_delivery WHERE dedupe_key LIKE :k"),
                           {"k": f"tt:{vid}:%"}).all()
    assert {str(r) for t, r in got if t == "user"} == {str(moved[1])}
    others = owner_db.execute(text("SELECT count(DISTINCT user_id) FROM timetable_slot WHERE version_id = :v AND "
                                   "user_id <> :u"), {"v": vid, "u": moved[1]}).scalar()
    assert others >= 1  # other teachers exist and were not told

    # substitution: qualified candidates first, assign once, substitute notified
    slot = owner_db.execute(text("SELECT id, day, subject_id FROM timetable_slot WHERE version_id = :v ORDER BY day, "
                                 "period LIMIT 1 OFFSET 3"), {"v": vid}).one()
    owner_db.rollback()
    d = institution_today() + timedelta(days=14)
    d += timedelta(days=(slot[1] - d.weekday()) % 7)
    r = p.post(f"{A}/timetable/substitutions", json={"slot_id": str(slot[0]), "on_date": d.isoformat()})
    assert r.status_code == 201, r.text
    body = r.json()
    q = body["qualified"]
    assert body["candidates"][: len(q)] == q  # qualified staff are listed first
    if not body["candidates"]:
        return
    who = body["candidates"][0]
    ok = p.post(f"{A}/timetable/substitutions/{body['id']}/assign", json={"substitute_user_id": who})
    assert ok.status_code == 200
    assert p.post(f"{A}/timetable/substitutions/{body['id']}/assign", json={"substitute_user_id": who}
                  ).json()["error"]["code"] == "invalid_state"
    n = owner_db.execute(text("SELECT count(*) FROM message_delivery WHERE dedupe_key = :k"),
                         {"k": f"sub:{body['id']}:{who}"}).scalar()
    assert n == 1
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'timetable.substitution_assigned' "
                                 "AND target_id = :i"), {"i": body["id"]}).scalar() == 1
