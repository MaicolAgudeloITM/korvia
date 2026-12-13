"""permitir que una versión repita el contenido de otra anterior

Revision ID: a1f3c9d27b54
Revises: cadcbf46d947
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op


revision: str = "a1f3c9d27b54"
down_revision: Union[str, Sequence[str], None] = "cadcbf46d947"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Volver a un archivo antiguo es un cambio válido y debe ser una versión nueva.
    with op.batch_alter_table("document_versions") as batch_op:
        batch_op.drop_constraint("uq_version_document_hash", type_="unique")


def downgrade() -> None:
    # Falla si ya hay versiones con contenido repetido; no se borra historial.
    with op.batch_alter_table("document_versions") as batch_op:
        batch_op.create_unique_constraint(
            "uq_version_document_hash", ["document_id", "content_sha256"]
        )
