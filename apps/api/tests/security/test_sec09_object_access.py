"""SEC-09 object-level authorisation: guardians see only linked students; faculty only assigned classes;
cross-tenant ids return 404; restricted fields masked."""


def _ids(s):
    return [x["id"] for x in s.get("/api/v1/students/mine").json()]


def test_guardian_sees_only_linked_children(login):
    p1 = login("parent@school-a.example")
    p2 = login("parent2@school-a.example")
    mine1, mine2 = _ids(p1), _ids(p2)
    assert len(mine1) == 2 and len(mine2) == 1 and not set(mine1) & set(mine2)
    assert p1.get(f"/api/v1/students/{mine1[0]}").status_code == 200
    r = p1.get(f"/api/v1/students/{mine2[0]}")
    assert r.status_code == 404 and "student" not in r.text.lower().replace("student not found", "")
    lst = p1.get("/api/v1/students").json()
    assert {x["id"] for x in lst["items"]} == set(mine1)


def test_cross_tenant_id_is_404(login):
    a = login("principal@school-a.example")
    b_parent = login("parent@school-b.example")
    b_child = _ids(b_parent)[0]
    assert a.get(f"/api/v1/students/{b_child}").status_code == 404


def test_faculty_limited_to_assigned_sections(login):
    t = login("teacher2@school-a.example", mfa=False)
    principal = login("principal@school-a.example")
    all_ids = {x["id"] for x in principal.get("/api/v1/students", params={"limit": 200}).json()["items"]}
    mine = {x["id"] for x in t.get("/api/v1/students", params={"limit": 200}).json()["items"]}
    assert 0 < len(mine) < len(all_ids)
    outside = next(iter(all_ids - mine))
    assert t.get(f"/api/v1/students/{outside}").status_code == 404


def test_restricted_fields_masked_for_cashier(login):
    c = login("cashier@school-a.example")
    sid = c.get("/api/v1/students", params={"limit": 1}).json()["items"][0]["id"]
    d = c.get(f"/api/v1/students/{sid}").json()
    assert d["date_of_birth"] == "[restricted]"


def test_adult_student_privacy_blocks_guardian_when_none(login):
    stu = login("student@college-c.example", mfa=False)
    parent = login("parent@college-c.example")
    me = _ids(stu)[0]
    assert me in _ids(parent)
    principal = login("principal@college-c.example")
    v = principal.get(f"/api/v1/students/{me}").json()["version"]
    r = principal.c.patch(f"/api/v1/students/{me}", json={"version": v, "guardian_visibility": "none"},
                          headers={"X-CSRF-Token": principal.csrf})
    assert r.status_code == 200, r.text
    assert me not in _ids(parent)
    principal.c.patch(f"/api/v1/students/{me}", json={"version": v + 1, "guardian_visibility": "summary"},
                      headers={"X-CSRF-Token": principal.csrf})


def test_stale_version_conflict(login):
    p = login("principal@school-a.example")
    sid = p.get("/api/v1/students", params={"limit": 1}).json()["items"][0]["id"]
    r = p.c.patch(f"/api/v1/students/{sid}", json={"version": 999, "house": "Blue"}, headers={"X-CSRF-Token": p.csrf})
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_version"


def test_invalid_sort_field_rejected(login):
    p = login("principal@school-a.example")
    r = p.get("/api/v1/students", params={"sort": "password_hash"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "sort_not_allowed"
    r = p.get("/api/v1/students", params={"q": "'; DROP TABLE student; --"})
    assert r.status_code == 200 and r.json()["total"] == 0
