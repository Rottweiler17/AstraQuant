"""Forward-only fix for monthly_index_tick_determinations verification_status default & ref gate.

Revision ID: 20261208_0009
Revises: 20261208_0008
Create Date: 20261208 18:40:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0009"
down_revision: str | Sequence[str] | None = "20261208_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enforce UNVERIFIED server default, downgrade blank-ref rows, and add ref CHECK gate."""
    op.execute(
        sa.text(
            """
            UPDATE monthly_index_tick_determinations
            SET verification_status = 'UNVERIFIED'
            WHERE verification_status != 'UNVERIFIED'
              AND (
                  source_reference IS NULL
                  OR LENGTH(TRIM(source_reference)) = 0
                  OR UPPER(TRIM(source_reference)) IN ('UNKNOWN', 'N/A', 'NONE')
                  OR observation_source IS NULL
                  OR LENGTH(TRIM(observation_source)) = 0
              )
            """
        )
    )

    with op.batch_alter_table("monthly_index_tick_determinations") as batch_op:
        batch_op.alter_column(
            "verification_status",
            existing_type=sa.Text(),
            existing_nullable=False,
            server_default="UNVERIFIED",
        )
        batch_op.create_check_constraint(
            "ck_monthly_tick_verif_status",
            "verification_status IN ('VERIFIED', 'UNVERIFIED')",
        )
        batch_op.create_check_constraint(
            "ck_monthly_tick_verified_requires_ref",
            "verification_status != 'VERIFIED' OR ("
            "LENGTH(TRIM(source_reference)) > 0 "
            "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE') "
            "AND LENGTH(TRIM(observation_source)) > 0)",
        )


def downgrade() -> None:
    """Safely revert server_default and CHECK constraints without deleting or promoting row data."""
    with op.batch_alter_table("monthly_index_tick_determinations") as batch_op:
        batch_op.drop_constraint("ck_monthly_tick_verified_requires_ref", type_="check")
        batch_op.drop_constraint("ck_monthly_tick_verif_status", type_="check")
        batch_op.alter_column(
            "verification_status",
            existing_type=sa.Text(),
            existing_nullable=False,
            server_default="VERIFIED",
        )
