"""Exam screens: overview (papers + marks progress), teacher marksheet grid, staff results list after publish."""
from .test_w2_exams import E, _one, _roster, _subject, _tid


def test_overview_marksheet_and_results(login, owner_db):
    ex = login("exams@school-a.example")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=_tid(owner_db, "school-a")))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    math = _subject(owner_db, "school-a", "MATH8")
    scheme = ex.post(f"{E}/schemes", json={"code": "SCREEN-TERM"}).json()["id"]
    sid = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": "Screen Term", "scheme_version_id": scheme,
                                         "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]
    assert ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": math, "on_date": "2026-12-10"}).status_code == 201
    ex.post(f"{E}/sessions/{sid}/advance")
    ex.post(f"{E}/sessions/{sid}/register")
    ex.post(f"{E}/sessions/{sid}/advance")

    ov = ex.get(f"{E}/sessions/{sid}/overview").json()
    assert ov["status"] == "marks_entry" and ov["registered"] == len(roster) and ov["sections"][0]["name"] == "Class 8-A"
    assert ov["papers"][0]["subject_code"] == "MATH8" and ov["papers"][0]["marks_complete"] == 0
    assert [c["key"] for c in ov["components"]] == ["internal", "external"]

    t = login("teacher@school-a.example")
    assert any(a["session_id"] == sid and a["subject"] for a in t.get(f"{E}/marks/assignments").json())
    ms = t.get(f"{E}/sessions/{sid}/marksheet", params={"subject_id": math}).json()
    assert ms["editable"] and len(ms["students"]) == len(roster) and ms["students"][0]["full_name"]
    entries = [{"student_id": s["student_id"], "component": c, "marks": m}
               for i, s in enumerate(ms["students"]) for c, m in (("internal", 30 - i), ("external", 50 - i))]
    assert t.post(f"{E}/sessions/{sid}/marks", json={"subject_id": math, "entries": entries}).status_code == 200
    ms = t.get(f"{E}/sessions/{sid}/marksheet", params={"subject_id": math}).json()
    assert ms["students"][0]["entries"]["internal"]["version"] == 1
    t2 = login("teacher2@school-a.example", mfa=False)
    assert t2.get(f"{E}/sessions/{sid}/marksheet", params={"subject_id": math}).status_code == 403
    assert ex.get(f"{E}/sessions/{sid}/overview").json()["papers"][0]["marks_complete"] == len(roster)

    ex.post(f"{E}/sessions/{sid}/advance")
    assert t.post(f"{E}/sessions/{sid}/approve").status_code == 403  # mark entry staff never approve
    assert ex.post(f"{E}/sessions/{sid}/approve").json()["status"] == "approved"
    assert ex.post(f"{E}/sessions/{sid}/publish", json={}).status_code == 200
    res = ex.get(f"{E}/sessions/{sid}/results").json()
    assert res["released"] and len(res["items"]) == len(roster)
    assert res["items"][0]["rank"] == 1 and res["items"][0]["subjects"]["MATH8"]["grade"]
    g = login("parent@school-a.example", mfa=False)
    assert g.get(f"{E}/sessions/{sid}/results").status_code == 403
