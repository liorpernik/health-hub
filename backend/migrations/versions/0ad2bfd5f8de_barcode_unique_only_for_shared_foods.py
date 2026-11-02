"""barcode unique only for shared foods

Revision ID: 0ad2bfd5f8de
Revises: 6f5252dbf1f1
Create Date: 2026-11-01 14:42:50.032023

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0ad2bfd5f8de'
down_revision: Union[str, Sequence[str], None] = '6f5252dbf1f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Written by hand: an index's WHERE can't be changed in place, so drop it and
    # create it again. Now only shared foods (no owner) must have unique barcodes,
    # so a private manual food can't block the shared copy of a product.
    op.drop_index("food_item_barcode_unique_idx", table_name="food_item")
    op.create_index(
        "food_item_barcode_unique_idx",
        "food_item",
        ["barcode"],
        unique=True,
        postgresql_where=sa.text("user_id IS NULL AND barcode IS NOT NULL AND barcode <> ''"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Fails (on purpose) if a private food now shares a barcode with another food.
    op.drop_index("food_item_barcode_unique_idx", table_name="food_item")
    op.create_index(
        "food_item_barcode_unique_idx",
        "food_item",
        ["barcode"],
        unique=True,
        postgresql_where=sa.text("barcode IS NOT NULL AND barcode <> ''"),
    )
