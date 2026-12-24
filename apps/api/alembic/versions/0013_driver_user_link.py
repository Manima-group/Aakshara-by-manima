"""Link a bus driver record to a staff login so the driver app shows only that driver's routes.

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("driver", sa.Column("user_id", sa.Uuid(), sa.ForeignKey("app_user.id"), nullable=True))
    op.create_index("ix_driver_user_id", "driver", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_driver_user_id", table_name="driver")
    op.drop_column("driver", "user_id")
