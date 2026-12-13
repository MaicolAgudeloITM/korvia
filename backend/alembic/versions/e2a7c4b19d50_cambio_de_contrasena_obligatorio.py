"""Cambio de contraseña obligatorio para usuarios creados por otra persona.

Revision ID: e2a7c4b19d50
Revises: cadcbf46d947
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e2a7c4b19d50"
down_revision: Union[str, Sequence[str], None] = "cadcbf46d947"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("must_change_password")
