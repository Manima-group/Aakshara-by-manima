"""Academic structure screen: sections need a grade/programme, duplicates get a clear message, teachers can be assigned."""


def _year(s):
    years = s.get("/api/v1/academics/years").json()
    return next(y for y in years if y["status"] == "active")["id"]


def test_school_section_validation_and_teacher_assignment(login):
    s = login("owner@school-a.example")
    year, campus = _year(s), s.get("/api/v1/institution/campuses").json()[0]["id"]
    st = s.get("/api/v1/academics/structure").json()
    grade = st["grades"][0]["id"]
    base = {"academic_year_id": year, "campus_id": campus, "name": "QA-Z", "capacity": 30}

    r = s.post("/api/v1/academics/sections", json=base)  # previously a 409 "conflicts with existing data"
    assert r.status_code == 422 and r.json()["error"]["code"] == "section_grade_or_program"
    r = s.post("/api/v1/academics/sections", json={**base, "grade_id": grade})
    assert r.status_code == 201, r.text
    sec = r.json()["id"]
    r = s.post("/api/v1/academics/sections", json={**base, "grade_id": grade})
    assert r.status_code == 409 and r.json()["error"]["code"] == "section_exists"

    members = s.get("/api/v1/institution/members").json()
    assert all(m["user_id"] for m in members)
    teacher = next(m for m in members if "faculty" in m["roles"] and m["status"] == "active")
    cashier = next(m for m in members if m["roles"] == ["cashier"])
    subject = next((x for x in st["subjects"] if x["grade_id"] == grade), None) or next(x for x in st["subjects"] if not x["grade_id"] and not x["program_id"])
    ta = {"academic_year_id": year, "section_id": sec, "subject_id": subject["id"], "user_id": teacher["user_id"], "periods_per_week": 5}
    r = s.post("/api/v1/academics/teaching-assignments", json={**ta, "user_id": cashier["user_id"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "teacher_role_required"
    assert s.post("/api/v1/academics/teaching-assignments", json=ta).status_code == 201
    r = s.post("/api/v1/academics/teaching-assignments", json=ta)
    assert r.status_code == 409 and r.json()["error"]["code"] == "assignment_exists"
    rows = s.get(f"/api/v1/academics/teaching-assignments?section_id={sec}").json()
    assert [(x["teacher"], x["periods_per_week"]) for x in rows] == [(teacher["name"], 5)]


def test_college_section_needs_programme_semester(login):
    s = login("owner@college-c.example")
    year, campus = _year(s), s.get("/api/v1/institution/campuses").json()[0]["id"]
    prog = s.get("/api/v1/academics/structure").json()["programs"][0]
    base = {"academic_year_id": year, "campus_id": campus, "name": "QA-C", "capacity": 60, "program_id": prog["id"]}
    r = s.post("/api/v1/academics/sections", json=base)
    assert r.status_code == 422 and r.json()["error"]["code"] == "section_semester"
    assert s.post("/api/v1/academics/sections", json={**base, "semester": 1}).status_code == 201
