"""SEC-16 secure uploads: allowlist, signature (magic byte) checks, size caps, quarantine + malware scan."""
from __future__ import annotations

import hashlib
import io
import re
import socket
import struct
import uuid
import zipfile

from sqlalchemy.orm import Session

from ..config import get_settings
from .errors import Unprocessable
from .models import StoredFile
from .storage import object_key, storage

SIGNATURES: dict[str, list[bytes]] = {
    "application/pdf": [b"%PDF-"],
    "image/png": [b"\x89PNG\r\n\x1a\n"],
    "image/jpeg": [b"\xff\xd8\xff"],
    "image/webp": [b"RIFF"],
    "application/zip": [b"PK\x03\x04"],
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [b"PK\x03\x04"],
}
TEXT_TYPES = {"text/csv", "application/json"}
EXT = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp",
       "application/zip": ".zip", "text/csv": ".csv", "application/json": ".json",
       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx"}

PURPOSES: dict[str, set[str]] = {
    "document": {"application/pdf", "image/png", "image/jpeg"},
    "image": {"image/png", "image/jpeg", "image/webp"},
    "admission_document": {"application/pdf", "image/png", "image/jpeg"},
    "lms_resource": {"application/pdf", "image/png", "image/jpeg"},
    "submission": {"application/pdf", "image/png", "image/jpeg", "text/csv"},
    "import": {"text/csv", "application/json", "application/zip",
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    "receipt_pdf": {"application/pdf"},
    "evidence": {"application/pdf", "image/png", "image/jpeg"},
    "answer_script": {"application/pdf", "image/png", "image/jpeg"},
    "form_attachment": {"application/pdf", "image/png", "image/jpeg"},
}
SIZE_CAPS = {"form_attachment": 5 * 1024 * 1024, "image": 2 * 1024 * 1024, "import": 25 * 1024 * 1024, "answer_script": 40 * 1024 * 1024}
ZIP_MAX_FILES = 2000
ZIP_MAX_RATIO = 100
ZIP_MAX_UNCOMPRESSED = 200 * 1024 * 1024
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def safe_display_name(name: str | None) -> str:
    name = (name or "file").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")[:120]
    return name or "file"


def sniff(content_type: str, data: bytes) -> bool:
    if content_type in TEXT_TYPES:
        try:
            text = data[:65536].decode("utf-8")
        except UnicodeDecodeError:
            return False
        return "\x00" not in text
    sigs = SIGNATURES.get(content_type, [])
    ok = any(data.startswith(s) for s in sigs)
    if ok and content_type == "image/webp":
        ok = data[8:12] == b"WEBP"
    return ok


def check_zip(data: bytes) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise Unprocessable("Malformed archive", code="upload_malformed_archive") from exc
    infos = zf.infolist()
    if len(infos) > ZIP_MAX_FILES:
        raise Unprocessable("Archive has too many entries", code="upload_archive_limits")
    total = 0
    for i in infos:
        if i.filename.startswith("/") or ".." in i.filename.split("/"):
            raise Unprocessable("Archive contains unsafe paths", code="upload_archive_unsafe")
        total += i.file_size
        if i.compress_size and i.file_size / max(i.compress_size, 1) > ZIP_MAX_RATIO:
            raise Unprocessable("Archive compression ratio too high", code="upload_archive_limits")
    if total > ZIP_MAX_UNCOMPRESSED:
        raise Unprocessable("Archive expands beyond limit", code="upload_archive_limits")


def scan(data: bytes) -> str:
    """Return clean|infected|error. ClamAV INSTREAM protocol in deployed envs."""
    s = get_settings()
    if s.malware_scanner == "sandbox":
        return "infected" if EICAR in data else "clean"
    try:
        with socket.create_connection((s.clamav_host, s.clamav_port), timeout=10) as sock:
            sock.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 8192):
                chunk = data[i:i + 8192]
                sock.sendall(struct.pack("!L", len(chunk)) + chunk)
            sock.sendall(struct.pack("!L", 0))
            reply = sock.recv(4096)
        reply = reply.strip(b"\0").strip()
        if reply.endswith(b" OK"):
            return "clean"
        if reply.endswith(b" FOUND"):
            return "infected"
        return "error"  # e.g. "INSTREAM size limit exceeded. ERROR": never treat as clean, never mislabel as malware
    except OSError:
        return "error"


def accept_upload(db: Session, tenant_id: uuid.UUID, *, purpose: str, filename: str | None, content_type: str | None,
                  data: bytes, owner_type: str | None = None, owner_id: uuid.UUID | None = None,
                  campus_id: uuid.UUID | None = None, scan_now: bool = True) -> StoredFile:
    allowed = PURPOSES.get(purpose)
    if not allowed:
        raise Unprocessable("Unknown upload purpose", code="upload_purpose_invalid")
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype not in allowed:
        raise Unprocessable("File type is not allowed", code="upload_type_not_allowed")
    cap = min(SIZE_CAPS.get(purpose, get_settings().max_upload_bytes), get_settings().max_upload_bytes * 3)
    if len(data) == 0 or len(data) > cap:
        raise Unprocessable("File size not allowed", code="upload_size_not_allowed")
    if not sniff(ctype, data):
        raise Unprocessable("File content does not match its type", code="upload_signature_mismatch")
    if ctype in ("application/zip",):
        check_zip(data)
    key = object_key(tenant_id, purpose, EXT.get(ctype, ""))
    storage().put(key, data, ctype)
    f = StoredFile(tenant_id=tenant_id, campus_id=campus_id, object_key=key, display_name=safe_display_name(filename),
                   content_type=ctype, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                   scan_status="quarantined", purpose=purpose, owner_type=owner_type, owner_id=owner_id)
    db.add(f)
    db.flush()
    if scan_now:
        f.scan_status = scan(data)
    return f


def require_clean(f: StoredFile) -> StoredFile:
    """Refuse a file that is not scanned clean. Infected -> 422; scanner error/unreachable -> 503 (retry later)."""
    from .errors import ProviderUnavailable

    if f.scan_status == "infected":
        raise Unprocessable("File failed the malware scan", code="upload_infected")
    if f.scan_status != "clean":
        raise ProviderUnavailable("The malware scanner is not available; try again shortly", code="scan_unavailable")
    return f
