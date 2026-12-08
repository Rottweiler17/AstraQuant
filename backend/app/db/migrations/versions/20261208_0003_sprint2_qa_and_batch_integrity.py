"""Sprint 2 QA resynchronization & Parquet batch manifest integrity columns.

Revision ID: 20261208_0003
Revises: 20261207_0002
Create Date: 2026-12-08 07:20:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261208_0003"
down_revision: str | Sequence[str] | None = "20261207_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_VARIANT = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Add batch file_manifest and QA stream symbol + resynchronization audit columns."""
    op.add_column(
        "ingestion_batches",
        sa.Column("file_manifest", JSON_VARIANT, nullable=False, server_default="[]"),
    )
    op.add_column(
        "data_quality_events",
        sa.Column("canonical_symbol", sa.Text(), nullable=True),
    )
    op.add_column(
        "data_quality_events",
        sa.Column("resolved_ts_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "data_quality_events",
        sa.Column("resync_ref", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Remove QA resync & batch manifest columns."""
    op.drop_column("data_quality_events", "resync_ref")
    op.drop_column("data_quality_events", "resolved_ts_utc")
    op.drop_column("data_quality_events", "canonical_symbol")
    op.drop_column("ingestion_batches", "file_manifest")
