"""Configurable enquiry funnel (V4-06.01.03, D-FUNNEL-01). Each institution names and orders its own working stages
between the fixed ones the system relies on: new (first), applied (set when an application starts), won, lost and
waitlisted (the last two always need a reason, from the institution's own list when it keeps one)."""
from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.errors import Conflict, Unprocessable
from ..tenancy.models import Tenant

SYSTEM = {"new": "New enquiry", "applied": "Applied", "won": "Enrolled", "lost": "Lost", "waitlisted": "Waitlisted"}
DEFAULT = {
    "stages": [{"key": "new", "label": "New enquiry"}, {"key": "contacted", "label": "Contacted"},
               {"key": "visit", "label": "Campus visit"}, {"key": "applied", "label": "Applied"},
               {"key": "won", "label": "Enrolled"}, {"key": "waitlisted", "label": "Waitlisted"},
               {"key": "lost", "label": "Lost"}],
    "lost_reasons": [], "waitlist_reasons": [],
}
KEY = re.compile(r"^[a-z][a-z0-9_]{1,19}$")


def config(db: Session, tenant_id) -> dict:
    t = db.get(Tenant, tenant_id)
    c = (t.settings or {}).get("admissions_funnel") if t else None
    return c or DEFAULT


def stage_keys(db: Session, tenant_id) -> list[str]:
    return [s["key"] for s in config(db, tenant_id)["stages"]]


def validate(db: Session, tenant_id, new: dict) -> dict:
    from .models import Lead

    stages = new.get("stages") or []
    keys = [s.get("key", "") for s in stages]
    if not 5 <= len(stages) <= 15:
        raise Unprocessable("Keep between 5 and 15 stages", code="funnel_invalid")
    if len(set(keys)) != len(keys) or any(not KEY.match(k) for k in keys):
        raise Unprocessable("Stage keys must be unique, lower case, 2 to 20 letters", code="funnel_invalid")
    missing = [k for k in SYSTEM if k not in keys]
    if missing:
        raise Unprocessable(f"These stages are needed by the system: {', '.join(missing)}", code="funnel_system_stage")
    if keys[0] != "new":
        raise Unprocessable("The first stage must be New enquiry", code="funnel_system_stage")
    clean = {"stages": [{"key": s["key"], "label": str(s.get("label") or SYSTEM.get(s["key"], s["key"])).strip()[:40]}
                        for s in stages]}
    for field in ("lost_reasons", "waitlist_reasons"):
        vals = [str(v).strip()[:80] for v in (new.get(field) or []) if str(v).strip()]
        if len(vals) > 20 or len(set(v.lower() for v in vals)) != len(vals):
            raise Unprocessable("Reasons must be unique, at most 20", code="funnel_invalid")
        clean[field] = vals
    removed = set(stage_keys(db, tenant_id)) - set(keys)
    if removed:
        in_use = dict(db.execute(select(Lead.stage, func.count()).where(Lead.stage.in_(removed)).group_by(Lead.stage)).all())
        if in_use:
            raise Conflict("Move these enquiries before removing their stage: "
                           + ", ".join(f"{k} ({n})" for k, n in in_use.items()), code="stage_in_use")
    return clean


def check_move(db: Session, tenant_id, stage: str, reason: str | None) -> None:
    c = config(db, tenant_id)
    if stage not in [s["key"] for s in c["stages"]]:
        raise Unprocessable("That stage is not part of this institution's funnel", code="stage_unknown")
    if stage in ("lost", "waitlisted"):
        if not reason:
            raise Unprocessable("A reason is required", code="lost_reason_required" if stage == "lost" else "waitlist_reason_required")
        allowed = c["lost_reasons" if stage == "lost" else "waitlist_reasons"]
        if allowed and reason not in allowed:
            raise Unprocessable("Choose one of the institution's reasons", code="reason_not_in_list")
