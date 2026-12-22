"""Document Studio screen: template list names authors/approvers, vocabulary lists the allowlist, and the
second-person approval is visible to the author. Synthetic data only."""
from __future__ import annotations

API = "/api/v1/documents"
SCHEMA = {"blocks": [{"type": "heading", "path": "institution.name"}, {"type": "text", "text": "Screen test"}]}


def test_vocabulary_and_template_rows(login):
    acc = login("accounts@school-a.example")
    voc = acc.get(f"{API}/template-vocabulary").json()
    assert "student.name" in voc["field_paths"] and "heading" in voc["block_types"] and "A4" in voc["page_sizes"]
    assert any(d["code"] == "bonafide" for d in voc["doc_types"])

    rows = acc.get(f"{API}/templates").json()
    seeded = next(r for r in rows if r["doc_type"] == "fee_receipt")
    assert seeded["doc_type_label"] == "Fee Receipt" and seeded["live_version"] >= 1
    assert seeded["versions"][0]["author"] == "System" or seeded["versions"][0]["author"]

    v = acc.post(f"{API}/templates", json={"doc_type": "bonafide", "name": "Bonafide screen test", "page_size": "A4",
                                           "schema": SCHEMA}).json()
    mine = next(r for r in acc.get(f"{API}/templates").json() if r["id"] == v["template_id"])
    draft = mine["versions"][0]
    assert draft["authored_by_me"] is True and draft["author"] and mine["live_version"] is None
    assert acc.post(f"{API}/template-versions/{v['id']}/approve").status_code == 409  # self-approval refused

    p = login("owner@school-a.example")
    r = p.post(f"{API}/template-versions/{v['id']}/approve")
    assert r.status_code == 200, r.text
    row = next(x for x in p.get(f"{API}/templates").json() if x["id"] == v["template_id"])["versions"][0]
    assert row["approver"] and row["authored_by_me"] is False
    assert acc.post(f"{API}/template-versions/{v['id']}/retire").status_code == 200


def test_vocabulary_needs_studio_permission(login):
    t = login("teacher@school-a.example")
    assert t.get(f"{API}/template-vocabulary").status_code == 403
