"""add username to app_user

Revision ID: 9a7bb014b0ee
Revises: c7996f6d047d
Create Date: 2026-10-31 18:32:25.886893

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9a7bb014b0ee'
down_revision: Union[str, Sequence[str], None] = 'c7996f6d047d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Written by hand: existing users need a username before the column can be NOT NULL,
# which autogenerate can't do.

# Same rule as UserCreate.username: lowercase letters, digits, dot, underscore; 3-30 long.
USERNAME_RULE = "username ~ '^[a-z0-9._]{3,30}$'"


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Add the column as nullable, since existing rows have no value yet.
    op.add_column("app_user", sa.Column("username", sa.Text(), nullable=True))

    # 2. Fill it from the email, before the @: "Lior.P+x@gmail.com" -> "lior.p_x".
    #    Characters outside the rule become "_", short names are padded to 3, long ones cut to 30.
    #    (rpad also cuts text longer than its length, hence greatest(): pad only when shorter.)
    op.execute(
        """
        UPDATE app_user
        SET username = regexp_replace(lower(split_part(email, '@', 1)), '[^a-z0-9._]', '_', 'g')
        """
    )
    op.execute("UPDATE app_user SET username = left(rpad(username, greatest(length(username), 3), '_'), 30)")

    # 3. Now every row has one, so make it required, unique and valid.
    op.alter_column("app_user", "username", nullable=False)
    op.create_unique_constraint("app_user_username_key", "app_user", ["username"])
    op.create_check_constraint("app_user_username_valid", "app_user", USERNAME_RULE)


def downgrade() -> None:
    """Downgrade schema."""
    # Dropping the column also drops its UNIQUE and CHECK constraints.
    op.drop_column("app_user", "username")
