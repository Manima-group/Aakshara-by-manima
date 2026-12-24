"""W3 Aakshara Learn (V4-10, Appendix A pp28-30): T-07 journeys, quiz integrity, grade sync, uploads, offline,
provider gating, feature-disabled denial and guardian privacy. Synthetic data only; no live provider calls."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

API = "/api/v1/lms"
COURSE = {"school-a": "C8A-MATH-LEARN", "college-c": "CS201-LEARN"}
KEY_BY_PROMPT = {"Pick the correct option": "b", "True or false?": "true", "Compute 3 x 4": 12}
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


# ------------------------------------------------------------------ helpers
def set_feature(db, slug: str, key: str, mode: str = "on") -> None:
    from aakshara.modules.entitlements.models import TenantFeatureOverride
    from aakshara.modules.tenancy.models import Tenant

    t = db.query(Tenant).filter(Tenant.slug == slug).one()
    ov = db.query(TenantFeatureOverride).filter_by(tenant_id=t.id, feature_key=key).one_or_none()
    if ov is None:
        db.add(TenantFeatureOverride(tenant_id=t.id, feature_key=key, mode=mode, reason="W3 test"))
    else:
        ov.mode = mode
    t.config_version += 1  # invalidates the resolver cache
    db.commit()


def student_id(db, email: str) -> str:
    return str(db.execute(text("select s.id from student s join app_user u on u.id = s.user_id where u.email = :e"),
                          {"e": email}).scalar_one())


def guardian_children(db, email: str) -> list[str]:
    return [str(r[0]) for r in db.execute(text(
        "select gs.student_id from guardian_student gs join guardian g on g.id = gs.guardian_id "
        "join app_user u on u.id = g.user_id where u.email = :e order by gs.is_primary desc"), {"e": email})]


def course(s, slug):
    return next(c for c in s.get(f"{API}/courses").json() if c["code"] == COURSE[slug])


def answers_for(attempt: dict) -> dict:
    return {q["id"]: KEY_BY_PROMPT[q["prompt"]] for q in attempt["questions"]}


def make_quiz(t, cid, title, attempts=1, release=None):
    r = t.post(f"{API}/courses/{cid}/quizzes", json={"title": title, "question_keys": ["Q1", "Q2", "Q3"],
                                                     "attempts_allowed": attempts, "answers_release_at": release})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ------------------------------------------------------------------ T-07
@pytest.mark.parametrize("slug", ["school-a", "college-c"])
def test_t07_learner_journey(login, slug, owner_db):
    s = login(f"student@{slug}.example")
    t = login(f"teacher@{slug}.example")
    c = course(s, slug)
    assert c["role"] == "learner"
    cid = c["id"]
    assert course(t, slug)["role"] == "teacher"

    # resume + prerequisites + progress versioning
    assert s.get(f"{API}/courses/{cid}/resume").json()["lesson_key"] == "L1"
    r = s.post(f"{API}/courses/{cid}/progress", json={"lesson_key": "L2", "position_s": 10})
    assert r.status_code == 409 and r.json()["error"]["code"] == "prerequisite_incomplete"
    p = s.post(f"{API}/courses/{cid}/progress", json={"lesson_key": "L1", "position_s": 42}).json()
    res = s.get(f"{API}/courses/{cid}/resume").json()
    assert res["lesson_key"] == "L1" and res["position_s"] == 42
    stale = s.post(f"{API}/courses/{cid}/progress", json={"lesson_key": "L1", "position_s": 50, "version": p["version"] + 5})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_version"
    s.post(f"{API}/courses/{cid}/progress", json={"lesson_key": "L1", "position_s": 300, "completed": True,
                                                   "version": p["version"]})
    assert s.post(f"{API}/courses/{cid}/progress", json={"lesson_key": "L2", "position_s": 600,
                                                          "completed": True}).status_code == 200
    assert s.post(f"{API}/courses/{cid}/bookmarks", json={"lesson_key": "L2", "position_s": 120,
                                                           "note": "revise"}).status_code == 201

    # certificate refused before completion criteria (grade) are met
    r = s.post(f"{API}/courses/{cid}/certificate")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_complete"

    # assignment: draft (sanitised) -> submit (idempotent) -> grade with rubric
    a = next(x for x in s.get(f"{API}/courses/{cid}/assignments").json() if x["title"] == "Practice set 1")
    d = s.put(f"{API}/assignments/{a['id']}/submission", json={"text": "<p>My work</p><script>alert(1)</script>"})
    assert d.status_code == 200, d.text
    r = s.put(f"{API}/assignments/{a['id']}/submission", json={"text": "<p>old tab</p>", "version": d.json()["version"] - 1})
    assert r.status_code == 409
    sub = s.post(f"{API}/assignments/{a['id']}/submit").json()
    assert sub["status"] == "submitted" and sub["late"] is False
    assert s.post(f"{API}/assignments/{a['id']}/submit").json()["duplicate"] is True
    assert s.put(f"{API}/assignments/{a['id']}/submission", json={"text": "edit"}).status_code == 409
    subs = t.get(f"{API}/assignments/{a['id']}/submissions").json()
    mine = next(x for x in subs if x["id"] == sub["id"])
    assert "<script" not in (mine["text"] or "")
    r = t.post(f"{API}/submissions/{sub['id']}/grade", json={"marks": 8, "rubric_scores": {"accuracy": 7, "working": 1},
                                                             "version": mine["version"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "rubric_invalid"
    g = t.post(f"{API}/submissions/{sub['id']}/grade", json={"marks": 8, "rubric_scores": {"accuracy": 5, "working": 3},
                                                             "feedback": "Good", "version": mine["version"]})
    assert g.status_code == 200 and g.json()["marks"] == 8

    # quiz: no answer key before release, autosave, immutable submit
    qz = next(q for q in s.get(f"{API}/courses/{cid}/quizzes").json() if q["title"] == "Quick check")
    at = s.post(f"{API}/quizzes/{qz['id']}/attempts")
    assert at.status_code == 201, at.text
    at = at.json()
    assert at["answers_released"] is False and all("answer" not in q for q in at["questions"])
    assert 0 < at["remaining_s"] <= 900
    ans = answers_for(at)
    v = s.put(f"{API}/attempts/{at['id']}/autosave", json={"answers": ans, "version": at["version"]}).json()["version"]
    out = s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": ans, "version": v}).json()
    assert out["status"] == "graded"
    again = s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": {}, "version": v + 1}).json()
    assert again["duplicate"] is True
    view = s.get(f"{API}/attempts/{at['id']}").json()
    assert view["score"] is None and all("answer" not in q for q in view["questions"])  # not yet published/released

    # grades hidden until published, then weighted
    assert s.get(f"{API}/courses/{cid}/my-grades").json()["items"] == []
    assert t.post(f"{API}/courses/{cid}/grades/publish").json()["published"] >= 2
    mg = s.get(f"{API}/courses/{cid}/my-grades").json()
    assert {i["item_type"] for i in mg["items"]} == {"assignment", "quiz"}
    w = c["category_weights"]  # assignment 8/10 (80%), quiz 5/5 (100%)
    assert mg["weighted_pct_x100"] == (8000 * int(w["assignment"]) + 10000 * int(w["quiz"])) // (int(w["assignment"]) + int(w["quiz"]))
    assert s.get(f"{API}/attempts/{at['id']}").json()["score"] == 5

    # certificate via documents outbox (idempotent)
    r = s.post(f"{API}/courses/{cid}/certificate")
    assert r.status_code == 202 and r.json()["status"] == "requested"
    assert s.post(f"{API}/courses/{cid}/certificate").json()["duplicate"] is True
    from tests.integration.test_w1_finance import _dispatch

    tid = owner_db.execute(text("SELECT id FROM tenant WHERE slug = :s"), {"s": slug}).scalar()
    _dispatch(tid)
    owner_db.expire_all()
    doc = owner_db.execute(text("SELECT status, doc_type, number FROM document_issue WHERE source_key LIKE :k"),
                           {"k": f"lms-cert:{cid}:%"}).all()
    assert len(doc) == 1 and doc[0].status == "issued" and doc[0].doc_type == "course_certificate" and doc[0].number


def test_certificate_and_grade_sync_outbox_idempotent(login, owner_db):
    e = login("exams@school-a.example")
    t = login("teacher@school-a.example")
    cid = course(t, "school-a")["id"]
    first = e.post(f"{API}/courses/{cid}/grade-sync")
    assert first.status_code == 200, first.text
    assert first.json()["queued"] >= 1
    dup = e.post(f"{API}/courses/{cid}/grade-sync").json()
    assert dup["queued"] == 0 and dup["unchanged"] == first.json()["queued"]
    n_sync = owner_db.execute(text("select count(*) from lms_grade_sync where course_id = :c"), {"c": cid}).scalar_one()
    n_out = owner_db.execute(text("select count(*) from outbox_event where topic = 'lms.grade_sync' "
                                  "and payload->>'course_id' = :c"), {"c": cid}).scalar_one()
    assert n_sync == n_out == first.json()["queued"]
    certs = owner_db.execute(text("select count(*) from outbox_event where topic = 'documents.issue_requested' "
                                  "and dedupe_key like :k"), {"k": f"lms-cert:{cid}:%"}).scalar_one()
    assert certs == 1
    # a faculty member without the sync permission cannot trigger sync
    assert t.post(f"{API}/courses/{cid}/grade-sync").status_code == 403


def test_answer_key_released_only_after_release_time(login):
    t = login("teacher@college-c.example")
    s = login("student@college-c.example")
    cid = course(t, "college-c")["id"]
    past = "2026-01-01T00:00:00+00:00"
    qid = make_quiz(t, cid, "Released quiz", release=past)
    at = s.post(f"{API}/quizzes/{qid}/attempts").json()
    assert all("answer" not in q for q in at["questions"])  # never while in progress, even after release time
    s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": answers_for(at), "version": at["version"]})
    view = s.get(f"{API}/attempts/{at['id']}").json()
    assert view["answers_released"] is True and all("answer" in q for q in view["questions"])


def test_simultaneous_autosave_conflict_and_attempt_limit(login):
    t = login("teacher@school-a.example")
    s = login("student@school-a.example")
    cid = course(t, "school-a")["id"]
    qid = make_quiz(t, cid, "Autosave quiz", attempts=1)
    at = s.post(f"{API}/quizzes/{qid}/attempts").json()
    assert s.post(f"{API}/quizzes/{qid}/attempts").json()["id"] == at["id"]  # resume, not a new attempt
    ids = [q["id"] for q in at["questions"]]
    body1 = {"answers": {ids[0]: "a"}, "version": at["version"]}
    body2 = {"answers": {ids[0]: "c"}, "version": at["version"]}
    with ThreadPoolExecutor(2) as ex:
        codes = sorted(f.result().status_code for f in [ex.submit(s.put, f"{API}/attempts/{at['id']}/autosave", body1),
                                                        ex.submit(s.put, f"{API}/attempts/{at['id']}/autosave", body2)])
    assert codes == [200, 409]
    cur = s.get(f"{API}/attempts/{at['id']}").json()
    s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": answers_for(cur), "version": cur["version"]})
    r = s.put(f"{API}/attempts/{at['id']}/autosave", json={"answers": {}, "version": cur["version"] + 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "attempt_submitted"
    r = s.post(f"{API}/quizzes/{qid}/attempts")
    assert r.status_code == 409 and r.json()["error"]["code"] == "attempts_exhausted"


def test_extra_time_accommodation(login, owner_db):
    t = login("teacher@college-c.example")
    p = login("lms@college-c.example")
    s = login("student@college-c.example")
    sid = student_id(owner_db, "student@college-c.example")
    assert p.put(f"{API}/accommodations", json={"student_id": sid, "extra_time_pct": 50}).status_code == 200
    qid = make_quiz(t, course(t, "college-c")["id"], "Accommodated quiz")
    at = s.post(f"{API}/quizzes/{qid}/attempts").json()
    assert 900 < at["remaining_s"] <= 1350
    p.put(f"{API}/accommodations", json={"student_id": sid, "extra_time_pct": 0})


def test_30_parallel_quiz_submissions_are_exactly_30_immutable_attempts(login, owner_db):
    t = login("teacher@school-a.example")
    s = login("student@school-a.example")
    cid = course(t, "school-a")["id"]
    attempts = []
    for i in range(30):
        qid = make_quiz(t, cid, f"Parallel quiz {i:02d}")
        attempts.append(s.post(f"{API}/quizzes/{qid}/attempts").json())

    def submit(at):
        return s.post(f"{API}/attempts/{at['id']}/submit", json={"answers": answers_for(at), "version": at["version"]})

    with ThreadPoolExecutor(10) as ex:
        results = list(ex.map(submit, attempts + attempts))  # every attempt submitted twice, concurrently
    assert all(r.status_code == 200 for r in results), [r.text for r in results if r.status_code != 200][:3]
    assert sum(1 for r in results if r.json().get("duplicate")) == 30
    ids = [a["id"] for a in attempts]
    n = owner_db.execute(text("select count(*) from lms_attempt_answer where attempt_id = any(cast(:ids as uuid[]))"),
                         {"ids": ids}).scalar_one()
    assert n == 30
    with pytest.raises(Exception):  # append-only: submitted answers cannot be altered even by the owner role
        owner_db.execute(text("update lms_attempt_answer set answers = '{}' where attempt_id = cast(:i as uuid)"),
                         {"i": ids[0]})
        owner_db.commit()
    owner_db.rollback()


def test_forbidden_submission_uploads(login):
    s = login("student@college-c.example")
    t = login("teacher@college-c.example")
    cid = course(s, "college-c")["id"]
    r = t.post(f"{API}/courses/{cid}/assignments", json={"title": "Upload task", "max_marks": 5,
                                                         "due_at": "2030-01-01T00:00:00+00:00"})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    url = f"{API}/assignments/{aid}/submission/file"
    h = {"X-CSRF-Token": s.csrf}
    exe = s.c.post(url, files={"file": ("run.exe", b"MZ\x90\x00" + b"\x00" * 64, "application/x-msdownload")}, headers=h)
    assert exe.status_code == 422 and exe.json()["error"]["code"] == "upload_type_not_allowed"
    fake = s.c.post(url, files={"file": ("x.pdf", b"MZ\x90\x00not a pdf", "application/pdf")}, headers=h)
    assert fake.status_code == 422
    virus = s.c.post(url, files={"file": ("v.pdf", PDF + EICAR, "application/pdf")}, headers=h)
    assert virus.status_code == 422 and virus.json()["error"]["code"] == "upload_infected"
    ok = s.c.post(url, files={"file": ("answers.pdf", PDF, "application/pdf")}, headers=h)
    assert ok.status_code == 200, ok.text
    assert s.post(f"{API}/assignments/{aid}/submit").json()["status"] == "submitted"


def test_late_policy_reject_and_penalty(login):
    t = login("teacher@school-a.example")
    s = login("student@school-a.example")
    cid = course(t, "school-a")["id"]
    past = "2026-01-01T00:00:00+00:00"
    rej = t.post(f"{API}/courses/{cid}/assignments", json={"title": "Closed task", "max_marks": 10, "due_at": past,
                                                           "late_policy": "reject"}).json()["id"]
    s.put(f"{API}/assignments/{rej}/submission", json={"text": "late"})
    r = s.post(f"{API}/assignments/{rej}/submit")
    assert r.status_code == 409 and r.json()["error"]["code"] == "deadline_passed"
    pen = t.post(f"{API}/courses/{cid}/assignments", json={"title": "Penalty task", "max_marks": 10, "due_at": past,
                                                           "late_policy": "penalty", "late_penalty_pct": 10}).json()["id"]
    s.put(f"{API}/assignments/{pen}/submission", json={"text": "late work"})
    sub = s.post(f"{API}/assignments/{pen}/submit").json()
    assert sub["status"] == "late"
    v = next(x for x in t.get(f"{API}/assignments/{pen}/submissions").json() if x["id"] == sub["id"])["version"]
    g = t.post(f"{API}/submissions/{sub['id']}/grade", json={"marks": 10, "version": v}).json()
    assert g["marks"] == 9 and g["late_penalty_applied"] is True
    # return for resubmission creates a new version
    assert t.post(f"{API}/submissions/{sub['id']}/return").status_code == 200
    d = s.put(f"{API}/assignments/{pen}/submission", json={"text": "second try"}).json()
    assert d["attempt_no"] == 2


def test_guardian_summary_scope_and_adult_privacy(login, owner_db):
    kids = guardian_children(owner_db, "parent@school-a.example")
    g = login("parent@school-a.example")
    r = g.get(f"{API}/guardian/students/{kids[0]}/summary")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["courses"] and "answers" not in str(body) and "feedback" not in str(body)
    other = guardian_children(owner_db, "parent2@school-a.example")[0]
    assert g.get(f"{API}/guardian/students/{other}/summary").status_code in (403, 404)
    # adult learner who has withdrawn guardian visibility
    adult = guardian_children(owner_db, "parent@college-c.example")[0]
    gc = login("parent@college-c.example")
    assert gc.get(f"{API}/guardian/students/{adult}/summary").status_code == 200
    owner_db.execute(text("update student set guardian_visibility = 'none' where id = cast(:i as uuid)"), {"i": adult})
    owner_db.commit()
    try:
        assert gc.get(f"{API}/guardian/students/{adult}/summary").status_code in (403, 404)
    finally:
        owner_db.execute(text("update student set guardian_visibility = 'summary' where id = cast(:i as uuid)"), {"i": adult})
        owner_db.commit()


def test_lms_disabled_denies_new_actions(login):
    s = login("student@school-b.example")
    r = s.get(f"{API}/courses")
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"


def test_discussion_moderation(login):
    s = login("student@school-a.example")
    t = login("teacher@school-a.example")
    cid = course(s, "school-a")["id"]
    p = s.post(f"{API}/courses/{cid}/discussions", json={"body": "Question <img src=x onerror=alert(1)>"})
    assert p.status_code == 201, p.text
    pid = p.json()["id"]
    assert s.post(f"{API}/discussions/{pid}/report").status_code == 200
    assert s.post(f"{API}/discussions/{pid}/moderate", json={"action": "hide", "reason": "spam"}).status_code == 403
    assert t.post(f"{API}/discussions/{pid}/moderate", json={"action": "hide", "reason": "off topic"}).status_code == 200
    listing = str(s.get(f"{API}/courses/{cid}/discussions").json())
    assert "onerror" not in listing and pid not in listing


def test_offline_entitlement_expiry_and_revocation(login, owner_db):
    set_feature(owner_db, "college-c", "lms.offline", "on")
    s = login("student@college-c.example")
    p = login("lms@college-c.example")
    cid = course(s, "college-c")["id"]
    gr = s.post(f"{API}/courses/{cid}/offline-grants", json={"device_id": "tablet-01"})
    assert gr.status_code == 201, gr.text
    gid = gr.json()["grant_id"]
    assert gr.json()["lesson_keys"] == ["L1"]
    ev = {"grant_id": gid, "events": [{"op_id": "op-1", "lesson_key": "L1", "position_s": 10}]}
    assert s.post(f"{API}/offline/sync", json=ev).json()["results"][0]["status"] == "applied"
    assert s.post(f"{API}/offline/sync", json=ev).json()["results"][0]["status"] == "duplicate"
    assert p.post(f"{API}/offline-grants/{gid}/revoke").status_code == 200
    r = s.post(f"{API}/offline/sync", json=ev)
    assert r.status_code == 403 and r.json()["error"]["code"] == "offline_grant_invalid"
    gid2 = s.post(f"{API}/courses/{cid}/offline-grants", json={"device_id": "tablet-02"}).json()["grant_id"]
    owner_db.execute(text("update lms_offline_grant set expires_at = now() - interval '1 minute' where id = cast(:i as uuid)"),
                     {"i": gid2})
    owner_db.commit()
    assert s.post(f"{API}/offline/sync", json={"grant_id": gid2, "events": []}).status_code == 403
    set_feature(owner_db, "college-c", "lms.offline", "off")
    assert s.post(f"{API}/courses/{cid}/offline-grants", json={"device_id": "tablet-03"}).status_code == 403


def test_provider_gated_adapters(login, owner_db):
    t = login("teacher@school-a.example")
    cid = course(t, "school-a")["id"]
    # not entitled
    assert t.get(f"{API}/courses/{cid}/interop/launch").status_code == 403
    set_feature(owner_db, "school-a", "lms.interop", "on")
    set_feature(owner_db, "school-a", "lms.live", "on")
    try:
        r = t.get(f"{API}/courses/{cid}/interop/launch")  # no readiness record for the LTI provider
        assert r.status_code in (409, 503) and r.json()["error"]["code"] == "provider_not_ready"
        r = t.post(f"{API}/courses/{cid}/live-sessions", json={"title": "Doubt clearing", "starts_at": "2030-01-01T10:00:00+05:30"})
        assert r.status_code == 201, r.text
        assert r.json()["mode"] == "sandbox" and "SANDBOX" in r.json()["label"]
    finally:
        set_feature(owner_db, "school-a", "lms.interop", "off")
        set_feature(owner_db, "school-a", "lms.live", "off")


def test_course_version_workflow_and_roster(login):
    t = login("teacher@college-c.example")
    p = login("lms@college-c.example")
    c = course(t, "college-c")
    cid = c["id"]
    v = t.post(f"{API}/courses/{cid}/versions")
    assert v.status_code == 201, v.text
    vid = v.json()["id"]
    u = t.post(f"{API}/courses/{cid}/versions/{vid}/units", json={"title": "Unit 2"})
    assert u.status_code == 201, u.text
    le = t.post(f"{API}/courses/{cid}/versions/{vid}/lessons",
                json={"unit_id": u.json()["id"], "lesson_key": "l3", "title": "Trees", "kind": "text",
                      "body": "<p>Trees</p><script>x()</script>"})
    assert le.status_code == 201, le.text
    assert "<script" not in str(t.get(f"{API}/courses/{cid}/versions/{vid}/outline").json())
    assert t.post(f"{API}/courses/{cid}/versions/{vid}/publish").status_code == 403  # author cannot publish
    assert t.post(f"{API}/courses/{cid}/versions/{vid}/submit-review").status_code == 200
    r = p.post(f"{API}/courses/{cid}/versions/{vid}/publish")
    assert r.status_code == 200, r.text
    before = t.get(f"{API}/courses/{cid}/roster").json()
    p.post(f"{API}/courses/{cid}/roster/sync")
    p.post(f"{API}/courses/{cid}/roster/sync")
    after = t.get(f"{API}/courses/{cid}/roster").json()
    ids = [x["student_id"] for x in (after["items"] if isinstance(after, dict) else after)]
    assert len(ids) == len(set(ids)) and len(ids) == len(before["items"] if isinstance(before, dict) else before)
