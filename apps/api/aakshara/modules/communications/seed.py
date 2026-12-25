"""Synthetic Connect data: approved templates per tenant, sandbox messaging account refs, one notice."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..entitlements.models import ProviderReadiness
from .models import MessageTemplate, Notice

TEMPLATES = [
    ("fee_due", "email", "en", "Fee reminder", "Dear {{name}}, a fee of {{amount}} is due on {{due_date}}."),
    ("fee_due", "sms", "en", None, "Fee {{amount}} due {{due_date}}. - {{school}}"),
    ("fee_due", "whatsapp", "en", None, "Dear {{name}}, fee {{amount}} is due on {{due_date}}."),
    ("fee_due", "inapp", "en", None, "A fee of {{amount}} for {{student}} is due on {{due_date}}. You can pay or "
                                     "ask the office about a payment plan."),
    ("fee_due", "whatsapp", "te", None, "ప్రియమైన {{name}}, {{due_date}} నాటికి {{amount}} ఫీజు చెల్లించాలి."),
    ("absence_alert", "sms", "en", None, "{{student}} was marked absent today. - {{school}}"),
    ("absence_alert", "whatsapp", "en", None, "{{student}} was marked absent today."),
    ("absence_alert", "email", "en", "Absence alert", "{{student}} was marked absent today."),
    ("absence_alert", "inapp", "en", None, "{{student}} was marked absent on {{date}}."),
    ("general_notice", "email", "en", "{{title}}", "{{message}}"),
    ("general_notice", "whatsapp", "en", None, "{{message}}"),
    ("general_notice", "inapp", "en", None, "{{message}}"),
    ("lms_grade_published", "inapp", "en", None, "Your grade for {{item}} has been published."),
    ("birthday_wish", "inapp", "en", None, "Happy birthday, {{name}}! {{message}} With best wishes from {{sender}}."),
    ("timetable_changed", "inapp", "en", None, "Your timetable has changed from {{from}}. Please check the new periods."),
    ("substitution_assigned", "inapp", "en", None, "You are covering {{subject}} for {{section}} on {{date}}, period {{period}}."),
]


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, tid in tenants.items():
        for pr in db.scalars(select(ProviderReadiness).where(ProviderReadiness.tenant_id == tid,
                                                              ProviderReadiness.provider.in_(["email", "sms", "whatsapp"]))):
            if pr.account_ref is None:
                pr.account_ref = f"sandbox-{pr.provider}-{slug}"
        fresh = db.scalar(select(MessageTemplate.id).where(MessageTemplate.tenant_id == tid)) is None
        have = set(db.execute(select(MessageTemplate.key, MessageTemplate.channel, MessageTemplate.language)
                              .where(MessageTemplate.tenant_id == tid)).tuples())
        for key, ch, lang, subj, body in TEMPLATES:  # templates added in later releases reach existing tenants
            if (key, ch, lang) not in have:
                db.add(MessageTemplate(tenant_id=tid, key=key, channel=ch, language=lang, version_no=1,
                                       status="approved", subject=subj, body=body))
        if not fresh:
            continue
        now = datetime.now(UTC)
        db.add(Notice(tenant_id=tid, title="Welcome to the new term", body="<p>Classes resume on Monday.</p>",
                      audience="all", publish_at=now - timedelta(days=1), expires_at=now + timedelta(days=60)))
    db.flush()
