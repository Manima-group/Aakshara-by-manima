"""V4-14 Aakshara People: salary confidentiality, payroll versioning/exceptions/proration, outbox, exit."""
from sqlalchemy import select, text

from aakshara.core.models import OutboxEvent
from aakshara.modules.people.models import Employee, PayrollAccessLog

from .w4_support import add_member, tenant_id, user_id

C = "college-c"


def _emp(db, email):
    return str(db.scalar(select(Employee.id).where(Employee.user_id == user_id(db, email))))


def test_salary_is_confidential_and_access_logged(login, owner_db):
    other = _emp(owner_db, "teacher2@college-c.example")
    t = login("teacher@college-c.example")
    r = t.get(f"/api/v1/people/employees/{other}/salary")
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"
    assert t.get("/api/v1/people/employees").status_code == 403
    assert t.get(f"/api/v1/people/employees/{other}").status_code == 403
    pr = login("principal@college-c.example")
    assert pr.get(f"/api/v1/people/employees/{other}/salary").status_code == 403
    # own record through self-service only
    me = t.get("/api/v1/people/me")
    assert me.status_code == 200 and me.json()["employee_no"] == "GDC-E-002"
    p = login("payroll@college-c.example")
    r = p.get(f"/api/v1/people/employees/{other}/salary")
    assert r.status_code == 200 and r.json()[0]["components"][0]["code"] == "BASIC"
    assert owner_db.scalar(select(PayrollAccessLog.id).where(PayrollAccessLog.actor_user_id == user_id(owner_db, "payroll@college-c.example"),
                                                             PayrollAccessLog.resource == "salary_structure"))


