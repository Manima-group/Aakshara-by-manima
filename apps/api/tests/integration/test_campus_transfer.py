"""Campus transfer within one institution (V4-07.03.05, V4-07.05.04): asked by one person, approved by another who
acts for the destination campus; the old enrollment is kept as history, a new one starts on the
target campus, the student's campus changes, and the move is audited and on the timeline. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .test_w1_finance import _student

S = "/api/v1/students"


def test_campus_transfer_keeps_history_and_moves_the_student(login, owner_db):
    sid = _student(owner_db, "school-a", 9)
    row = owner_db.execute(text("""SELECT e.academic_year_id, sec.grade_id, sec.campus_id, sec.id FROM enrollment e
        JOIN section sec ON sec.id = e.section_id WHERE e.student_id = :s AND e.status = 'active'"""), {"s": sid}).one()
    year, grade, campus, old_sec = (str(x) for x in row)
    north = str(owner_db.execute(text("""SELECT c.id FROM campus c WHERE c.tenant_id = (SELECT tenant_id FROM student
        WHERE id = :s) AND c.id <> :c LIMIT 1"""), {"s": sid, "c": campus}).scalar())
    owner_db.rollback()
    o = login("owner@school-a.example")
    sec = o.post("/api/v1/academics/sections", json={"academic_year_id": year, "campus_id": north, "grade_id": grade,
                                                     "name": "North transfer test"})
    assert sec.status_code == 201, sec.text
    nsec = sec.json()["id"]
    try:
        assert o.post(f"{S}/{sid}/campus-transfer", json={"to_section_id": old_sec, "reason": "Closer to home"}
                      ).json()["error"]["code"] == "same_campus"
        assert login("teacher@school-a.example").post(f"{S}/{sid}/campus-transfer", json={
            "to_section_id": nsec, "reason": "Closer to home"}).status_code == 403
        p = login("principal@school-a.example")
        q = p.post(f"{S}/{sid}/campus-transfer", json={"to_section_id": nsec, "reason": "Family moved closer to North"})
        assert q.status_code == 201 and q.json()["status"] == "pending", q.text
        # asking moves nothing; a second request is refused; the requester cannot approve
        assert o.get(f"{S}/{sid}").json()["campus_id"] == campus
        assert p.post(f"{S}/{sid}/campus-transfer", json={"to_section_id": nsec, "reason": "again please"}
                      ).json()["error"]["code"] == "transfer_pending"
        pend = o.get(f"{S}/campus-transfers/pending").json()
        assert any(x["id"] == q.json()["id"] and x["can_decide"] for x in pend)
        assert p.post(f"{S}/campus-transfers/{q.json()['id']}/decide", json={"approve": True}
                      ).json()["error"]["code"] == "separation_of_duties"
        r = o.post(f"{S}/campus-transfers/{q.json()['id']}/decide", json={"approve": True, "note": "Seat confirmed"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "approved" and r.json()["student"]["campus_id"] == north
        enr = {e["section_id"]: e["status"] for e in r.json()["student"]["enrollments"]}
        assert enr[old_sec] == "transferred" and enr[nsec] == "active"
        tl = o.get(f"{S}/{sid}/timeline").json()
        assert any(e["kind"] == "campus_transfer" for e in (tl["items"] if isinstance(tl, dict) else tl))
        n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'student.campus_transferred' "
                                  "AND target_id = :s"), {"s": sid}).scalar()
        assert n == 1
    finally:
        owner_db.rollback()
        owner_db.execute(text("DELETE FROM enrollment WHERE section_id = :n"), {"n": nsec})
        owner_db.execute(text("DELETE FROM campus_transfer_request WHERE to_section_id = :n"), {"n": nsec})
        owner_db.execute(text("UPDATE enrollment SET status = 'active' WHERE student_id = :s AND section_id = :o"),
                         {"s": sid, "o": old_sec})
        owner_db.execute(text("UPDATE student SET campus_id = :c WHERE id = :s"), {"c": campus, "s": sid})
        owner_db.execute(text("DELETE FROM section WHERE id = :n"), {"n": nsec})
        owner_db.commit()
