"""Clinic staff get the minimum necessary records (V4-30.11.01): health-relevant student fields, the clinic day book,
nothing from finance, HR, members, guardians' contacts, exams, counselling or discipline, and no home address.
Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .test_w2_academic_ops import _children
from .w4_support import set_features


def test_clinic_staff_see_minimum_necessary_records(login, owner_db):
    set_features(login, "school-a", {"student.health": "on"})
    sid = _children(owner_db, "parent@school-a.example")[0]
    owner_db.execute(text("UPDATE student SET address = 'Synthetic street 1', blood_group = 'O+', "
                          "custom = '{\"bus_note\": \"synthetic\"}' WHERE id = :s"), {"s": sid})
    owner_db.commit()
    try:
        c = login("clinic@school-a.example")
        for url in ("/api/v1/finance/dues", "/api/v1/people/employees", "/api/v1/institution/members",
                    f"/api/v1/students/{sid}/guardians", "/api/v1/exams/sessions", "/api/v1/discipline",
                    f"/api/v1/campus/clinic/counselling/students/{sid}/notes"):
            assert c.get(url).status_code == 403, url
        d = c.get(f"/api/v1/students/{sid}").json()
        assert d["blood_group"] == "O+" and d["date_of_birth"] and d["enrollments"]
        assert d["address"] == "[restricted]" and d["custom"] == "[restricted]"
        assert c.get("/api/v1/campus/clinic/visits").status_code == 200
        # the principal still sees the address; the gate never sees health fields
        assert login("principal@school-a.example").get(f"/api/v1/students/{sid}").json()["address"] == "Synthetic street 1"
        g = login("gate@school-a.example", mfa=False).get(f"/api/v1/students/{sid}")
        assert g.status_code == 403 or g.json()["blood_group"] == "[restricted]"
    finally:
        owner_db.execute(text("UPDATE student SET address = NULL, blood_group = NULL, custom = '{}' WHERE id = :s"),
                         {"s": sid})
        owner_db.commit()
