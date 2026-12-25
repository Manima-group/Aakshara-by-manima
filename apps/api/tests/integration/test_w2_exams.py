"""W2 examinations (V4-09), OBE (V4-18), regulatory exports (V4-19)."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

E = "/api/v1/exams"


def _tid(db, slug):
    return db.execute(text("SELECT id FROM tenant WHERE slug=:s"), {"s": slug}).scalar()


def _one(db, sql, **kw):
    return db.execute(text(sql), kw).scalar()


def _subject(db, slug, code):
    return str(_one(db, "SELECT id FROM subject WHERE tenant_id=:t AND code=:c", t=_tid(db, slug), c=code))


def _roster(db, slug, name):
    sec = _one(db, "SELECT id FROM section WHERE tenant_id=:t AND name=:n", t=_tid(db, slug), n=name)
    return str(sec), [str(x) for x in db.execute(text(
        "SELECT student_id FROM enrollment WHERE section_id=:s AND status='active' ORDER BY roll_no::int"), {"s": sec}).scalars()]


def _children(db, email):
    return [str(x) for x in db.execute(text("""SELECT gs.student_id FROM guardian_student gs JOIN guardian g ON g.id=gs.guardian_id
        JOIN app_user u ON u.id=g.user_id WHERE u.email=:e ORDER BY gs.is_primary DESC"""), {"e": email}).scalars()]


def _session_ids(sess, student_id):
    r = sess.get(f"{E}/students/{student_id}/results")
    assert r.status_code == 200, r.text
    return {x["session_id"]: x for x in r.json()}


def test_marks_scope_versioning_release_and_ranking(login, owner_db):
    ex = login("exams@school-a.example")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=_tid(owner_db, "school-a")))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    math, eng = _subject(owner_db, "school-a", "MATH8"), _subject(owner_db, "school-a", "ENG8")
    scheme = ex.post(f"{E}/schemes", json={"code": "W2-TERM2"}).json()["id"]
    bad = ex.post(f"{E}/schemes", json={"code": "BAD", "rules": {"components": [], "grades": [], "pass_pct": 35}})
    assert bad.status_code == 422
    s = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": "W2 Term 2", "scheme_version_id": scheme,
                                       "section_ids": [sec], "min_attendance_pct": 0}).json()
    sid = s["id"]
    for i, sub in enumerate((math, eng)):
        assert ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": sub, "on_date": f"2026-12-0{i + 1}"}).status_code == 201
    assert ex.post(f"{E}/sessions/{sid}/register").json()["error"]["code"] == "invalid_state"
    ex.post(f"{E}/sessions/{sid}/advance")
    reg = ex.post(f"{E}/sessions/{sid}/register").json()
    assert reg["registered"] == len(roster)
    # Hall tickets: every eligible registration becomes a governed document request that the document service accepts.
    ht = ex.post(f"{E}/sessions/{sid}/hall-tickets").json()
    assert ht["requested"] == len(roster)
    from tests.integration.test_w1_finance import _dispatch

    _dispatch(_tid(owner_db, "school-a"))
    owner_db.expire_all()
    docs = owner_db.execute(text("SELECT d.status, d.subject_id FROM document_issue d JOIN exam_registration r "
                                 "ON d.source_key = 'hall_ticket:' || r.id WHERE r.session_id = :s"), {"s": sid}).all()
    assert len(docs) == len(roster) and {d.status for d in docs} == {"pending"}  # hall tickets need approval
    assert {str(d.subject_id) for d in docs} == set(roster)
    dead = owner_db.execute(text("SELECT count(*) FROM outbox_event WHERE topic = 'documents.issue_requested' "
                                 "AND status = 'dead' AND payload::text LIKE :s"), {"s": f"%{sid}%"}).scalar()
    assert dead == 0
    ex.post(f"{E}/sessions/{sid}/advance")

    # unauthorised faculty (not assigned to Class 8-A) cannot enter marks
    t2 = login("teacher2@school-a.example", mfa=False)
    r = t2.post(f"{E}/sessions/{sid}/marks", json={"subject_id": math, "entries": [
        {"student_id": roster[0], "component": "internal", "marks": 30}]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_assigned"
    t = login("teacher@school-a.example")
    plan = {0: (35, 45), 1: (35, 45), 2: (30, 40)}  # students 0 and 1 tie, 2 is lower
    for sub in (math, eng):
        entries = []
        for i, st in enumerate(roster):
            ia, ea = plan.get(i, (20 + i, 30 + i))
            entries += [{"student_id": st, "component": "internal", "marks": ia}, {"student_id": st, "component": "external", "marks": ea}]
        r = t.post(f"{E}/sessions/{sid}/marks", json={"subject_id": sub, "entries": entries})
        assert r.status_code == 200, r.text
    over = t.post(f"{E}/sessions/{sid}/marks", json={"subject_id": math, "entries": [
        {"student_id": roster[0], "component": "internal", "marks": 41, "version": 1}]})
    assert over.status_code == 422 and over.json()["error"]["code"] == "marks_exceed_max"
    # optimistic versioning: second writer with a stale version gets 409
    ok = t.post(f"{E}/sessions/{sid}/marks", json={"subject_id": eng, "entries": [
        {"student_id": roster[7], "component": "external", "code": "AB", "version": 1}]})
    assert ok.status_code == 200 and ok.json()["saved"][0]["version"] == 2
    stale = t.post(f"{E}/sessions/{sid}/marks", json={"subject_id": eng, "entries": [
        {"student_id": roster[7], "component": "external", "marks": 10, "version": 1}]})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "version_conflict"

    # results are invisible to guardian/student before publication
    g = login("parent@school-a.example", mfa=False)
    stu = login("student@school-a.example", mfa=False)
    child = _children(owner_db, "parent@school-a.example")[0]
    assert child == roster[0]
    assert sid not in _session_ids(g, child) and sid not in _session_ids(stu, child)
    # V4-09.03.05: saving (draft) marks notifies nobody
    notified = "SELECT count(*) FROM outbox_event WHERE topic='exams.results_published' AND payload->>'session_id'=:s"
    assert _one(owner_db, notified, s=sid) == 0
    assert ex.post(f"{E}/sessions/{sid}/publish", json={}).json()["error"]["code"] == "not_approved"
    ex.post(f"{E}/sessions/{sid}/advance")  # -> moderation
    assert t.post(f"{E}/sessions/{sid}/approve").status_code == 403
    assert ex.post(f"{E}/sessions/{sid}/approve").json()["status"] == "approved"
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    pub = ex.post(f"{E}/sessions/{sid}/publish", json={"publish_at": future}).json()
    assert pub["status"] == "published" and pub["results"] == len(roster)
    owner_db.rollback()
    assert _one(owner_db, notified, s=sid) == 1  # one publication event; guardians are notified from it at publish_at
    # scheduled: still hidden from guardian/student; staff can preview
    assert sid not in _session_ids(g, child) and sid not in _session_ids(stu, child)
    p = login("principal@school-a.example")
    assert sid in _session_ids(p, child)
    owner_db.execute(text("UPDATE exam_session SET publish_at = now() - interval '1 minute' WHERE id=:s"), {"s": sid})
    owner_db.commit()
    mine = _session_ids(g, child)[sid]
    assert mine["rank"] == 1 and mine["version_no"] == 1
    sib = _session_ids(g, roster[1])[sid]
    assert sib["rank"] == 1  # tie shares rank
    third = _session_ids(p, roster[2])[sid]
    assert third["rank"] == 3  # competition ranking skips
    absent = _session_ids(p, roster[7])[sid]
    assert absent["subjects"]["ENG8"]["status"] == "absent" and "ENG8" in absent["backlogs"]
    # guardian cannot read another family's results
    other = _children(owner_db, "parent2@school-a.example")[0]
    assert g.get(f"{E}/students/{other}/results").status_code == 404
    # math: 80/100 -> A2 (9 points) in both subjects -> mean points 9.00
    assert mine["sgpa"] == "9.00" and mine["subjects"]["MATH8"]["grade"] == "A2"
    # V4-09.03.02: the family sees how the numbers were produced
    math = mine["subjects"]["MATH8"]
    assert sum(r["counted"] for r in math["inputs"]) == math["total"] and sum(r["max"] for r in math["inputs"]) == math["max"]
    assert all({"component", "entered", "moderation", "counted", "max"} <= set(r) for r in math["inputs"])
    calc = mine["calculation"]
    assert calc["rules_version"] and calc["rounding"] == "ROUND_HALF_UP 2dp" and calc["ranking"].startswith("competition")
    assert calc["pass_pct"] is not None
    assert [r["code"] for r in absent["subjects"]["ENG8"]["inputs"]].count("AB") >= 1


def test_revaluation_creates_new_result_version_and_append_only(login, owner_db):
    stu_id = str(_one(owner_db, "SELECT s.id FROM student s JOIN app_user u ON u.id=s.user_id WHERE u.email='student@college-c.example'"))
    sid = str(_one(owner_db, "SELECT id FROM exam_session WHERE tenant_id=:t AND name='Semester 3 (2026)'", t=_tid(owner_db, "college-c")))
    cs201 = _subject(owner_db, "college-c", "CS201")
    st = login("student@college-c.example", mfa=False)
    before = _session_ids(st, stu_id)[sid]
    assert before["version_no"] == 1
    r = st.post(f"{E}/sessions/{sid}/students/{stu_id}/revaluation", json={"subject_id": cs201})
    assert r.status_code == 201, r.text
    assert r.json()["fee_minor"] == 50000
    fee = _one(owner_db, "SELECT payload FROM outbox_event WHERE topic='exams.revaluation_fee_due' AND dedupe_key=:k",
               k=f"reval_fee:{r.json()['id']}")
    assert fee["fee_head_code"] == "REVAL"
    assert st.post(f"{E}/sessions/{sid}/students/{stu_id}/revaluation", json={"subject_id": cs201}).status_code == 409
    ex = login("exams@college-c.example")
    d = ex.post(f"{E}/revaluations/{r.json()['id']}/decide",
                json={"outcome": "amended", "new_marks": {"external": 60, "internal": 40}, "reason": "Totalling error found"})
    assert d.status_code == 200 and d.json()["result_version"] == 2, d.text
    after = _session_ids(st, stu_id)[sid]
    assert after["version_no"] == 2 and after["subjects"]["CS201"]["total"] == 100 and after["subjects"]["CS201"]["grade"] == "A1"
    n = _one(owner_db, "SELECT count(*) FROM exam_result_version WHERE session_id=:s AND student_id=:t", s=sid, t=stu_id)
    assert n == 2
    with pytest.raises(Exception):
        owner_db.execute(text("UPDATE exam_result_version SET reason='tamper' WHERE session_id=:s"), {"s": sid})
        owner_db.flush()
    owner_db.rollback()
    tr = st.get(f"{E}/students/{stu_id}/transcript").json()
    assert tr["sessions"][0]["version_no"] == 2 and Decimal(tr["cgpa"]) > 0
    ga = ex.get(f"{E}/students/{stu_id}/graduation-audit").json()
    assert ga["program"] == "BSC-CS" and ga["credits_required"] == 120 and ga["eligible"] is False and ga["shortfall"] > 0


def test_vault_author_reviewer_separation_and_access_log(login, owner_db):
    cs201 = _subject(owner_db, "college-c", "CS201")
    t = login("teacher@college-c.example")
    q = t.post(f"{E}/vault/questions", json={"subject_id": cs201, "topic": "Stacks", "marks": 5,
                                             "body": "Explain stack overflow with an example.", "answer_key": "LIFO..."}).json()["id"]
    raw = _one(owner_db, "SELECT body_enc FROM vault_question WHERE id=:q", q=q)
    assert "stack overflow" not in raw  # encrypted at rest
    t2 = login("teacher2@college-c.example", mfa=False)
    r = t2.get(f"{E}/vault/questions/{q}")
    assert r.status_code == 403 and r.json()["error"]["code"] == "vault_denied"
    ex = login("exams@college-c.example")
    assert ex.post(f"{E}/vault/questions/{q}/review", json={"approve": True}).json()["status"] == "reviewed"
    log = ex.get(f"{E}/vault/access-log").json()
    assert any(x["object_id"] == q and x["outcome"] == "denied" for x in log)
    eq = ex.post(f"{E}/vault/questions", json={"subject_id": cs201, "topic": "Queues", "marks": 5, "body": "Define a queue."}).json()["id"]
    r = ex.post(f"{E}/vault/questions/{eq}/review", json={"approve": True})
    assert r.status_code == 403 and r.json()["error"]["code"] == "separation_of_duties"


def test_obe_attainment_matches_stored_formula(login, owner_db):
    tid = _tid(owner_db, "college-c")
    sid = str(_one(owner_db, "SELECT id FROM exam_session WHERE tenant_id=:t AND name='Semester 3 (2026)'", t=tid))
    cs201 = _subject(owner_db, "college-c", "CS201")
    hod = login("principal@college-c.example")
    outs = {o["code"]: o["id"] for o in hod.get("/api/v1/obe/outcomes").json()}
    co, po = outs["CS201-CO1"], outs["PO1"]
    assert hod.post("/api/v1/obe/mappings", json={"co_id": co, "component": "external"}).status_code == 201
    assert hod.post("/api/v1/obe/mappings", json={"co_id": co, "po_id": po, "weight": 3}).status_code == 201
    assert hod.post("/api/v1/obe/mappings", json={"co_id": co}).status_code == 422
    r = hod.post("/api/v1/obe/attainment", json={"subject_id": cs201, "session_id": sid, "threshold_pct": 60,
                                                  "indirect": {"CS201-CO1": 2}})
    assert r.status_code == 201, r.text
    res = r.json()
    # independent recomputation from stored marks (formula obe-v1)
    marks = owner_db.execute(text("SELECT marks + moderation_delta FROM exam_mark_entry WHERE session_id=:s AND subject_id=:u "
                                  "AND component='external'"), {"s": sid, "u": cs201}).scalars().all()
    achieved = sum(1 for m in marks if Decimal(m * 100) / 60 >= 60)
    pct = (Decimal(achieved * 100) / len(marks)).quantize(Decimal("0.01"))
    level = 3 if pct >= 70 else 2 if pct >= 60 else 1 if pct >= 50 else 0
    final = (Decimal("0.8") * level + Decimal("0.2") * 2).quantize(Decimal("0.01"))
    c = res["co"]["CS201-CO1"]
    assert c["achieved"] == achieved and c["pct"] == str(pct) and c["level"] == level and c["final"] == str(final)
    assert res["po"]["PO1"] == str(final) and res["formula"] == "obe-v1" and "0.8*direct" in res["formula_text"]
    assert hod.post(f"/api/v1/obe/attainment/{res['id']}/approve").status_code == 403
    o = login("owner@college-c.example")
    assert o.post(f"/api/v1/obe/attainment/{res['id']}/approve").json()["status"] == "approved"


def _set_feature(login, slug, key, mode):
    p = login("operator@manima.example", portal="platform")
    t = next(x for x in p.get("/api/v1/platform/tenants").json() if x["slug"] == slug)
    pv = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                json={"changes": [{"feature_key": key, "mode": mode}], "expected_version": t["config_version"]}).json()
    r = p.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": "W2 regulatory export test"})
    if r.json().get("status") == "pending_approval":
        r = login("approver@manima.example", portal="platform").post(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}/approve")
    assert r.json()["status"] == "committed", r.text


def test_regulatory_export_missing_fields_lineage_no_submission(login, owner_db):
    o = login("owner@college-c.example")
    r = o.post("/api/v1/regulatory/templates", json={"scheme": "AISHE", "mapping": [{"field": "x", "source": "student.first_name"}]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"
    _set_feature(login, "college-c", "integration.gov", "on")
    try:
        o = login("owner@college-c.example")
        bad = o.post("/api/v1/regulatory/templates", json={"scheme": "AISHE", "mapping": [{"field": "x", "source": "student.password"}]})
        assert bad.status_code == 422
        t = o.post("/api/v1/regulatory/templates", json={"scheme": "AISHE", "mapping": [
            {"field": "admission_no", "source": "student.admission_no", "required": True},
            {"field": "name", "source": "student.first_name", "required": True},
            {"field": "apaar_id", "source": "external_id.APAAR", "required": True}]}).json()
        ex = o.post("/api/v1/regulatory/exports", json={"template_id": t["id"]})
        assert ex.status_code == 201, ex.text
        body = ex.json()
        assert body["rows"] >= 16 and body["status"] == "generated" and "no direct submission" in body["submission"]
        assert {m["field"] for m in body["missing"]} == {"apaar_id"} and len(body["missing"]) == body["rows"]
        assert body["lineage"]["fields"]["apaar_id"] == {"source": "external_id.APAAR", "required": True}
        dl = o.get(f"/api/v1/regulatory/exports/{body['id']}/download")
        assert dl.status_code == 200 and dl.json()["url"]
        teacher = login("teacher@college-c.example")
        assert teacher.post("/api/v1/regulatory/exports", json={"template_id": t["id"]}).status_code == 403
    finally:
        _set_feature(login, "college-c", "integration.gov", "inherit")
