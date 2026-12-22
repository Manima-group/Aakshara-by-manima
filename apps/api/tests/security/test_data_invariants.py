"""Schema invariants (V4-27.01, V4-28.10.03, A-10.05): checked against the migrated database, not the models."""
from __future__ import annotations

from sqlalchemy import text

from aakshara.db import get_owner_engine

NULLABLE_TENANT_OK = {"audit_event", "crm_lead", "outbox_event", "saas_ledger_entry"}  # platform-level rows allowed


def _q(sql):
    with get_owner_engine().connect() as c:
        return c.execute(text(sql)).all()


def test_money_is_integer_minor_units_never_float():
    floats = _q("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = 'public' "
                "AND data_type IN ('real', 'double precision', 'numeric', 'money')")
    assert floats == []
    minor = _q("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = 'public' "
               "AND column_name LIKE '%\\_minor' AND data_type NOT IN ('bigint', 'integer')")
    assert minor == []


def test_timestamps_are_timezone_aware_utc():
    naive = _q("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' "
               "AND data_type = 'timestamp without time zone'")
    assert naive == []
    assert _q("SHOW timezone")[0][0] in ("UTC", "Etc/UTC")


def test_uuid_primary_keys_and_required_tenant_id():
    not_uuid = _q("SELECT table_name, data_type FROM information_schema.columns WHERE table_schema = 'public' "
                  "AND column_name = 'id' AND data_type <> 'uuid'")
    assert not_uuid == []
    nullable = {r[0] for r in _q("SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
                                 "AND column_name = 'tenant_id' AND is_nullable = 'YES'")}
    assert nullable <= NULLABLE_TENANT_OK, nullable - NULLABLE_TENANT_OK
