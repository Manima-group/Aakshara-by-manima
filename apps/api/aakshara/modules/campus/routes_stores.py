"""Inventory, canteen POS and procurement PR > quotation > PO > GRN > bill with three-way match (V4-16)."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from aakshara.core.clock import institution_today

from ...core import idempotency
from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.scope import campus_allowed, get_student, student_scope
from ...core.text import clean_plain
from ..students.models import Student
from .common import get_or_404, insert_or_conflict
from .models import (
    Allergy,
    CanteenDayClose,
    GoodsReceipt,
    InventoryItem,
    MealPlan,
    MealSubscription,
    MealToken,
    PosOrder,
    PurchaseOrder,
    PurchaseRequest,
    Quotation,
    StockMovement,
    SupplierBill,
    Vendor,
)

router = APIRouter(prefix="/api/v1/campus", tags=["campus-stores"])
INV = "campus.inventory"
CANTEEN = "campus.canteen"
PROC = "campus.procurement"


class ItemIn(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(pattern="^(canteen|uniform|stationery|consumable|asset)$")
    unit: str = Field(default="pc", max_length=10)
    price_minor: int = Field(default=0, ge=0)
    reorder_level: int = Field(default=0, ge=0)
    allow_negative: bool = False
    allergens: list[str] = Field(default_factory=list, max_length=20)


class AdjustIn(BaseModel):
    qty: int
    kind: str = Field(pattern="^(receipt|issue|adjustment|return)$")
    reason: str = Field(min_length=2, max_length=200)


class PosLine(BaseModel):
    item_id: uuid.UUID
    qty: int = Field(gt=0, le=1000)


class PosIn(BaseModel):
    lines: list[PosLine] = Field(min_length=1, max_length=50)
    payment_mode: str = Field(pattern="^(cash|institution_account|online)$")
    student_id: uuid.UUID | None = None
    campus_id: uuid.UUID | None = None


class VendorIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    gstin: str | None = Field(default=None, max_length=20)
    bank_account_last4: str | None = Field(default=None, pattern=r"^\d{4}$")


class PRLine(BaseModel):
    item_id: uuid.UUID
    qty: int = Field(gt=0)
    est_unit_minor: int = Field(ge=0)


class PRIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    lines: list[PRLine] = Field(min_length=1, max_length=100)
    budget_id: uuid.UUID | None = None


class QLine(BaseModel):
    item_id: uuid.UUID
    qty: int = Field(gt=0)
    unit_minor: int = Field(ge=0)


class QuoteIn(BaseModel):
    vendor_id: uuid.UUID
    lines: list[QLine] = Field(min_length=1, max_length=100)


class POIn(BaseModel):
    quotation_id: uuid.UUID


class GRNLine(BaseModel):
    item_id: uuid.UUID
    qty: int = Field(gt=0)


class GRNIn(BaseModel):
    lines: list[GRNLine] = Field(min_length=1, max_length=100)


class BillIn(BaseModel):
    bill_no: str = Field(min_length=1, max_length=40)
    amount_minor: int = Field(gt=0)


def _move(ctx: Ctx, item: InventoryItem, qty: int, kind: str, ref_type: str | None, ref_id, reason: str | None) -> None:
    new = item.stock_qty + qty
    if new < 0 and not item.allow_negative:
        raise Conflict(f"Insufficient stock for {item.code}", code="insufficient_stock",
                       details={"item": item.code, "available": item.stock_qty, "requested": -qty})
    item.stock_qty = new
    ctx.db.add(StockMovement(item_id=item.id, qty=qty, kind=kind, ref_type=ref_type, ref_id=ref_id, reason=reason))


def _lock_items(ctx: Ctx, ids: list[uuid.UUID]) -> dict[uuid.UUID, InventoryItem]:
    rows = ctx.db.scalars(select(InventoryItem).where(InventoryItem.id.in_(ids)).order_by(InventoryItem.id)
                          .with_for_update()).all()
    found = {r.id: r for r in rows}
    if set(ids) - set(found):
        raise NotFound("Item not found")
    return found


# ---------------- Inventory ----------------

@router.post("/inventory/items", status_code=201)
def add_item(body: ItemIn, ctx: Ctx = access(INV, "campus.inventory.administer")):
    it = insert_or_conflict(ctx, InventoryItem(code=clean_plain(body.code), name=clean_plain(body.name),
                                               category=body.category, unit=body.unit, price_minor=body.price_minor,
                                               reorder_level=body.reorder_level, allow_negative=body.allow_negative,
                                               allergens=body.allergens), "item_exists", "Item code already exists")
    ctx.audit("inventory.item.created", "inventory_item", it.id, after={"code": it.code})
    return {"id": str(it.id), "code": it.code}


@router.get("/inventory/items")
def list_items(ctx: Ctx = access(INV, "campus.inventory.read")):
    return [{"id": str(i.id), "code": i.code, "name": i.name, "category": i.category, "stock_qty": i.stock_qty,
             "price_minor": i.price_minor, "reorder": i.stock_qty <= i.reorder_level, "allergens": i.allergens}
            for i in ctx.db.scalars(select(InventoryItem).order_by(InventoryItem.code))]


@router.post("/inventory/items/{item_id}/movements", status_code=201)
def adjust(item_id: uuid.UUID, body: AdjustIn, ctx: Ctx = access(INV, "campus.inventory.operate")):
    if body.qty == 0:
        raise Unprocessable("Quantity cannot be zero", code="zero_qty")
    item = _lock_items(ctx, [item_id])[item_id]
    _move(ctx, item, body.qty, body.kind, "manual", None, clean_plain(body.reason))
    ctx.audit("inventory.movement", "inventory_item", item.id, after={"qty": body.qty, "kind": body.kind},
              reason=body.reason)
    return {"id": str(item.id), "stock_qty": item.stock_qty}


@router.get("/inventory/items/{item_id}/movements")
def item_movements(item_id: uuid.UUID, ctx: Ctx = access(INV, "campus.inventory.read")):
    """Stock ledger for one item, newest first."""
    get_or_404(ctx, InventoryItem, item_id, "Item")
    rows = ctx.db.scalars(select(StockMovement).where(StockMovement.item_id == item_id)
                          .order_by(StockMovement.created_at.desc()).limit(200))
    return [{"qty": m.qty, "kind": m.kind, "reason": m.reason, "ref_type": m.ref_type, "at": m.created_at.isoformat()}
            for m in rows]


@router.get("/inventory/reorder")
def reorder(ctx: Ctx = access(INV, "campus.inventory.read")):
    rows = ctx.db.scalars(select(InventoryItem).where(InventoryItem.stock_qty <= InventoryItem.reorder_level))
    return [{"id": str(i.id), "code": i.code, "stock_qty": i.stock_qty, "reorder_level": i.reorder_level} for i in rows]


# ---------------- Canteen POS ----------------

@router.get("/canteen/menu")
def canteen_menu(ctx: Ctx = access(CANTEEN, "campus.canteen.read")):
    """Saleable items for the counter: price, stock and allergens (canteen, uniform and stationery categories)."""
    rows = ctx.db.scalars(select(InventoryItem).where(InventoryItem.category.in_(("canteen", "uniform", "stationery")))
                          .order_by(InventoryItem.category, InventoryItem.name))
    return [{"id": str(i.id), "code": i.code, "name": i.name, "category": i.category, "price_minor": i.price_minor,
             "stock_qty": i.stock_qty, "allow_negative": i.allow_negative, "allergens": i.allergens or []} for i in rows]


@router.get("/canteen/orders")
def canteen_orders(ctx: Ctx = access(CANTEEN, "campus.canteen.read")):
    """Today's counter sales (institution day, IST), newest first, with totals by payment mode."""
    from datetime import datetime, time, timedelta

    from aakshara.core.clock import INSTITUTION_TZ, institution_today

    start = datetime.combine(institution_today(), time.min, tzinfo=INSTITUTION_TZ)
    rows = list(ctx.db.scalars(select(PosOrder).where(PosOrder.created_at >= start, PosOrder.created_at < start + timedelta(days=1))
                               .order_by(PosOrder.created_at.desc()).limit(500)))
    totals: dict[str, int] = {}
    for o in rows:
        if o.status not in ("cancelled", "refunded"):
            totals[o.payment_mode] = totals.get(o.payment_mode, 0) + o.total_minor
    return {"orders": [{"id": str(o.id), "at": o.created_at.isoformat(), "total_minor": o.total_minor, "status": o.status,
                        "payment_mode": o.payment_mode, "items": sum(int(ln["qty"]) for ln in o.lines),
                        "lines": o.lines} for o in rows], "totals_minor": totals}


