"""Notices & messages and Helpdesk screens: bulk approval queue, wording approval by a second person, ticket thread names."""
from .w4_support import set_features

C = "/api/v1/connect"


def test_bulk_queue_and_wording_need_a_second_person(login):
    o, p = login("owner@school-a.example"), login("principal@school-a.example")
    b = o.post(f"{C}/bulk/preview", json={"template_key": "general_notice", "channel": "inapp",
                                          "audience": {"type": "all_guardians"}, "data": {"message": "Sports day on Friday"}})
    assert b.status_code == 201, b.text
    bid = b.json()["id"]
    mine = next(x for x in o.get(f"{C}/bulk").json()["items"] if x["id"] == bid)
    assert mine["requested_by_me"] is True and mine["audience"] == "All guardians"
    assert mine["preview"]["sample"] == "Sports day on Friday" and mine["requested_by"]
    assert o.post(f"{C}/bulk/{bid}/approve").json()["error"]["code"] == "self_approval_denied"
    theirs = next(x for x in p.get(f"{C}/bulk").json()["items"] if x["id"] == bid)
    assert theirs["requested_by_me"] is False
    assert p.post(f"{C}/bulk/{bid}/approve").json()["status"] == "sent"
    assert all(x["id"] != bid for x in p.get(f"{C}/bulk").json()["items"])  # default view is the waiting queue
    assert any(x["id"] == bid and x["status"] == "sent" for x in p.get(f"{C}/bulk", params={"status": ""}).json()["items"])

    t = o.post(f"{C}/templates", json={"key": "general_notice", "channel": "inapp", "body": "Notice: {{message}}"}).json()
    assert t["status"] == "draft"
    assert o.post(f"{C}/templates/{t['id']}/approve").json()["error"]["code"] == "self_approval_denied"
    assert p.post(f"{C}/templates/{t['id']}/approve").json()["status"] == "approved"


def test_helpdesk_thread_names_assignees_and_privacy(login):
    set_features(login, "school-a", {"connect.helpdesk": "on"})
    teacher, o = login("teacher@school-a.example"), login("owner@school-a.example")
    t = teacher.post(f"{C}/tickets", json={"category": "it_support", "subject": "Projector in 6A", "body": "No signal"}).json()
    assert any(x["id"] == t["id"] and x["raised_by_me"] for x in teacher.get(f"{C}/tickets").json()["items"])
    people = o.get(f"{C}/ticket-assignees").json()
    assert people and all(set(x) == {"user_id", "name"} for x in people)
    assert teacher.get(f"{C}/ticket-assignees").status_code == 403
    principal = next(x for x in people if "Principal" in x["name"] or "principal" in x["name"].lower())
    assert o.post(f"{C}/tickets/{t['id']}/assign", json={"user_id": principal["user_id"]}).json()["status"] == "assigned"
    o.post(f"{C}/tickets/{t['id']}/messages", json={"body": "Checking cable", "internal": True})
    d = o.get(f"{C}/tickets/{t['id']}").json()
    assert d["raised_by"] and d["assignee"] == principal["name"] and d["messages"][0]["author"] == d["raised_by"]
    assert [m["internal"] for m in d["messages"]] == [False, True]
    assert len(teacher.get(f"{C}/tickets/{t['id']}").json()["messages"]) == 1  # staff note hidden from the requester

    s = teacher.post(f"{C}/tickets", json={"category": "counselling", "subject": "Personal", "body": "Need to talk"}).json()
    row = next(x for x in o.get(f"{C}/tickets").json()["items"] if x["id"] == s["id"])
    assert row["redacted"] and row["subject"] == "Sensitive ticket"
    assert o.get(f"{C}/tickets/{s['id']}").status_code == 404
