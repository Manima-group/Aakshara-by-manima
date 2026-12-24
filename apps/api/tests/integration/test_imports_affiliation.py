"""Imports and university affiliation (gap build 2026-12-24): staff CSV, marks CSV, fee dues CSV with second-person
posting, Kalashala university affiliation and registration numbers. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .test_w2_exams import E, _one, _roster, _subject, _tid


def test_staff_import_validates_everything_then_applies_once(login, owner_db):
    hr = login("hr@college-c.example")
    dept = _one(owner_db, "SELECT code FROM department WHERE tenant_id=:t LIMIT 1", t=_tid(owner_db, "college-c"))
    tag = uuid.uuid4().hex[:5].upper()
    bad = (f"Employee No,Full Name,Join Date,Department,Designation,Campus\n"
           f"I{tag}1,Meena Rao,2026-06-01,{dept},ASST_PROF,MAIN\n"
           f"I{tag}2,Ravi Kumar,31/13/2026,{dept},ASST_PROF,MAIN\n"
           f"I{tag}3,Anita Das,2026-07-01,NOPE,ASST_PROF,MAIN\n"
           f"I{tag}1,Copy Row,2026-06-01,,,\n")
    r = hr.post("/api/v1/people/employees/import", json={"csv": bad, "dry_run": False})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["applied"] is False and out["error_count"] == 3
    assert {(e["line"], e["field"]) for e in out["errors"]} == {(3, "join_date"), (4, "department"), (5, "employee_no")}
    assert not owner_db.execute(text("SELECT 1 FROM employee WHERE employee_no=:n"), {"n": f"I{tag}1"}).first()  # nothing applied

    good = (f"employee_no,full_name,join_date,department,designation,campus,annual_leave_days\n"
            f"I{tag}1,Meena Rao,2026-06-01,{dept},ASST_PROF,MAIN,15\n"
            f"I{tag}2,Ravi Kumar,01/07/2026,,LAB,MAIN,\n")
    dry = hr.post("/api/v1/people/employees/import", json={"csv": good, "dry_run": True}).json()
    assert dry["applied"] is False and dry["create"] == 2 and dry["error_count"] == 0
    done = hr.post("/api/v1/people/employees/import", json={"csv": good, "dry_run": False}).json()
    assert done["applied"] is True and done["create"] == 2
    lb = owner_db.execute(text("SELECT lb.balance_half_days FROM staff_leave_balance lb JOIN employee e ON e.id = lb.employee_id "
                               "WHERE e.employee_no=:n AND lb.leave_type='casual'"), {"n": f"I{tag}1"}).scalar()
    assert lb == 30  # 15 days, stored in half days
    again = hr.post("/api/v1/people/employees/import", json={"csv": good, "dry_run": False}).json()
    assert again["create"] == 0 and sorted(again["skipped_existing"]) == [f"I{tag}1", f"I{tag}2"]
    missing = hr.post("/api/v1/people/employees/import", json={"csv": "full_name\nX Y\n", "dry_run": True})
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "csv_missing_columns"
    assert login("teacher@college-c.example").post("/api/v1/people/employees/import", json={"csv": good}).status_code == 403
    # remove the imported staff again: they have no salary structure and would show up as payroll exceptions
    ids = {"p": f"I{tag}%"}
    for t in ("employee_contract_version", "onboarding_task", "staff_leave_balance"):
        owner_db.execute(text(f"DELETE FROM {t} WHERE employee_id IN (SELECT id FROM employee WHERE employee_no LIKE :p)"), ids)  # noqa: S608
    owner_db.execute(text("DELETE FROM employee WHERE employee_no LIKE :p"), ids)
    owner_db.commit()


def test_marks_import_uses_marks_entry_rules(login, owner_db):
    ex = login("exams@school-a.example")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=_tid(owner_db, "school-a")))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    math = _subject(owner_db, "school-a", "MATH8")
    scheme = ex.post(f"{E}/schemes", json={"code": f"IMP-{uuid.uuid4().hex[:4]}"}).json()["id"]
    sid = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": "Import Term", "scheme_version_id": scheme,
                                         "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]
    ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": math, "on_date": "2026-12-11"})
    ex.post(f"{E}/sessions/{sid}/advance")
    ex.post(f"{E}/sessions/{sid}/register")
    ex.post(f"{E}/sessions/{sid}/advance")
    adm = [owner_db.execute(text("SELECT admission_no FROM student WHERE id=:i"), {"i": x}).scalar() for x in roster]

    t = login("teacher@school-a.example")
    rows = "\n".join(f"{a},{20 + i % 5},{40 + i % 7}" for i, a in enumerate(adm[1:]))
    bad = f"admission_no,internal,external\n{adm[0]},31,50\nNOT-A-STUDENT,10,10\n{adm[0]},AB,AB\n{rows}\n"
    out = t.post(f"{E}/sessions/{sid}/marks/import", json={"subject_id": math, "csv": bad, "dry_run": False}).json()
    assert out["applied"] is False and out["error_count"] >= 2
    fields = {(e["line"], e["field"]) for e in out["errors"]}
    assert (3, "admission_no") in fields and (4, "admission_no") in fields  # unknown student, duplicate row
    over_max = [e for e in out["errors"] if e["line"] == 2]
    assert not over_max or "maximum" in over_max[0]["message"]

    good = f"admission_no,internal,external\n{adm[0]},AB,AB\n{rows}\n"
    dry = t.post(f"{E}/sessions/{sid}/marks/import", json={"subject_id": math, "csv": good}).json()
    assert dry["applied"] is False and dry["entries"] == 2 * len(adm) and dry["components"] == ["internal", "external"]
    done = t.post(f"{E}/sessions/{sid}/marks/import", json={"subject_id": math, "csv": good, "dry_run": False}).json()
    assert done["applied"] is True, done
    ms = t.get(f"{E}/sessions/{sid}/marksheet", params={"subject_id": math}).json()
    first = next(s for s in ms["students"] if s["admission_no"] == adm[0])
    assert first["entries"]["internal"]["code"] == "AB"
    # re-importing the same file changes nothing; a changed value needs overwrite
    same = t.post(f"{E}/sessions/{sid}/marks/import", json={"subject_id": math, "csv": good, "dry_run": False}).json()
    assert same["entries"] == 0 and same["unchanged"] == 2 * len(adm)
    changed = f"admission_no,internal\n{adm[1]},25\n"
    if f"{adm[1]},25" not in good:
        refused = t.post(f"{E}/sessions/{sid}/marks/import", json={"subject_id": math, "csv": changed, "dry_run": False}).json()
        assert refused["applied"] is False and "replace" in refused["errors"][0]["message"]
        ok = t.post(f"{E}/sessions/{sid}/marks/import", json={"subject_id": math, "csv": changed, "dry_run": False,
                                                              "overwrite": True}).json()
        assert ok["applied"] is True
    # a teacher not assigned to the subject is refused
    t2 = login("teacher2@school-a.example", mfa=False)
    assert t2.post(f"{E}/sessions/{sid}/marks/import", json={"subject_id": math, "csv": good}).status_code == 403


def test_fee_import_is_staged_then_posted_by_someone_else(login, owner_db):
    acc = login("accounts@school-a.example")
    pr = login("principal@school-a.example")
    adm = owner_db.execute(text("SELECT admission_no FROM student s JOIN tenant t ON t.id=s.tenant_id WHERE t.slug='school-a' "
                                "ORDER BY admission_no LIMIT 2")).scalars().all()
    tag = uuid.uuid4().hex[:6]
    bad = f"admission_no,fee_head,amount,due_date,description\n{adm[0]},TUITION,abc,,x\nZZZ-NONE,TUITION,100,,\n{adm[1]},NOHEAD,100,,\n"
    out = acc.post("/api/v1/finance/fee-imports", json={"csv": bad, "dry_run": False}).json()
    assert out["applied"] is False and {e["field"] for e in out["errors"]} == {"amount", "admission_no", "fee_head"}

    csv = (f"admission_no,fee_head,amount,due_date,description\n"
           f"{adm[0]},TUITION,\"12,500.50\",2027-01-10,Term 3 tuition {tag}\n"
           f"{adm[0]},EXAM,1500,10/01/2027,Exam fee {tag}\n"
           f"{adm[1]},TUITION,12500,,Term 3 tuition {tag}\n")
    dry = acc.post("/api/v1/finance/fee-imports", json={"csv": csv}).json()
    assert dry["applied"] is False and dry["total_minor"] == 1250050 + 150000 + 1250000 and dry["students"] == 2
    before = owner_db.execute(text("SELECT count(*) FROM fee_invoice WHERE source='import'")).scalar()
    staged = acc.post("/api/v1/finance/fee-imports", json={"csv": csv, "dry_run": False, "note": "Term 3"}).json()
    assert staged["applied"] is True
    b = staged["batch"]
    assert b["status"] == "staged" and b["row_count"] == 3
    assert owner_db.execute(text("SELECT count(*) FROM fee_invoice WHERE source='import'")).scalar() == before  # not posted yet
    dup = acc.post("/api/v1/finance/fee-imports", json={"csv": csv, "dry_run": False})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "fee_import_duplicate"

    own = acc.post(f"/api/v1/finance/fee-imports/{b['id']}/post")
    assert own.status_code == 403 and own.json()["error"]["code"] == "second_person_required"
    assert login("cashier@school-a.example").post(f"/api/v1/finance/fee-imports/{b['id']}/post").status_code == 403
    posted = pr.post(f"/api/v1/finance/fee-imports/{b['id']}/post")
    assert posted.status_code == 200, posted.text
    assert posted.json()["status"] == "posted" and posted.json()["invoice_count"] == 2
    inv = owner_db.execute(text("SELECT number FROM fee_invoice WHERE number LIKE :p ORDER BY number"),
                           {"p": f"{b['number']}-%"}).all()
    assert len(inv) == 2
    # the ledger balances for the posted invoices
    dr, cr = owner_db.execute(text("SELECT sum(jl.debit_minor), sum(jl.credit_minor) FROM journal_line jl JOIN journal j ON j.id=jl.journal_id "
                                   "WHERE j.ref LIKE :p"), {"p": f"inv:{b['number']}-%"}).one()
    assert dr == cr == 1250050 + 150000 + 1250000
    assert pr.post(f"/api/v1/finance/fee-imports/{b['id']}/post").json()["error"]["code"] == "fee_import_not_staged"
    assert acc.post(f"/api/v1/finance/fee-imports/{b['id']}/cancel").status_code == 409
    # parents hold finance.invoice.read for their own child, but never see import batches (other families' amounts)
    par = login("parent@school-a.example")
    assert par.get("/api/v1/finance/fee-imports").status_code == 403
    assert par.get(f"/api/v1/finance/fee-imports/{b['id']}").status_code == 403


def test_university_affiliation_and_registrations(login, owner_db):
    o = login("owner@college-c.example")
    code = f"U{uuid.uuid4().hex[:5].upper()}"
    u = o.post("/api/v1/academics/affiliation/universities", json={"code": code, "name": "Demo State University (synthetic)",
                                                                  "affiliation_no": "AFF/2019/123", "valid_until": "2027-03-31"})
    assert u.status_code == 201, u.text
    uid = u.json()["id"]
    assert u.json()["expiring"] in (True, False)
    progs = o.get("/api/v1/academics/affiliation/programmes").json()
    assert progs, "college-c has programmes"
    p = next((x for x in progs if x["enrolled"]), progs[0])
    ap = {"program_id": p["program_id"], "university_id": uid, "approved_intake": max(p["enrolled"] - 1, 0),
          "approval_ref": "UGC/2026/77", "valid_from": "2026-06-01", "valid_until": "2027-05-31"}
    assert o.post("/api/v1/academics/affiliation/programmes", json=ap).status_code == 201
    assert o.post("/api/v1/academics/affiliation/programmes", json=ap).json()["error"]["code"] == "approval_overlap"
    assert o.post("/api/v1/academics/affiliation/programmes", json=ap | {"valid_until": "2026-01-01"}).status_code == 422
    row = next(x for x in o.get("/api/v1/academics/affiliation/programmes").json() if x["program_id"] == p["program_id"])
    assert row["current"]["approval_ref"] == "UGC/2026/77"
    if p["enrolled"]:
        assert "over_intake" in row["flags"]

    regs = o.get("/api/v1/academics/affiliation/registrations", params={"university_id": uid}).json()
    assert regs["students"] and regs["missing"] == len(regs["students"])
    a, b = regs["students"][0], regs["students"][1] if len(regs["students"]) > 1 else None
    r1 = o.put(f"/api/v1/academics/affiliation/students/{a['student_id']}/registration",
               json={"university_id": uid, "registration_no": f"{code}-0001"})
    assert r1.status_code == 200 and r1.json()["registration_no"] == f"{code}-0001"
    if b:
        clash = o.put(f"/api/v1/academics/affiliation/students/{b['student_id']}/registration",
                      json={"university_id": uid, "registration_no": f"{code}-0001"})
        assert clash.status_code == 409 and clash.json()["error"]["code"] == "registration_taken"
        csv = f"admission_no,registration_no\n{b['admission_no']},{code}-0001\n"
        out = o.post("/api/v1/academics/affiliation/registrations/import", json={"university_id": uid, "csv": csv, "dry_run": False}).json()
        assert out["applied"] is False and "another student" in out["errors"][0]["message"]
        csv = f"admission_no,registration_no\n{b['admission_no']},{code}-0002\n"
        out = o.post("/api/v1/academics/affiliation/registrations/import", json={"university_id": uid, "csv": csv, "dry_run": False}).json()
        assert out["applied"] is True and out["updates"] == 1
    after = o.get("/api/v1/academics/affiliation/registrations", params={"university_id": uid, "missing_only": True}).json()
    assert a["student_id"] not in {x["student_id"] for x in after["students"]}
    # Pathashala schools do not have this feature; teachers cannot change registrations
    assert login("owner@school-a.example").get("/api/v1/academics/affiliation/universities").status_code in (403, 404)
    t = login("teacher@college-c.example")
    assert t.put(f"/api/v1/academics/affiliation/students/{a['student_id']}/registration",
                 json={"university_id": uid, "registration_no": f"{code}-0009"}).status_code == 403
