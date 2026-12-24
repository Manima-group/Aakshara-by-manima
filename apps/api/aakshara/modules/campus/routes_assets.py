"""Fixed asset register, post and courier register, school health checkups (gap build 2026-12-24).

Assets: tagged items with custodian, location history (append-only movements) and straight-line depreciation.
Disposal needs campus.inventory.approve and a reason, and is final.

Post register: front office logs inward and outward post; inward items are handed over against a name.

Health checkups: clinic staff run a campaign and record results. Detail stays with the clinic role (as for clinic
visits). Families see their own child's results only after the clinic publishes the campaign. Others with
students.health.read see counts only.
"""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import campus_allowed, get_student, student_scope
from ...core.text import clean_plain
from ..students.models import Student
from .common import get_or_404, insert_or_conflict, now
from .models import AssetMovement, CheckupResult, FixedAsset, HealthCheckup, PostalEntry

router = APIRouter(prefix="/api/v1/campus", tags=["campus-assets"])
INV, POST, HEALTH = "campus.inventory", "campus.postal", "student.health"
ASSET_STATUSES = "^(in_use|in_store|repair|lost)$"


def _clean(v: str | None) -> str | None:
    return clean_plain(v) if v else None


# ------------------------------------------------------------------------------------------------ assets
class AssetIn(BaseModel):
    tag: str = Field(pattern=r"^[A-Za-z0-9/_-]{2,40}$")
    name: str = Field(min_length=2, max_length=200)
    category: str = Field(min_length=2, max_length=40)
    campus_id: uuid.UUID | None = None
    location: str | None = Field(default=None, max_length=120)
    custodian: str | None = Field(default=None, max_length=200)
    serial_no: str | None = Field(default=None, max_length=80)
    vendor: str | None = Field(default=None, max_length=200)
    purchase_date: date | None = None
    cost_minor: int = Field(default=0, ge=0, le=10**13)
    salvage_minor: int = Field(default=0, ge=0, le=10**13)
    useful_life_months: int = Field(default=60, ge=1, le=600)
    warranty_until: date | None = None


class MoveIn(BaseModel):
    kind: str = Field(pattern="^(moved|repair|returned|lost|verified)$")
    to_location: str | None = Field(default=None, max_length=120)
    custodian: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)


class DisposeRequestIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class DisposeIn(BaseModel):
    approve: bool = True
    on_date: date | None = None


def depreciation(a: FixedAsset, on: date) -> dict:
    """Straight-line monthly depreciation from the purchase month; stops at salvage value."""
    base = max(a.cost_minor - a.salvage_minor, 0)
    months = 0
    if a.purchase_date and on >= a.purchase_date:
        months = (on.year - a.purchase_date.year) * 12 + (on.month - a.purchase_date.month)
    months = min(months, a.useful_life_months)
    acc = base * months // a.useful_life_months if a.useful_life_months else 0
    return {"months_used": months, "accumulated_minor": acc, "book_value_minor": a.cost_minor - acc}


def _asset_out(a: FixedAsset, on: date | None = None) -> dict:
    on = on or institution_today()
    return {"id": str(a.id), "tag": a.tag, "name": a.name, "category": a.category,
            "campus_id": str(a.campus_id) if a.campus_id else None, "location": a.location, "custodian": a.custodian,
            "serial_no": a.serial_no, "vendor": a.vendor,
            "purchase_date": a.purchase_date.isoformat() if a.purchase_date else None, "cost_minor": a.cost_minor,
            "salvage_minor": a.salvage_minor, "useful_life_months": a.useful_life_months,
            "warranty_until": a.warranty_until.isoformat() if a.warranty_until else None,
            "under_warranty": bool(a.warranty_until and a.warranty_until >= on), "status": a.status,
            "disposed_on": a.disposed_on.isoformat() if a.disposed_on else None, "disposal_note": a.disposal_note,
            "disposal_pending": bool(a.disposal_requested_by) and a.status != "disposed",
            "version": a.version, **depreciation(a, on)}


