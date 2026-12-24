"""Required demonstration tenants (V4-38.02.01/02, A-24.06.01/02): School A runs admissions, attendance, fees,
receipts, transport and LMS; School B only student records, attendance, fees and receipts. Checked through the
effective-feature contract each member's screens use, and by calling the modules themselves. Synthetic data only."""
from __future__ import annotations

SHOWN = {"student.master", "academics.attendance", "finance.fees", "documents.receipts"}
SCHOOL_A_EXTRA = {"admissions.crm", "campus.transport", "lms.core"}


def _on(s):
    feats = s.get("/api/v1/me/capabilities").json()["features"]
    return {k for k, v in feats.items() if v["state"] == "enabled"}


def test_school_a_and_school_b_demonstrate_different_module_sets(login):
    a = login("owner@school-a.example")
    b = login("owner@school-b.example")
    on_a, on_b = _on(a), _on(b)
    assert SHOWN | SCHOOL_A_EXTRA <= on_a, (SHOWN | SCHOOL_A_EXTRA) - on_a
    assert SHOWN <= on_b, SHOWN - on_b
    assert not (SCHOOL_A_EXTRA & on_b), SCHOOL_A_EXTRA & on_b
    # the server enforces the same split, not just the menus
    for url in ("/api/v1/admissions/leads", "/api/v1/campus/transport/routes", "/api/v1/lms/courses"):
        assert a.get(url).status_code == 200, url
        r = b.get(url)
        assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled", (url, r.text)
    for url in ("/api/v1/students?limit=1", "/api/v1/academics/attendance/corrections", "/api/v1/finance/dues",
                "/api/v1/receipts"):
        assert b.get(url).status_code == 200, url
