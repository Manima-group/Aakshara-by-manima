"""Aakshara Connect delivery pipeline (V4-23, V4-17).

send_notification() is the single entry point other modules use (directly, or via outbox topic
``connect.notify``). It applies, in order: dedupe, migration-mode suppression, channel entitlement and
provider readiness, consent/opt-out, preferences, quiet hours. Delivery itself happens in the outbox
handler ``connect.deliver`` through labelled sandbox adapters (no live provider calls exist in this build).
"""
from __future__ import annotations

import hashlib
import hmac
import html
import re
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.models import OutboxEvent
from ...core.outbox import emit
from ..identity.models import User
from ..students.models import Consent, Guardian, Student
from ..tenancy.models import Tenant
from .models import MessageDelivery, MessageTemplate, NotificationPreference

CHANNEL_FEATURE = {"email": "connect.email", "sms": "connect.sms", "whatsapp": "connect.whatsapp",
                   "push": "connect.push", "inapp": None}
CHANNELS = set(CHANNEL_FEATURE)
MAX_DELIVERY_ATTEMPTS = 3
_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


class SandboxAdapter:
    """Labelled sandbox adapter: records a synthetic provider id; never contacts a real provider.

    Deterministic test hooks: an address containing ``fail`` fails, one containing ``timeout`` yields
    an unknown outcome (resolved later by a provider callback).
    """

    label = "sandbox"

    def __init__(self, channel: str):
        self.channel = channel

    def send(self, to: str, subject: str | None, body: str) -> dict:
        if "fail" in to:
            return {"status": "failed", "error": "sandbox_rejected"}
        if "timeout" in to:
            return {"status": "unknown", "provider_message_id": f"sbx-{self.channel}-{uuid.uuid4().hex[:16]}"}
        return {"status": "sent", "provider_message_id": f"sbx-{self.channel}-{uuid.uuid4().hex[:16]}"}


def adapter_for(channel: str) -> SandboxAdapter:
    return SandboxAdapter(channel)


def mask(addr: str | None) -> str | None:
    if not addr:
        return None
    if "@" in addr:
        user, dom = addr.split("@", 1)
        return (user[:1] + "***@" + dom)[:60]
    return ("*" * max(0, len(addr) - 4) + addr[-4:])[-12:]


def recipient_address(db: Session, recipient_type: str, recipient_id: uuid.UUID, channel: str) -> tuple[str | None, str]:
    """Returns (address, language)."""
    if recipient_type == "guardian":
        g = db.get(Guardian, recipient_id)
        if g is None:
            return None, "en"
        return (g.email if channel == "email" else g.phone if channel in ("sms", "whatsapp") else str(g.id)), g.preferred_language
    if recipient_type == "student":
        s = db.get(Student, recipient_id)
        if s is None:
            return None, "en"
        u = db.get(User, s.user_id) if s.user_id else None
        return (u.email if (u and channel == "email") else str(s.id) if channel in ("inapp", "push") else None), "en"
    if recipient_type == "user":
        u = db.get(User, recipient_id)
        return ((u.email if channel == "email" else str(u.id)) if u else None), "en"
    return None, "en"


def render(tpl: MessageTemplate, data: dict) -> str:
    """Placeholder substitution only (no expressions). Values are escaped for HTML channels."""
    esc = (lambda v: html.escape(str(v))) if tpl.channel == "email" else (lambda v: str(v))
    return _PLACEHOLDER.sub(lambda m: esc(data.get(m.group(1), "")), tpl.body)


def current_template(db: Session, key: str, channel: str, language: str) -> MessageTemplate | None:
    for lang in dict.fromkeys([language, "en"]):
        t = db.scalar(select(MessageTemplate).where(
            MessageTemplate.key == key, MessageTemplate.channel == channel, MessageTemplate.language == lang,
            MessageTemplate.status == "approved").order_by(MessageTemplate.version_no.desc()).limit(1))
        if t:
            return t
    return None