@router.get("/assets")
def list_assets(q: str | None = None, category: str | None = None, status: str | None = None,
                campus_id: uuid.UUID | None = None, ctx: Ctx = access(INV, "campus.inventory.read")):
    stmt = select(FixedAsset)
    if ctx.principal.campus_ids:
        stmt = stmt.where(or_(FixedAsset.campus_id.is_(None), FixedAsset.campus_id.in_(ctx.principal.campus_ids)))
    if campus_id:
        stmt = stmt.where(FixedAsset.campus_id == campus_id)
    if category:
        stmt = stmt.where(FixedAsset.category == category)
    if status:
        stmt = stmt.where(FixedAsset.status == status)
    if q:
        like = f"%{q.strip()[:60]}%"
        stmt = stmt.where(or_(FixedAsset.tag.ilike(like), FixedAsset.name.ilike(like), FixedAsset.custodian.ilike(like),
                              FixedAsset.location.ilike(like), FixedAsset.serial_no.ilike(like)))
    rows = list(ctx.db.scalars(stmt.order_by(FixedAsset.tag).limit(500)))
    today = institution_today()
    items = [_asset_out(a, today) for a in rows]
    live = [i for i in items if i["status"] != "disposed"]
    return {"items": items, "totals": {"count": len(live), "cost_minor": sum(i["cost_minor"] for i in live),
                                       "book_value_minor": sum(i["book_value_minor"] for i in live)}}


