"""default macro targets

Revision ID: f3a91c2d7b40
Revises: b8ba86c72e98
Create Date: 2026-11-16 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a91c2d7b40'
down_revision: Union[str, Sequence[str], None] = 'b8ba86c72e98'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Grams per day; together 150×4 + 200×4 + 70×9 = 2030 kcal.
DEFAULTS = {"protein_target": 150, "carbs_target": 200, "fat_target": 70}


def upgrade() -> None:
    """Targets are always set: existing accounts without one get the default, then NULL is no longer allowed."""
    # Written by hand: autogenerate doesn't detect server_default changes.
    for column, value in DEFAULTS.items():
        # Fill the gaps first, or NOT NULL would fail on accounts that have none.
        op.execute(f"UPDATE app_user SET {column} = {value} WHERE {column} IS NULL")
        op.alter_column("app_user", column, server_default=sa.text(str(value)), nullable=False)


def downgrade() -> None:
    """Targets may be NULL again, with no default. Backfilled values stay: they can't be told apart from typed ones."""
    for column in DEFAULTS:
        op.alter_column("app_user", column, server_default=None, nullable=True)
