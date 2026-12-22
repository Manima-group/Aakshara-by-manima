"""API contract (V4-29.01, A-11.01) and platform role boundaries (V4-30.03/04, V4-30.14)."""
from __future__ import annotations

import uuid

from sqlalchemy import text

LEAK_MARKERS = ("Traceback", "sqlalchemy", "psycopg", "duplicate key", "violates", "uq_", "pk_", "SELECT ", "File \"")


def _no_leak(r):
    body = r.text
    assert not any(m in body for m in LEAK_MARKERS), body


def test_every_route_is_versioned_and_documented(app):
    from aakshara.main import iter_routes

    paths = {r.path for r in iter_routes(app.routes) if getattr(r, "methods", None)}
    # Only probes and the non-production docs live outside /api/v1 (docs/openapi are off in production, see main.py).
    infra = {"/health/live", "/health/ready", "/docs", "/docs/oauth2-redirect", "/openapi.json"}
    unversioned = sorted(p for p in paths if not p.startswith("/api/v1/") and p not in infra)
    assert unversioned == [], unversioned
    spec = app.openapi()
    documented = set(spec["paths"])
    missing = sorted(p for p in paths if p.startswith("/api/v1/") and p not in documented)
    assert missing == [], missing


def test_request_id_echo_and_field_level_validation_errors(login):
    s = login("owner@school-a.example")
    rid = "contract-" + uuid.uuid4().hex[:12]
    r = s.c.post("/api/v1/institution/campuses", json={"code": "X"},
                 headers={"X-Request-ID": rid, "X-CSRF-Token": s.csrf})
    assert r.status_code == 422 and r.headers["X-Request-ID"] == rid
    err = r.json()["error"]
    assert err["code"] == "validation_failed" and err["request_id"] == rid
    assert "name" in {d["field"] for d in err["details"]}
    _no_leak(r)
    # A malformed request id is replaced, never reflected.
    bad = s.get("/api/v1/me", headers={"X-Request-ID": "<script>alert(1)</script>"})
    assert bad.headers["X-Request-ID"] != "<script>alert(1)</script>" and len(bad.headers["X-Request-ID"]) == 32


def test_database_errors_are_mapped_without_internals(login):
    s = login("owner@school-a.example")
    code = "C" + uuid.uuid4().hex[:6].upper()
    assert s.post("/api/v1/institution/campuses", json={"code": code, "name": "Contract campus"}).status_code == 201
    dup = s.post("/api/v1/institution/campuses", json={"code": code, "name": "Again"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] in ("conflict", "campus_code_taken")
    _no_leak(dup)
    # Unknown foreign reference: 4xx with a plain message, not a raw FK error.
    r = s.post("/api/v1/academics/sections", json={"name": "Z", "grade_id": str(uuid.uuid4()), "academic_year_id": str(uuid.uuid4())})
    assert 400 <= r.status_code < 500
    _no_leak(r)


def test_tenant_is_derived_from_membership_not_headers_or_query(login, owner_db):
    a = str(owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-a'")).scalar())
    b = str(owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-b'")).scalar())
    s = login("principal@school-a.example")
    r = s.get("/api/v1/students", params={"tenant_id": b, "limit": 200},
              headers={"X-Tenant-Id": b, "X-Tenant": "school-b", "X-Campus-Id": str(uuid.uuid4())})
    assert r.status_code == 200
    ids = [i["id"] for i in r.json()["items"]]
    assert ids
    owners = set(owner_db.execute(text("SELECT DISTINCT CAST(tenant_id AS text) FROM student WHERE CAST(id AS text) = ANY(:ids)"),
                                  {"ids": ids}).scalars())
    assert owners == {a}


def test_cursor_pagination_is_stable_complete_and_bounded(login):
    s = login("principal@school-a.example")
    full = s.get("/api/v1/students", params={"limit": 200, "sort": "admission_no"}).json()
    seen, cursor, pages = [], None, 0
    while True:
        params = {"limit": 3, "sort": "admission_no", **({"cursor": cursor} if cursor else {})}
        page = s.get("/api/v1/students", params=params).json()
        seen += [i["id"] for i in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if not cursor or pages > 200:
            break
    assert seen == [i["id"] for i in full["items"]] and len(seen) == len(set(seen)) == full["total"]
    assert s.get("/api/v1/students", params={"cursor": "!!not-a-cursor"}).json()["error"]["code"] == "invalid_cursor"
    assert s.get("/api/v1/students", params={"sort": "date_of_birth"}).json()["error"]["code"] == "sort_not_allowed"
    big = s.get("/api/v1/students", params={"limit": 100000}).json()
    assert len(big["items"]) <= 200


def test_platform_staff_have_scoped_roles_and_no_routine_student_access(login, owner_db):
    tid = str(owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-a'")).scalar())
    for email in ("owner@manima.example", "billing@manima.example", "support@manima.example", "auditor@manima.example"):
        p = login(email, portal="platform")
        r = p.get("/api/v1/students")
        assert r.status_code == 403 and r.json()["error"]["code"] == "membership_required", email
    bill = login("billing@manima.example", portal="platform")
    assert bill.get("/api/v1/platform/billing/invoices").status_code == 200
    assert bill.get(f"/api/v1/platform/tenants/{tid}/entitlements").status_code == 403
    assert bill.post("/api/v1/platform/emergency-blocks", json={"feature_key": "campus.gps", "reason": "billing"}).status_code == 403
    sup = login("support@manima.example", portal="platform")
    assert sup.get("/api/v1/platform/billing/invoices").status_code == 403
    aud = login("auditor@manima.example", portal="platform")
    assert aud.get("/api/v1/platform/audit-events").status_code == 200
    assert aud.post(f"/api/v1/platform/tenants/{tid}/invoices").status_code == 403
    assert aud.post(f"/api/v1/platform/tenants/{tid}/lifecycle", json={"lifecycle": "active", "reason": "auditor"}).status_code == 403
