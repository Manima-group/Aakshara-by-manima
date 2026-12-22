"""Fees screen: dues per student, concessions with names, grade-scoped assessment preview."""
from sqlalchemy import text

F = "/api/v1/finance"
ACC = "accounts@school-a.example"


def _sid(db, n):
    db.rollback()
    return str(db.execute(text("SELECT s.id FROM student s JOIN tenant t ON t.id=s.tenant_id WHERE t.slug='school-a' "
                               "AND s.status='active' ORDER BY s.admission_no OFFSET :n LIMIT 1"), {"n": n}).scalar())


def test_dues_and_concession_list(login, owner_db):
    a = login(ACC)
    sid = _sid(owner_db, 3)
    inv = a.post(f"{F}/invoices", json={"student_id": sid, "lines": [{"fee_head": "TUITION", "amount_minor": 123400,
                                                                      "due_date": "2026-01-10"}]}).json()
    d = a.get(f"{F}/dues").json()
    row = next(x for x in d["items"] if x["student_id"] == sid)
    assert row["student_name"] and row["due_minor"] >= 123400 and row["overdue_minor"] >= 123400 and row["days_overdue"] > 0
    assert d["total_due_minor"] >= row["due_minor"]
    assert all(x["overdue_minor"] > 0 for x in a.get(f"{F}/dues", params={"overdue_only": True}).json()["items"])
    c = a.post(f"{F}/concessions", json={"invoice_line_id": inv["lines"][0]["id"], "kind": "merit", "amount_minor": 1000,
                                         "reason": "Merit list"}).json()
    lst = a.get(f"{F}/concessions").json()
    item = next(x for x in lst if x["id"] == c["id"])
    assert item["student_name"] and item["requested_by_me"] and item["fee_head"] == "TUITION"
    assert login("parent@school-a.example").get(f"{F}/dues").status_code in (403, 200)


def test_assess_preview_scoped_to_template(login):
    a = login(ACC)
    v = next(v for t in a.get(f"{F}/fee-templates").json() for v in t["versions"] if v["status"] == "published")
    p = a.get(f"{F}/fee-template-versions/{v['id']}/assess-preview").json()
    assert p["students"] >= p["already_invoiced"] and p["to_invoice"] == p["students"] - p["already_invoiced"]
    assert p["total_per_student_minor"] == v["total_minor"]
