"""Lost & found (V4-17.02.04, D-LOST-01): the desk logs an item with a scanned photo and hidden marks; the community
list shows only item, place and date; a family claims with proof; a different desk person checks the claim against the
hidden marks; collection records who took it and who handed it over; unclaimed items are disposed of only after
30 days, with a reason. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .w4_support import add_member, set_features

L = "/api/v1/campus/lost-found"
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _up(s, data, name, ctype):
    r = s.c.post(f"{L}/uploads", files={"file": (name, data, ctype)}, headers={"X-CSRF-Token": s.csrf})
    assert r.status_code == 201, r.text
    return r.json()["file_id"]


def test_claims_are_checked_by_a_second_person_and_listings_stay_minimal(login, owner_db):
    set_features(login, "school-a", {"campus.lost_found": "on"})
    try:
        add_member(owner_db, "school-a", "lostdesk@school-a.example", "campus_admin", mfa=True)
        desk, desk2 = login("owner@school-a.example"), login("lostdesk@school-a.example")
        parent, teacher = login("parent@school-a.example"), login("teacher@school-a.example")
        photo = _up(desk, PNG, "bottle.png", "image/png")
        item = desk.post(L, json={"description": "Blue steel water bottle", "location": "Ground floor corridor",
                                  "hidden_marks": "Name sticker 'A.R.' under the base", "photo_file_id": photo})
        assert item.status_code == 201, item.text
        iid = item.json()["id"]
        # a photo cannot be reused for a second item
        again = desk.post(L, json={"description": "Other", "location": "Hall", "photo_file_id": photo})
        assert again.status_code == 422 and again.json()["error"]["code"] == "file_invalid"

        row = next(x for x in parent.get(L).json() if x["id"] == iid)
        assert set(row) == {"id", "description", "location", "status", "found_at", "my_claim"}  # nothing else leaks
        assert parent.get(f"{L}/{iid}/verification").status_code == 403

        proof = _up(parent, PDF, "receipt.pdf", "application/pdf")
        c = parent.post(f"{L}/{iid}/claim", json={"claimant_name": "Parent of Arjun", "proof_file_id": proof,
                                                  "claim_details": "Has the initials A.R. under the base"})
        assert c.status_code == 200, c.text
        assert teacher.post(f"{L}/{iid}/claim", json={"claimant_name": "Teacher", "claim_details": "Mine too"}).status_code == 409
        assert all(x["id"] != iid for x in teacher.get(L).json())  # claimed items leave the community list
        assert next(x for x in parent.get(L).json() if x["id"] == iid)["my_claim"]

        v = desk.get(f"{L}/{iid}/verification").json()
        assert v["hidden_marks"].startswith("Name sticker") and v["has_photo"] and v["has_proof"]
        assert desk.get(f"{L}/{iid}/files/proof").json()["url"]
        assert desk.post(f"{L}/{iid}/collect", json={"collected_by_name": "Someone", "id_checked": True}).status_code == 409
        ok = desk2.post(f"{L}/{iid}/verify", json={"verified": True, "note": "Initials match"})
        assert ok.status_code == 200 and ok.json()["status"] == "verified", ok.text
        got = desk.post(f"{L}/{iid}/collect", json={"collected_by_name": "Ravi Rao (father)", "id_checked": True})
        assert got.status_code == 200 and got.json()["status"] == "collected"
        owner_db.rollback()
        acts = [a for (a,) in owner_db.execute(text("SELECT action FROM audit_event WHERE target_id=:i ORDER BY created_at"),
                                               {"i": iid})]
        assert acts[0] == "lost_found.logged" and {"lost_found.claimed", "lost_found.claim_verified",
                                                   "lost_found.collected"} <= set(acts)
        coll = owner_db.execute(text("SELECT collected_by_name, handed_over_by IS NOT NULL FROM lost_item WHERE id=:i"),
                                {"i": iid}).one()
        assert coll == ("Ravi Rao (father)", True)

        # the desk cannot verify its own claim
        own = desk.post(L, json={"description": "Black umbrella", "location": "Library"}).json()["id"]
        desk.post(f"{L}/{own}/claim", json={"claimant_name": "Owner", "claim_details": "My umbrella, broken spoke"})
        self_check = desk.post(f"{L}/{own}/verify", json={"verified": True})
        assert self_check.status_code == 403 and self_check.json()["error"]["code"] == "separation_of_duties"

        # unclaimed items: disposal only after 30 days, with a reason
        old = desk.post(L, json={"description": "Pencil box", "location": "Room 8-A"}).json()["id"]
        early = desk.post(f"{L}/{old}/dispose", json={"reason": "Donated to stationery bank"})
        assert early.status_code == 422 and early.json()["error"]["code"] == "too_early"
        owner_db.execute(text("UPDATE lost_item SET created_at = now() - interval '31 days' WHERE id=:i"), {"i": old})
        owner_db.commit()
        assert desk.post(f"{L}/{old}/dispose", json={"reason": "Donated to stationery bank"}).json()["status"] == "disposed"
    finally:
        set_features(login, "school-a", {"campus.lost_found": "inherit"})
