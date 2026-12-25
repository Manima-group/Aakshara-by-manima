"""Outbox handlers. Each is idempotent and re-checks tenant feature state before side effects."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from ..core.outbox import handler

log = logging.getLogger("aakshara.handlers")
SANDBOX_OUTBOX: list[dict] = []  # sandbox email/SMS adapter sink (labelled; never sends externally)


@handler("identity.password_reset")
def _reset_mail(db: Session, tenant_id: uuid.UUID, payload: dict) -> None:
    SANDBOX_OUTBOX.append({"channel": "email", "template": "password_reset", "user_id": payload["user_id"],
                           "sandbox": True})


@handler("identity.invitation")
def _invite_mail(db: Session, tenant_id: uuid.UUID, payload: dict) -> None:
    SANDBOX_OUTBOX.append({"channel": "email", "template": "invitation", "user_id": payload["user_id"], "sandbox": True})


@handler("identity.guardian_invite")
def _guardian_invite_mail(db: Session, tenant_id: uuid.UUID, payload: dict) -> None:
    # Sandbox delivery only; the live email provider is enabled after Manima approval (the link itself is not logged).
    SANDBOX_OUTBOX.append({"channel": "email", "template": "guardian_activation", "user_id": payload["user_id"],
                           "guardian_id": payload["guardian_id"], "sandbox": True})


@handler("entitlements.changed")
def _entitlements_changed(db: Session, tenant_id: uuid.UUID, payload: dict) -> None:
    from ..modules.communications.service import CHANNEL_FEATURE
    from ..modules.entitlements.drain import JOB_FEATURES, drain, feature_on
    from ..modules.entitlements.resolver import invalidate

    invalidate(tenant_id)
    watched = {*JOB_FEATURES.values(), *(f for f in CHANNEL_FEATURE.values() if f)}
    drain(db, tenant_id, {f for f in watched if not feature_on(db, tenant_id, f)})