def _consent(db: Session, subject_type: str, subject_id: uuid.UUID, purpose: str, channel: str) -> bool | None:
    rows = list(db.scalars(select(Consent).where(Consent.subject_type == subject_type, Consent.subject_id == subject_id,
                                                 Consent.purpose == purpose).order_by(Consent.created_at.desc())))
    for c in rows:  # latest decision wins; channel-specific or channel-agnostic
        if c.channel in (None, channel):
            return c.granted
    return None


def _preference(db: Session, rtype: str, rid: uuid.UUID, channel: str, event: str) -> NotificationPreference | None:
    prefs = list(db.scalars(select(NotificationPreference).where(
        NotificationPreference.subject_type == rtype, NotificationPreference.subject_id == rid,
        NotificationPreference.channel == channel, NotificationPreference.event.in_([event, "*"]))))
    prefs.sort(key=lambda p: p.event == "*")  # specific event first
    return prefs[0] if prefs else None


def _in_quiet_hours(pref: NotificationPreference | None, tz: str, at: datetime) -> datetime | None:
    if pref is None or pref.quiet_start_hour is None or pref.quiet_end_hour is None:
        return None
    local = at.astimezone(ZoneInfo(tz or "Asia/Kolkata"))
    s, e, h = pref.quiet_start_hour, pref.quiet_end_hour, local.hour
    quiet = (s <= h < e) if s < e else (h >= s or h < e)
    if not quiet:
        return None
    release = local.replace(hour=e, minute=0, second=0, microsecond=0)
    if release <= local:
        release += timedelta(days=1)
    return release.astimezone(UTC)


def _provider_ready(db: Session, tenant_id: uuid.UUID, feature: str | None) -> tuple[bool, str | None]:
    if feature is None:
        return True, None
    from ..entitlements.resolver import resolve

    eff = resolve(db, tenant_id).get(feature)
    if eff is None or not eff.enabled:
        return False, "channel_not_enabled"
    if eff.provider_state not in ("sandbox", "live"):
        return False, "provider_not_ready"
    return True, None


def send_notification(db: Session, tenant_id: uuid.UUID, *, event: str, recipient_type: str, recipient_id: uuid.UUID,
                      channel: str, template_key: str, data: dict | None = None, purpose: str = "transactional",
                      dedupe_key: str | None = None, bulk_id: uuid.UUID | None = None) -> MessageDelivery:
    """Queue (or suppress) one message. Idempotent on dedupe_key."""
    if channel not in CHANNELS:
        raise ValueError("unknown channel")
    data = data or {}
    rid = uuid.UUID(str(recipient_id))
    dk = dedupe_key or f"{event}:{recipient_type}:{rid}:{channel}:{template_key}:" + hashlib.sha256(
        repr(sorted(data.items())).encode()).hexdigest()[:16]
    existing = db.scalar(select(MessageDelivery).where(MessageDelivery.dedupe_key == dk))
    if existing:
        return existing
    addr, lang = recipient_address(db, recipient_type, rid, channel)
    d = MessageDelivery(tenant_id=tenant_id, event=event, recipient_type=recipient_type, recipient_id=rid,
                        recipient_masked=mask(addr), channel=channel, template_key=template_key, purpose=purpose,
                        status="queued", dedupe_key=dk, bulk_id=bulk_id, provider=adapter_for(channel).label, sandbox=True)
    tenant = db.get(Tenant, tenant_id)
    pref = _preference(db, recipient_type, rid, channel, event)
    if pref and pref.language:
        lang = pref.language
    tpl = current_template(db, template_key, channel, lang)
    reason = None
    if tenant is not None and tenant.migration_mode:
        reason = "migration_mode"  # V4-25: imports and migrations never message real families
    if reason is None:
        ok, why = _provider_ready(db, tenant_id, CHANNEL_FEATURE[channel])
        reason = None if ok else why
    if reason is None and addr is None:
        reason = "no_address"
    if reason is None and tpl is None:
        reason = "template_missing"
    if reason is None:
        if purpose == "marketing":
            if _consent(db, recipient_type, rid, "marketing", channel) is not True:
                reason = "no_marketing_consent"
        elif purpose == "transactional" and _consent(db, recipient_type, rid, "transactional_messages", channel) is False:
            reason = "opted_out"
    if reason is None and pref is not None and not pref.enabled and purpose != "emergency":
        reason = "preference_opt_out"
    if tpl is not None:
        d.template_version = tpl.version_no
        d.rendered = render(tpl, data)
    if reason:
        d.status, d.suppressed_reason = "suppressed", reason
        db.add(d)
        db.flush()
        return d
    if purpose != "emergency":
        d.not_before = _in_quiet_hours(pref, tenant.timezone if tenant else "Asia/Kolkata", datetime.now(UTC))
    db.add(d)
    db.flush()
    if d.not_before is None:
        emit(db, "connect.deliver", f"deliver:{d.id}:0", {"delivery_id": str(d.id)}, tenant_id=tenant_id)
    return d


