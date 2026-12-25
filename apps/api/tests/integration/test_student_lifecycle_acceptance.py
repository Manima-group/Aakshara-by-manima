"""Student lifecycle acceptance (V4-07.05.04): a college student with failed subjects moves to the next semester
carrying the backlog (not silently promoted clean, not held back), a withdrawn student is not carried, and a child
with two guardians is visible to both, each with their own rights (one may pay, the other may only view).
Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import text

from .test_w2_academic_ops import A, _tid


def test_college_backlog_carries_to_next_semester_and_withdrawn_is_not_carried(login, owner_db):
    from aakshara.modules.academics.models import AcademicYear, Enrollment, Program, Section
    from aakshara.modules.exams.models import ExamSession, ResultVersion
    from aakshara.modules.students.models import Student

    tid = _tid(owner_db, "college-c")
    campus = owner_db.execute(text("SELECT id FROM campus WHERE tenant_id=:t AND code='MAIN'"), {"t": tid}).scalar()
    prog = owner_db.query(Program).filter(Program.tenant_id == tid, Program.semesters >= 5).first()
    scheme = owner_db.execute(text("SELECT id FROM exam_scheme_version WHERE tenant_id=:t LIMIT 1"), {"t": tid}).scalar()
    fy = AcademicYear(tenant_id=tid, code="2036-37", start_date=date(2036, 6, 1), end_date=date(2037, 3, 31), status="closing")
    ty = AcademicYear(tenant_id=tid, code="2037-38", start_date=date(2037, 6, 1), end_date=date(2038, 3, 31), status="draft")
    owner_db.add_all([fy, ty])
    owner_db.flush()
    sec = Section(tenant_id=tid, academic_year_id=fy.id, campus_id=campus, program_id=prog.id, semester=3,
                  name=f"{prog.code} Sem 3-Q", capacity=10)
    owner_db.add(sec)
    owner_db.flush()
    studs = []
    for i in range(3):
        st = Student(tenant_id=tid, campus_id=campus, admission_no=f"GDC-LIFE-{i}", first_name=f"Life{i}", last_name="Test",
                     status="withdrawn" if i == 2 else "active")
        owner_db.add(st)
        owner_db.flush()
        owner_db.add(Enrollment(tenant_id=tid, student_id=st.id, academic_year_id=fy.id, section_id=sec.id,
                                status="withdrawn" if i == 2 else "active"))
        studs.append(st)
    es = ExamSession(tenant_id=tid, academic_year_id=fy.id, name="Sem 3 end exams (life test)", scheme_version_id=scheme,
                     section_ids=[str(sec.id)], status="published")
    owner_db.add(es)
    owner_db.flush()
    owner_db.add(ResultVersion(tenant_id=tid, session_id=es.id, student_id=studs[1].id, version_no=1,
                               data={"backlogs": ["DS301", "MA302"], "sgpa": "4.10"}))
    owner_db.add(ResultVersion(tenant_id=tid, session_id=es.id, student_id=studs[0].id, version_no=1,
                               data={"backlogs": [], "sgpa": "8.20"}))
    owner_db.commit()
    ids = [str(s.id) for s in studs]

    p = login("principal@college-c.example")
    run = p.post(f"{A}/rollover/preview", json={"from_year_id": str(fy.id), "to_year_id": str(ty.id)})
    assert run.status_code in (200, 201), run.text
    run = run.json()
    rows = {r["student_id"]: r for r in run["rows"]}
    assert rows[ids[0]]["outcome"] == "promoted" and rows[ids[1]]["outcome"] == "backlog"
    assert rows[ids[2]]["outcome"] == "withdrawn" and rows[ids[2]]["target_section_id"] is None
    nxt = rows[ids[0]]["target_section_id"]
    assert rows[ids[1]]["target_section_id"] == nxt  # moves on with the cohort, carrying the backlog
    name = owner_db.execute(text("SELECT name, semester FROM section WHERE id = :s"), {"s": nxt}).one()
    assert name.semester == 5 and "Sem 5" in name.name
    login("owner@college-c.example").post(f"{A}/rollover/{run['id']}/approve")
    ex = p.post(f"{A}/rollover/{run['id']}/execute")
    assert ex.status_code == 200, ex.text
    new = dict(owner_db.execute(text("SELECT student_id::text, section_id::text FROM enrollment WHERE academic_year_id = :y"),
                                {"y": ty.id}).all())
    assert new.get(ids[0]) == nxt and new.get(ids[1]) == nxt and ids[2] not in new
    # the failed subjects stay on record for the supplementary exam
    kept = owner_db.execute(text("SELECT data FROM exam_result_version WHERE student_id = :s"), {"s": ids[1]}).scalar()
    assert kept["backlogs"] == ["DS301", "MA302"]


def test_two_guardians_both_see_the_child_with_their_own_rights(login, app, owner_db):
    g1 = login("parent@school-a.example")
    child = g1.get("/api/v1/finance/guardian/fee-summary").json()["students"][0]["student_id"]
    owner = login("owner@school-a.example")
    email = f"second.guardian.{uuid.uuid4().hex[:6]}@example.org"
    r = owner.post(f"/api/v1/students/{child}/guardians", json={"full_name": "Second Guardian (synthetic)", "email": email,
                                                               "relationship": "mother", "can_pay": False, "is_primary": False})
    assert r.status_code == 201, r.text
    gid = r.json()["guardian_id"]
    url = owner.post(f"/api/v1/students/{child}/guardians/{gid}/invite").json()["activation_url"]
    c = TestClient(app)
    ok = c.post("/api/v1/auth/activate", json={"tenant_slug": "school-a", "token": url.split("token=")[1],
                                                "new_password": "Guardian@2026y"})
    assert ok.status_code == 200, ok.text
    lr = c.post("/api/v1/auth/login", json={"email": email, "password": "Guardian@2026y", "portal": "institution",
                                             "tenant_slug": "school-a"})
    assert lr.status_code == 200, lr.text
    from tests.conftest import Session

    g2 = Session(c, lr.json()["csrf_token"])
    mine = g2.get("/api/v1/finance/guardian/fee-summary").json()["students"]
    assert [m["student_id"] for m in mine] == [child]  # only this child, not the first guardian's other children
    assert mine[0]["can_pay"] is False
    first = {m["student_id"]: m for m in g1.get("/api/v1/finance/guardian/fee-summary").json()["students"]}
    assert child in first and first[child]["can_pay"] is True
    gl = owner.get(f"/api/v1/students/{child}/guardians").json()
    assert len(gl) >= 2 and any(x["id"] == gid and x["verified"] is True for x in gl)
