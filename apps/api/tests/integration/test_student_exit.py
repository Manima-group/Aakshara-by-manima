"""Exit and return: department clearance (no-dues) gates graduation/transfer/withdrawal, principal/owner override
with reason, Transfer Certificate requested on leaving, readmission back into a class."""
from aakshara.core.outbox import dispatch_tenant

from .test_w1_finance import ACC, _invoice, _student
from .w4_support import tenant_id

S = "/api/v1/students"


def test_clearance_blocks_then_override_tc_and_readmit(login, owner_db):
    sid = _student(owner_db, "school-a", 11)
    _invoice(login(ACC), sid, 120000)
    o = login("owner@school-a.example")
    cl = o.get(f"{S}/{sid}/clearance", params={"action": "transfer_out"}).json()
    fees = next(i for i in cl["items"] if i["dept"] == "fees")
    assert cl["clear"] is False and fees["status"] == "pending" and cl["can_override"] is True
    assert {i["dept"] for i in cl["items"]} >= {"fees", "library", "hostel", "transport"}

    r = o.post(f"{S}/{sid}/lifecycle", json={"action": "transfer_out", "reason": "Family moving to Pune"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "clearance_pending"
    assert any(d["dept"] == "fees" for d in r.json()["error"]["details"])

    r = o.post(f"{S}/{sid}/lifecycle", json={"action": "transfer_out", "reason": "Family moving to Pune; dues waived by board",
                                              "override_clearance": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "transferred" and "fees" in body["clearance_overridden"] and body["tc_requested"]
    dispatch_tenant(tenant_id(owner_db, "school-a"))
    issues = o.get("/api/v1/documents/issues", params={"doc_type": "transfer_certificate", "subject_id": sid}).json()
    assert len(issues) >= 1
    tl = o.get(f"{S}/{sid}/timeline").json()
    assert any(e["kind"] == "transfer_out" for e in (tl["items"] if isinstance(tl, dict) else tl))

    assert o.post(f"{S}/{sid}/lifecycle", json={"action": "readmit", "reason": "Family returned"}).status_code == 422
    sec = next(s for s in o.get("/api/v1/academics/sections").json() if s["name"] == "Class 7-A")
    r = o.post(f"{S}/{sid}/lifecycle", json={"action": "readmit", "reason": "Family returned", "section_id": sec["id"]})
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["section"] == "Class 7-A"
    enr = o.get(f"{S}/{sid}").json()["enrollments"]
    assert any(e["section_id"] == sec["id"] and e["status"] == "active" for e in enr)


def test_college_graduation_clearance_includes_credits(login, owner_db):
    sid = _student(owner_db, "college-c", 0)
    o = login("owner@college-c.example")
    cl = o.get(f"{S}/{sid}/clearance", params={"action": "graduate"})
    assert cl.status_code == 200, cl.text
    acad = next(i for i in cl.json()["items"] if i["dept"] == "academics")
    assert "credits" in acad["detail"] and acad["status"] in ("clear", "pending")
