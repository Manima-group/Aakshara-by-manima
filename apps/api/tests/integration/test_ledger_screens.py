"""Ledger & close and Reconciliation screens: accounts, journals with lines, journal request queue, close checklist, bank lines."""
import uuid

ACC = "accounts@school-a.example"
F = "/api/v1/finance"


def test_ledger_lists_and_journal_reject(login):
    a, o = login(ACC), login("owner@school-a.example")
    accts = a.get(f"{F}/ledger/accounts").json()
    assert any(x["code"] == "1110" for x in accts) and all({"code", "name", "kind"} <= set(x) for x in accts)
    js = a.get(f"{F}/ledger/journals", params={"limit": 5}).json()
    assert js and all(sum(ln["debit_minor"] for ln in j["lines"]) == sum(ln["credit_minor"] for ln in j["lines"]) for j in js)
    assert all(any(ln["account"] == "1110" for ln in j["lines"]) for j in a.get(f"{F}/ledger/journals", params={"account": "1110"}).json())
    m = a.post(f"{F}/ledger/journal-requests", json={"memo": "Stationery expense", "lines": [
        {"account": "1110", "credit_minor": 5000}, {"account": "2200", "debit_minor": 5000}]}).json()
    mine = next(x for x in a.get(f"{F}/ledger/journal-requests").json() if x["id"] == m["id"])
    assert mine["requested_by_me"] and not mine["can_approve"] and mine["total_minor"] == 5000 and mine["lines"][0]["name"]
    theirs = next(x for x in o.get(f"{F}/ledger/journal-requests", params={"status": "requested"}).json() if x["id"] == m["id"])
    assert theirs["can_approve"] and theirs["requested_by"]
    assert o.post(f"{F}/ledger/journal-requests/{m['id']}/reject", json={"reason": "Wrong account"}).json()["status"] == "rejected"
    assert o.post(f"{F}/ledger/journal-requests/{m['id']}/approve").json()["error"]["code"] == "invalid_state"


def test_close_checklist_preview_and_bank_lines(login):
    a = login(ACC)
    p = next(x for x in a.get(f"{F}/periods").json() if x["status"] == "open")
    c = a.get(f"{F}/periods/{p['id']}/checklist").json()
    assert set(c) >= {"pending_cheques", "unmatched_bank_lines", "trial_balance_balanced", "unposted_journal_requests",
                      "pending_adjustments", "receivables_minor", "advances_minor", "deposits_held_minor"}
    assert next(x for x in a.get(f"{F}/periods").json() if x["id"] == p["id"])["status"] == "open"  # preview does not close
    ref = f"UTR-{uuid.uuid4().hex[:8]}"
    a.post(f"{F}/bank-lines/import", json={"items": [{"bank_ref": ref, "amount_minor": 12345, "value_date": p["start_date"],
                                                      "narration": "NEFT unknown payer"}]})
    row = next(b for b in a.get(f"{F}/bank-lines").json() if b["bank_ref"] == ref)
    assert row["status"] == "suspense" and row["narration"] == "NEFT unknown payer"
    assert a.get(f"{F}/periods/{p['id']}/checklist").json()["unmatched_bank_lines"] >= 1
    assert all(b["status"] == "matched" for b in a.get(f"{F}/bank-lines", params={"status": "matched"}).json())
    assert login("teacher@school-a.example").get(f"{F}/bank-lines").status_code == 403
