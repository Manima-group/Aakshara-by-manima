"""SEC-16: ClamAV INSTREAM client. A fake clamd checks the wire protocol and reply parsing on every run; the
same checks run against a real clamd when AAKSHARA_TEST_CLAMAV_HOST is set (evidence: docs/evidence)."""
from __future__ import annotations

import os
import socket
import struct
import threading

import pytest

from aakshara.config import get_settings
from aakshara.core import uploads

EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def _fake_clamd(reply_for):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    seen: list[bytes] = []

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            with c:
                buf = b""
                while not buf.startswith(b"zINSTREAM\0") or len(buf) < 10:
                    buf += c.recv(4096)
                data, rest = b"", buf[10:]
                while True:
                    while len(rest) < 4:
                        rest += c.recv(4096)
                    n = struct.unpack("!L", rest[:4])[0]
                    rest = rest[4:]
                    if n == 0:
                        break
                    while len(rest) < n:
                        rest += c.recv(4096)
                    data, rest = data + rest[:n], rest[n:]
                seen.append(data)
                c.sendall(reply_for(data) + b"\0")

    threading.Thread(target=serve, daemon=True).start()
    return srv, seen


@pytest.fixture
def clamav_settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "malware_scanner", "clamav")
    return s


def test_instream_protocol_and_reply_parsing(clamav_settings, monkeypatch):
    def reply(data):
        if EICAR in data:
            return b"stream: Win.Test.EICAR_HDB-1 FOUND"
        if data.startswith(b"BIG"):
            return b"INSTREAM size limit exceeded. ERROR"
        return b"stream: OK"

    srv, seen = _fake_clamd(reply)
    monkeypatch.setattr(clamav_settings, "clamav_host", "127.0.0.1")
    monkeypatch.setattr(clamav_settings, "clamav_port", srv.getsockname()[1])
    try:
        payload = b"%PDF-1.4 " + b"x" * 20000  # spans several 8 KiB chunks
        assert uploads.scan(payload) == "clean" and seen[-1] == payload
        assert uploads.scan(b"prefix " + EICAR) == "infected"
        assert uploads.scan(b"BIG file") == "error"  # a scanner error is never reported as clean
    finally:
        srv.close()


def test_scanner_unreachable_is_error_not_clean(clamav_settings, monkeypatch):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setattr(clamav_settings, "clamav_host", "127.0.0.1")
    monkeypatch.setattr(clamav_settings, "clamav_port", port)
    assert uploads.scan(b"hello") == "error"


@pytest.mark.skipif(not os.environ.get("AAKSHARA_TEST_CLAMAV_HOST"), reason="real clamd not configured")
def test_real_clamd(clamav_settings, monkeypatch):
    monkeypatch.setattr(clamav_settings, "clamav_host", os.environ["AAKSHARA_TEST_CLAMAV_HOST"])
    monkeypatch.setattr(clamav_settings, "clamav_port", int(os.environ.get("AAKSHARA_TEST_CLAMAV_PORT", "3310")))
    assert uploads.scan(b"%PDF-1.4 harmless synthetic document") == "clean"
    assert uploads.scan(EICAR) == "infected"


def test_scanner_outage_refuses_upload_with_503_not_infected(login, monkeypatch):
    """An unreachable scanner must block the upload (never stored as usable) and say so honestly."""
    from pathlib import Path

    s = get_settings()
    monkeypatch.setattr(s, "malware_scanner", "clamav")
    monkeypatch.setattr(s, "clamav_host", "127.0.0.1")
    monkeypatch.setattr(s, "clamav_port", 9)  # nothing listens here
    m = login("migration@school-a.example")
    pid = m.post("/api/v1/migration/projects", json={"name": "Scan outage", "source_system": "legacy_school_erp_csv"}).json()["id"]
    fix = Path(__file__).resolve().parent.parent / "fixtures" / "migration" / "legacy_school_erp.csv"
    r = m.c.post(f"/api/v1/migration/projects/{pid}/files", files={"file": ("s.csv", fix.read_bytes(), "text/csv")},
                 data={"batch_label": "initial"}, headers={"X-CSRF-Token": m.csrf})
    assert r.status_code == 503 and r.json()["error"]["code"] == "scan_unavailable"
    m.post(f"/api/v1/migration/projects/{pid}/cancel")
