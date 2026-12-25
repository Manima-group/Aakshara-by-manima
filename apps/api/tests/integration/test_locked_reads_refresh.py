"""D-LOCK-01: a row re-read FOR UPDATE reflects the locked database row, not an older copy already loaded in the same
session. Without this, two approvers of one refund could both pass the version check (V4-12.05.03)."""
from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from aakshara.db import get_owner_engine
from aakshara.modules.tenancy.models import Tenant


def test_lock_read_sees_a_concurrent_commit(owner_db):
    t = owner_db.scalar(select(Tenant).where(Tenant.slug == "school-a"))
    stale = t.name
    owner_db.rollback()
    t = owner_db.get(Tenant, t.id)  # loaded into this session's identity map
    assert t.name == stale
    try:
        with Session(get_owner_engine()) as other:
            other.execute(text("UPDATE tenant SET name = name || ' (changed)' WHERE id = :i"), {"i": t.id})
            other.commit()
        assert owner_db.get(Tenant, t.id).name == stale  # plain read: same object, unchanged (expected)
        assert owner_db.get(Tenant, t.id, with_for_update=True).name == stale + " (changed)"
        assert owner_db.scalar(select(Tenant).where(Tenant.id == t.id).with_for_update()).name == stale + " (changed)"
    finally:
        owner_db.rollback()
        owner_db.execute(text("UPDATE tenant SET name = :n WHERE id = :i"), {"n": stale, "i": t.id})
        owner_db.commit()
