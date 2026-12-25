"""Procurement separation of duties (V4-16.04.03): the person who approves or orders a purchase cannot confirm its
delivery, whoever received the goods cannot record or approve the supplier's bill, and the bill is approved by
someone who neither requested, approved nor received the purchase. Synthetic data only."""
from __future__ import annotations

import uuid

from .w4_support import add_member, set_features

CP = "/api/v1/campus"


def test_requester_approver_receiver_and_bill_approver_are_kept_apart(login, owner_db):
    set_features(login, "college-c", {"campus.inventory": "on", "campus.procurement": "on"})
    add_member(owner_db, "college-c", "store@college-c.example", "store_manager")
    add_member(owner_db, "college-c", "campusadmin@college-c.example", "campus_admin", mfa=True)
    add_member(owner_db, "college-c", "campusadmin2@college-c.example", "campus_admin", mfa=True)
    o, sm = login("owner@college-c.example"), login("store@college-c.example")
    ca, ca2 = login("campusadmin@college-c.example"), login("campusadmin2@college-c.example")
    item = o.post(f"{CP}/inventory/items", json={"code": f"INK-{uuid.uuid4().hex[:5]}", "name": "Printer ink",
                                                 "category": "consumable"}).json()
    pr = sm.post(f"{CP}/procurement/requests", json={"title": "Ink for office", "lines": [
        {"item_id": item["id"], "qty": 4, "est_unit_minor": 90000}]}).json()
    assert ca.post(f"{CP}/procurement/requests/{pr['id']}/approve").json()["status"] == "approved"
    v = ca.post(f"{CP}/procurement/vendors", json={"name": f"Ink House {uuid.uuid4().hex[:4]} (synthetic)"}).json()
    q = sm.post(f"{CP}/procurement/requests/{pr['id']}/quotations", json={"vendor_id": v["id"], "lines": [
        {"item_id": item["id"], "qty": 4, "unit_minor": 85000}]}).json()
    po = ca.post(f"{CP}/procurement/requests/{pr['id']}/order", json={"quotation_id": q["id"]}).json()
    grn = {"lines": [{"item_id": item["id"], "qty": 4}]}
    r = ca.post(f"{CP}/procurement/orders/{po['id']}/receipts", json=grn)
    assert r.status_code == 403 and r.json()["error"]["code"] == "separation_of_duties"  # approver cannot receive
    assert sm.post(f"{CP}/procurement/orders/{po['id']}/receipts", json=grn).status_code == 201
    # the receiver may not record the bill (store staff lack the permission anyway); the owner records it
    bill = o.post(f"{CP}/procurement/orders/{po['id']}/bills", json={"bill_no": "INV-INK-1", "amount_minor": 340000})
    assert bill.status_code == 201 and bill.json()["match_status"] == "matched", bill.text
    bid = bill.json()["id"]
    assert o.post(f"{CP}/procurement/bills/{bid}/approve").json()["error"]["code"] == "self_approval_forbidden"
    r = ca.post(f"{CP}/procurement/bills/{bid}/approve")
    assert r.status_code == 403 and r.json()["error"]["code"] == "separation_of_duties"  # approved the request
    assert ca2.post(f"{CP}/procurement/bills/{bid}/approve").json()["status"] == "approved"

    # someone who received goods on an order cannot record its bill
    pr2 = sm.post(f"{CP}/procurement/requests", json={"title": "More ink", "lines": [
        {"item_id": item["id"], "qty": 1, "est_unit_minor": 90000}]}).json()
    assert ca2.post(f"{CP}/procurement/requests/{pr2['id']}/approve").status_code == 200
    q2 = sm.post(f"{CP}/procurement/requests/{pr2['id']}/quotations", json={"vendor_id": v["id"], "lines": [
        {"item_id": item["id"], "qty": 1, "unit_minor": 85000}]}).json()
    po2 = ca2.post(f"{CP}/procurement/requests/{pr2['id']}/order", json={"quotation_id": q2["id"]}).json()
    assert ca.post(f"{CP}/procurement/orders/{po2['id']}/receipts", json={"lines": [{"item_id": item["id"], "qty": 1}]}
                   ).status_code == 201
    r = ca.post(f"{CP}/procurement/orders/{po2['id']}/bills", json={"bill_no": "INV-INK-2", "amount_minor": 85000})
    assert r.status_code == 403 and r.json()["error"]["code"] == "separation_of_duties"
