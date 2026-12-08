"""Sprint 2 stream-isolated QA identity & explicit option-chain capability columns.

Revision ID: 20261208_0004
Revises: 20261208_0003
Create Date: 2026-12-08 13:15:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261208_0004"
down_revision: str | Sequence[str] | None = "20261208_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_VARIANT = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Add explicit option-chain capabilities and QA dataset_type stream identity."""
    op.add_column(
        "data_capability_profiles",
        sa.Column(
            "option_chain_available",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "data_capability_profiles",
        sa.Column(
            "supported_option_chain_cadences_sec",
            JSON_VARIANT,
            nullable=False,
            server_default="[]",
        ),
    )
    op.add_column(
        "data_quality_events",
        sa.Column("dataset_type", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Remove stream dataset_type and option-chain capability columns."""
    op.drop_column("data_quality_events", "dataset_type")
    op.drop_column("data_capability_profiles", "supported_option_chain_cadences_sec")
    op.drop_column("data_capability_profiles", "option_chain_available")
