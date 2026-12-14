"""merge workstreams

Revision ID: 0008
Revises: 0003, 0004, 0005, 0006, 0007
Create Date: 2026-12-14 19:15:08.438554

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0008'
down_revision: Union[str, Sequence[str], None] = ('0003', '0004', '0005', '0006', '0007')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
