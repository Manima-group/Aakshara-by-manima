"""List endpoints feed the web workspaces: totals/names must come from authoritative records (UI shows no blanks)."""

def test_invoice_list_totals_match_lines_and_receipts_show_snapshot_names(login):
    s = login("accounts@school-a.example")
    inv = s.get("/api/v1/finance/invoices").json()["items"]
    assert inv, "seeded invoices expected"
    for i in inv[:10]:
        detail = s.get(f"/api/v1/finance/invoices/{i['id']}").json()
        lines = [ln for ln in detail["lines"]]
        assert i["total_minor"] == sum(ln["amount_minor"] for ln in lines)
        assert i["paid_minor"] == sum(ln["paid_minor"] for ln in lines)
        assert i["due_minor"] == sum(ln["collectible_minor"] for ln in lines if ln["status"] != "cancelled")
        assert i["total_minor"] >= i["due_minor"] >= 0
        if i["student_id"]:
            assert i["student_name"] and i["admission_no"]
    rc = s.get("/api/v1/receipts").json()["items"]
    assert rc and all(r["student_name"] and r["admission_no"] for r in rc if r["student_id"])
