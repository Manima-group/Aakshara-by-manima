"""Past receipts and refunds brought over from the old system (V4-24.04.01, D-MIG-03). Reference only: they never
change dues or the ledger, because the migrated opening balance is already what remains to be paid."""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.scope import get_student
from .models import LegacyFeeHistory

router = APIRouter(prefix="/api/v1/students", tags=["migration"])


@router.get("/{student_id}/legacy-fee-history")
def legacy_fee_history(student_id: uuid.UUID, ctx: Ctx = access("finance.fees", "finance.payment.read", history=True)):
    s = get_student(ctx, student_id)  # staff by campus; families only their own children (SEC-09)
    rows = ctx.db.scalars(select(LegacyFeeHistory).where(LegacyFeeHistory.student_id == s.id)
                          .order_by(LegacyFeeHistory.paid_on.desc(), LegacyFeeHistory.legacy_receipt_no))
    return {"student_id": str(s.id), "note": "From the previous system, for reference. Not part of current dues.",
            "items": [{"legacy_receipt_no": h.legacy_receipt_no, "paid_on": h.paid_on.isoformat(), "kind": h.kind,
                       "amount_minor": h.amount_minor, "mode": h.mode, "source_system": h.source_system} for h in rows]}
