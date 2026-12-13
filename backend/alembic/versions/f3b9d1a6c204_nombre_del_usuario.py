"""Nombre visible de cada usuario.

Revision ID: f3b9d1a6c204
Revises: e2a7c4b19d50
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f3b9d1a6c204"
down_revision: Union[str, Sequence[str], None] = "e2a7c4b19d50"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("full_name", sa.String(120), nullable=False, server_default="")
    )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("full_name")
