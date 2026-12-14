"""V4-20/21/22 Aakshara Studio: Form Studio (public, CAPTCHA, idempotency, XSS, hidden-field escalation),
Custom Fields, Workflow engine (School A / School B leave), Automation, Report/Dashboard and Website Studio."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update


def _me(s):
    return s.get("/api/v1/me").json()["user"]["id"]


def _tid(owner_db, slug):
    from aakshara.modules.tenancy.models import Tenant

    return owner_db.scalar(select(Tenant.id).where(Tenant.slug == slug))


# ------------------------------------------------------------------ expression evaluator

@pytest.mark.parametrize("src", ["__import__('os')", "a.b", "x[0]", "f(1)", "lambda: 1", "(1).__class__", "_secret == 1",
                                 "[i for i in y]", "{'a': 1}"])
def test_expr_rejects_code(src):
    from aakshara.modules.studios import expr

    with pytest.raises(expr.ExprError):
        expr.evaluate(src, {})


def test_expr_typed_evaluation():
    from aakshara.modules.studios import expr

    assert expr.evaluate("days > 3 and kind in ['casual', 'sick']", {"days": 4, "kind": "sick"}) is True
    assert expr.evaluate("not wants_hostel", {"wants_hostel": False}) is True
    with pytest.raises(expr.ExprError):
        expr.evaluate("days > 'x'", {"days": 4})


# ------------------------------------------------------------------ Form Studio

SCHEMA = {"fields": [
    {"key": "student_name", "type": "text", "required": True, "label": {"en": "Student name", "te": "విద్యార్థి పేరు"}},
    {"key": "grade", "type": "dropdown", "options": ["C7", "C8"], "required": True, "label": {"en": "Class", "te": "తరగతి"}},
    {"key": "wants_hostel", "type": "checkbox", "label": {"en": "Needs hostel?"}},
    {"key": "hostel_type", "type": "dropdown", "options": ["ac", "non_ac"], "visible_if": "wants_hostel == True",
     "required": True, "label": {"en": "Hostel type"}},
    {"key": "parent_email", "type": "email", "label": {"en": "Parent email"}},
    {"key": "fee_waiver_pct", "type": "numeric", "audience": "staff", "label": {"en": "Fee waiver %"}},
]}


def _make_public_form(studio, key="enquiry"):
    f = studio.post("/api/v1/studio/forms", json={"key": key, "name": "Admission enquiry <b>2026</b>",
                                                  "purpose": "admission", "is_public": True})
    assert f.status_code == 201, f.text
    fid = f.json()["id"]
    v = studio.post(f"/api/v1/studio/forms/{fid}/versions", json={"schema": SCHEMA})
    assert v.status_code == 201, v.text
    assert studio.post(f"/api/v1/studio/forms/{fid}/versions/1/publish").json()["status"] == "published"
    return fid


def test_public_form_captcha_idempotency_xss_and_hidden_fields(login, app):
    from fastapi.testclient import TestClient

    studio = login("studio@school-a.example")
    fid = _make_public_form(studio)
    anon = TestClient(app)
    g = anon.get("/api/v1/public/forms/school-a/enquiry")
    assert g.status_code == 200
    keys = [x["key"] for x in g.json()["schema"]["fields"]]
    assert "fee_waiver_pct" not in keys and "student_name" in keys
    assert g.json()["schema"]["fields"][0]["label"]["te"] == "విద్యార్థి పేరు"

    url = "/api/v1/public/forms/school-a/enquiry/submissions"
    good = {"student_name": "<script>alert(1)</script>Ravi <img src=x onerror=alert(2)>", "grade": "C7",
            "wants_hostel": False, "parent_email": "parent@example.com"}
    r = anon.post(url, json={"data": good, "captcha_token": "sandbox-pass"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_key_required"
    r = anon.post(url, json={"data": good, "captcha_token": "wrong"}, headers={"Idempotency-Key": "k-1"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "captcha_failed"

    # hidden-field escalation: staff-only field and a field hidden by visibility rules
    r = anon.post(url, json={"data": {**good, "fee_waiver_pct": 100}, "captcha_token": "sandbox-pass"}, headers={"Idempotency-Key": "k-2"})
    assert r.status_code == 422 and any(d["issue"] == "field_not_permitted" for d in r.json()["error"]["details"])
    r = anon.post(url, json={"data": {**good, "hostel_type": "ac"}, "captcha_token": "sandbox-pass"}, headers={"Idempotency-Key": "k-3"})
    assert r.status_code == 422 and any(d["issue"] == "hidden_field_submitted" for d in r.json()["error"]["details"])
    r = anon.post(url, json={"data": {**good, "wants_hostel": True}, "captcha_token": "sandbox-pass"}, headers={"Idempotency-Key": "k-4"})
    assert r.status_code == 422 and any(d["field"] == "hostel_type" and d["issue"] == "required" for d in r.json()["error"]["details"])
    r = anon.post(url, json={"data": {**good, "is_admin": True}, "captcha_token": "sandbox-pass"}, headers={"Idempotency-Key": "k-5"})
    assert r.status_code == 422 and any(d["issue"] == "field_not_allowed" for d in r.json()["error"]["details"])

    # idempotency: same key twice -> one record
    ok1 = anon.post(url, json={"data": good, "captcha_token": "sandbox-pass"}, headers={"Idempotency-Key": "k-ok"})
    ok2 = anon.post(url, json={"data": good, "captcha_token": "sandbox-pass"}, headers={"Idempotency-Key": "k-ok"})
    assert ok1.status_code == ok2.status_code == 202
    assert ok1.json()["reference"] == ok2.json()["reference"] and ok2.json()["replayed"] is True
    subs = studio.get(f"/api/v1/studio/forms/{fid}/submissions").json()
    assert len(subs) == 1
    stored = subs[0]["data"]["student_name"]
    assert "<script" not in stored and "onerror" not in stored and "Ravi" in stored

    # pause -> public submissions refused; other tenant slug / disabled feature -> 404
    assert studio.post(f"/api/v1/studio/forms/{fid}/versions/1/pause").json()["status"] == "paused"
    r = anon.post(url, json={"data": good, "captcha_token": "sandbox-pass"}, headers={"Idempotency-Key": "k-p"})
    assert r.status_code == 409
    assert anon.get("/api/v1/public/forms/school-b/enquiry").status_code == 404  # school-b lacks studio.forms
    assert studio.post(f"/api/v1/studio/forms/{fid}/versions/1/resume").json()["status"] == "published"


def test_form_schema_validation_rejects_bad_expressions(login):
    studio = login("studio@school-a.example")
    fid = studio.post("/api/v1/studio/forms", json={"key": "survey-x", "name": "Survey", "purpose": "survey"}).json()["id"]
    bad = {"fields": [{"key": "a", "type": "text", "label": {"en": "A"}, "visible_if": "__import__('os').system('x')"}]}
    r = studio.post(f"/api/v1/studio/forms/{fid}/versions", json={"schema": bad})
    assert r.status_code == 422 and r.json()["error"]["details"][0]["issue"] == "visible_if_invalid"
    r = studio.post("/api/v1/studio/forms", json={"key": "hook", "name": "Hook", "purpose": "general",
                                                  "action": {"type": "http", "url": "https://evil.example"}})
    assert r.status_code == 422


# ------------------------------------------------------------------ Custom fields

def test_custom_fields_student_validation(login, owner_db):
    from aakshara.modules.students.models import Student

    studio = login("studio@school-a.example")
    r = studio.post("/api/v1/studio/fields", json={"entity": "student", "key": "blood_group", "label": {"en": "Blood group", "te": "రక్త వర్గం"},
                                                   "field_type": "dropdown", "options": ["A+", "B+", "O+"], "required": False})
    assert r.status_code == 201, r.text
    assert studio.post("/api/v1/studio/fields", json={"entity": "vehicle", "key": "x", "label": {"en": "X"},
                                                      "field_type": "text"}).status_code == 422
    for ent in ("guardian", "employee", "application", "asset"):
        assert studio.post("/api/v1/studio/fields", json={"entity": ent, "key": "note_code", "label": {"en": "Note"},
                                                          "field_type": "text"}).status_code == 201
    sid = owner_db.scalar(select(Student.id).where(Student.tenant_id == _tid(owner_db, "school-a")).limit(1))
    owner = login("owner@school-a.example")
    r = owner.put(f"/api/v1/studio/fields/values/student/{sid}", json={"values": {"blood_group": "Z-"}})
    assert r.status_code == 422
    r = owner.put(f"/api/v1/studio/fields/values/student/{sid}", json={"values": {"unknown_key": "1"}})
    assert r.status_code == 422
    r = owner.put(f"/api/v1/studio/fields/values/student/{sid}", json={"values": {"blood_group": "O+"}})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ Workflow engine

def _start_leave(s, days, key=None):
    h = {"Idempotency-Key": key} if key else None
    r = s.post("/api/v1/workflows/staff_leave/instances", json={"data": {"days": days, "reason": "Family function"}}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _decide(s, inst, decision="approve", task=None, key=None, version=None):
    task = task or next(t for t in inst["tasks"] if t["status"] in ("open", "escalated"))
    return s.post(f"/api/v1/workflows/instances/{inst['id']}/decisions",
                  json={"task_id": task["id"], "decision": decision, "expected_version": version or inst["version"]},
                  headers={"Idempotency-Key": key or str(uuid.uuid4())})


def test_school_a_single_level_leave(login):
    teacher = login("teacher@school-a.example")
    hod = login("hod@school-a.example")
    inst = _start_leave(teacher, 5)
    assert [t["assignee_role"] for t in inst["tasks"]] == ["hod"]
    # self-approval forbidden even though faculty holds decide permission
    r = _decide(teacher, inst)
    assert r.status_code == 403 and r.json()["error"]["code"] in ("self_approval_forbidden", "not_assignee")
    r = _decide(hod, inst)
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    hist = teacher.get(f"/api/v1/workflows/instances/{inst['id']}").json()["history"]
    assert any(h["kind"] == "action_executed" for h in hist)


def test_school_b_principal_only_when_days_over_3(login):
    teacher = login("teacher@school-b.example")
    hod = login("hod@school-b.example")
    principal = login("principal@school-b.example")
    short = _start_leave(teacher, 2)
    assert _decide(hod, short).json()["status"] == "approved"
    long = _start_leave(teacher, 5)
    r = _decide(hod, long).json()
    assert r["status"] == "running" and r["tasks"][-1]["assignee_role"] == "principal"
    assert _decide(hod, r).status_code == 403  # hod is not the principal approver
    done = _decide(principal, r)
    assert done.json()["status"] == "approved"


def test_rejection_concurrency_idempotency_and_cancel(login):
    teacher = login("teacher@school-b.example")
    hod = login("hod@school-b.example")
    hod2 = login("owner@school-b.example")  # owner also may decide (studio.workflow.decide) but holds no hod role
    inst = _start_leave(teacher, 1)
    r1 = _decide(hod, inst, "reject", key="dec-1")
    assert r1.status_code == 200 and r1.json()["status"] == "rejected"
    replay = _decide(hod, inst, "reject", key="dec-1")
    assert replay.status_code == 200 and replay.json() == r1.json()  # idempotent replay
    # concurrent approver with a stale version
    inst2 = _start_leave(teacher, 1)
    assert _decide(hod, inst2).status_code == 200
    stale = _decide(hod, inst2, task=inst2["tasks"][0])
    assert stale.status_code == 409 and stale.json()["error"]["code"] in ("stale_version", "workflow_not_running")
    assert _decide(hod2, _start_leave(teacher, 1)).status_code == 403
    # cancelled workflow cannot run actions
    inst3 = _start_leave(teacher, 7)
    c = teacher.post(f"/api/v1/workflows/instances/{inst3['id']}/cancel", json={"reason": "Plans changed"})
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    r = _decide(hod, inst3, version=c.json()["version"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "workflow_not_running"


def test_delegation_with_expiry_and_sla_escalation(login):
    teacher = login("teacher@school-a.example")
    hod = login("hod@school-a.example")
    t2 = login("teacher2@school-a.example", mfa=False)
    t2_id = _me(t2)
    inst = _start_leave(teacher, 2)
    assert _decide(t2, inst).status_code == 403
    d = hod.post("/api/v1/workflows/delegations", json={"to_user_id": t2_id, "reason": "On leave myself",
                                                        "valid_until": (datetime.now(UTC) + timedelta(days=2)).isoformat()})
    assert d.status_code == 201, d.text
    bad = hod.post("/api/v1/workflows/delegations", json={"to_user_id": t2_id, "reason": "Too long",
                                                          "valid_until": (datetime.now(UTC) + timedelta(days=400)).isoformat()})
    assert bad.status_code == 422
    assert any(x["instance_id"] == inst["id"] for x in t2.get("/api/v1/workflows/tasks/mine").json())
    assert _decide(t2, inst).json()["status"] == "approved"
    assert hod.post(f"/api/v1/workflows/delegations/{d.json()['id']}/revoke").status_code == 200
    inst2 = _start_leave(teacher, 2)
    assert _decide(t2, inst2).status_code == 403  # revoked
    # SLA escalation (24h) re-routes to the principal
    studio = login("studio@school-a.example")
    esc = studio.post("/api/v1/workflows/escalations/run", json={"now": (datetime.now(UTC) + timedelta(hours=25)).isoformat()})
    assert esc.status_code == 200 and esc.json()["escalated"] >= 1
    cur = teacher.get(f"/api/v1/workflows/instances/{inst2['id']}").json()
    assert cur["tasks"][0]["escalated"] is True and cur["tasks"][0]["assignee_role"] == "principal"
    principal = login("principal@school-a.example")
    assert _decide(principal, cur).json()["status"] == "approved"


def test_graph_validation_and_publishing(login):
    studio = login("studio@school-a.example")
    owner = login("owner@school-a.example")
    assert studio.post("/api/v1/workflows", json={"key": "fee_concession", "name": "Concession"}).status_code == 201
    cycle = {"nodes": [{"id": "s", "type": "start"}, {"id": "a", "type": "approval", "assignee": {"role": "principal"}},
                       {"id": "b", "type": "task", "assignee": {"role": "accountant"}}, {"id": "e", "type": "end", "outcome": "approved"}],
             "edges": [{"from": "s", "to": "a"}, {"from": "a", "to": "b", "on": "approved"}, {"from": "b", "to": "a"},
                       {"from": "a", "to": "e", "on": "rejected"}]}
    r = studio.post("/api/v1/workflows/fee_concession/validate", json={"graph": cycle})
    assert r.status_code == 422 and any("cycle" in e for e in r.json()["error"]["details"])
    dead = {"nodes": [{"id": "s", "type": "start"}, {"id": "a", "type": "approval", "assignee": {}},
                      {"id": "x", "type": "service_action", "action": "http.post"}, {"id": "e", "type": "end", "outcome": "approved"}],
            "edges": [{"from": "s", "to": "a"}, {"from": "a", "to": "x", "on": "approved"}]}
    errs = studio.post("/api/v1/workflows/fee_concession/validate", json={"graph": dead}).json()["error"]["details"]
    assert any("approver" in e for e in errs) and any("dead end" in e for e in errs) and any("registered" in e for e in errs)
    good = {"nodes": [{"id": "s", "type": "start"}, {"id": "a", "type": "approval", "assignee": {"role": "principal"}},
                      {"id": "ok", "type": "end", "outcome": "approved"}, {"id": "no", "type": "end", "outcome": "rejected"}],
            "edges": [{"from": "s", "to": "a"}, {"from": "a", "to": "ok", "on": "approved"}, {"from": "a", "to": "no", "on": "rejected"}]}
    assert studio.post("/api/v1/workflows/fee_concession/versions", json={"graph": good}).status_code == 201
    assert studio.post("/api/v1/workflows/fee_concession/versions/1/submit-review").status_code == 200
    assert studio.post("/api/v1/workflows/fee_concession/versions/1/publish").json()["error"]["code"] == "maker_checker"
    assert owner.post("/api/v1/workflows/fee_concession/versions/1/publish").status_code == 200
    acts = studio.get("/api/v1/workflows/actions").json()
    assert {"record_outcome", "leave.mark_approved"} <= {a["key"] if isinstance(a, dict) else a for a in acts}


def test_version_pinned_and_feature_disabled_mid_run(login, owner_db):
    """Instances keep their pinned version; disabling studio.workflow mid-run blocks decisions."""
    from aakshara.modules.studios.models import WorkflowInstance, WorkflowVersion

    teacher = login("teacher@school-b.example")
    hod = login("hod@school-b.example")
    inst = _start_leave(teacher, 2)
    pinned = owner_db.scalar(select(WorkflowInstance.version_id).where(WorkflowInstance.id == uuid.UUID(inst["id"])))
    op = login("operator@manima.example", portal="platform")
    t = next(x for x in op.get("/api/v1/platform/tenants").json() if x["slug"] == "school-b")

    def toggle(mode):
        cur = next(x for x in op.get("/api/v1/platform/tenants").json() if x["slug"] == "school-b")
        pv = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                     json={"changes": [{"feature_key": "studio.workflow", "mode": mode}], "expected_version": cur["config_version"]})
        assert pv.status_code == 200, pv.text
        r = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv.json()["preview_id"],
                                                                                    "reason": f"W5 test {mode}"})
        if r.json().get("status") != "committed":
            ap = login("approver@manima.example", portal="platform")
            rid = r.json().get("request_id") or pv.json()["preview_id"]
            r = ap.post(f"/api/v1/platform/entitlement-requests/{rid}/approve", json={"reason": "W5 test"})
        assert r.status_code == 200, r.text

    toggle("off")
    try:
        r = _decide(hod, inst)
        assert r.status_code == 403 and r.json()["error"]["code"] in ("feature_disabled", "feature_not_enabled")
    finally:
        toggle("on")
    assert owner_db.scalar(select(WorkflowVersion.status).where(WorkflowVersion.id == pinned)) == "published"
    assert _decide(hod, inst).json()["status"] == "approved"


# ------------------------------------------------------------------ Automation

def test_automation_dedupe_recursion_stop_and_no_http(login, owner_db):
    from aakshara.core.models import OutboxEvent
    from aakshara.modules.tenancy.models import Tenant

    tid = _tid(owner_db, "school-a")
    owner_db.execute(update(Tenant).where(Tenant.id == tid).values(migration_mode=False))
    owner_db.commit()
    studio = login("studio@school-a.example")
    owner = login("owner@school-a.example")
    assert studio.post("/api/v1/automations", json={"key": "webhook", "name": "Hook", "trigger_topic": "form.submitted",
                                                    "actions": [{"type": "notify", "url": "https://evil.example"}]}).status_code == 422
    assert studio.post("/api/v1/automations", json={"key": "bad-topic", "name": "Bad", "trigger_topic": "db.raw",
                                                    "actions": [{"type": "notify"}]}).status_code == 422
    r = studio.post("/api/v1/automations", json={"key": "absent-alert", "name": "Absent alert", "trigger_topic": "attendance.absent",
                                                 "condition": "days_absent >= 2",
                                                 "actions": [{"type": "notify", "template": "absence", "to_role": "principal"}]})
    rid = r.json()["id"]
    assert studio.post(f"/api/v1/automations/{rid}/publish").status_code == 200

    def fire(key, depth=0, **data):
        return studio.post("/api/v1/automations/events", json={"topic": "attendance.absent", "event_key": key, "data": data,
                                                               "depth": depth}).json()["results"]

    assert fire("e1", days_absent=1) == [{"rule": "absent-alert", "status": "skipped_condition"}]
    assert fire("e2", days_absent=3) == [{"rule": "absent-alert", "status": "executed"}]
    assert fire("e2", days_absent=3) == [{"rule": "absent-alert", "status": "duplicate"}]
    assert fire("e3", depth=3, days_absent=3) == [{"rule": "absent-alert", "status": "recursion_capped"}]
    assert owner_db.scalar(select(func.count()).select_from(OutboxEvent).where(
        OutboxEvent.tenant_id == tid, OutboxEvent.topic == "connect.notify", OutboxEvent.dedupe_key.like(f"auto:{rid}:%"))) == 1
    assert owner.post(f"/api/v1/automations/{rid}/emergency-stop", json={"reason": "Parents complaining"}).status_code == 200
    assert fire("e4", days_absent=3) == [{"rule": "absent-alert", "status": "stopped"}]
    pv = studio.post(f"/api/v1/automations/{rid}/preview", json={"payload": {"days_absent": 5}}).json()
    assert pv["condition_matches"] is True and pv["recipients"][0]["role"] == "principal"
    # bulk rules need a second person
    b = studio.post("/api/v1/automations", json={"key": "bulk-fee", "name": "Bulk", "trigger_topic": "invoice.due", "bulk": True,
                                                 "actions": [{"type": "notify", "to_role": "accountant"}]}).json()
    assert studio.post(f"/api/v1/automations/{b['id']}/publish").status_code == 403
    assert login("teacher@school-a.example").get("/api/v1/automations").status_code == 403


def test_automation_feature_recheck_at_execution(owner_db):
    """Rule exists but tenant (school-b) has no studio.automation: runtime records feature_disabled."""
    from aakshara.db import scoped_session
    from aakshara.modules.studios.automation import dispatch_event
    from aakshara.modules.studios.models import AutomationRule

    tid = _tid(owner_db, "school-b")
    with scoped_session(tenant_id=tid) as db:
        db.add(AutomationRule(tenant_id=tid, key="orphan", name="Orphan", trigger_topic="form.submitted", status="published",
                              actions=[{"type": "notify"}]))
    with scoped_session(tenant_id=tid) as db:
        assert dispatch_event(db, tid, "form.submitted", "x1", {}) == [{"rule": "orphan", "status": "feature_disabled"}]


# ------------------------------------------------------------------ Reports & dashboards

def test_report_catalog_scope_injection_and_export_rules(login, owner_db):
    from aakshara.modules.students.models import Student
    from aakshara.modules.studios import reports as rep

    principal = login("principal@school-a.example")
    teacher = login("teacher@school-a.example")
    cat = {d["key"] for d in principal.get("/api/v1/reports/catalog").json()}
    assert {"students", "enrollments", "guardians", "sections"} <= cat

    spec = {"dataset": "students", "fields": ["admission_no", "first_name"], "limit": 1000}
    all_rows = principal.post("/api/v1/reports/run", json={"spec": spec}).json()
    mine = teacher.post("/api/v1/reports/run", json={"spec": spec}).json()
    assert 0 < mine["row_count"] < all_rows["row_count"]  # scope applied before the query

    for bad in ({"dataset": "students", "fields": ["admission_no"], "filters": [{"field": "first_name", "op": "raw", "value": "1=1"}]},
                {"dataset": "students", "fields": ["admission_no; DROP TABLE student"]},
                {"dataset": "students", "fields": ["admission_no"], "sort": [{"field": "id) desc --"}]},
                {"dataset": "pg_catalog.pg_user", "fields": ["usename"]}):
        r = principal.post("/api/v1/reports/run", json={"spec": bad})
        assert r.status_code == 422, (bad, r.text)
    inj = principal.post("/api/v1/reports/run", json={"spec": {**spec, "filters": [
        {"field": "first_name", "op": "contains", "value": "' OR '1'='1"}]}}).json()
    assert inj["row_count"] == 0
    # sensitive field needs extra permission
    r = teacher.post("/api/v1/reports/run", json={"spec": {"dataset": "students", "fields": ["date_of_birth"]}})
    assert r.status_code == 403

    # teacher cannot export at all (finance or any other department's data)
    assert teacher.post("/api/v1/reports/export", json={"spec": spec}).status_code == 403
    if "finance_invoices" not in rep.DATASETS:
        rep.register_dataset(rep.Dataset("finance_invoices", "Invoices", "finance.fees", "finance.invoice.read",
                                         rep._students_base, {"admission_no": rep.Field(Student.admission_no, "text", "Adm")}))
    r = teacher.post("/api/v1/reports/run", json={"spec": {"dataset": "finance_invoices", "fields": ["admission_no"]}})
    assert r.status_code == 403
    hod = login("hod@school-a.example")
    assert hod.post("/api/v1/reports/run", json={"spec": {"dataset": "finance_invoices", "fields": ["admission_no"]}}).status_code == 403

    # CSV injection: export neutralises formulas
    tid = _tid(owner_db, "school-a")
    sid = owner_db.scalar(select(Student.id).where(Student.tenant_id == tid).order_by(Student.admission_no).limit(1))
    old = owner_db.scalar(select(Student.house).where(Student.id == sid))
    owner_db.execute(update(Student).where(Student.id == sid).values(house="=HYPERLINK(\"http://x\")"))
    owner_db.commit()
    try:
        csv_resp = principal.post("/api/v1/reports/export", json={"spec": {"dataset": "students", "fields": ["admission_no", "house"]}})
        assert csv_resp.status_code == 200, csv_resp.text
        assert "'=HYPERLINK" in csv_resp.text
        assert not any(line.split(",", 1)[-1].startswith("=") for line in csv_resp.text.splitlines())
    finally:
        owner_db.execute(update(Student).where(Student.id == sid).values(house=old))
        owner_db.commit()


def test_saved_report_versions_schedule_and_dashboard(login):
    principal = login("principal@school-a.example")
    defs = principal.get("/api/v1/reports/definitions").json()
    seeded = next(d for d in defs if d["key"] == "section_strength")
    r = principal.post(f"/api/v1/reports/definitions/{seeded['id']}/versions",
                       json={"spec": {"dataset": "sections", "fields": ["section", "capacity"]}})
    assert r.status_code == 201 and r.json()["version"] == 2
    sch = principal.post(f"/api/v1/reports/definitions/{seeded['id']}/schedules",
                         json={"frequency": "weekly", "recipient_user_ids": [_me(principal)]})
    assert sch.status_code == 201
    run = principal.post(f"/api/v1/reports/schedules/{sch.json()['id']}/run")
    assert run.status_code == 200, run.text
    studio = login("studio@school-a.example")
    assert studio.get("/api/v1/dashboards/metrics").status_code == 200
    teacher = login("teacher@school-a.example")
    assert teacher.get("/api/v1/dashboards/mine").status_code == 200


# ------------------------------------------------------------------ Website Studio

def test_website_publish_rollback_and_public(login, app):
    from fastapi.testclient import TestClient

    anon = TestClient(app)
    seeded = anon.get("/api/v1/public/sites/college-c")
    assert seeded.status_code == 200 and seeded.json()["pages"][0]["path"] == "/"
    assert anon.get("/api/v1/public/sites/school-b").status_code == 404  # no studio.website
    studio = login("studio@school-a.example")
    v0 = anon.get("/api/v1/public/sites/school-a").json()["version"]
    r = studio.put("/api/v1/studio/website/pages", json={"path": "/about", "title": "About <script>x</script>", "blocks": [
        {"type": "rich_text", "html": "<p onclick=\"steal()\">Hello<script>alert(1)</script><a href=\"javascript:alert(1)\">x</a></p>"},
        {"type": "hero", "title": "Hi", "cta_href": "/admissions"}]})
    assert r.status_code == 200, r.text
    js = studio.put("/api/v1/studio/website/pages", json={"path": "/js", "title": "JS", "blocks": [
        {"type": "hero", "title": "Hi", "cta_href": "javascript:alert(1)"}]})
    assert js.status_code == 422 and js.json()["error"]["code"] == "block_invalid"
    assert studio.put("/api/v1/studio/website/pages", json={"path": "/x", "title": "X", "blocks": [{"type": "iframe", "src": "x"}]}).status_code == 422
    # draft is not public until published
    assert all(p["path"] != "/about" for p in anon.get("/api/v1/public/sites/school-a").json()["pages"])
    pub = studio.post("/api/v1/studio/website/publish", json={"note": "About page"})
    assert pub.status_code == 200
    site = anon.get("/api/v1/public/sites/school-a").json()
    about = next(p for p in site["pages"] if p["path"] == "/about")
    html = about["blocks"][0]["html"]
    assert "<script" not in html and "onclick" not in html and "javascript:" not in html
    assert about["blocks"][1]["cta_href"] == "/admissions" and "<script" not in about["title"]
    assert studio.post("/api/v1/studio/website/rollback", json={"version_no": v0}).status_code == 200
    assert anon.get("/api/v1/public/sites/school-a").json()["version"] == v0
    assert login("teacher@school-a.example").post("/api/v1/studio/website/publish", json={}).status_code == 403