@router.post("/assets", status_code=201)
def register_asset(body: AssetIn, ctx: Ctx = access(INV, "campus.inventory.administer")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    if body.salvage_minor > body.cost_minor:
        raise Unprocessable("Salvage value cannot be more than the cost", code="salvage_above_cost")
    a = FixedAsset(tenant_id=ctx.tenant_id, tag=body.tag.upper(), name=clean_plain(body.name),
                   category=clean_plain(body.category), campus_id=body.campus_id, location=_clean(body.location),
                   custodian=_clean(body.custodian), serial_no=_clean(body.serial_no), vendor=_clean(body.vendor),
                   purchase_date=body.purchase_date, cost_minor=body.cost_minor, salvage_minor=body.salvage_minor,
                   useful_life_months=body.useful_life_months, warranty_until=body.warranty_until, created_by=ctx.user_id)
    insert_or_conflict(ctx, a, "asset_tag_exists", "An asset with this tag already exists")
    ctx.db.add(AssetMovement(tenant_id=ctx.tenant_id, asset_id=a.id, kind="registered", to_location=a.location,
                             custodian=a.custodian, created_by=ctx.user_id))
    ctx.audit("asset.registered", "fixed_asset", a.id, after={"tag": a.tag, "cost_minor": a.cost_minor})
    return _asset_out(a)


@router.get("/assets/{asset_id}")
def get_asset(asset_id: uuid.UUID, ctx: Ctx = access(INV, "campus.inventory.read")):
    a = get_or_404(ctx, FixedAsset, asset_id, "Asset")
    out = _asset_out(a)
    out["history"] = [{"kind": m.kind, "from": m.from_location, "to": m.to_location, "custodian": m.custodian,
                       "note": m.note, "at": m.created_at.isoformat()}
                      for m in ctx.db.scalars(select(AssetMovement).where(AssetMovement.asset_id == a.id)
                                              .order_by(AssetMovement.created_at.desc()))]
    return out


@router.post("/assets/{asset_id}/movements", status_code=201)
def move_asset(asset_id: uuid.UUID, body: MoveIn, ctx: Ctx = access(INV, "campus.inventory.operate")):
    a = get_or_404(ctx, FixedAsset, asset_id, "Asset", lock=True)
    if a.status == "disposed":
        raise Conflict("This asset has been disposed of", code="asset_disposed")
    if body.kind == "moved" and not (body.to_location or body.custodian):
        raise Unprocessable("Say where it went or who holds it now", code="destination_required")
    m = AssetMovement(tenant_id=ctx.tenant_id, asset_id=a.id, kind=body.kind, from_location=a.location,
                      to_location=_clean(body.to_location) or a.location, custodian=_clean(body.custodian) or a.custodian,
                      note=_clean(body.note), created_by=ctx.user_id)
    ctx.db.add(m)
    before = {"location": a.location, "custodian": a.custodian, "status": a.status}
    a.location, a.custodian = m.to_location, m.custodian
    a.status = {"moved": "in_use", "repair": "repair", "returned": "in_store", "lost": "lost"}.get(body.kind, a.status)
    a.version += 1
    ctx.audit("asset.moved", "fixed_asset", a.id, before=before,
              after={"location": a.location, "custodian": a.custodian, "status": a.status})
    return _asset_out(a)


@router.post("/assets/{asset_id}/dispose-request")
def request_disposal(asset_id: uuid.UUID, body: DisposeRequestIn, ctx: Ctx = access(INV, "campus.inventory.operate")):
    """Ask to write an asset off. A different person with campus.inventory.approve confirms it (maker-checker)."""
    a = get_or_404(ctx, FixedAsset, asset_id, "Asset", lock=True)
    if a.status == "disposed":
        raise Conflict("This asset has already been disposed of", code="asset_disposed")
    if a.disposal_requested_by:
        raise Conflict("A disposal request is already waiting", code="disposal_pending")
    a.disposal_requested_by, a.disposal_requested_at, a.disposal_note = ctx.user_id, now(), clean_plain(body.reason)
    a.version += 1
    ctx.audit("asset.disposal_requested", "fixed_asset", a.id, reason=a.disposal_note)
    return _asset_out(a)


@router.post("/assets/{asset_id}/dispose")
def dispose_asset(asset_id: uuid.UUID, body: DisposeIn, ctx: Ctx = access(INV, "campus.inventory.approve")):
    a = get_or_404(ctx, FixedAsset, asset_id, "Asset", lock=True)
    if a.status == "disposed":
        raise Conflict("This asset has already been disposed of", code="asset_disposed")
    if not a.disposal_requested_by:
        raise Conflict("Nobody has asked to dispose of this asset", code="no_disposal_request")
    if a.disposal_requested_by == ctx.user_id:
        raise Forbidden("A different person must confirm the disposal", code="second_person_required")
    if not body.approve:
        a.disposal_requested_by = a.disposal_requested_at = None
        a.version += 1
        ctx.audit("asset.disposal_rejected", "fixed_asset", a.id, reason=a.disposal_note)
        return _asset_out(a)
    on = body.on_date or institution_today()
    if on > institution_today():
        raise Unprocessable("Disposal date cannot be in the future", code="future_date")
    book = depreciation(a, on)["book_value_minor"]
    before = a.status
    a.status, a.disposed_on, a.version = "disposed", on, a.version + 1
    ctx.db.add(AssetMovement(tenant_id=ctx.tenant_id, asset_id=a.id, kind="disposed", from_location=a.location,
                             note=a.disposal_note, created_by=ctx.user_id))
    ctx.audit("asset.disposed", "fixed_asset", a.id, before={"status": before},
              after={"status": "disposed", "book_value_minor": book}, reason=a.disposal_note)
    return _asset_out(a)


# ------------------------------------------------------------------------------------------- post register
class PostIn(BaseModel):
    direction: str = Field(pattern="^(inward|outward)$")
    kind: str = Field(pattern="^(letter|parcel|courier|legal|cheque)$")
    campus_id: uuid.UUID | None = None
    party: str = Field(min_length=2, max_length=200)
    addressee: str | None = Field(default=None, max_length=200)
    carrier: str | None = Field(default=None, max_length=120)
    tracking_no: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=500)


