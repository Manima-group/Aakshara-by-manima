"""SEC-13 private object storage with tenant-scoped keys and short-lived links issued after authorisation."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path

from ..config import get_settings


def object_key(tenant_id: uuid.UUID, purpose: str, ext: str = "") -> str:
    safe_purpose = "".join(c for c in purpose if c.isalnum() or c in "-_")[:40]
    return f"t/{tenant_id}/{safe_purpose}/{uuid.uuid4().hex}{ext}"


def assert_tenant_key(tenant_id: uuid.UUID, key: str) -> None:
    if not key.startswith(f"t/{tenant_id}/") or ".." in key:
        raise PermissionError("object key outside tenant scope")


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root.resolve())):
            raise PermissionError("invalid key")
        return p

    def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.chmod(p, 0o600)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def signed_url(self, key: str, ttl: int, filename: str, content_type: str) -> str:
        s = get_settings()
        payload = {"k": key, "e": int(time.time()) + ttl, "f": filename, "c": content_type}
        raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        sig = hmac.new(s.secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()
        return f"{s.api_base_url}/api/v1/files/blob?t={raw}.{sig}"


def verify_local_token(token: str) -> dict | None:
    s = get_settings()
    try:
        raw, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    expected = hmac.new(s.secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except ValueError:
        return None
    if int(payload.get("e", 0)) < int(time.time()):
        return None
    return payload


class S3Storage:
    def __init__(self):
        import boto3

        s = get_settings()
        self.bucket = s.s3_bucket
        self.client = boto3.client("s3", endpoint_url=s.s3_endpoint_url, aws_access_key_id=s.s3_access_key,
                                   aws_secret_access_key=s.s3_secret_key)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type,
                               ServerSideEncryption="AES256")

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def signed_url(self, key: str, ttl: int, filename: str, content_type: str) -> str:
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key, "ResponseContentType": content_type,
                    "ResponseContentDisposition": f'attachment; filename="{filename}"'},
            ExpiresIn=ttl,
        )


_storage = None


def storage():
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3Storage() if s.storage_backend == "s3" else LocalStorage(s.storage_local_dir)
    return _storage
