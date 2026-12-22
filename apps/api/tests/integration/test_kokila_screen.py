"""Kokila screen: every suggested example question routes to its own tool; the log names who asked."""
from __future__ import annotations

import pytest

from aakshara.modules.ai import service as svc

from .test_w3_connect_ai import set_feature


@pytest.fixture
def kokila(owner_db):
    for k in ("ai.kokila", "ai.management", "ai.fees", "ai.admissions"):
        set_feature(owner_db, "school-a", k, "on")
    yield
    for k in ("ai.admissions", "ai.fees", "ai.management", "ai.kokila"):
        set_feature(owner_db, "school-a", k, "off")


def test_examples_route_to_their_tool():
    for name, q in svc.EXAMPLES.items():
        assert svc.route(q) == ("tool", name), (name, q)


def test_catalog_examples_and_named_log(login, kokila):
    o = login("owner@school-a.example")
    items = o.get("/api/v1/ai/kokila/tools").json()["items"]
    assert all(t["example"] for t in items)
    a = o.post("/api/v1/ai/kokila/ask", json={"question": "How many students do we have?"}).json()
    assert a["outcome"] == "answered"
    log = o.get("/api/v1/ai/kokila/calls").json()["items"]
    assert log[0]["user"] and log[0]["outcome"] == "answered"


def test_tools_answer_from_real_tables(login, kokila, owner_db):
    """Regression: absences, collections and child tools used model names that do not exist and always said
    'module unavailable'."""
    from sqlalchemy import text

    o = login("owner@school-a.example")
    for q in ("Who is absent today?", "What are today's collections?", "How many applications are pending review?"):
        a = o.post("/api/v1/ai/kokila/ask", json={"question": q}).json()
        assert a["outcome"] == "answered", (q, a)
    child = owner_db.execute(text(
        "select gs.student_id from guardian_student gs join guardian g on g.id = gs.guardian_id "
        "join app_user u on u.id = g.user_id where u.email = 'parent@school-a.example' limit 1")).scalar_one()
    g = login("parent@school-a.example", mfa=False)
    for q in ("What is my child's attendance?", "What fees are due for my child?"):
        a = g.post("/api/v1/ai/kokila/ask", json={"question": q, "student_id": str(child)}).json()
        assert a["outcome"] == "answered", (q, a)
