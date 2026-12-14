"""Trigram indexes for student search (ILIKE '%q%' on name/admission number). pg_trgm is a trusted extension.

Revision ID: 0011
Revises: 0010
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

COLS = ("first_name", "last_name", "admission_no")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for c in COLS:
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_student_{c}_trgm ON student USING gin ({c} gin_trgm_ops)")


def downgrade() -> None:
    for c in COLS:
        op.execute(f"DROP INDEX IF EXISTS ix_student_{c}_trgm")
