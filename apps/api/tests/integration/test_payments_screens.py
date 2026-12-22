"""Payments, Refunds and Receipts screens: names on lists, payment detail with refundable lines, refund reject, receipt search."""
from sqlalchemy import text

ACC = "accounts@school-a.example"
F = "/api/v1/finance"


def _seed_payment(owner_db):
    return owner_db.execute(text(
        "SELECT p.id, p.student_id FROM payment p JOIN payment_allocation al ON al.payment_id=p.id JOIN tenant t ON t.id=p.tenant_id "
        "WHERE t.slug='school-a' AND p.status='captured' AND p.refunded_minor=0 AND p.student_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM refund r WHERE r.payment_id=p.id) LIMIT 1")).first()


def test_payment_list_and_detail(login, owner_db):
    row = _seed_payment(owner_db)
    a = login(ACC, mfa=True)
    items = a.get(f"{F}/payments", params={"student_id": str(row.student_id)}).json()["items"]
    p = next(x for x in items if x["id"] == str(row.id))
    assert p["student_name"] and p["admission_no"] and p["receipt"]["number"]
    assert all(x["mode"] == "cash" for x in a.get(f"{F}/payments", params={"mode": "cash"}).json()["items"])
    d = a.get(f"{F}/payments/{row.id}").json()
    assert d["lines"] and d["refundable_minor"] > 0
    line = d["lines"][0]
    assert line["refundable_minor"] == line["allocated_minor"] and line["invoice_no"] and line["description"]
    teacher = login("teacher@school-a.example")
    assert teacher.get(f"{F}/payments/{row.id}").status_code == 403


def test_refund_queue_reject_and_names(login, owner_db):
    row = _seed_payment(owner_db)
    a = login(ACC, mfa=True)
    line = a.get(f"{F}/payments/{row.id}").json()["lines"][0]
    rf = a.post(f"{F}/refunds", json={"payment_id": str(row.id), "invoice_line_id": line["invoice_line_id"],
                                      "amount_minor": 100, "reason": "Duplicate charge"}).json()
    after = a.get(f"{F}/payments/{row.id}").json()
    assert next(x for x in after["lines"] if x["invoice_line_id"] == line["invoice_line_id"])["refundable_minor"] == line["allocated_minor"] - 100
    mine = next(x for x in a.get(f"{F}/refunds", params={"status": "requested"}).json() if x["id"] == rf["id"])
    assert mine["requested_by_me"] and not mine["can_approve"] and mine["student_name"] and mine["payment_mode"]
    p = login("principal@school-a.example")
    theirs = next(x for x in p.get(f"{F}/refunds").json() if x["id"] == rf["id"])
    assert theirs["can_approve"] and theirs["requested_by_name"]
    assert p.post(f"{F}/refunds/{rf['id']}/reject", json={"reason": "x"}).status_code == 422
    r = p.post(f"{F}/refunds/{rf['id']}/reject", json={"reason": "Not a duplicate"}).json()
    assert r["status"] == "rejected"
    assert p.post(f"{F}/refunds/{rf['id']}/approve", json={"version": r["version"]}).json()["error"]["code"] == "invalid_state"
    assert all(x["status"] == "rejected" for x in p.get(f"{F}/refunds", params={"status": "rejected"}).json())


def test_receipt_number_search(login, owner_db):
    a = login(ACC, mfa=True)
    first = a.get("/api/v1/receipts", params={"limit": 1}).json()["items"][0]
    hits = a.get("/api/v1/receipts", params={"number": first["number"]}).json()["items"]
    assert [h["id"] for h in hits] == [first["id"]]
    assert all(h["financial_status"] == "valid" for h in a.get("/api/v1/receipts", params={"status": "valid"}).json()["items"])
