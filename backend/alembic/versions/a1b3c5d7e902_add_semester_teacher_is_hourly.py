"""add semester_teachers.is_hourly (鐘點教師)

Whether a teacher is a 鐘點教師 in a 排課紀錄 (wizard step 教師設定). Their
soft constraint is coming in on as few days as possible; 專任 teachers
instead keep to 5 periods a day, spread evenly. Every existing row becomes
FALSE (專任).

Revision ID: a1b3c5d7e902
Revises: f9a1c3e5b726
Create Date: 2026-11-29 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b3c5d7e902'
down_revision: Union[str, Sequence[str], None] = 'f9a1c3e5b726'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'semester_teachers',
        sa.Column('is_hourly', sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('semester_teachers', 'is_hourly')
