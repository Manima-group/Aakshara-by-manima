"""SEC-07 CORS allowlist, SEC-08 HTTPS/HSTS, SEC-18 security headers."""
from fastapi.testclient import TestClient


def test_security_headers_present(app):
    r = TestClient(app).get("/health/live")
    h = r.headers
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-frame-options"] == "DENY"
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "x-request-id" in h


def test_cors_only_configured_origins(app):
    c = TestClient(app)
    ok = c.options("/api/v1/me", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert ok.headers.get("access-control-allow-credentials") == "true"
    bad = c.options("/api/v1/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_https_enforced_and_hsts_when_enabled(monkeypatch):
    from aakshara import config

    s = config.get_settings()
    monkeypatch.setattr(s, "https_only", True)
    from aakshara.main import create_app

    c = TestClient(create_app())
    r = c.get("/api/v1/me")
    assert r.status_code == 400 and r.json()["error"]["code"] == "https_required"
    r2 = c.get("/api/v1/me", headers={"X-Forwarded-Proto": "https"})
    assert r2.headers["strict-transport-security"].startswith("max-age=31536000")


def test_production_refuses_insecure_config(monkeypatch):
    import pytest

    from aakshara.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("AAKSHARA_ENV", "production")
    monkeypatch.setenv("AAKSHARA_HTTPS_ONLY", "false")
    with pytest.raises(RuntimeError):
        get_settings()
    get_settings.cache_clear()
    monkeypatch.setenv("AAKSHARA_ENV", "test")
    monkeypatch.delenv("AAKSHARA_HTTPS_ONLY")
    assert isinstance(get_settings(), Settings)
