"""allow food lines in servings

Revision ID: c7996f6d047d
Revises: 924eee5598d8
Create Date: 2026-10-29 07:34:21.852457

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7996f6d047d'
down_revision: Union[str, Sequence[str], None] = '924eee5598d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Written by hand: autogenerate does not detect changes inside a CHECK.
# Postgres can't edit a CHECK, so each one is dropped and created again.

# Old rule: a food line is in grams only; a recipe line is in servings.
OLD_CHECK = (
    "(food_item_id IS NOT NULL AND {recipe} IS NULL AND amount_g IS NOT NULL AND amount_g > 0 AND servings IS NULL) OR "
    "({recipe} IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)"
)

# New rule: a food line is in grams or in servings (exactly one); a recipe line is still in servings.
NEW_CHECK = (
    "(food_item_id IS NOT NULL AND {recipe} IS NULL AND "
    "((amount_g > 0 AND servings IS NULL) OR (servings > 0 AND amount_g IS NULL))) OR "
    "({recipe} IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)"
)

# (constraint name, table, the column that points at a recipe)
CHECKS = [
    ("recipe_component_valid_quantity", "recipe_component", "component_recipe_id"),
    ("log_entry_valid_quantity", "log_entry", "recipe_id"),
]


def upgrade() -> None:
    """Upgrade schema."""
    for name, table, recipe_column in CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, NEW_CHECK.format(recipe=recipe_column))


def downgrade() -> None:
    """Downgrade schema."""
    # Fails if any food line is stored in servings; convert or delete those rows first.
    for name, table, recipe_column in CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, OLD_CHECK.format(recipe=recipe_column))
