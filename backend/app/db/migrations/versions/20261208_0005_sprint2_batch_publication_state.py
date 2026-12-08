"""Sprint 2 Parquet batch publication & commit state column.

Revision ID: 20261208_0005
Revises: 20261208_0004
Create Date: 2026-12-08 14:55:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0005"
down_revision: str | Sequence[str] | None = "20261208_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add publication_status state tracking to ingestion_batches."""
    op.add_column(
        "ingestion_batches",
        sa.Column(
            "publication_status",
            sa.Text(),
            nullable=False,
            server_default="COMMITTED",
        ),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.create_check_constraint(
            "ck_ingestion_batches_pub_status",
            "ingestion_batches",
            "publication_status IN ('STAGED', 'COMMITTED', 'ROLLED_BACK', 'ORPHANED')",
        )


def downgrade() -> None:
    """Remove publication_status state column from ingestion_batches."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "ck_ingestion_batches_pub_status", "ingestion_batches", type_="check"
        )
    op.drop_column("ingestion_batches", "publication_status")
