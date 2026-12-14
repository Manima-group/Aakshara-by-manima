"""Dead-letter visibility for the Control Centre without exposing payloads.

Revision ID: 0010
Revises: 0009
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

FN = """
CREATE OR REPLACE FUNCTION outbox_dead_summary(max_rows integer DEFAULT 200)
RETURNS TABLE(id uuid, tenant_id uuid, topic text, attempts bigint, error_class text, created_at timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  SELECT o.id, o.tenant_id, o.topic::text, o.attempts, split_part(coalesce(o.last_error, ''), ':', 1), o.created_at
  FROM outbox_event o WHERE o.status = 'dead' ORDER BY o.created_at DESC LIMIT least(max_rows, 1000);
$$;
REVOKE ALL ON FUNCTION outbox_dead_summary(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION outbox_dead_summary(integer) TO aakshara_app;
"""


def upgrade() -> None:
    op.execute(FN)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS outbox_dead_summary(integer)")
