"""Encryption for confidential exam artefacts (V4-09). Key derived from the app secret per tenant;
in deployed environments AAKSHARA_SECRET_KEY comes from the secret manager (rotation documented in runbook)."""
from __future__ import annotations

import base64
import hashlib
import uuid

from cryptography.fernet import Fernet

from ...config import get_settings


def _fernet(tenant_id: uuid.UUID) -> Fernet:
    key = hashlib.sha256(f"vault:{tenant_id}:{get_settings().secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(tenant_id: uuid.UUID, text: str) -> str:
    return _fernet(tenant_id).encrypt(text.encode()).decode()


def decrypt(tenant_id: uuid.UUID, token: str) -> str:
    return _fernet(tenant_id).decrypt(token.encode()).decode()
