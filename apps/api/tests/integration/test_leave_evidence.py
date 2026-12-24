"""Leave with supporting evidence (V4-07.04.01): the family uploads a scanned, private document, only the uploader can
attach it, and only staff who can see the student can open it (signed link, audited). Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .test_w2_academic_ops import A, _children
from .test_w3_lms import EICAR, PDF


def test_leave_request_carries_private_supporting_evidence(login, owner_db):
    child = _children(owner_db, "parent@school-a.example")[0]
    g = login("parent@school-a.example", mfa=False)
    g2 = login("parent2@school-a.example", mfa=False)

    def up(s, data, name="note.pdf", ctype="application/pdf"):
        return s.c.post(f"{A}/leave/evidence", files={"file": (name, data, ctype)}, headers={"X-CSRF-Token": s.csrf})

    bad = up(g, EICAR, "virus.pdf")
    assert bad.status_code == 422, bad.text
    assert up(g, b"MZ\x90\x00", "a.exe", "application/x-msdownload").status_code == 422
    r = up(g, PDF)
    assert r.status_code == 201 and r.json()["scan_status"] == "clean", r.text
    fid = r.json()["file_id"]
    body = {"student_id": child, "from_date": "2026-11-02", "to_date": "2026-11-02", "reason": "Medical appointment",
            "evidence_file_id": fid}
    # another family cannot attach someone else's upload, even for their own child
    other_child = _children(owner_db, "parent2@school-a.example")[0]
    owner_db.rollback()
    assert g2.post(f"{A}/leave", json={**body, "student_id": other_child}).json()["error"]["code"] == "evidence_invalid"
    lv = g.post(f"{A}/leave", json=body)
    assert lv.status_code == 201 and lv.json()["has_evidence"] is True, lv.text
    lid = lv.json()["id"]
    # the same upload cannot be reused for a second request
    assert g.post(f"{A}/leave", json={**body, "from_date": "2026-11-03", "to_date": "2026-11-03"}
                  ).json()["error"]["code"] == "evidence_invalid"
    t = login("teacher@school-a.example")
    v = t.get(f"{A}/leave/{lid}/evidence")
    assert v.status_code == 200 and v.json()["url"], v.text
    assert g2.get(f"{A}/leave/{lid}/evidence").status_code == 404
    n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action='leave.evidence_viewed' AND target_id=:i"),
                         {"i": lid}).scalar()
    assert n == 1
    owner_db.execute(text("UPDATE student_leave_request SET status='cancelled' WHERE id=:i"), {"i": lid})
    owner_db.commit()
