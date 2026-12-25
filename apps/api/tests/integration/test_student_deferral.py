"""Gap year and deferral (V4-07.01.05): a deferred student leaves the class register but keeps their record and
history, cannot be deferred twice, and rejoins a class on readmission with both steps on the timeline.
Synthetic data only."""
from aakshara.core.clock import institution_today

from .test_w1_finance import _student

S = "/api/v1/students"


def test_deferral_keeps_history_and_readmission_rejoins_class(login, owner_db):
    sid = _student(owner_db, "school-a", 13)
    o = login("owner@school-a.example")
    before = o.get(f"{S}/{sid}").json()
    enr = next(e for e in before["enrollments"] if e["status"] == "active")
    today = institution_today().isoformat()

    def on_register():
        reg = o.get("/api/v1/academics/attendance/register", params={"section_id": enr["section_id"], "on_date": today})
        return any(x["student_id"] == sid for x in reg.json()["students"])

    assert on_register()
    r = o.post(f"{S}/{sid}/lifecycle", json={"action": "defer", "reason": "Gap year for medical recovery"})
    assert r.status_code == 200 and r.json()["status"] == "deferred", r.text
    assert not on_register()
    after = o.get(f"{S}/{sid}").json()
    assert after["admission_no"] == before["admission_no"] and after["status"] == "deferred"
    assert any(e["section_id"] == enr["section_id"] and e["status"] == "withdrawn" for e in after["enrollments"])
    again = o.post(f"{S}/{sid}/lifecycle", json={"action": "defer", "reason": "Gap year again"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_transition"

    r = o.post(f"{S}/{sid}/lifecycle", json={"action": "readmit", "reason": "Returned after gap year",
                                              "section_id": enr["section_id"]})
    assert r.status_code == 200 and r.json()["status"] == "active", r.text
    assert on_register()
    tl = o.get(f"{S}/{sid}/timeline").json()
    kinds = [e["kind"] for e in (tl["items"] if isinstance(tl, dict) else tl)]
    assert "defer" in kinds and "readmit" in kinds
