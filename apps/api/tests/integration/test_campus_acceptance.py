"""Campus least-privilege checks that prove single spec sentences (V4-15 / V4-16)."""
from __future__ import annotations

from .w4_support import children_of, set_features

LIB = "/api/v1/campus/library"


def _ok(code):
    return code in (403, 404)


def test_borrowing_records_restricted_to_library_staff(login, owner_db):
    """V4-16.01.04: only library staff see who borrowed what; borrowers see only their own loans."""
    set_features(login, "school-a", {"campus.library": "on"})
    assert login("library@school-a.example").get(f"{LIB}/loans").status_code == 200
    for email in ("teacher@school-a.example", "parent@school-a.example", "student@school-a.example",
                  "gate@school-a.example", "hostel@school-a.example"):
        s = login(email, mfa=False) if email.split("@")[0] in ("teacher", "parent", "student") else login(email)
        assert _ok(s.get(f"{LIB}/loans").status_code), email
        assert _ok(s.get(f"{LIB}/overdue").status_code), email
    mine = login("student@school-a.example", mfa=False).get(f"{LIB}/my/loans")
    assert mine.status_code == 200 and isinstance(mine.json(), list)


def test_gate_staff_see_only_operational_details(login, owner_db):
    """V4-15.02.03: gate staff work the gate but cannot open finance, medical, HR or academic records."""
    set_features(login, "school-a", {"campus.gate": "on", "campus.visitors": "on", "student.health": "on"})
    g = login("gate@school-a.example")
    child = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    assert g.get("/api/v1/campus/gate/visitors/on-campus").status_code == 200
    assert g.get(f"/api/v1/campus/gate/students/{child}/pickups").status_code == 200
    assert _ok(g.get("/api/v1/campus/gate/log").status_code)  # the full gate log is for administrators
    for url in ("/api/v1/finance/invoices", f"/api/v1/finance/students/{child}/balance", "/api/v1/receipts",
                f"/api/v1/campus/clinic/students/{child}", "/api/v1/campus/clinic/visits",
                "/api/v1/people/employees", f"/api/v1/exams/students/{child}/results"):
        assert _ok(g.get(url).status_code), url


def test_warden_cannot_open_unrelated_academic_or_finance_records(login, owner_db):
    """V4-16.02.05: the hostel warden runs the hostel only."""
    from sqlalchemy import text

    w = login("hostel@college-c.example")
    child = str(owner_db.execute(text("SELECT s.id FROM student s JOIN app_user u ON u.id=s.user_id "
                                      "WHERE u.email='student@college-c.example'")).scalar())
    assert w.get("/api/v1/campus/hostel/occupancy").status_code == 200
    for url in ("/api/v1/finance/invoices", f"/api/v1/finance/students/{child}/balance",
                f"/api/v1/exams/students/{child}/results", "/api/v1/people/employees",
                f"/api/v1/campus/clinic/students/{child}", "/api/v1/lms/courses"):
        assert _ok(w.get(url).status_code), url


def test_notice_scheduled_publish_and_expiry_by_audience(login, owner_db):
    """V4-17.03.01: a notice appears to its audience only between publish_at and expires_at."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import text

    C = "/api/v1/connect"
    p = login("principal@school-a.example")
    g = login("parent@school-a.example", mfa=False)
    t = login("teacher@school-a.example", mfa=False)
    now = datetime.now(UTC)
    later = p.post(f"{C}/notices", json={"title": "Sports day schedule", "body": "Details soon", "audience": "guardians",
                                         "publish_at": (now + timedelta(days=1)).isoformat()}).json()
    live = p.post(f"{C}/notices", json={"title": "PTM on Saturday", "body": "Bring the diary", "audience": "guardians",
                                        "expires_at": (now + timedelta(days=2)).isoformat()}).json()
    ids = lambda s: {n["id"] for n in s.get(f"{C}/notices").json()["items"]}  # noqa: E731
    seen = ids(g)
    assert live["id"] in seen and later["id"] not in seen  # scheduled one is not visible yet
    assert live["id"] not in ids(t)  # wrong audience
    owner_db.execute(text("UPDATE notice SET publish_at = now() - interval '1 minute' WHERE id=:i"), {"i": later["id"]})
    owner_db.execute(text("UPDATE notice SET expires_at = now() - interval '1 minute' WHERE id=:i"), {"i": live["id"]})
    owner_db.commit()
    seen = ids(g)
    assert later["id"] in seen and live["id"] not in seen  # published on schedule, expired one gone
    bad = p.post(f"{C}/notices", json={"title": "Bad window", "body": "x", "publish_at": now.isoformat(),
                                       "expires_at": (now - timedelta(hours=1)).isoformat()})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "notice_window_invalid"