def test_payroll_run_lifecycle(login, owner_db):
    hr = login("hr@college-c.example")
    p = login("payroll@college-c.example")
    # mid-cycle joiner (16 of 31 days) and an employee whose deductions exceed earnings
    mid = hr.post("/api/v1/people/employees", json={"employee_no": "GDC-T-MID", "full_name": "Mid Cycle Joiner",
                                                    "join_date": "2026-10-16"}).json()["id"]
    neg = hr.post("/api/v1/people/employees", json={"employee_no": "GDC-T-NEG", "full_name": "Negative Net",
                                                    "join_date": "2025-01-01"}).json()["id"]
    assert p.post(f"/api/v1/people/employees/{mid}/salary-structures", json={"effective_from": "2026-10-01", "components": [
        {"code": "BASIC", "name": "Basic", "kind": "earning", "amount_minor": 3_100_000}]}).status_code == 201
    assert p.post(f"/api/v1/people/employees/{neg}/salary-structures", json={"effective_from": "2026-01-01", "components": [
        {"code": "BASIC", "name": "Basic", "kind": "earning", "amount_minor": 100_000},
        {"code": "LOAN", "name": "Loan recovery", "kind": "deduction", "amount_minor": 500_000}]}).status_code == 201
    r = p.post("/api/v1/people/payroll-runs", json={"period": "2026-10"})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "draft"
    assert "statutory_rule_unverified:PF_EMPLOYEE" in run["warnings"]  # rules flagged as requiring verification
    dup = p.post("/api/v1/people/payroll-runs", json={"period": "2026-10"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "duplicate_payroll_run"
    detail = p.get(f"/api/v1/people/payroll-runs/{run['id']}").json()
    lines = {x["employee_id"]: x for x in detail["lines"]}
    assert lines[mid]["paid_days"] == 16 and lines[mid]["period_days"] == 31
    assert next(d for d in lines[mid]["detail"] if d["code"] == "BASIC")["amount_minor"] == 3_100_000 * 16 // 31
    assert lines[neg]["exception"] == "negative_net" and lines[neg]["net_minor"] < 0
    v = p.post(f"/api/v1/people/payroll-runs/{run['id']}/validate")
    assert v.status_code == 422 and v.json()["error"]["code"] == "unresolved_exceptions"
    assert p.post(f"/api/v1/people/payroll-runs/{run['id']}/lines/{lines[neg]['id']}/hold",
                  json={"held": True, "reason": "Recovery to be rescheduled"}).status_code == 200
    assert p.post(f"/api/v1/people/payroll-runs/{run['id']}/validate").json()["status"] == "validated"
    a = p.post(f"/api/v1/people/payroll-runs/{run['id']}/approve")
    assert a.status_code == 403 and a.json()["error"]["code"] == "self_approval_forbidden"
    assert p.post(f"/api/v1/people/payroll-runs/{run['id']}/lock").status_code == 409  # not approved yet
    o = login("owner@college-c.example")
    assert o.post(f"/api/v1/people/payroll-runs/{run['id']}/approve").json()["status"] == "approved"
    locked = o.post(f"/api/v1/people/payroll-runs/{run['id']}/lock").json()
    assert locked["status"] == "locked"
    # V4-14.02.05: generating the bank file is not payment; confirmation needs the export and a bank reference
    rid = run["id"]
    assert locked["payment_confirmed"] is False
    r = o.post(f"/api/v1/people/payroll-runs/{rid}/confirm-payment", json={"bank_reference": "UTR-PAY-1"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"
    assert o.get(f"/api/v1/people/payroll-runs/{rid}/bank-export").status_code == 200
    after = o.get(f"/api/v1/people/payroll-runs/{rid}").json()
    after = after.get("run", after)
    assert after["bank_export_generated"] is True and after["payment_confirmed"] is False
    assert o.post(f"/api/v1/people/payroll-runs/{rid}/confirm-payment", json={"bank_reference": "UTR-PAY-1"}).json() == {
        "payment_confirmed": True}
    assert p.post(f"/api/v1/people/payroll-runs/{run['id']}/lines/{lines[mid]['id']}/hold",
                  json={"held": True, "reason": "too late now"}).status_code == 409
    owner_db.expire_all()
    tid = tenant_id(owner_db, "college-c")
    topics = [e.topic for e in owner_db.scalars(select(OutboxEvent).where(OutboxEvent.tenant_id == tid))
              if run["id"] in str(e.payload)]
    assert "finance.payroll_posting_requested" in topics
    assert topics.count("documents.issue_requested") == len(detail["lines"]) - 1  # held line gets no payslip
    from tests.integration.test_w1_finance import _dispatch

    _dispatch(tid)
    owner_db.expire_all()
    slips = owner_db.execute(text("SELECT d.status, d.subject_type, d.snapshot FROM document_issue d JOIN payroll_line l "
                                  "ON d.source_key = 'payslip:' || l.id WHERE l.run_id = :r"), {"r": run["id"]}).all()
    assert len(slips) == len(detail["lines"]) - 1
    assert {(x.status, x.subject_type) for x in slips} == {("issued", "employee")}
    assert all(x.snapshot["subject"]["name"] and x.snapshot["data"]["period"] == "2026-10" for x in slips)
    # employee sees own locked payslip only
    t = login("teacher@college-c.example")
    slips = t.get("/api/v1/people/me/payslips").json()
    assert [s["period"] for s in slips] == ["2026-10"]


def test_exit_revokes_sessions(login, owner_db):
    uid = add_member(owner_db, C, "leaving.staff@college-c.example", "faculty")
    s = login("leaving.staff@college-c.example", mfa=False)
    assert s.get("/api/v1/me/capabilities").status_code == 200
    hr = login("hr@college-c.example")
    eid = hr.post("/api/v1/people/employees", json={"employee_no": "GDC-T-EXIT", "full_name": "Leaving Staff",
                                                    "join_date": "2024-06-01", "user_id": str(uid)}).json()["id"]
    r = hr.post(f"/api/v1/people/employees/{eid}/exit", json={"exit_date": "2026-12-31", "reason": "Resigned (synthetic)"})
    assert r.status_code == 200 and r.json()["sessions_revoked"] >= 1
    assert s.get("/api/v1/me/capabilities").status_code == 401
    assert hr.post(f"/api/v1/people/employees/{eid}/exit", json={"exit_date": "2026-12-31", "reason": "again"}).status_code == 409
    tasks = hr.get(f"/api/v1/people/employees/{eid}").json()["tasks"]
    assert any(t["kind"] == "offboarding" for t in tasks)


def test_expense_self_approval_blocked(login):
    hr = login("hr@college-c.example")
    c = hr.post("/api/v1/people/expenses", json={"category": "travel", "amount_minor": 120_000, "description": "Campus visit"})
    assert c.status_code == 201
    r = hr.post(f"/api/v1/people/expenses/{c.json()['id']}/decide", json={"approve": True, "reason": "self"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_forbidden"


def test_payroll_run_list_headers_only_and_permissioned(login):
    p = login("payroll@college-c.example")
    r = p.get("/api/v1/people/payroll-runs")
    assert r.status_code == 200
    for run in r.json():
        assert "lines" not in run and {"period", "status", "net_minor"} <= run.keys()
    assert login("teacher@college-c.example").get("/api/v1/people/payroll-runs").status_code == 403
    # people.payroll is history-protected: a tenant without it keeps read access to past runs (V4 history rule)
