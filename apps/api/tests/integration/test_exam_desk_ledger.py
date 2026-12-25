"""Exam desk (V4-09.01.05, D-EXDESK-01): question papers and answer booklets are counted into the desk, handed only
to the room's assigned invigilator (question papers only on the exam day), returned or spoiled per room, and the desk
closes only when every room has accounted for everything, or with an explanation recorded as an incident."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today

from .test_exam_operations import A, _session
from .test_w2_exams import E, _one, _roster, _subject, _tid


def test_exam_desk_counts_papers_and_booklets_room_by_room(login, owner_db):
    ex, o = login("exams@school-a.example"), login("owner@school-a.example")
    tid = _tid(owner_db, "school-a")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=tid))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    eng = _subject(owner_db, "school-a", "ENG8")
    owner_db.rollback()
    scheme = ex.post(f"{E}/schemes", json={"code": f"DESK-{uuid.uuid4().hex[:6]}"}).json()["id"]
    s1 = _session(ex, year, sec, scheme, "Desk term")
    today, later = institution_today(), institution_today() + timedelta(days=30)
    p = ex.post(f"{E}/sessions/{s1}/papers", json={"subject_id": eng, "on_date": today.isoformat(), "start_period": 7}).json()["id"]
    p_later = ex.post(f"{E}/sessions/{s1}/papers", json={"subject_id": _subject(owner_db, "school-a", "MATH8"),
                                                          "on_date": later.isoformat(), "start_period": 7}).json()["id"]
    owner_db.rollback()
    ex.post(f"{E}/sessions/{s1}/advance")
    ex.post(f"{E}/sessions/{s1}/register")
    campus = str(_one(owner_db, "SELECT id FROM campus WHERE tenant_id=:t AND code='MAIN'", t=tid))
    owner_db.rollback()
    room = o.post(f"{A}/rooms", json={"campus_id": campus, "code": f"DSK-{uuid.uuid4().hex[:5]}", "capacity": len(roster) + 5,
                                      "kind": "hall"}).json()["id"]
    room2 = o.post(f"{A}/rooms", json={"campus_id": campus, "code": f"DSK-{uuid.uuid4().hex[:5]}", "capacity": len(roster) + 5,
                                       "kind": "hall"}).json()["id"]
    assert ex.post(f"{E}/papers/{p}/seating", json={"room_ids": [room]}).json()["seated"] == len(roster)
    assert ex.post(f"{E}/papers/{p_later}/seating", json={"room_ids": [room2]}).status_code == 200
    inv = str(_one(owner_db, """SELECT u.id FROM app_user u JOIN membership m ON m.user_id = u.id WHERE m.tenant_id=:t
        AND m.roles::text LIKE '%faculty%' AND u.id NOT IN (SELECT user_id FROM teaching_assignment WHERE subject_id IN
        (:a)) LIMIT 1""", t=tid, a=eng))
    stranger = str(_one(owner_db, "SELECT u.id FROM app_user u WHERE u.email='accounts@school-a.example'"))
    owner_db.rollback()
    assert ex.post(f"{E}/papers/{p}/invigilators", json={"room_id": room, "user_id": inv}).status_code == 201
    assert ex.post(f"{E}/papers/{p_later}/invigilators", json={"room_id": room2, "user_id": inv}).status_code == 201
    D = f"{E}/papers/{p}/desk"

    def mv(path, **b):
        return ex.post(f"{path}/movements", json=b)

    n = len(roster)
    assert mv(D, item="question_paper", action="stock_in", quantity=n + 2).status_code == 201
    assert mv(D, item="answer_booklet", action="stock_in", quantity=n + 10, serial_from="AB-1000",
              serial_to=f"AB-{1000 + n + 9}").status_code == 201
    # handover rules: seated room, its own invigilator, no more than the desk holds
    r = mv(D, item="question_paper", action="issue", quantity=n, room_id=room2, handed_to=inv)
    assert r.status_code == 422 and r.json()["error"]["code"] == "room_not_seated"
    r = mv(D, item="question_paper", action="issue", quantity=n, room_id=room, handed_to=stranger)
    assert r.status_code == 422 and r.json()["error"]["code"] == "not_room_invigilator"
    r = mv(D, item="answer_booklet", action="issue", quantity=n + 11, room_id=room, handed_to=inv)
    assert r.status_code == 409 and r.json()["error"]["code"] == "desk_stock_insufficient"
    # a question paper for another day never leaves the desk early
    mv(f"{E}/papers/{p_later}/desk", item="question_paper", action="stock_in", quantity=5)
    r = mv(f"{E}/papers/{p_later}/desk", item="question_paper", action="issue", quantity=1, room_id=room2, handed_to=inv)
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_exam_day"

    assert mv(D, item="question_paper", action="issue", quantity=n, room_id=room, handed_to=inv).status_code == 201
    st = mv(D, item="answer_booklet", action="issue", quantity=n + 2, room_id=room, handed_to=inv).json()
    assert st["desk_stock"] == {"question_paper": 2, "answer_booklet": 8}
    r = mv(D, item="answer_booklet", action="return_used", quantity=n + 3, room_id=room, handed_to=inv)
    assert r.status_code == 409 and r.json()["error"]["code"] == "room_balance_exceeded"
    mv(D, item="answer_booklet", action="return_used", quantity=n - 1, room_id=room, handed_to=inv)
    mv(D, item="answer_booklet", action="spoiled", quantity=1, room_id=room, note="Ink spill")
    st = mv(D, item="question_paper", action="return_used", quantity=n, room_id=room, handed_to=inv).json()
    rm = next(x for x in st["rooms"] if x["room_id"] == room)
    assert rm["answer_booklet"]["outstanding"] == 2 and rm["question_paper"]["outstanding"] == 0
    assert st["unaccounted_rooms"] == [rm["room"]]

    # closing needs everything back, or an explanation that becomes a booklet incident
    r = ex.post(f"{D}/close", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "desk_unaccounted"
    mv(D, item="answer_booklet", action="return_unused", quantity=1, room_id=room, handed_to=inv)
    closed = ex.post(f"{D}/close", json={"explanation": "One blank booklet missing after recount; invigilator statement filed"})
    assert closed.status_code == 200 and closed.json()["closed_at"], closed.text
    assert closed.json()["desk_stock"]["answer_booklet"] == 9
    owner_db.rollback()
    inc = owner_db.execute(text("SELECT detail FROM exam_incident WHERE paper_id=:p AND kind='booklet'"), {"p": p}).scalars().all()
    assert len(inc) == 1 and "1 answer booklet" in inc[0]
    assert mv(D, item="answer_booklet", action="stock_in", quantity=1).json()["error"]["code"] == "desk_closed"
    # the ledger is append-only, and only the exam office runs the desk
    try:
        owner_db.execute(text("UPDATE exam_desk_movement SET quantity = 1 WHERE paper_id=:p"), {"p": p})
        raise AssertionError("ledger row was changed")
    except Exception as exc:  # noqa: BLE001
        assert "AssertionError" not in type(exc).__name__
    owner_db.rollback()
    assert login("teacher@school-a.example").get(D).status_code == 403
