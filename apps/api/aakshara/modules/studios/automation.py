"""Automation Studio runtime: event triggers, typed conditions, allowlisted actions, dedupe, recursion cap,
emergency stop, feature + migration-mode re-check at execution time (V4-21)."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ...core.outbox import emit, handler
from ..tenancy.models import Tenant
from . import expr
from .models import AutomationRule, AutomationRun

ALLOWED_ACTIONS = {"notify", "task", "export"}  # never arbitrary HTTP
ALLOWED_TRIGGERS = {"admission.submitted", "attendance.absent", "invoice.due", "receipt.issued", "assignment.due",
                    "stock.low", "form.submitted", "workflow.completed", "migration.record_imported", "automation.event"}
MAX_DEPTH = 3


def validate_rule(trigger: str, condition: str | None, actions: list) -> None:
    from ...core.errors import Unprocessable

    if trigger not in ALLOWED_TRIGGERS:
        raise Unprocessable("Trigger is not an approved event", code="trigger_not_allowed")
    if condition:
        try:
            expr.parse(condition)
        except expr.ExprError as exc:
            raise Unprocessable(str(exc), code="condition_invalid") from exc
    if not actions or len(actions) > 10:
        raise Unprocessable("1-10 actions required", code="actions_invalid")
    for a in actions:
        if not isinstance(a, dict) or a.get("type") not in ALLOWED_ACTIONS:
            raise Unprocessable("Action type not allowed", code="action_not_allowed")
        if "url" in a or "http" in str(a).lower():
            raise Unprocessable("External calls are not allowed in tenant automation", code="action_not_allowed")


def _record(db, tenant_id, rule, key, status, depth, detail=None) -> bool:
    res = db.execute(insert(AutomationRun).values(id=uuid.uuid4(), tenant_id=tenant_id, rule_id=rule.id, dedupe_key=key,
                                                 status=status, depth=depth, detail=detail or {})
                     .on_conflict_do_nothing(index_elements=["tenant_id", "rule_id", "dedupe_key"])
                     .returning(AutomationRun.id))
    return res.scalar() is not None  # rowcount is unreliable here (-1); RETURNING tells us if we inserted


def dispatch_event(db: Session, tenant_id: uuid.UUID, topic: str, event_key: str, payload: dict, depth: int = 0) -> list[dict]:
    """Run every published rule for this topic once per (rule, event_key)."""
    from ..entitlements.resolver import resolve

    results = []
    rules = list(db.scalars(select(AutomationRule).where(AutomationRule.trigger_topic == topic,
                                                         AutomationRule.status == "published")))
    if not rules:
        return results
    eff = resolve(db, tenant_id).get("studio.automation")
    tenant = db.get(Tenant, tenant_id)
    for rule in rules:
        key = f"{topic}:{event_key}"
        if rule.emergency_stopped:
            status = "stopped"
        elif not (eff and eff.enabled):
            status = "feature_disabled"
        elif depth >= MAX_DEPTH:
            status = "recursion_capped"
        elif rule.condition and not _safe_eval(rule.condition, payload):
            status = "skipped_condition"
        elif tenant.migration_mode:
            status = "suppressed_migration"
        else:
            status = "executed"
        if not _record(db, tenant_id, rule, key, status, depth, {"payload_keys": sorted(payload)[:20]}):
            results.append({"rule": rule.key, "status": "duplicate"})
            continue
        if status == "executed":
            for i, a in enumerate(rule.actions):
                if a["type"] == "notify":
                    emit(db, "connect.notify", f"auto:{rule.id}:{key}:{i}",
                         {"template": a.get("template", "automation"), "to_role": a.get("to_role"),
                          "user_id": payload.get("user_id"), "rule": rule.key}, tenant_id=tenant_id)
                elif a["type"] == "task":
                    emit(db, "studio.task_requested", f"auto:{rule.id}:{key}:{i}",
                         {"role": a.get("role"), "title": a.get("title", rule.name)}, tenant_id=tenant_id)
                elif a["type"] == "export":
                    emit(db, "studio.export_requested", f"auto:{rule.id}:{key}:{i}",
                         {"report_key": a.get("report_key")}, tenant_id=tenant_id)
        results.append({"rule": rule.key, "status": status})
    return results


def _safe_eval(cond: str, payload: dict) -> bool:
    try:
        return expr.evaluate(cond, {k: v for k, v in payload.items() if isinstance(v, (str, int, float, bool, type(None)))})
    except expr.ExprError:
        return False


@handler("automation.event")
def _on_event(db: Session, tenant_id: uuid.UUID, payload: dict) -> None:
    dispatch_event(db, tenant_id, payload["topic"], payload["event_key"], payload.get("data", {}),
                   depth=int(payload.get("depth", 0)))