@router.post("/canteen/orders", status_code=201)
def pos_order(body: PosIn, ctx: Ctx = access(CANTEEN, "campus.canteen.operate")):
    key = idempotency.key_from(ctx)
    payload = body.model_dump(mode="json")
    prior = idempotency.lookup(ctx, "campus.pos_order", key, payload)
    if prior is not None:
        return prior
    if body.payment_mode == "institution_account" and not body.student_id:
        raise Unprocessable("Student is required for account sales", code="student_required")
    if _day_closed(ctx, institution_today(), body.campus_id):
        raise Conflict("The canteen day is closed", code="day_closed")
    if body.student_id:
        get_student(ctx, body.student_id)
    items = _lock_items(ctx, sorted({ln.item_id for ln in body.lines}))
    total = 0
    lines = []
    order = PosOrder(campus_id=body.campus_id, lines=[], total_minor=0, payment_mode=body.payment_mode,
                     status="paid" if body.payment_mode == "cash" else "pending", student_id=body.student_id,
                     idempotency_key=key)
    ctx.db.add(order)
    ctx.db.flush()
    for ln in body.lines:
        it = items[ln.item_id]
        if it.category not in ("canteen", "uniform", "stationery"):
            raise Unprocessable(f"{it.code} is not a saleable item", code="not_saleable")
        _move(ctx, it, -ln.qty, "sale", "pos_order", order.id, None)
        total += it.price_minor * ln.qty
        lines.append({"item_id": str(it.id), "code": it.code, "qty": ln.qty, "unit_minor": it.price_minor,
                      "allergens": it.allergens})
    order.lines, order.total_minor = lines, total
    if body.payment_mode == "institution_account":
        emit(ctx.db, "finance.charge_requested", f"pos:{order.id}",
             {"source_key": f"pos:{order.id}", "student_id": str(body.student_id), "fee_head_code": "CANTEEN", "amount_minor": total, "currency": "INR",
              "reason": "Canteen purchase", "source": {"type": "pos_order", "id": str(order.id)}})
    out = {"id": str(order.id), "total_minor": total, "status": order.status, "lines": lines}
    idempotency.store(ctx, "campus.pos_order", key, payload, out, 201)
    return out


