"""delete workouts instead of archiving

Revision ID: b8ba86c72e98
Revises: a2094055fc67
Create Date: 2026-11-08 07:29:48.686390

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b8ba86c72e98'
down_revision: Union[str, Sequence[str], None] = 'a2094055fc67'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Workouts archived so far are deleted for real (their lines go too, by ON DELETE CASCADE);
    # otherwise an archived "A" next to a live "A" would break the stricter index below.
    op.execute("DELETE FROM workout WHERE archived_at IS NOT NULL")
    op.drop_index('workout_user_name_unique_idx', table_name='workout', postgresql_where=sa.text('archived_at IS NULL'))
    op.create_index('workout_user_name_unique_idx', 'workout', ['user_id', 'name'], unique=True)
    op.drop_column('workout', 'archived_at')


def downgrade() -> None:
    """Downgrade schema."""
    # The deleted workouts can't come back; every remaining workout is simply "not archived".
    op.add_column('workout', sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
    op.drop_index('workout_user_name_unique_idx', table_name='workout')
    op.create_index('workout_user_name_unique_idx', 'workout', ['user_id', 'name'], unique=True, postgresql_where=sa.text('archived_at IS NULL'))
