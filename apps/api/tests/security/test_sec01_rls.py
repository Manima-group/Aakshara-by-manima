"""SEC-01 row-level security: runtime role cannot bypass RLS; transaction-scoped context; pools and jobs."""
import uuid

import pytest
from sqlalchemy import text

from aakshara.db import get_engine, scoped_session

PLATFORM_TABLES_WITH_TENANT_ID_ALLOWED_NO_RLS: set[str] = set()


def test_runtime_role_cannot_bypass_rls():
    with get_engine().connect() as c:
        row = c.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
        assert row == (False, False)
        owners = c.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tableowner = current_user")).scalar()
        assert owners == 0, "runtime role must not own tables"


def test_every_tenant_table_has_rls_enabled():
    with get_engine().connect() as c:
        rows = c.execute(text("""
            SELECT c.relname, c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r'
              AND EXISTS (SELECT 1 FROM information_schema.columns k WHERE k.table_name = c.relname AND k.column_name = 'tenant_id')
        """)).all()
    assert rows, "expected tenant tables"
    missing = [r[0] for r in rows if not r[1] and r[0] not in PLATFORM_TABLES_WITH_TENANT_ID_ALLOWED_NO_RLS]
    assert missing == []


def _tenants():
    with scoped_session(platform=True) as db:
        return dict(db.execute(text("SELECT slug, id FROM tenant")).all())


def test_no_context_sees_nothing_and_tenants_are_isolated():
    t = _tenants()
    with scoped_session() as db:
        assert db.execute(text("SELECT count(*) FROM campus")).scalar() == 0
    with scoped_session(tenant_id=t["school-a"]) as db:
        rows = db.execute(text("SELECT DISTINCT tenant_id FROM campus")).scalars().all()
        assert rows == [t["school-a"]]
        # cannot read another tenant's row even by id
        assert db.execute(text("SELECT count(*) FROM campus WHERE tenant_id = :b"), {"b": t["school-b"]}).scalar() == 0


def test_cannot_write_into_other_tenant():
    t = _tenants()
    with pytest.raises(Exception) as ei:
        with scoped_session(tenant_id=t["school-a"]) as db:
            db.execute(text("INSERT INTO campus (id, tenant_id, code, name, status, created_at) VALUES (:i, :b, 'X', 'X', 'active', now())"),
                       {"i": uuid.uuid4(), "b": t["school-b"]})
    assert "row-level security" in str(ei.value).lower()


def test_context_is_transaction_scoped_on_pooled_connection():
    t = _tenants()
    eng = get_engine()
    with eng.connect() as c:
        with c.begin():
            c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t["school-a"])})
            assert c.execute(text("SELECT count(*) FROM campus")).scalar() > 0
        # same physical connection, new transaction: context must be gone
        with c.begin():
            assert c.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar() in ("", None)
            assert c.execute(text("SELECT count(*) FROM campus")).scalar() == 0


def test_pool_reuse_across_tenants_many_times():
    t = _tenants()
    for _ in range(25):
        for slug in ("school-a", "school-b", "college-c"):
            with scoped_session(tenant_id=t[slug]) as db:
                ids = set(db.execute(text("SELECT tenant_id FROM campus")).scalars())
                assert ids == {t[slug]}


def test_background_job_context_per_tenant():
    """Jobs open a scoped session per tenant; a job for A never sees B rows."""
    from aakshara.core.outbox import dispatch_tenant, emit, handler

    seen = []

    @handler("test.probe")
    def _probe(db, tenant_id, payload):
        seen.append((tenant_id, set(db.execute(text("SELECT tenant_id FROM campus")).scalars())))

    t = _tenants()
    for slug in ("school-a", "college-c"):
        with scoped_session(tenant_id=t[slug]) as db:
            emit(db, "test.probe", f"probe-{uuid.uuid4()}", {})
    dispatch_tenant(t["school-a"])
    dispatch_tenant(t["college-c"])
    assert all(tid in ids and len(ids) == 1 for tid, ids in seen)
    assert {s[0] for s in seen} == {t["school-a"], t["college-c"]}


def test_tenant_cannot_grant_itself_features_at_db_level():
    t = _tenants()
    with pytest.raises(Exception):
        with scoped_session(tenant_id=t["school-b"]) as db:
            db.execute(text("INSERT INTO tenant_feature_override (id, tenant_id, feature_key, mode, effective_at, reason, created_at)"
                            " VALUES (:i, :t, 'campus.transport', 'on', now(), 'x', now())"), {"i": uuid.uuid4(), "t": t["school-b"]})


def test_audit_log_is_append_only():
    t = _tenants()
    with pytest.raises(Exception):
        with scoped_session(tenant_id=t["school-a"]) as db:
            db.execute(text("UPDATE audit_event SET action = 'tampered'"))
    with pytest.raises(Exception):
        with scoped_session(tenant_id=t["school-a"]) as db:
            db.execute(text("DELETE FROM audit_event"))


def test_context_set_mid_session_survives_savepoints():
    """apply_context()/as_tenant() inside a session must hold across begin_nested(): the SaaS billing webhook
    scopes itself to platform after opening and then settles the invoice inside a SAVEPOINT."""
    from aakshara.core.tenant_switch import as_tenant
    from aakshara.db import apply_context

    t = _tenants()
    with scoped_session() as db:
        apply_context(db, platform=True)
        with db.begin_nested():
            assert db.execute(text("SELECT current_setting('app.platform', true)")).scalar() == "on"
            assert db.execute(text("SELECT count(*) FROM tenant")).scalar() >= 3
        with as_tenant(db, t["school-b"]):
            with db.begin_nested():
                rows = db.execute(text("SELECT DISTINCT tenant_id FROM campus")).scalars().all()
                assert rows == [t["school-b"]]
        assert db.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar() == ""