@router.post("/canteen/orders/{order_id}/cancel")
def cancel_order(order_id: uuid.UUID, ctx: Ctx = access(CANTEEN, "campus.canteen.administer")):
    o = ctx.db.scalar(select(PosOrder).where(PosOrder.id == order_id).with_for_update())
    if o is None:
        raise NotFound("Order not found")
    if o.status in ("cancelled", "refunded"):
        raise Conflict("Order already cancelled", code="already_cancelled")
    items = _lock_items(ctx, sorted({uuid.UUID(ln["item_id"]) for ln in o.lines}))
    for ln in o.lines:
        _move(ctx, items[uuid.UUID(ln["item_id"])], ln["qty"], "reversal", "pos_order", o.id, "order cancelled")
    o.status = "cancelled"
    ctx.audit("canteen.order.cancelled", "pos_order", o.id)
    return {"id": str(o.id), "status": o.status}


# ---------------- Meal plans, tokens and day close (V4-16.03.01, D-MEAL-01) ----------------

class MealPlanIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{1,29}$")
    name: str = Field(min_length=2, max_length=120)
    meal: str = Field(pattern=r"^(breakfast|lunch|snack|dinner)$")
    campus_id: uuid.UUID | None = None
    price_minor: int = Field(ge=0, le=10_000_000)
    valid_from: date
    valid_to: date

    @model_validator(mode="after")
    def _range(self):
        if self.valid_to < self.valid_from:
            raise ValueError("valid_to must be on or after valid_from")
        return self


class SubscribeIn(BaseModel):
    student_id: uuid.UUID


class TokenIssueIn(BaseModel):
    student_id: uuid.UUID
    meal: str = Field(pattern=r"^(breakfast|lunch|snack|dinner)$")
    campus_id: uuid.UUID | None = None


class DayCloseIn(BaseModel):
    campus_id: uuid.UUID | None = None
    cash_counted_minor: int = Field(ge=0)
    note: str | None = Field(default=None, max_length=300)


def _plan_out(p: MealPlan) -> dict:
    return {"id": str(p.id), "code": p.code, "name": p.name, "meal": p.meal, "price_minor": p.price_minor,
            "valid_from": p.valid_from.isoformat(), "valid_to": p.valid_to.isoformat(), "active": p.active,
            "campus_id": str(p.campus_id) if p.campus_id else None}


