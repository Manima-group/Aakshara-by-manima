"""Row-level security DDL used by Alembic migrations (SEC-01).

The runtime role (aakshara_app) is NOT the table owner and has NOBYPASSRLS, so these policies always
apply to it. Context comes from transaction-local GUCs set in db.apply_context().
"""
from __future__ import annotations

T = "nullif(current_setting('app.tenant_id', true), '')::uuid"
U = "nullif(current_setting('app.user_id', true), '')::uuid"
P = "(current_setting('app.platform', true) = 'on')"

POLICIES: dict[str, tuple[str, str]] = {
    # kind: (USING, WITH CHECK)
    "tenant": (f"tenant_id = {T}", f"tenant_id = {T}"),
    "membership": (f"tenant_id = {T} OR user_id = {U} OR {P}", f"tenant_id = {T} OR {P}"),
    "config": (f"tenant_id = {T} OR {P}", f"{P}"),
    "usage": (f"tenant_id = {T} OR {P}", f"tenant_id = {T} OR {P}"),
    "audit": (f"tenant_id = {T} OR {P}", f"tenant_id IS NULL OR tenant_id = {T} OR {P}"),
    "platform_only": (f"{P}", f"tenant_id IS NULL OR {P}"),
    "outbox": (f"tenant_id = {T} OR (tenant_id IS NULL AND {P})", f"tenant_id IS NULL OR tenant_id = {T} OR {P}"),
}


def enable_sql(table: str, kind: str) -> list[str]:
    using, check = POLICIES[kind]
    return [
        f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY',
        f'DROP POLICY IF EXISTS {table}_isolation ON "{table}"',
        f'CREATE POLICY {table}_isolation ON "{table}" USING ({using}) WITH CHECK ({check})',
    ]


def grants_sql(app_role: str = "aakshara_app") -> list[str]:
    return [
        f"GRANT USAGE ON SCHEMA public TO {app_role}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {app_role}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app_role}",
        f"REVOKE UPDATE, DELETE ON audit_event FROM {app_role}",
        f"REVOKE ALL ON alembic_version FROM {app_role}",
        f"GRANT SELECT ON alembic_version TO {app_role}",
    ]


APPEND_ONLY_FN = """
CREATE OR REPLACE FUNCTION aakshara_block_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'append-only table %: % not permitted', TG_TABLE_NAME, TG_OP USING ERRCODE = '42501';
END $$;
"""


def append_only_sql(table: str) -> list[str]:
    return [f'DROP TRIGGER IF EXISTS {table}_append_only ON "{table}"',
            f'CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON "{table}" '
            f"FOR EACH ROW EXECUTE FUNCTION aakshara_block_mutation()"]


def rls_tables(metadata) -> dict[str, str]:
    """Map table -> RLS kind using the model __rls__ markers and tenant_id presence."""
    from .db import Base

    out: dict[str, str] = {}
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        kind = getattr(cls, "__rls__", "none")
        table = cls.__table__.name
        if kind == "none":
            continue
        out[table] = kind
    return out


OUTBOX_FN = """
CREATE OR REPLACE FUNCTION outbox_pending_tenants() RETURNS TABLE(tenant_id uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  SELECT DISTINCT o.tenant_id FROM outbox_event o WHERE o.status = 'pending' AND o.available_at <= now();
$$;
REVOKE ALL ON FUNCTION outbox_pending_tenants() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION outbox_pending_tenants() TO aakshara_app;
"""


def finalize(op, tables: dict[str, str], append_only: list[str] = ()) -> None:
    """Apply RLS policies, grants and append-only triggers for tables created in a migration."""
    op.execute(APPEND_ONLY_FN)
    for t, kind in tables.items():
        for stmt in enable_sql(t, kind):
            op.execute(stmt)
    for t in append_only:
        for stmt in append_only_sql(t):
            op.execute(stmt)
    for stmt in grants_sql():
        op.execute(stmt)
