"""RLS for platform catalog and SaaS billing child tables (SEC-01, V4-27.01.03).

Before this revision the runtime role could read every tenant's SaaS invoice lines, payments and credit
notes, and could change plan grants, emergency blocks and the feature catalog from a tenant session.
Catalog tables stay readable (the entitlement resolver reads them in tenant context) but only a
platform-context session may change them. SaaS billing children are visible to a tenant only through its
own saas_invoice row.

Revision ID: 0012
Revises: 0011
"""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

P = "(current_setting('app.platform', true) = 'on')"

CATALOG = ("plan", "plan_version", "plan_feature", "platform_feature_block", "feature_definition", "feature_dependency")
PLATFORM_ONLY = ("reseller", "platform_sequence", "saas_provider_event")
INVOICE_CHILDREN = ("saas_invoice_line", "saas_payment", "saas_credit_note")


def _reset(table: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    for name in ("isolation", "read", "write"):
        op.execute(f'DROP POLICY IF EXISTS {table}_{name} ON "{table}"')


def upgrade() -> None:
    for t in CATALOG:
        _reset(t)
        op.execute(f'CREATE POLICY {t}_read ON "{t}" FOR SELECT USING (true)')
        op.execute(f'CREATE POLICY {t}_write ON "{t}" FOR ALL USING ({P}) WITH CHECK ({P})')
    for t in PLATFORM_ONLY:
        _reset(t)
        op.execute(f'CREATE POLICY {t}_isolation ON "{t}" USING ({P}) WITH CHECK ({P})')
    for t in INVOICE_CHILDREN:
        _reset(t)
        # saas_invoice's own RLS limits the subquery to the caller's tenant (or all rows for platform).
        op.execute(f'CREATE POLICY {t}_read ON "{t}" FOR SELECT USING ({P} OR invoice_id IN (SELECT id FROM saas_invoice))')  # noqa: S608
        op.execute(f'CREATE POLICY {t}_write ON "{t}" FOR ALL USING ({P}) WITH CHECK ({P})')


def downgrade() -> None:
    for t in CATALOG + PLATFORM_ONLY + INVOICE_CHILDREN:
        for name in ("isolation", "read", "write"):
            op.execute(f'DROP POLICY IF EXISTS {t}_{name} ON "{t}"')
        op.execute(f'ALTER TABLE "{t}" DISABLE ROW LEVEL SECURITY')
