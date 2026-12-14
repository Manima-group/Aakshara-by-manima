"""SEC-12 administrative audit log with redaction of sensitive values."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditEvent

SENSITIVE_KEYS = {"password", "password_hash", "mfa_secret", "secret", "token", "otp", "card", "cvv", "account_number",
                  "aadhaar", "secret_ref", "api_key", "signature", "phone", "email_raw", "bank_account"}


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if any(s in k.lower() for s in SENSITIVE_KEYS) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def record(db: Session, *, action: str, target_type: str, target_id=None, before=None, after=None, reason=None,
           outcome="success", request_id=None, ip=None, actor_user_id=None, actor_label=None, tenant_id=None,
           campus_id=None) -> None:
    db.add(AuditEvent(
        tenant_id=tenant_id, campus_id=campus_id, actor_user_id=actor_user_id, actor_label=actor_label,
        action=action, target_type=target_type, target_id=str(target_id) if target_id is not None else None,
        outcome=outcome, reason=reason, before=redact(before), after=redact(after), request_id=request_id, ip=ip,
    ))