class HandOverIn(BaseModel):
    handed_to: str = Field(min_length=2, max_length=200)


def _post_out(p: PostalEntry) -> dict:
    return {"id": str(p.id), "ref_no": p.ref_no, "direction": p.direction, "kind": p.kind, "party": p.party,
            "addressee": p.addressee, "carrier": p.carrier, "tracking_no": p.tracking_no, "note": p.note,
            "status": p.status, "handed_to": p.handed_to, "handed_at": p.handed_at.isoformat() if p.handed_at else None,
            "logged_at": p.created_at.isoformat(), "campus_id": str(p.campus_id) if p.campus_id else None}


@router.get("/postal")
def list_post(direction: str | None = None, status: str | None = None, q: str | None = None,
              ctx: Ctx = access(POST, "campus.postal.read")):
    stmt = select(PostalEntry)
    if ctx.principal.campus_ids:
        stmt = stmt.where(or_(PostalEntry.campus_id.is_(None), PostalEntry.campus_id.in_(ctx.principal.campus_ids)))
    if direction:
        stmt = stmt.where(PostalEntry.direction == direction)
    if status:
        stmt = stmt.where(PostalEntry.status == status)
    if q:
        like = f"%{q.strip()[:60]}%"
        stmt = stmt.where(or_(PostalEntry.ref_no.ilike(like), PostalEntry.party.ilike(like),
                              PostalEntry.addressee.ilike(like), PostalEntry.tracking_no.ilike(like)))
    return [_post_out(p) for p in ctx.db.scalars(stmt.order_by(PostalEntry.created_at.desc()).limit(300))]


