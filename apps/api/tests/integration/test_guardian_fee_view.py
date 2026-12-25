"""Guardian fee view (V4-11.02.06): a guardian sees their child's dues, a line they disputed, and the flexible
payment schedule the school set up, while another family sees none of it. Synthetic data only."""
from __future__ import annotations

from .w4_support import children_of, set_features

F = "/api/v1/finance"


def test_guardian_sees_dues_dispute_and_schedule_for_own_child_only(login, owner_db):
    set_features(login, "school-a", {"finance.flex": "on"})
    kid = children_of(owner_db, "school-a", "parent@school-a.example")[-1]
    a = login("accounts@school-a.example")
    inv = a.post(f"{F}/invoices", json={"student_id": kid, "lines": [
        {"fee_head": "TUITION", "amount_minor": 300_000, "description": "Term 3 tuition (synthetic)", "due_date": "2099-01-10"},
        {"fee_head": "MISC", "amount_minor": 5_000, "description": "Club kit (synthetic)", "due_date": "2099-01-10"}]})
    assert inv.status_code == 201, inv.text
    inv = inv.json()
    kit = next(ln["id"] for ln in inv["lines"] if ln["fee_head"] == "MISC")
    plan = a.post(f"{F}/flex/plans", json={"invoice_id": inv["id"], "deposit_minor": 0, "count": 3,
                                           "first_due": "2099-01-10"}).json()
    g = login("parent@school-a.example", mfa=False)
    assert g.post(f"{F}/invoice-lines/{kit}/dispute", json={"reason": "Kit was never handed over"}).status_code == 200

    me = next(s for s in g.get(f"{F}/guardian/fee-summary").json()["students"] if s["student_id"] == kid)
    line = next(ln for ln in me["open_lines"] if ln["id"] == kit)
    assert line["disputed"] is True and line["collectible_minor"] == 5_000
    shown = next(p for p in me["plans"] if p["id"] == plan["id"])
    assert [i["amount_minor"] for i in shown["installments"]] == [i["amount_minor"] for i in plan["installments"]]
    assert shown["due_minor"] == 305_000 and len(shown["installments"]) == 3
    assert g.get(f"{F}/flex/plans/{plan['id']}").status_code == 200

    other = login("parent2@school-a.example", mfa=False)
    assert all(s["student_id"] != kid for s in other.get(f"{F}/guardian/fee-summary").json()["students"])
    assert other.get(f"{F}/flex/plans/{plan['id']}").status_code == 404
