"""Teacher daily dashboard: sections the teacher teaches with register status, pending leave, homework."""
from datetime import timedelta

from aakshara.core.clock import institution_today

A = "/api/v1/academics"


def test_teacher_my_day_shows_only_own_sections(login):
    t = login("teacher@school-a.example")
    day = (institution_today() - timedelta(days=90)).isoformat()
    r = t.get(f"{A}/my-day", params={"on_date": day})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sections"], "seeded teacher teaches at least one section"
    sec = body["sections"][0]
    assert sec["register_taken"] is False and sec["students"] > 0
    pending_before = body["registers_pending"]
    if sec["class_teacher"]:
        reg = t.get(f"{A}/attendance/register", params={"section_id": sec["id"], "on_date": day}).json()
        recs = [{"student_id": s["student_id"], "status": "present"} for s in reg["students"]]
        assert t.post(f"{A}/attendance/sessions", json={"section_id": sec["id"], "on_date": day, "records": recs}).status_code == 201
        after = t.get(f"{A}/my-day", params={"on_date": day}).json()
        assert next(x for x in after["sections"] if x["id"] == sec["id"])["register_taken"] is True
        assert after["registers_pending"] == pending_before - 1
    other = login("teacher2@school-a.example").get(f"{A}/my-day", params={"on_date": day}).json()
    assert {x["id"] for x in other["sections"]} != {x["id"] for x in body["sections"]}
    assert login("parent@school-a.example").get(f"{A}/my-day").status_code == 403
