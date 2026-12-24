"""delete unused archived recipes

Revision ID: 5d1e7c0a9b42
Revises: f3a91c2d7b40
Create Date: 2026-12-24 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '5d1e7c0a9b42'
down_revision: Union[str, Sequence[str], None] = 'f3a91c2d7b40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# An archived recipe that no log entry and no other recipe uses. The old code archived every
# deleted recipe; now those are deleted for real, so the ones archived before stop blocking their foods.
DELETE_UNUSED_ARCHIVED = """
    DELETE FROM recipe r
    WHERE r.archived_at IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM log_entry e WHERE e.recipe_id = r.id)
      AND NOT EXISTS (SELECT 1 FROM recipe_component c WHERE c.component_recipe_id = r.id)
"""


def upgrade() -> None:
    """Upgrade schema."""
    # Their components go too, by ON DELETE CASCADE. Run twice: deleting an outer recipe can leave
    # an archived inner one unused, and recipes nest one level only.
    op.execute(DELETE_UNUSED_ARCHIVED)
    op.execute(DELETE_UNUSED_ARCHIVED)


def downgrade() -> None:
    """Downgrade schema."""
    # The deleted recipes can't come back, and nothing used them.
    pass
