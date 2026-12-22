"""Studios screen: forms list carries live version, schema and response count; approval-flow list carries the
graph and author flag for the second-person publish rule. Synthetic data only."""
from __future__ import annotations

import uuid

CHAIN = {"nodes": [{"id": "start", "type": "start"},
                   {"id": "step1", "type": "approval", "assignee": {"role": "hod"}, "sla_hours": 24},
                   {"id": "step2", "type": "approval", "assignee": {"role": "principal"}, "sla_hours": 48},
                   {"id": "done", "type": "end", "outcome": "approved"}, {"id": "rejected", "type": "end", "outcome": "rejected"}],
         "edges": [{"from": "start", "to": "step1"}, {"from": "step1", "to": "step2", "on": "approved"},
                   {"from": "step1", "to": "rejected", "on": "rejected"}, {"from": "step2", "to": "done", "on": "approved"},
                   {"from": "step2", "to": "rejected", "on": "rejected"}]}


def test_forms_list_shape(login):
    s = login("studio@school-a.example")
    key = f"screen-{uuid.uuid4().hex[:6]}"
    fid = s.post("/api/v1/studio/forms", json={"key": key, "name": "Screen survey", "purpose": "survey"}).json()["id"]
    schema = {"fields": [{"key": "rating", "type": "dropdown", "label": {"en": "Rating"}, "options": ["Good", "Poor"], "required": True}]}
    assert s.post(f"/api/v1/studio/forms/{fid}/versions", json={"schema": schema}).status_code == 201
    row = next(f for f in s.get("/api/v1/studio/forms").json() if f["id"] == fid)
    assert row["live_version"] is None and row["submissions"] == 0
    assert row["versions"][0]["schema"]["fields"][0]["label"]["en"] == "Rating"
    s.post(f"/api/v1/studio/forms/{fid}/versions/1/retire")


def test_chain_builder_graph_validates_and_flags_author(login):
    s = login("studio@school-a.example")
    roles = s.get("/api/v1/workflows/roles").json()
    assert "hod" in roles and "principal" in roles
    key = f"screen.{uuid.uuid4().hex[:6]}"
    assert s.post("/api/v1/workflows", json={"key": key, "name": "Screen chain"}).status_code == 201
    r = s.post(f"/api/v1/workflows/{key}/versions", json={"graph": CHAIN})
    assert r.status_code == 201, r.text
    w = next(x for x in s.get("/api/v1/workflows").json() if x["key"] == key)
    v = w["versions"][0]
    assert v["created_by_me"] is True and v["graph"]["nodes"][1]["assignee"]["role"] == "hod"
    assert s.post(f"/api/v1/workflows/{key}/versions/1/retire").status_code == 200
