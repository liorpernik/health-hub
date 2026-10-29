"""rename meal to recipe, add description and servings_count

Revision ID: 924eee5598d8
Revises: bfe28e2273c1
Create Date: 2026-10-28 10:44:06.001347

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '924eee5598d8'
down_revision: Union[str, Sequence[str], None] = 'bfe28e2273c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Written by hand: autogenerate can't detect renames and would drop and recreate
# the tables instead, losing the CHECK on log_entry. Renaming keeps every row,
# constraint and foreign key; Postgres updates CHECK expressions to the new
# column names by itself.

TABLES = [("meal", "recipe"), ("meal_component", "recipe_component")]

# (table, old column, new column), table names already renamed.
COLUMNS = [
    ("recipe_component", "meal_id", "recipe_id"),
    ("recipe_component", "component_meal_id", "component_recipe_id"),
    ("log_entry", "meal_id", "recipe_id"),
]

# Names Postgres generated or we chose, renamed so they match the new tables.
# (table, old name, new name)
CONSTRAINTS = [
    ("recipe", "meal_pkey", "recipe_pkey"),
    ("recipe", "meal_user_id_fkey", "recipe_user_id_fkey"),
    ("recipe", "meal_name_non_empty", "recipe_name_non_empty"),
    ("recipe_component", "meal_component_pkey", "recipe_component_pkey"),
    ("recipe_component", "meal_component_meal_id_fkey", "recipe_component_recipe_id_fkey"),
    ("recipe_component", "meal_component_component_meal_id_fkey", "recipe_component_component_recipe_id_fkey"),
    ("recipe_component", "meal_component_food_item_id_fkey", "recipe_component_food_item_id_fkey"),
    ("recipe_component", "meal_component_valid_quantity", "recipe_component_valid_quantity"),
    ("recipe_component", "meal_component_no_self_reference", "recipe_component_no_self_reference"),
    ("log_entry", "log_entry_meal_id_fkey", "log_entry_recipe_id_fkey"),
]

INDEXES = [
    ("meal_user_id_idx", "recipe_user_id_idx"),
    ("meal_component_meal_id_idx", "recipe_component_recipe_id_idx"),
    ("meal_component_component_meal_id_idx", "recipe_component_component_recipe_id_idx"),
]

# The counters behind the SERIAL id columns.
SEQUENCES = [("meal_id_seq", "recipe_id_seq"), ("meal_component_id_seq", "recipe_component_id_seq")]


def upgrade() -> None:
    """Upgrade schema."""
    for old, new in TABLES:
        op.rename_table(old, new)
    for table, old, new in COLUMNS:
        op.alter_column(table, old, new_column_name=new)
    # Alembic has no rename operation for these, so they are plain SQL.
    for table, old, new in CONSTRAINTS:
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new}")
    for old, new in INDEXES:
        op.execute(f"ALTER INDEX {old} RENAME TO {new}")
    for old, new in SEQUENCES:
        op.execute(f"ALTER SEQUENCE {old} RENAME TO {new}")

    op.add_column("recipe", sa.Column("description", sa.Text(), nullable=True))
    # server_default fills existing rows and future inserts with 1 portion.
    op.add_column(
        "recipe",
        sa.Column("servings_count", sa.Numeric(precision=10, scale=2), server_default=sa.text("1"), nullable=False),
    )
    op.create_check_constraint("recipe_servings_count_positive", "recipe", "servings_count > 0")


def downgrade() -> None:
    """Downgrade schema."""
    # Exactly the reverse of upgrade(), in reverse order.
    op.drop_constraint("recipe_servings_count_positive", "recipe", type_="check")
    op.drop_column("recipe", "servings_count")
    op.drop_column("recipe", "description")

    for old, new in SEQUENCES:
        op.execute(f"ALTER SEQUENCE {new} RENAME TO {old}")
    for old, new in INDEXES:
        op.execute(f"ALTER INDEX {new} RENAME TO {old}")
    for table, old, new in CONSTRAINTS:
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {new} TO {old}")
    for table, old, new in COLUMNS:
        op.alter_column(table, new, new_column_name=old)
    for old, new in TABLES:
        op.rename_table(new, old)
