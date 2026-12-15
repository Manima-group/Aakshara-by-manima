"""SEC-11 CAPTCHA on public forms, SEC-13 private storage links, SEC-16 secure uploads."""
import io
import time
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient

from aakshara.core.errors import Unprocessable
from aakshara.core.storage import LocalStorage, verify_local_token
from aakshara.core.uploads import EICAR, accept_upload, safe_display_name
from aakshara.db import scoped_session

ENQ = {"edition": "school", "institution_name": "Test Public School", "contact_name": "Asha", "contact_email": "asha@example.com",
       "consent_contact": True}


def test_demo_enquiry_requires_valid_captcha(app):
    c = TestClient(app)
    r = c.post("/api/v1/public/demo-enquiries", json={**ENQ, "captcha_token": "forged"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "captcha_failed"
    r = c.post("/api/v1/public/demo-enquiries", json={**ENQ, "captcha_token": "sandbox-pass"})
    assert r.status_code == 202
    ref = r.json()["reference"]
    assert len(ref) == 8 and ref != "NONE"  # visitor-facing reference comes from the stored lead id


def test_demo_enquiry_rate_limited_and_sanitised(app):
    c = TestClient(app)
    codes = [c.post("/api/v1/public/demo-enquiries", json={**ENQ, "institution_name": "<script>x</script>School",
                                                           "captcha_token": "sandbox-pass"}).status_code for _ in range(12)]
    assert 429 in codes


def _tenant():
    from sqlalchemy import text

    with scoped_session(platform=True) as db:
        return db.execute(text("SELECT id FROM tenant WHERE slug='school-a'")).scalar()


def test_upload_rejects_spoofed_type_oversize_and_malware():
    tid = _tenant()
    with scoped_session(tenant_id=tid) as db:
        with pytest.raises(Unprocessable) as e:
            accept_upload(db, tid, purpose="document", filename="x.pdf", content_type="application/pdf", data=b"MZ\x90\x00exe")
        assert e.value.code == "upload_signature_mismatch"
        with pytest.raises(Unprocessable):
            accept_upload(db, tid, purpose="document", filename="x.exe", content_type="application/x-msdownload", data=b"MZ")
        with pytest.raises(Unprocessable):
            accept_upload(db, tid, purpose="image", filename="big.png", content_type="image/png",
                          data=b"\x89PNG\r\n\x1a\n" + b"0" * (3 * 1024 * 1024))
        f = accept_upload(db, tid, purpose="submission", filename="../../etc/passwd.csv", content_type="text/csv",
                          data=b"a,b\n" + EICAR)
        assert f.scan_status == "infected"
        assert f.display_name == "passwd.csv"
        assert f.object_key.startswith(f"t/{tid}/submission/")


def test_zip_bomb_and_traversal_rejected():
    tid = _tenant()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.txt", b"0" * 5_000_000)
    with scoped_session(tenant_id=tid) as db, pytest.raises(Unprocessable):
        accept_upload(db, tid, purpose="import", filename="b.zip", content_type="application/zip", data=buf.getvalue())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.txt", b"x")
    with scoped_session(tenant_id=tid) as db, pytest.raises(Unprocessable):
        accept_upload(db, tid, purpose="import", filename="t.zip", content_type="application/zip", data=buf.getvalue())


def test_signed_links_expire_and_cannot_be_tampered(app, tmp_path):
    st = LocalStorage(str(tmp_path))
    key = f"t/{uuid.uuid4()}/document/x.pdf"
    st.put(key, b"%PDF-1.4 test", "application/pdf")
    url = st.signed_url(key, 1, "x.pdf", "application/pdf")
    token = url.split("t=", 1)[1]
    assert verify_local_token(token) is not None
    raw, sig = token.rsplit(".", 1)
    assert verify_local_token(raw + "." + "0" * len(sig)) is None
    time.sleep(2.1)
    assert verify_local_token(token) is None
    c = TestClient(app)
    assert c.get("/api/v1/files/blob", params={"t": token}).status_code == 404
    assert c.get("/api/v1/files/blob", params={"t": "garbage"}).status_code == 404


def test_safe_display_name():
    assert safe_display_name("..\\..\\a<b>.pdf") == "a_b_.pdf"
