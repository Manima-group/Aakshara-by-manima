"""Counter screen flow: open shift -> current shift shows each collection with its receipt and tender totals ->
close with a count -> accountant sees the cashier's name and approves (never the cashier)."""
import uuid

from .test_w1_finance import ACC, _invoice, _student


def test_current_shift_lists_collections_and_closes_for_approval(login, owner_db):
    sid = _student(owner_db, "school-a", 7)
    a = login(ACC)
    _invoice(a, sid, 300000)
    c = login("cashier@school-a.example")
    assert c.get("/api/v1/finance/shifts/current").json()["shift"] is None
    shift = c.post("/api/v1/finance/shifts", json={"counter": "Front desk", "opening_float_minor": 5000}).json()
    r = c.post("/api/v1/finance/collections", headers={"Idempotency-Key": uuid.uuid4().hex},
               json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 120000}]})
    assert r.status_code == 201, r.text
    r = c.post("/api/v1/finance/collections", headers={"Idempotency-Key": uuid.uuid4().hex},
               json={"student_id": sid, "tenders": [{"mode": "cheque", "amount_minor": 30000, "reference": "CHQ 001122"}]})
    assert r.status_code == 201, r.text

    cur = c.get("/api/v1/finance/shifts/current").json()
    assert cur["shift"]["id"] == shift["id"] and cur["shift"]["created_at"]
    assert cur["totals"] == {"cash": 120000, "cheque": 30000}
    cash = next(x for x in cur["collections"] if x["mode"] == "cash")
    assert cash["receipt_no"] and cash["student_name"] and cash["admission_no"]
    assert next(x for x in cur["collections"] if x["mode"] == "cheque")["receipt_no"] is None

    closed = c.post(f"/api/v1/finance/shifts/{shift['id']}/close", json={"counted_cash_minor": 125000}).json()
    assert closed["status"] == "closed" and closed["variance_minor"] == 0
    assert c.get("/api/v1/finance/shifts/current").json()["shift"] is None
    mine = next(s for s in c.get("/api/v1/finance/shifts").json() if s["id"] == shift["id"])
    assert mine["mine"] is True
    assert c.post(f"/api/v1/finance/shifts/{shift['id']}/approve").status_code == 403
    row = next(s for s in a.get("/api/v1/finance/shifts").json() if s["id"] == shift["id"])
    assert row["cashier"] and row["mine"] is False
    assert a.post(f"/api/v1/finance/shifts/{shift['id']}/approve").json()["status"] == "approved"