@router.post("/postal", status_code=201)
def log_post(body: PostIn, ctx: Ctx = access(POST, "campus.postal.operate")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    prefix = f"{'IN' if body.direction == 'inward' else 'OUT'}-{institution_today().year}-"
    for _ in range(5):  # ref numbers are per tenant; retry on a concurrent insert of the same number
        n = ctx.db.scalar(select(func.count()).select_from(PostalEntry).where(PostalEntry.ref_no.like(f"{prefix}%"))) or 0
        p = PostalEntry(tenant_id=ctx.tenant_id, ref_no=f"{prefix}{n + 1:05d}", direction=body.direction, kind=body.kind,
                        campus_id=body.campus_id, party=clean_plain(body.party), addressee=_clean(body.addressee),
                        carrier=_clean(body.carrier), tracking_no=_clean(body.tracking_no), note=_clean(body.note),
                        status="received" if body.direction == "inward" else "dispatched", created_by=ctx.user_id)
        try:
            insert_or_conflict(ctx, p, "postal_ref_exists", "Reference already used")
        except Conflict:
            continue
        ctx.audit("postal.logged", "postal_entry", p.id, after={"ref_no": p.ref_no})
        return _post_out(p)
    raise Conflict("Could not allocate a reference number, try again", code="postal_ref_busy")


@router.post("/postal/{entry_id}/hand-over")
def hand_over(entry_id: uuid.UUID, body: HandOverIn, ctx: Ctx = access(POST, "campus.postal.operate")):
    p = get_or_404(ctx, PostalEntry, entry_id, "Post entry", lock=True)
    if p.direction != "inward":
        raise Unprocessable("Only inward post is handed over", code="not_inward")
    if p.status == "handed_over":
        raise Conflict("Already handed over", code="already_handed_over")
    p.status, p.handed_to, p.handed_at = "handed_over", clean_plain(body.handed_to), now()
    ctx.audit("postal.handed_over", "postal_entry", p.id, after={"handed_to": p.handed_to})
    return _post_out(p)


@router.post("/postal/{entry_id}/returned")
def mark_returned(entry_id: uuid.UUID, ctx: Ctx = access(POST, "campus.postal.operate")):
    p = get_or_404(ctx, PostalEntry, entry_id, "Post entry", lock=True)
    if p.status in ("handed_over", "returned"):
        raise Conflict("This item is closed", code="postal_closed")
    p.status = "returned"
    ctx.audit("postal.returned", "postal_entry", p.id)
    return _post_out(p)


# ---------------------------------------------------------------------------------------- health checkups
class CheckupIn(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    kind: str = Field(pattern="^(general|dental|vision|hearing)$")
    held_on: date
    conducted_by: str | None = Field(default=None, max_length=200)


class ResultIn(BaseModel):
    student_id: uuid.UUID
    height_mm: int | None = Field(default=None, ge=400, le=2500)
    weight_g: int | None = Field(default=None, ge=5000, le=250000)
    vision_left: str | None = Field(default=None, pattern=r"^[0-9]{1,2}/[0-9]{1,3}$")
    vision_right: str | None = Field(default=None, pattern=r"^[0-9]{1,2}/[0-9]{1,3}$")
    dental: str | None = Field(default=None, max_length=200)
    hearing: str | None = Field(default=None, pattern="^(normal|refer)$")
    findings: str | None = Field(default=None, max_length=1000)
    referral: str | None = Field(default=None, max_length=500)


def _clinic(ctx: Ctx) -> None:
    if "clinic" not in ctx.principal.roles:
        raise Forbidden("Health records are restricted to clinic staff", code="restricted_record")


def _bmi(r: CheckupResult) -> float | None:
    if not (r.height_mm and r.weight_g):
        return None
    m = r.height_mm / 1000
    return round((r.weight_g / 1000) / (m * m), 1)


def _result_out(r: CheckupResult, name: str | None = None) -> dict:
    return {"student_id": str(r.student_id), "name": name, "height_cm": r.height_mm / 10 if r.height_mm else None,
            "weight_kg": r.weight_g / 1000 if r.weight_g else None, "bmi": _bmi(r), "vision_left": r.vision_left,
            "vision_right": r.vision_right, "dental": r.dental, "hearing": r.hearing, "findings": r.findings,
            "referral": r.referral}


def _checkup_out(c: HealthCheckup) -> dict:
    return {"id": str(c.id), "name": c.name, "kind": c.kind, "held_on": c.held_on.isoformat(),
            "conducted_by": c.conducted_by, "status": c.status,
            "published_at": c.published_at.isoformat() if c.published_at else None}


@router.get("/clinic/checkups")
def list_checkups(ctx: Ctx = access(HEALTH, "students.health.read")):
    rows = list(ctx.db.scalars(select(HealthCheckup).order_by(HealthCheckup.held_on.desc()).limit(100)))
    counts = dict(ctx.db.execute(select(CheckupResult.checkup_id, func.count()).group_by(CheckupResult.checkup_id)).all())
    return [_checkup_out(c) | {"recorded": counts.get(c.id, 0)} for c in rows]


@router.post("/clinic/checkups", status_code=201)
def create_checkup(body: CheckupIn, ctx: Ctx = access(HEALTH, "students.health.create")):
    _clinic(ctx)
    c = HealthCheckup(tenant_id=ctx.tenant_id, name=clean_plain(body.name), kind=body.kind, held_on=body.held_on,
                      conducted_by=_clean(body.conducted_by), created_by=ctx.user_id)
    ctx.db.add(c)
    ctx.db.flush()
    ctx.audit("checkup.created", "health_checkup", c.id)
    return _checkup_out(c)


@router.put("/clinic/checkups/{checkup_id}/results")
def record_result(checkup_id: uuid.UUID, body: ResultIn, ctx: Ctx = access(HEALTH, "students.health.update")):
    """Add or replace one student's result while the campaign is open."""
    _clinic(ctx)
    c = get_or_404(ctx, HealthCheckup, checkup_id, "Checkup")
    if c.status != "open":
        raise Conflict("This checkup is published; results are final", code="checkup_published")
    s = get_student(ctx, body.student_id)
    r = ctx.db.scalar(select(CheckupResult).where(CheckupResult.checkup_id == c.id, CheckupResult.student_id == s.id))
    if r is None:
        r = CheckupResult(tenant_id=ctx.tenant_id, checkup_id=c.id, student_id=s.id, created_by=ctx.user_id)
        ctx.db.add(r)
    r.height_mm, r.weight_g, r.vision_left, r.vision_right = body.height_mm, body.weight_g, body.vision_left, body.vision_right
    r.dental, r.hearing, r.findings, r.referral = _clean(body.dental), body.hearing, _clean(body.findings), _clean(body.referral)
    ctx.db.flush()
    ctx.audit("checkup.result_recorded", "health_checkup", c.id, after={"student_id": str(s.id)})
    return _result_out(r, s.full_name)


@router.get("/clinic/checkups/{checkup_id}/results")
def checkup_results(checkup_id: uuid.UUID, ctx: Ctx = access(HEALTH, "students.health.read")):
    _clinic(ctx)
    c = get_or_404(ctx, HealthCheckup, checkup_id, "Checkup")
    rows = ctx.db.execute(select(CheckupResult, Student).join(Student, Student.id == CheckupResult.student_id)
                          .where(CheckupResult.checkup_id == c.id, Student.id.in_(student_scope(ctx)))
                          .order_by(Student.admission_no)).all()
    ctx.audit("checkup.results_viewed", "health_checkup", c.id)
    return {"checkup": _checkup_out(c), "results": [_result_out(r, s.full_name) | {"admission_no": s.admission_no}
                                                    for r, s in rows]}


@router.get("/clinic/checkups/{checkup_id}/summary")
def checkup_summary(checkup_id: uuid.UUID, ctx: Ctx = access(HEALTH, "students.health.read")):
    """Counts only, for principals and owners who may not see individual medical detail."""
    c = get_or_404(ctx, HealthCheckup, checkup_id, "Checkup")
    rows = list(ctx.db.scalars(select(CheckupResult).where(CheckupResult.checkup_id == c.id)))
    bmis = [b for b in (_bmi(r) for r in rows) if b is not None]
    vision = sum(1 for r in rows if any(v and v.split("/")[0] != v.split("/")[1] for v in (r.vision_left, r.vision_right)))
    return {"checkup": _checkup_out(c), "recorded": len(rows), "referrals": sum(1 for r in rows if r.referral),
            "vision_follow_up": vision, "hearing_refer": sum(1 for r in rows if r.hearing == "refer"),
            "average_bmi": round(sum(bmis) / len(bmis), 1) if bmis else None}


@router.post("/clinic/checkups/{checkup_id}/publish")
def publish_checkup(checkup_id: uuid.UUID, ctx: Ctx = access(HEALTH, "students.health.update")):
    _clinic(ctx)
    c = get_or_404(ctx, HealthCheckup, checkup_id, "Checkup", lock=True)
    if c.status == "published":
        raise Conflict("Already published", code="checkup_published")
    c.status, c.published_at = "published", now()
    ctx.audit("checkup.published", "health_checkup", c.id)
    return _checkup_out(c)


@router.get("/clinic/checkups-mine")
def my_checkups(ctx: Ctx = access(HEALTH, "students.checkup.read")):
    """Parents and students: published checkup results for their own children only."""
    rows = ctx.db.execute(select(CheckupResult, HealthCheckup, Student)
                          .join(HealthCheckup, HealthCheckup.id == CheckupResult.checkup_id)
                          .join(Student, Student.id == CheckupResult.student_id)
                          .where(HealthCheckup.status == "published", Student.id.in_(student_scope(ctx)))
                          .order_by(HealthCheckup.held_on.desc())).all()
    return [{"checkup": _checkup_out(c), **_result_out(r, s.full_name)} for r, c, s in rows]
