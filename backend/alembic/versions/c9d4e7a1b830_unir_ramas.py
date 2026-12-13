"""unir las dos ramas de cambios (versiones repetidas y datos de usuario)

Revision ID: c9d4e7a1b830
Revises: a1f3c9d27b54, f3b9d1a6c204
"""

from __future__ import annotations

from typing import Sequence, Union


revision: str = "c9d4e7a1b830"
down_revision: Union[str, Sequence[str], None] = ("a1f3c9d27b54", "f3b9d1a6c204")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
