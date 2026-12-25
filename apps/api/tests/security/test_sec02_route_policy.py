"""SEC-02: every route declares an access policy; public/webhook routes are an approved allowlist."""
from aakshara.core.access import route_policy
from aakshara.main import assert_route_policies, iter_routes

APPROVED_PUBLIC = {
    "/health/live", "/health/ready", "/api/v1/auth/login", "/api/v1/auth/password/forgot", "/api/v1/auth/password/reset", "/api/v1/auth/activate",
    "/api/v1/public/demo-enquiries", "/api/v1/files/blob", "/api/v1/public/sites/{slug}",
    "/api/v1/public/applications", "/api/v1/public/applications/{token}", "/api/v1/verify/{token}",
    "/api/v1/public/forms/{slug}/{form_key}", "/api/v1/public/forms/{slug}/{form_key}/submissions",
}
APPROVED_WEBHOOKS = {"/api/v1/webhooks/payments/{provider}/{account_ref}", "/api/v1/webhooks/saas-billing/{provider}",
                     "/api/v1/webhooks/messaging/{provider}/{account_ref}",
                     "/api/v1/webhooks/attendance-devices"}


def test_all_routes_have_policy(app):
    assert assert_route_policies(app) == []


def test_public_routes_are_explicitly_approved(app):
    public, hooks = set(), set()
    n = 0
    for r in iter_routes(app.routes):
        n += 1
        pol = route_policy(r) if hasattr(r, "dependant") else None
        if pol and pol["kind"] == "public":
            public.add(r.path)
        if pol and pol["kind"] == "webhook":
            hooks.add(r.path)
    assert n > 50, "route walker must see nested routers"
    assert public <= APPROVED_PUBLIC, public - APPROVED_PUBLIC
    assert hooks <= APPROVED_WEBHOOKS, hooks - APPROVED_WEBHOOKS


def test_unauthenticated_requests_denied(app):
    from fastapi.testclient import TestClient

    c = TestClient(app)
    for path in ("/api/v1/me", "/api/v1/institution/campuses", "/api/v1/platform/tenants", "/api/v1/institution/members"):
        r = c.get(path)
        assert r.status_code == 401, (path, r.status_code)
        assert r.json()["error"]["code"] == "unauthenticated"