@router.post("/canteen/meal-plans", status_code=201)
def add_meal_plan(body: MealPlanIn, ctx: Ctx = access(CANTEEN, "campus.canteen.administer")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    p = MealPlan(code=body.code, name=clean_plain(body.name), meal=body.meal, campus_id=body.campus_id,
                 price_minor=body.price_minor, valid_from=body.valid_from, valid_to=body.valid_to)
    insert_or_conflict(ctx, p, "meal_plan_exists", "A meal plan with this code already exists")
    ctx.audit("canteen.meal_plan.created", "meal_plan", p.id, after={"code": p.code, "price_minor": p.price_minor})
    return _plan_out(p)


@router.get("/canteen/meal-plans")
def list_meal_plans(ctx: Ctx = access(CANTEEN, "campus.canteen.read")):
    rows = ctx.db.scalars(select(MealPlan).order_by(MealPlan.valid_from.desc(), MealPlan.code))
    out = []
    for p in rows:
        if p.campus_id and not campus_allowed(ctx, p.campus_id):
            continue
        n = ctx.db.scalar(select(func.count()).select_from(MealSubscription).where(
            MealSubscription.plan_id == p.id, MealSubscription.status == "active"))
        out.append({**_plan_out(p), "subscribers": n})
    return out


@router.post("/canteen/meal-plans/{plan_id}/subscriptions", status_code=201)
def subscribe_meal(plan_id: uuid.UUID, body: SubscribeIn, ctx: Ctx = access(CANTEEN, "campus.canteen.administer")):
    """Enrol a student; the plan price is billed to the family's account through finance (fee head CANTEEN)."""
    p = get_or_404(ctx, MealPlan, plan_id, "Meal plan")
    s = get_student(ctx, body.student_id)
    if not p.active or p.valid_to < institution_today():
        raise Conflict("This meal plan has ended", code="meal_plan_closed")
    if p.campus_id and p.campus_id != s.campus_id:
        raise Unprocessable("This plan is for another campus", code="wrong_campus")
    sub = MealSubscription(plan_id=p.id, student_id=s.id, charge_key="")
    try:
        with ctx.db.begin_nested():
            ctx.db.add(sub)
            ctx.db.flush()
    except IntegrityError as exc:
        raise Conflict("Already on this meal plan", code="already_subscribed") from exc
    sub.charge_key = f"meal:{sub.id}"
    if p.price_minor:
        emit(ctx.db, "finance.charge_requested", sub.charge_key,
             {"source_key": sub.charge_key, "student_id": str(s.id), "fee_head_code": "CANTEEN",
              "amount_minor": p.price_minor, "currency": "INR", "module": "canteen",
              "description": f"Meal plan: {p.name}", "source": {"type": "meal_subscription", "id": str(sub.id)}},
             tenant_id=ctx.tenant_id)
    ctx.audit("canteen.meal_subscribed", "meal_subscription", sub.id, after={"plan": p.code, "student_id": str(s.id)})
    return {"id": str(sub.id), "status": sub.status, "charged_minor": p.price_minor}


@router.post("/canteen/meal-subscriptions/{sub_id}/cancel")
def cancel_meal(sub_id: uuid.UUID, ctx: Ctx = access(CANTEEN, "campus.canteen.administer")):
    """Stop the plan: the unpaid part of the charge is cancelled; money already paid goes to a refund request."""
    sub = ctx.db.scalar(select(MealSubscription).where(MealSubscription.id == sub_id).with_for_update())
    if sub is None or sub.student_id not in set(ctx.db.scalars(select(Student.id).where(Student.id.in_(student_scope(ctx))))):
        raise NotFound("Subscription not found")
    if sub.status != "active":
        raise Conflict("Already cancelled", code="invalid_state")
    sub.status, sub.cancelled_at = "cancelled", datetime.now(UTC)
    emit(ctx.db, "finance.charge_cancelled", f"{sub.charge_key}:cancel",
         {"source_key": sub.charge_key, "reason": "Meal plan cancelled",
          "source": {"type": "meal_subscription", "id": str(sub.id)}}, tenant_id=ctx.tenant_id)
    ctx.audit("canteen.meal_cancelled", "meal_subscription", sub.id)
    return {"id": str(sub.id), "status": sub.status}


@router.post("/canteen/meal-tokens", status_code=201)
def issue_meal_token(body: TokenIssueIn, ctx: Ctx = access(CANTEEN, "campus.canteen.operate")):
    """Serve one meal: needs an active plan for this meal covering today; one token per student, meal and day.
    The counter sees the student's recorded allergens (names only) so nothing unsafe is served."""
    s = get_student(ctx, body.student_id)
    today = institution_today()
    sub = ctx.db.scalar(select(MealSubscription).join(MealPlan, MealPlan.id == MealSubscription.plan_id).where(
        MealSubscription.student_id == s.id, MealSubscription.status == "active", MealPlan.meal == body.meal,
        MealPlan.valid_from <= today, MealPlan.valid_to >= today))
    if sub is None:
        raise Conflict("No meal plan covers this meal today", code="no_meal_plan")
    if _day_closed(ctx, today, body.campus_id):
        raise Conflict("The canteen day is closed", code="day_closed")
    n = (ctx.db.scalar(select(func.max(MealToken.token_no)).where(MealToken.served_on == today, MealToken.meal == body.meal))
         or 0) + 1
    t = MealToken(subscription_id=sub.id, student_id=s.id, meal=body.meal, served_on=today, token_no=n,
                  campus_id=body.campus_id)
    try:
        with ctx.db.begin_nested():
            ctx.db.add(t)
            ctx.db.flush()
    except IntegrityError as exc:
        raise Conflict("This meal was already served today", code="meal_already_served") from exc
    allergens = list(ctx.db.scalars(select(Allergy.allergen).where(Allergy.student_id == s.id)))
    return {"token_no": n, "meal": body.meal, "student": f"{s.first_name} {s.last_name[:1]}".strip(),
            "allergens": sorted(set(allergens))}


def _scope(campus_id) -> str:
    return str(campus_id) if campus_id else "all"


def _day_closed(ctx: Ctx, day, campus_id) -> bool:
    return ctx.db.scalar(select(CanteenDayClose.id).where(CanteenDayClose.day == day,
                                                          CanteenDayClose.scope == _scope(campus_id))) is not None


@router.post("/canteen/day-close", status_code=201)
def canteen_day_close(body: DayCloseIn, ctx: Ctx = access(CANTEEN, "campus.canteen.administer")):
    """Close today's counter: cash sales expected vs cash counted (variance kept), totals by payment mode, meal
    tokens served. After closing, that counter takes no more sales or tokens for the day."""
    from datetime import time, timedelta

    from aakshara.core.clock import INSTITUTION_TZ

    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    today = institution_today()
    if _day_closed(ctx, today, body.campus_id):
        raise Conflict("Today is already closed for this counter", code="day_closed")
    start = datetime.combine(today, time.min, tzinfo=INSTITUTION_TZ)
    orders = ctx.db.scalars(select(PosOrder).where(PosOrder.created_at >= start, PosOrder.created_at < start + timedelta(days=1),
                                                   PosOrder.status.notin_(["cancelled", "refunded"]),
                                                   (PosOrder.campus_id == body.campus_id) if body.campus_id
                                                   else PosOrder.campus_id.is_(None)))
    totals: dict[str, int] = {}
    for o in orders:
        totals[o.payment_mode] = totals.get(o.payment_mode, 0) + o.total_minor
    tokens = ctx.db.scalar(select(func.count()).select_from(MealToken).where(
        MealToken.served_on == today, (MealToken.campus_id == body.campus_id) if body.campus_id
        else MealToken.campus_id.is_(None))) or 0
    expected = totals.get("cash", 0)
    c = CanteenDayClose(day=today, campus_id=body.campus_id, scope=_scope(body.campus_id), totals=totals,
                        cash_expected_minor=expected, cash_counted_minor=body.cash_counted_minor,
                        variance_minor=body.cash_counted_minor - expected, tokens_served=tokens,
                        note=clean_plain(body.note) if body.note else None)
    if c.variance_minor and not body.note:
        raise Unprocessable("Explain the cash difference", code="variance_note_required")
    insert_or_conflict(ctx, c, "day_closed", "Today is already closed for this counter")
    ctx.audit("canteen.day_closed", "canteen_day_close", c.id,
              after={"cash_expected_minor": expected, "cash_counted_minor": body.cash_counted_minor})
    return {"id": str(c.id), "day": today.isoformat(), "totals_minor": totals, "cash_expected_minor": expected,
            "cash_counted_minor": body.cash_counted_minor, "variance_minor": c.variance_minor, "tokens_served": tokens}


# ---------------- Procurement ----------------

@router.post("/procurement/vendors", status_code=201)
def add_vendor(body: VendorIn, ctx: Ctx = access(PROC, "campus.procurement.approve")):
    v = Vendor(name=clean_plain(body.name), gstin=body.gstin, bank_account_last4=body.bank_account_last4)
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("procurement.vendor.created", "vendor", v.id)
    return {"id": str(v.id)}


@router.get("/procurement/vendors")
def list_vendors(ctx: Ctx = access(PROC, "campus.procurement.read")):
    return [{"id": str(v.id), "name": v.name, "gstin": v.gstin, "bank_account_last4": v.bank_account_last4, "status": v.status}
            for v in ctx.db.scalars(select(Vendor).order_by(Vendor.name))]


def _item_names(ctx: Ctx) -> dict[str, dict]:
    return {str(i.id): {"code": i.code, "name": i.name, "unit": i.unit} for i in ctx.db.scalars(select(InventoryItem))}


def _user_names(ctx: Ctx, ids) -> dict:
    from ..identity.models import User
    ids = {i for i in ids if i}
    return {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def _named_lines(lines: list, items: dict) -> list:
    return [{**ln, **items.get(ln["item_id"], {"code": "?", "name": "Unknown item", "unit": ""})} for ln in lines]


@router.get("/procurement/requests")
def list_prs(status: str | None = None, ctx: Ctx = access(PROC, "campus.procurement.read")):
    """Purchase requests with item names, quotations (vendor, amount) and the order raised from them."""
    q = select(PurchaseRequest).order_by(PurchaseRequest.created_at.desc()).limit(200)
    if status:
        q = q.where(PurchaseRequest.status == status)
    prs = list(ctx.db.scalars(q))
    items = _item_names(ctx)
    vendors = {v.id: v.name for v in ctx.db.scalars(select(Vendor))}
    ids = [p.id for p in prs]
    quotes: dict = {}
    for qt in ctx.db.scalars(select(Quotation).where(Quotation.request_id.in_(ids)).order_by(Quotation.amount_minor)) if ids else []:
        quotes.setdefault(qt.request_id, []).append({"id": str(qt.id), "vendor": vendors.get(qt.vendor_id),
                                                     "amount_minor": qt.amount_minor, "lines": _named_lines(qt.lines, items)})
    pos = {po.request_id: {"id": str(po.id), "number": po.number, "status": po.status}
           for po in ctx.db.scalars(select(PurchaseOrder).where(PurchaseOrder.request_id.in_(ids)))} if ids else {}
    names = _user_names(ctx, [p.created_by for p in prs])
    can_approve = ctx.principal.has("campus.procurement.approve")
    return [{"id": str(p.id), "title": p.title, "status": p.status, "estimate_minor": p.estimate_minor, "budget_id": str(p.budget_id) if p.budget_id else None, "over_budget": p.over_budget,
             "lines": _named_lines(p.lines, items), "quotations": quotes.get(p.id, []), "order": pos.get(p.id),
             "requested_by": names.get(p.created_by), "requested_by_me": p.created_by == ctx.user_id,
             "can_approve": can_approve and p.status == "submitted" and p.created_by != ctx.user_id,
             "created_at": p.created_at.isoformat()} for p in prs]


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/procurement/requests/{pr_id}/reject")
def reject_pr(pr_id: uuid.UUID, body: RejectIn, ctx: Ctx = access(PROC, "campus.procurement.approve")):
    pr = get_or_404(ctx, PurchaseRequest, pr_id, "Purchase request", lock=True)
    if pr.status not in ("submitted", "approved"):
        raise Conflict("Request is not open", code="invalid_state")
    pr.status, pr.approved_by = "rejected", ctx.user_id
    ctx.audit("procurement.pr.rejected", "purchase_request", pr.id, reason=clean_plain(body.reason))
    return {"id": str(pr.id), "status": pr.status}


@router.get("/procurement/orders")
def list_pos(ctx: Ctx = access(PROC, "campus.procurement.read")):
    """Purchase orders with vendor, ordered vs received per item, and supplier bills."""
    pos = list(ctx.db.scalars(select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc()).limit(200)))
    items = _item_names(ctx)
    vendors = {v.id: v.name for v in ctx.db.scalars(select(Vendor))}
    ids = [p.id for p in pos]
    bills: dict = {}
    for b in ctx.db.scalars(select(SupplierBill).where(SupplierBill.po_id.in_(ids)).order_by(SupplierBill.created_at)) if ids else []:
        bills.setdefault(b.po_id, []).append(b)
    names = _user_names(ctx, [b.created_by for bs in bills.values() for b in bs])
    can_approve = ctx.principal.has("campus.procurement.approve")
    out = []
    for p in pos:
        got = _received(ctx, p.id)
        lines = [{**ln, "received": got.get(uuid.UUID(ln["item_id"]), 0)} for ln in _named_lines(p.lines, items)]
        out.append({"id": str(p.id), "number": p.number, "vendor": vendors.get(p.vendor_id), "status": p.status,
                    "amount_minor": p.amount_minor, "lines": lines, "created_at": p.created_at.isoformat(),
                    "bills": [{"id": str(b.id), "bill_no": b.bill_no, "amount_minor": b.amount_minor,
                               "match_status": b.match_status, "status": b.status, "recorded_by": names.get(b.created_by),
                               "can_approve": can_approve and b.status == "pending" and b.match_status == "matched"
                               and b.created_by != ctx.user_id} for b in bills.get(p.id, [])]})
    return out


@router.post("/procurement/requests", status_code=201)
def create_pr(body: PRIn, ctx: Ctx = access(PROC, "campus.procurement.request")):
    _lock_items(ctx, sorted({ln.item_id for ln in body.lines}))
    from ..finance import routes_budget as B

    est = sum(ln.qty * ln.est_unit_minor for ln in body.lines)
    budget = B.check(ctx.db, body.budget_id, est) if body.budget_id else {"exception": False, "why": []}
    pr = PurchaseRequest(title=clean_plain(body.title), lines=[ln.model_dump(mode="json") for ln in body.lines],
                         estimate_minor=est, budget_id=body.budget_id)
    ctx.db.add(pr)
    ctx.db.flush()
    ctx.audit("procurement.pr.created", "purchase_request", pr.id, after={"estimate_minor": pr.estimate_minor})
    return {"id": str(pr.id), "status": pr.status, "estimate_minor": pr.estimate_minor, "budget_check": budget}


@router.post("/procurement/requests/{pr_id}/approve")
def approve_pr(pr_id: uuid.UUID, ctx: Ctx = access(PROC, "campus.procurement.approve")):
    pr = get_or_404(ctx, PurchaseRequest, pr_id, "Purchase request", lock=True)
    if pr.created_by == ctx.user_id:
        raise Forbidden("The requester cannot approve their own purchase request", code="self_approval_forbidden")
    if pr.status != "submitted":
        raise Conflict("Request is not awaiting approval", code="invalid_state")
    budget = {"exception": False, "why": []}
    if pr.budget_id:
        from ..finance import routes_budget as B
        from ..finance.models import Budget

        ctx.db.scalar(select(Budget).where(Budget.id == pr.budget_id).with_for_update())  # one approval at a time
        budget = B.check(ctx.db, pr.budget_id, pr.estimate_minor, pr.id)
        if budget["exception"] and not ctx.principal.has("finance.budget.approve"):
            raise Conflict("This request goes over its budget; finance must approve the exception",
                           code="budget_exception_required", details=budget["why"])
    pr.status, pr.approved_by, pr.over_budget = "approved", ctx.user_id, budget["exception"]
    ctx.audit("procurement.pr.approved", "purchase_request", pr.id,
              after={"budget_exception": budget["why"]} if budget["exception"] else None)
    return {"id": str(pr.id), "status": pr.status, "over_budget": pr.over_budget, "budget_check": budget}


@router.post("/procurement/requests/{pr_id}/quotations", status_code=201)
def add_quote(pr_id: uuid.UUID, body: QuoteIn, ctx: Ctx = access(PROC, "campus.procurement.request")):
    pr = get_or_404(ctx, PurchaseRequest, pr_id, "Purchase request")
    get_or_404(ctx, Vendor, body.vendor_id, "Vendor")
    if pr.status not in ("submitted", "approved"):
        raise Conflict("Request is closed", code="invalid_state")
    q = Quotation(request_id=pr.id, vendor_id=body.vendor_id, lines=[ln.model_dump(mode="json") for ln in body.lines],
                  amount_minor=sum(ln.qty * ln.unit_minor for ln in body.lines))
    ctx.db.add(q)
    ctx.db.flush()
    return {"id": str(q.id), "amount_minor": q.amount_minor}


@router.post("/procurement/requests/{pr_id}/order", status_code=201)
def create_po(pr_id: uuid.UUID, body: POIn, ctx: Ctx = access(PROC, "campus.procurement.approve")):
    pr = get_or_404(ctx, PurchaseRequest, pr_id, "Purchase request", lock=True)
    if pr.status != "approved":
        raise Conflict("Purchase request must be approved first", code="pr_not_approved")
    q = get_or_404(ctx, Quotation, body.quotation_id, "Quotation")
    if q.request_id != pr.id:
        raise Unprocessable("Quotation does not belong to this request", code="quotation_mismatch")
    seq = ctx.db.scalar(select(func.count()).select_from(PurchaseOrder))
    po = insert_or_conflict(ctx, PurchaseOrder(number=f"PO-{seq + 1:05d}", request_id=pr.id, quotation_id=q.id,
                                               vendor_id=q.vendor_id, lines=q.lines, amount_minor=q.amount_minor),
                            "po_exists", "A purchase order already exists for this request")
    pr.status = "ordered"
    ctx.audit("procurement.po.issued", "purchase_order", po.id, after={"number": po.number, "amount": po.amount_minor})
    return {"id": str(po.id), "number": po.number, "amount_minor": po.amount_minor}


@router.post("/procurement/orders/{po_id}/receipts", status_code=201)
def receive(po_id: uuid.UUID, body: GRNIn, ctx: Ctx = access(PROC, "campus.procurement.receive")):
    po = get_or_404(ctx, PurchaseOrder, po_id, "Purchase order", lock=True)
    if po.status not in ("issued", "received"):
        raise Conflict("Order is not open for receipt", code="invalid_state")
    pr = ctx.db.get(PurchaseRequest, po.request_id)
    if ctx.user_id in (pr.approved_by, po.created_by):
        raise Forbidden("The person who approved or ordered the purchase cannot confirm its delivery",
                        code="separation_of_duties")
    ordered = {uuid.UUID(ln["item_id"]): ln["qty"] for ln in po.lines}
    received = _received(ctx, po.id)
    for ln in body.lines:
        if ln.item_id not in ordered:
            raise Unprocessable("Item not on purchase order", code="item_not_on_po")
        if received.get(ln.item_id, 0) + ln.qty > ordered[ln.item_id]:
            raise Unprocessable("Received quantity exceeds ordered quantity", code="over_receipt")
    grn = GoodsReceipt(po_id=po.id, lines=[ln.model_dump(mode="json") for ln in body.lines], received_by=ctx.user_id)
    ctx.db.add(grn)
    ctx.db.flush()
    items = _lock_items(ctx, sorted({ln.item_id for ln in body.lines}))
    for ln in body.lines:
        _move(ctx, items[ln.item_id], ln.qty, "receipt", "goods_receipt", grn.id, None)
    po.status = "received"
    ctx.audit("procurement.grn", "purchase_order", po.id, after={"grn_id": str(grn.id)})
    return {"id": str(grn.id)}


def _receivers(ctx: Ctx, po_id: uuid.UUID) -> set:
    return set(ctx.db.scalars(select(GoodsReceipt.received_by).where(GoodsReceipt.po_id == po_id)))


def _received(ctx: Ctx, po_id: uuid.UUID) -> dict[uuid.UUID, int]:
    out: dict[uuid.UUID, int] = {}
    for g in ctx.db.scalars(select(GoodsReceipt).where(GoodsReceipt.po_id == po_id)):
        for ln in g.lines:
            k = uuid.UUID(ln["item_id"])
            out[k] = out.get(k, 0) + ln["qty"]
    return out


@router.post("/procurement/orders/{po_id}/bills", status_code=201)
def record_bill(po_id: uuid.UUID, body: BillIn, ctx: Ctx = access(PROC, "campus.procurement.approve")):
    """Three-way match: bill amount must equal received quantity x PO unit price."""
    po = get_or_404(ctx, PurchaseOrder, po_id, "Purchase order", lock=True)
    if ctx.user_id in _receivers(ctx, po.id):
        raise Forbidden("The person who received the goods cannot record the supplier's bill",
                        code="separation_of_duties")
    received = _received(ctx, po.id)
    unit = {uuid.UUID(ln["item_id"]): ln["unit_minor"] for ln in po.lines}
    expected = sum(q * unit[i] for i, q in received.items())
    status = "matched" if received and body.amount_minor == expected else "mismatch"
    b = insert_or_conflict(ctx, SupplierBill(po_id=po.id, bill_no=clean_plain(body.bill_no), amount_minor=body.amount_minor,
                                             match_status=status, status="pending" if status == "matched" else "on_hold"),
                           "bill_exists", "This bill number is already recorded for the order")
    ctx.audit("procurement.bill.recorded", "supplier_bill", b.id, after={"match": status, "expected": expected})
    return {"id": str(b.id), "match_status": status, "expected_minor": expected, "status": b.status}


@router.post("/procurement/bills/{bill_id}/approve")
def approve_bill(bill_id: uuid.UUID, ctx: Ctx = access(PROC, "campus.procurement.approve")):
    b = get_or_404(ctx, SupplierBill, bill_id, "Bill", lock=True)
    if b.match_status != "matched":
        raise Unprocessable("Bill does not match PO and receipt", code="three_way_mismatch")
    if b.created_by == ctx.user_id:
        raise Forbidden("The person who recorded the bill cannot approve it", code="self_approval_forbidden")
    if b.status != "pending":
        raise Conflict("Bill is not pending", code="invalid_state")
    po = ctx.db.get(PurchaseOrder, b.po_id)
    pr = ctx.db.get(PurchaseRequest, po.request_id)
    if ctx.user_id in _receivers(ctx, po.id) | {pr.created_by, pr.approved_by}:
        raise Forbidden("Bill approval must come from someone who did not request, approve or receive this purchase",
                        code="separation_of_duties")
    b.status, b.approved_by, po.status = "approved", ctx.user_id, "billed"
    emit(ctx.db, "finance.payable_requested", f"supplier-bill:{b.id}",
         {"source": "supplier_bill", "source_id": str(b.id), "vendor_id": str(po.vendor_id),
          "amount_minor": b.amount_minor, "currency": "INR", "po_number": po.number, "bill_no": b.bill_no})
    ctx.audit("procurement.bill.approved", "supplier_bill", b.id)
    return {"id": str(b.id), "status": b.status}
