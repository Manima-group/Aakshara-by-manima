"""Default role boundaries (V4-30.05 to V4-30.15): each role's explicit restriction, checked through the API."""
from __future__ import annotations

import csv
from pathlib import Path

from aakshara.registry.permissions import PERMISSIONS, PLATFORM_ROLES, TENANT_ROLES, permissions_for

MATRIX = Path(__file__).resolve().parents[4] / "docs" / "reference" / "permissions.csv"


def test_generated_permission_matrix_matches_registry():
    rows = list(csv.reader(MATRIX.open()))
    header, body = rows[0], {r[0]: r for r in rows[1:]}
    assert set(header[1:]) == set(TENANT_ROLES) | set(PLATFORM_ROLES)
    assert set(PERMISSIONS) <= set(body)
    for role in header[1:]:
        col = header.index(role)
        granted = {p for p in PERMISSIONS if body[p][col].strip()}
        assert granted == set(permissions_for([role])) & set(PERMISSIONS), role


def test_auditor_is_read_only(login):
    perms = permissions_for(["auditor"])
    assert all(p.endswith(".read") or p == "audit.event.export" for p in perms), sorted(
        p for p in perms if not p.endswith(".read"))
    a = login("auditor@school-a.example")
    assert a.get("/api/v1/finance/dues").status_code == 200
    assert a.post("/api/v1/institution/campuses", json={"code": "AUD", "name": "Auditor campus"}).status_code == 403
    assert a.post("/api/v1/finance/fee-heads", json={"code": "AUDX", "name": "x", "ledger_account": "4000"}).status_code == 403


def test_hr_payroll_and_placement_have_no_student_finance(login):
    for email, mfa in (("hr@school-a.example", True), ("payroll@school-a.example", True), ("placements@school-a.example", False)):
        s = login(email, mfa=mfa)
        for url in ("/api/v1/finance/dues", "/api/v1/finance/payments"):
            r = s.get(url)
            assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied", (email, url)
    assert login("payroll@school-a.example").get("/api/v1/people/payroll-runs").status_code == 200


def test_accountant_has_no_payroll_or_role_administration(login):
    acc = login("accounts@school-a.example")
    assert acc.get("/api/v1/finance/dues").status_code == 200
    assert acc.get("/api/v1/people/payroll-runs").status_code == 403
    assert acc.get("/api/v1/institution/members").status_code == 403


def test_principal_cannot_delegate_roles_or_extend_plan(login):
    owner = login("owner@school-a.example")
    members = owner.get("/api/v1/institution/members").json()
    target = next(m for m in members if "faculty" in (m.get("roles") or []))
    pr = login("principal@school-a.example")
    r = pr.put(f"/api/v1/institution/members/{target['id']}/roles", json={"roles": ["institution_owner"]})
    assert r.status_code == 403
    r = pr.post("/api/v1/institution/entitlement-requests", json={"feature_key": "campus.gps", "mode": "on", "reason": "principal asks"})
    assert r.status_code == 403
    # The owner may delegate roles, but cannot grant itself a feature: it can only request one.
    req = owner.post("/api/v1/institution/entitlement-requests", json={"feature_key": "campus.gps", "mode": "on", "reason": "owner asks"})
    assert req.status_code == 202 and req.json()["status"] == "pending_approval"
    assert owner.get("/api/v1/me/capabilities").json()["features"]["campus.gps"]["state"] != "enabled"


def test_operational_staff_get_minimal_data(login):
    for email in ("transport@school-a.example", "gate@school-a.example", "library@school-a.example"):
        s = login(email, mfa=False) if email.startswith(("gate", "library")) else login(email)
        for url in ("/api/v1/finance/dues", "/api/v1/people/employees", "/api/v1/institution/members"):
            assert s.get(url).status_code == 403, (email, url)
