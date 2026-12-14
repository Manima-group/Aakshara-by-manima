"""Shared helpers for W4 (People / Campus / Career) acceptance tests."""
from __future__ import annotations

import threading

from sqlalchemy import select


def tenant(p, slug):
    return next(t for t in p.get("/api/v1/platform/tenants").json() if t["slug"] == slug)


def set_features(login, slug: str, changes: dict[str, str], reason: str = "W4 acceptance test toggle") -> dict:
    """Platform entitlement API (preview + commit, second approver when sensitive)."""
    op = login("operator@manima.example", portal="platform")
    t = tenant(op, slug)
    pv = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                 json={"changes": [{"feature_key": k, "mode": m} for k, m in changes.items()],
                       "expected_version": t["config_version"]})
    assert pv.status_code == 200, pv.text
    pv = pv.json()
    r = op.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": reason})
    assert r.status_code == 200, r.text
    if r.json()["status"] == "pending_approval":
        a = login("approver@manima.example", portal="platform")
        r = a.post(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}/approve")
        assert r.status_code == 200, r.text
    assert r.json()["status"] == "committed", r.text
    return pv


def tenant_id(db, slug):
    from aakshara.modules.tenancy.models import Tenant

    return db.scalar(select(Tenant.id).where(Tenant.slug == slug))


def user_id(db, email):
    from aakshara.modules.identity.models import User

    return db.scalar(select(User.id).where(User.email == email))


def students(db, slug, n=4):
    from aakshara.modules.students.models import Student

    tid = tenant_id(db, slug)
    return [str(s) for s in db.scalars(select(Student.id).where(Student.tenant_id == tid).order_by(Student.admission_no).limit(n))]


def children_of(db, slug, email):
    from aakshara.modules.students.models import Guardian, GuardianStudent

    tid = tenant_id(db, slug)
    uid = user_id(db, email)
    g = db.scalar(select(Guardian).where(Guardian.tenant_id == tid, Guardian.user_id == uid))
    return [str(x) for x in db.scalars(select(GuardianStudent.student_id).where(GuardianStudent.guardian_id == g.id))]


def add_member(db, slug, email, role, mfa=False):
    from aakshara.modules.tenancy.models import Membership
    from aakshara.seed import ensure_user

    u = ensure_user(db, email, f"Synthetic {role}", mfa=mfa)
    tid = tenant_id(db, slug)
    if not db.scalar(select(Membership).where(Membership.tenant_id == tid, Membership.user_id == u.id)):
        db.add(Membership(tenant_id=tid, user_id=u.id, roles=[role]))
    db.commit()
    return u.id


def race(calls):
    """Run callables simultaneously; return their results in order."""
    barrier = threading.Barrier(len(calls))
    out = [None] * len(calls)

    def run(i, fn):
        barrier.wait()
        out[i] = fn()

    ts = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(calls)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    return out
