"""Form Studio files, closing time and retirement (V4-20.01.05, V4-20.01.06): a file answer must be the respondent's
own scanned upload and is bound to that one submission; public forms take no files; a version stops taking answers
at its closing time and once retired. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .test_w3_lms import EICAR, PDF

S = "/api/v1/studio"


def _form(studio, schema, public=False):
    key = f"f-{uuid.uuid4().hex[:6]}"
    fid = studio.post(f"{S}/forms", json={"key": key, "name": "Club sign-up (synthetic)", "purpose": "general",
                                          "is_public": public}).json()["id"]
    v = studio.post(f"{S}/forms/{fid}/versions", json={"schema": schema})
    assert v.status_code == 201, v.text
    assert studio.post(f"{S}/forms/{fid}/versions/1/publish").json()["status"] == "published"
    return fid, key


def _up(s, data, name="consent.pdf", ctype="application/pdf"):
    return s.c.post(f"{S}/forms/uploads", files={"file": (name, data, ctype)}, headers={"X-CSRF-Token": s.csrf})


FILE_SCHEMA = {"fields": [{"key": "name", "type": "text", "required": True, "label": {"en": "Name"}},
                          {"key": "signed_slip", "type": "file", "required": True, "label": {"en": "Signed slip"}}]}


def _submit(s, key, data):
    return s.post(f"{S}/forms/{key}/submissions", json={"data": data}, headers={"Idempotency-Key": uuid.uuid4().hex})


def test_file_answers_are_own_scanned_uploads_bound_to_one_submission(login, owner_db):
    studio = login("studio@school-a.example")
    fid, key = _form(studio, FILE_SCHEMA)
    g, g2 = login("parent@school-a.example", mfa=False), login("parent2@school-a.example", mfa=False)
    assert _up(g, EICAR, "virus.pdf").status_code == 422
    mine = _up(g, PDF).json()["file_id"]
    theirs = _up(g2, PDF).json()["file_id"]
    r = _submit(g, key, {"name": "Asha", "signed_slip": theirs})
    assert r.status_code == 422 and r.json()["error"]["code"] == "file_invalid"  # someone else's upload
    r = _submit(g, key, {"name": "Asha", "signed_slip": str(uuid.uuid4())})
    assert r.json()["error"]["code"] == "file_invalid"
    ok = _submit(g, key, {"name": "Asha", "signed_slip": mine})
    assert ok.status_code == 201, ok.text
    owner_db.rollback()
    owner = owner_db.execute(text("SELECT owner_type, owner_id::text FROM stored_file WHERE id = :f"), {"f": mine}).one()
    assert owner == ("form_submission", ok.json()["submission_id"])
    again = _submit(g, key, {"name": "Asha again", "signed_slip": mine})
    assert again.json()["error"]["code"] == "file_invalid"  # already used by the first submission


def test_public_forms_take_no_files(login, app):
    from fastapi.testclient import TestClient
    studio = login("studio@school-a.example")
    _, key = _form(studio, FILE_SCHEMA, public=True)
    r = TestClient(app).post(f"/api/v1/public/forms/school-a/{key}/submissions",
                             json={"data": {"name": "Visitor", "signed_slip": str(uuid.uuid4())}, "captcha_token": "sandbox-pass"},
                             headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 422 and r.json()["error"]["code"] == "file_not_allowed_public", r.text


def test_closing_time_and_retirement_stop_new_answers(login):
    studio = login("studio@school-a.example")
    bad = {"fields": FILE_SCHEMA["fields"][:1], "closes_at": "next week"}
    fid0 = studio.post(f"{S}/forms", json={"key": f"f-{uuid.uuid4().hex[:6]}", "name": "Bad", "purpose": "general"}).json()["id"]
    assert studio.post(f"{S}/forms/{fid0}/versions", json={"schema": bad}).json()["error"]["code"] == "schema_invalid"
    closes = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    _, key = _form(studio, {"fields": FILE_SCHEMA["fields"][:1], "closes_at": closes})
    g = login("parent@school-a.example", mfa=False)
    r = _submit(g, key, {"name": "Late"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "form_closed"

    fid, key = _form(studio, {"fields": FILE_SCHEMA["fields"][:1],
                              "closes_at": (datetime.now(UTC) + timedelta(days=3)).isoformat()})
    assert _submit(g, key, {"name": "On time"}).status_code == 201
    assert studio.post(f"{S}/forms/{fid}/versions/1/retire").json()["status"] == "retired"
    r = _submit(g, key, {"name": "After retire"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "form_not_open"
    assert studio.post(f"{S}/forms/{fid}/versions/1/resume").json()["error"]["code"] == "invalid_transition"
    subs = studio.get(f"{S}/forms/{fid}/submissions").json()
    assert len(subs if isinstance(subs, list) else subs["items"]) == 1  # earlier answers are kept
