"""Sprint 3A final correction: traceable source_reference on monthly FUTIDX tick determinations.

Revision ID: 20261208_0008
Revises: 20261208_0007
Create Date: 2026-12-08 18:15:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0008"
down_revision: str | Sequence[str] | None = "20261208_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add source_reference column to monthly_index_tick_determinations."""
    op.add_column(
        "monthly_index_tick_determinations",
        sa.Column(
            "source_reference",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    """Remove source_reference column from monthly_index_tick_determinations."""
    op.drop_column("monthly_index_tick_determinations", "source_reference")
