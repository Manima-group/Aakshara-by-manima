"""SEC-04 rate limits, SEC-10 safe errors, SEC-14 admin protection + MFA, CSRF, sessions."""
from fastapi.testclient import TestClient

from tests.conftest import PASSWORD


def test_login_generic_error_and_account_rate_limit(app):
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    r2 = c.post("/api/v1/auth/login", json={"email": "owner@school-b.example", "password": "wrong-password"})
    assert r.status_code == r2.status_code == 401
    assert r.json()["error"]["message"] == r2.json()["error"]["message"]
    codes = [c.post("/api/v1/auth/login", json={"email": "cashier@school-b.example", "password": "bad-password!"}).status_code
             for _ in range(10)]
    assert 429 in codes
    assert "request_id" in r.json()["error"]


def test_password_reset_rate_limited(app):
    c = TestClient(app)
    codes = [c.post("/api/v1/auth/password/forgot", json={"email": "owner@school-a.example"}).status_code for _ in range(6)]
    assert codes[0] == 202 and 429 in codes


def test_mfa_required_for_privileged_and_platform(app, login):
    s = login("owner@school-a.example", mfa=False)
    r = s.get("/api/v1/institution/members")
    assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_required"
    p = login("owner@manima.example", portal="platform", mfa=False)
    assert p.get("/api/v1/platform/tenants").json()["error"]["code"] == "mfa_required"


def test_tenant_user_cannot_use_platform_api_and_vice_versa(login):
    s = login("owner@school-a.example")
    r = s.get("/api/v1/platform/tenants")
    assert r.status_code == 403 and r.json()["error"]["code"] == "platform_required"
    p = login("owner@manima.example", portal="platform")
    assert p.get("/api/v1/institution/campuses").json()["error"]["code"] == "membership_required"


def test_role_without_permission_denied(login):
    s = login("cashier@school-a.example")
    r = s.get("/api/v1/institution/members")
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"


def test_platform_role_separation(login):
    b = login("billing@manima.example", portal="platform")
    r = b.post("/api/v1/platform/emergency-blocks", json={"feature_key": "campus.gps", "reason": "billing tries"})
    assert r.status_code == 403


def test_csrf_enforced_for_cookie_sessions(login):
    s = login("owner@school-a.example")
    r = s.c.post("/api/v1/institution/campuses", json={"code": "CSRF", "name": "No token"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"


def test_logout_revokes_session(login):
    s = login("principal@school-a.example")
    assert s.get("/api/v1/me").status_code == 200
    s.post("/api/v1/auth/logout")
    assert s.get("/api/v1/me").status_code == 401


def test_bearer_token_for_mobile(app):
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": "teacher@school-a.example", "password": PASSWORD, "client": "mobile"})
    tok = r.json()["token"]
    c2 = TestClient(app)
    assert c2.get("/api/v1/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200


def test_validation_error_shape_has_no_internals(app):
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": "not-an-email", "password": "x"})
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "validation_failed" and body["details"][0]["field"] == "email"
    assert "Traceback" not in r.text and "psycopg" not in r.text