def deliver(db: Session, tenant_id: uuid.UUID, delivery_id: uuid.UUID) -> None:
    d = db.get(MessageDelivery, delivery_id, with_for_update=True)
    if d is None or d.status not in ("queued",):
        return  # already processed (idempotent handler)
    if d.not_before and d.not_before > datetime.now(UTC):
        return  # released later by release_deferred()
    from ..entitlements.drain import feature_on

    if not feature_on(db, tenant_id, CHANNEL_FEATURE.get(d.channel)):
        d.status, d.suppressed_reason = "suppressed", "feature_disabled"  # switched off before it went out
        return
    addr, _ = recipient_address(db, d.recipient_type, d.recipient_id, d.channel)
    tpl = db.scalar(select(MessageTemplate).where(MessageTemplate.key == d.template_key, MessageTemplate.channel == d.channel,
                                                  MessageTemplate.version_no == d.template_version).limit(1))
    d.attempts += 1
    res = adapter_for(d.channel).send(addr or "", tpl.subject if tpl else None, d.rendered or "")
    if res["status"] in ("sent", "unknown"):
        d.status, d.provider_message_id, d.last_error = res["status"], res.get("provider_message_id"), None
        return
    d.last_error = res.get("error", "send_failed")
    if d.attempts >= MAX_DELIVERY_ATTEMPTS:
        d.status = "failed"  # bounded retries; visible in delivery log
        return
    key = f"deliver:{d.id}:{d.attempts}"
    emit(db, "connect.deliver", key, {"delivery_id": str(d.id)}, tenant_id=tenant_id)
    db.execute(update(OutboxEvent).where(OutboxEvent.topic == "connect.deliver", OutboxEvent.dedupe_key == key)
               .values(available_at=datetime.now(UTC) + timedelta(seconds=2 ** d.attempts)))


def release_deferred(db: Session, tenant_id: uuid.UUID) -> int:
    n = 0
    for d in db.scalars(select(MessageDelivery).where(MessageDelivery.status == "queued", MessageDelivery.not_before.is_not(None),
                                                      MessageDelivery.not_before <= datetime.now(UTC))):
        d.not_before = None
        emit(db, "connect.deliver", f"deliver:{d.id}:released", {"delivery_id": str(d.id)}, tenant_id=tenant_id)
        n += 1
    return n


def sandbox_webhook_secret(provider: str, account_ref: str) -> bytes:
    """Sandbox signing secret (derived; live secrets come from the secret manager and are not available here)."""
    return hmac.new(get_settings().secret_key.encode(), f"sandbox-webhook:{provider}:{account_ref}".encode(),
                    hashlib.sha256).digest()


def sign(provider: str, account_ref: str, raw: bytes) -> str:
    return hmac.new(sandbox_webhook_secret(provider, account_ref), raw, hashlib.sha256).hexdigest()


CALLBACK_TRANSITIONS = {"sent": {"delivered", "failed"}, "unknown": {"sent", "delivered", "failed"},
                        "queued": {"sent", "delivered", "failed"}}
