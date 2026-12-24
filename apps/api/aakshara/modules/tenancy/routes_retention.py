"""Retention matrix (V4-34.02, A-13.02.03). Rules are per institution and per data area; the product ships with no
durations (V4-34.02.04). A proposal needs a reason/policy reference and becomes current only when a different person
holding tenancy.retention.approve (the owner) approves it (V4-34.02.05). This build only previews what a rule would
affect: deletion stays off until legal review and Manima approval (docs/blocked-on-manima.md)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import column, func, select, table

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound
from .models import RetentionRule

router = APIRouter(prefix="/api/v1/institution/retention", tags=["institution-retention"])
FT = "core.tenancy"

# Data area -> (label, tables whose created_at decides age). Fixed list: only these tables can ever be counted.
DOMAINS: dict[str, tuple[str, tuple[str, ...]]] = {
    "financial": ("Fees, payments and receipts", ("fee_invoice", "payment", "receipt")),
    "academic": ("Attendance and marks", ("attendance_record", "exam_mark_entry")),
    "admissions": ("Enquiries and leads", ("adm_lead",)),
    "health": ("Clinic visits", ("clinic_visit",)),
    "counselling": ("Counselling notes", ("counselling_note",)),
    "discipline": ("Discipline incidents", ("discipline_incident",)),
    "communications": ("Message delivery history", ("message_delivery",)),
    "security": ("Gate log, visitor passes and footage requests", ("gate_log", "visitor_pass", "cctv_footage_request")),
    "audit": ("Audit history", ("audit_event",)),
}
Domain = Literal["financial", "academic", "admissions", "health", "counselling", "discipline", "communications",
                 "security", "audit"]


class ProposeIn(BaseModel):
    domain: Domain
    keep_months: int | None = Field(default=None, ge=1, le=1200)  # None = keep indefinitely
    basis: str = Field(min_length=10, max_length=1000)


class DecideIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


def _out(r: RetentionRule | None) -> dict | None:
    if r is None:
        return None
    return {"id": str(r.id), "domain": r.domain, "keep_months": r.keep_months, "basis": r.basis, "status": r.status,
            "proposed_by": str(r.created_by) if r.created_by else None,
            "approved_by": str(r.approved_by) if r.approved_by else None,
            "decided_at": r.decided_at.isoformat() if r.decided_at else None, "decision_note": r.decision_note}


@router.get("")
def matrix(ctx: Ctx = access(FT, "tenancy.retention.read")):
    rows = list(ctx.db.scalars(select(RetentionRule).where(RetentionRule.status.in_(("approved", "proposed")))))
    out = []
    for key, (label, _) in DOMAINS.items():
        cur = next((r for r in rows if r.domain == key and r.status == "approved"), None)
        pend = next((r for r in rows if r.domain == key and r.status == "proposed"), None)
        out.append({"domain": key, "label": label, "current": _out(cur), "pending": _out(pend),
                    "effective": ("keep indefinitely" if cur is None or cur.keep_months is None
                                  else f"{cur.keep_months} months")})
    return {"items": out, "deletion_enabled": False,
            "can_propose": ctx.principal.has("tenancy.retention.propose"),
            "can_approve": ctx.principal.has("tenancy.retention.approve")}


@router.post("", status_code=201)
def propose(body: ProposeIn, ctx: Ctx = access(FT, "tenancy.retention.propose")):
    if ctx.db.scalar(select(RetentionRule.id).where(RetentionRule.domain == body.domain,
                                                   RetentionRule.status == "proposed")):
        raise Conflict("A proposal for this area is already waiting", code="proposal_pending")
    r = RetentionRule(tenant_id=ctx.tenant_id, domain=body.domain, keep_months=body.keep_months, basis=body.basis,
                      status="proposed", created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("retention.proposed", "retention_rule", r.id, after=_out(r), reason=body.basis)
    return _out(r)


@router.post("/{rule_id}/decide")
def decide(rule_id: uuid.UUID, body: DecideIn, ctx: Ctx = access(FT, "tenancy.retention.approve")):
    r = ctx.db.scalar(select(RetentionRule).where(RetentionRule.id == rule_id).with_for_update())
    if r is None:
        raise NotFound("Rule not found")
    if r.created_by == ctx.user_id:
        raise Forbidden("A different person must approve a retention rule", code="separation_of_duties")
    if r.status != "proposed":
        raise Conflict("Already decided", code="invalid_state")
    if body.approve:
        for old in ctx.db.scalars(select(RetentionRule).where(RetentionRule.domain == r.domain,
                                                              RetentionRule.status == "approved").with_for_update()):
            old.status = "superseded"
    r.status = "approved" if body.approve else "rejected"
    r.approved_by = ctx.user_id if body.approve else None
    r.decided_at, r.decision_note = datetime.now(UTC), body.note
    ctx.audit(f"retention.{r.status}", "retention_rule", r.id, after=_out(r), reason=body.note)
    return _out(r)


@router.get("/history")
def history(ctx: Ctx = access(FT, "tenancy.retention.read")):
    return [_out(r) for r in ctx.db.scalars(select(RetentionRule).order_by(RetentionRule.created_at.desc()).limit(200))]


@router.get("/preview")
def preview(ctx: Ctx = access(FT, "tenancy.retention.read")):
    """How many records are older than each approved rule allows. Nothing is deleted."""
    now = datetime.now(UTC)
    items = []
    for r in ctx.db.scalars(select(RetentionRule).where(RetentionRule.status == "approved")):
        if r.keep_months is None:
            continue
        cutoff = now - timedelta(days=round(r.keep_months * 30.44))
        counts = {}
        for name in DOMAINS[r.domain][1]:
            t = table(name, column("tenant_id"), column("created_at"))
            counts[name] = ctx.db.scalar(select(func.count()).select_from(t).where(
                t.c.tenant_id == ctx.tenant_id, t.c.created_at < cutoff))
        items.append({"domain": r.domain, "keep_months": r.keep_months, "older_than": cutoff.date().isoformat(),
                      "records": counts})
    return {"items": items, "deletion_enabled": False,
            "note": "Preview only. Deleting records stays off until legal review and Manima approval."}
