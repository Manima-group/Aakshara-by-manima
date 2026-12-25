"""Quiz integrity (V4-10.03.02/03): the server clock decides what counts, submitted answers never change, and the
answer key is never sent to a learner before the teacher's release time. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .test_w3_lms import API, answers_for, course, make_quiz


def _has_key(obj) -> bool:
    if isinstance(obj, dict):
        return any(k in ("answer", "answer_key", "correct", "key") or _has_key(v) for k, v in obj.items())
    if isinstance(obj, list):
        return any(_has_key(x) for x in obj)
    return False


def test_server_clock_decides_and_submitted_answers_are_final(login, owner_db):
    t = login("teacher@school-a.example")
    s = login("student@school-a.example")
    qid = make_quiz(t, course(t, "school-a")["id"], "Clock quiz")
    at = s.post(f"{API}/quizzes/{qid}/attempts").json()
    ids = [q["id"] for q in at["questions"]]
    saved = s.put(f"{API}/attempts/{at['id']}/autosave", json={"answers": {ids[0]: "wrong"}, "version": at["version"]})
    assert saved.status_code == 200
    # the deadline passed on the server (the client's own clock is never asked)
    owner_db.execute(text("UPDATE lms_attempt SET deadline_at = now() - interval '10 minutes' WHERE id = :i"), {"i": at["id"]})
    owner_db.commit()
    view = s.get(f"{API}/attempts/{at['id']}").json()
    assert view["remaining_s"] == 0 and view["server_time"]
    r = s.put(f"{API}/attempts/{at['id']}/autosave", json={"answers": answers_for(at), "version": saved.json()["version"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "attempt_expired"
    sub = s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": answers_for(at), "version": saved.json()["version"]})
    assert sub.status_code == 200 and sub.json()["late_by_s"] >= 590
    stored = owner_db.execute(text("SELECT answers FROM lms_attempt_answer WHERE attempt_id = :i"), {"i": at["id"]}).scalar()
    assert stored == {ids[0]: "wrong"}  # only what was autosaved before the deadline counts
    score = owner_db.execute(text("SELECT auto_score FROM lms_attempt WHERE id = :i"), {"i": at["id"]}).scalar()
    assert score == 0
    again = s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": answers_for(at), "version": sub.json().get("version", 0)})
    assert again.json()["duplicate"] is True
    assert owner_db.execute(text("SELECT answers FROM lms_attempt_answer WHERE attempt_id = :i"), {"i": at["id"]}
                            ).scalar() == {ids[0]: "wrong"}


def test_answer_key_never_reaches_learner_before_release(login):
    t = login("teacher@school-a.example")
    s = login("student@school-a.example")
    cid = course(t, "school-a")["id"]
    qid = make_quiz(t, cid, "Key quiz", release="2099-01-01T00:00:00+00:00")
    listing = s.get(f"{API}/courses/{cid}/quizzes")
    assert listing.status_code == 200 and not _has_key(listing.json())
    at = s.post(f"{API}/quizzes/{qid}/attempts").json()
    assert not _has_key(at["questions"])
    s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": answers_for(at), "version": at["version"]})
    view = s.get(f"{API}/attempts/{at['id']}").json()
    assert view["answers_released"] is False and not _has_key(view["questions"])
    # the teacher's review list (which shows what each student answered) is not open to learners
    assert s.get(f"{API}/quizzes/{qid}/attempts").status_code == 403
    assert s.get(f"{API}/courses/{cid}/questions").status_code == 403  # the question bank holds the keys
