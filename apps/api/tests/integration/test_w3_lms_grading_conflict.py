"""Teacher grading conflict (V4-10.05.02): two graders working from the same version of a submission cannot both
save; the second is told someone else changed it and nothing is overwritten. Synthetic data only."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from .test_w3_lms import API, course


def test_two_graders_on_one_version_only_one_saves(login):
    t = login("teacher@college-c.example")
    s = login("student@college-c.example")
    cid = course(t, "college-c")["id"]
    aid = t.post(f"{API}/courses/{cid}/assignments", json={"title": "Conflict task", "max_marks": 20,
                                                           "due_at": "2099-01-01T00:00:00+00:00"}).json()["id"]
    s.put(f"{API}/assignments/{aid}/submission", json={"text": "my answer"})
    sub = s.post(f"{API}/assignments/{aid}/submit").json()
    v = next(x for x in t.get(f"{API}/assignments/{aid}/submissions").json() if x["id"] == sub["id"])["version"]
    t2 = login("teacher@college-c.example")  # the same course open in a second session
    with ThreadPoolExecutor(2) as ex:
        res = [f.result() for f in [ex.submit(t.post, f"{API}/submissions/{sub['id']}/grade", json={"marks": 15, "version": v}),
                                    ex.submit(t2.post, f"{API}/submissions/{sub['id']}/grade", json={"marks": 9, "version": v})]]
    codes = sorted(r.status_code for r in res)
    assert codes == [200, 409], [r.text for r in res]
    loser = next(r for r in res if r.status_code == 409).json()["error"]
    assert loser["code"] == "stale_version" and loser["details"]["current_version"] == v + 1
    winner = next(r for r in res if r.status_code == 200).json()["marks"]
    now = next(x for x in t.get(f"{API}/assignments/{aid}/submissions").json() if x["id"] == sub["id"])
    assert now["marks"] == winner and now["version"] == v + 1  # the saved grade was not overwritten
    # with the fresh version the second grader can deliberately change it
    ok = t2.post(f"{API}/submissions/{sub['id']}/grade", json={"marks": 12, "version": now["version"]})
    assert ok.status_code == 200 and ok.json()["marks"] == 12
