"""Forward-only provenance guard requiring non-sentinel observation_source & source_reference.

Revision ID: 20261208_0010
Revises: 20261208_0009
Create Date: 2026-12-08 18:55:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0010"
down_revision: str | Sequence[str] | None = "20261208_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_CONSTRAINT = (
    "verification_status != 'VERIFIED' OR ("
    "LENGTH(TRIM(source_reference)) > 0 "
    "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE') "
    "AND LENGTH(TRIM(observation_source)) > 0)"
)

_NEW_CONSTRAINT = (
    "verification_status != 'VERIFIED' OR ("
    "LENGTH(TRIM(source_reference)) > 0 "
    "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE') "
    "AND LENGTH(TRIM(observation_source)) > 0 "
    "AND UPPER(TRIM(observation_source)) NOT IN ('UNKNOWN', 'N/A', 'NONE'))"
)


def upgrade() -> None:
    """Downgrade sentinel-sourced VERIFIED rows and tighten CHECK constraint cleanly."""
    op.execute(
        sa.text(
            """
            UPDATE monthly_index_tick_determinations
            SET verification_status = 'UNVERIFIED'
            WHERE verification_status = 'VERIFIED'
              AND (
                  source_reference IS NULL
                  OR LENGTH(TRIM(source_reference)) = 0
                  OR UPPER(TRIM(source_reference)) IN ('UNKNOWN', 'N/A', 'NONE')
                  OR observation_source IS NULL
                  OR LENGTH(TRIM(observation_source)) = 0
                  OR UPPER(TRIM(observation_source)) IN ('UNKNOWN', 'N/A', 'NONE')
              )
            """
        )
    )

    with op.batch_alter_table("monthly_index_tick_determinations") as batch_op:
        batch_op.drop_constraint("ck_monthly_tick_verified_requires_ref", type_="check")
        batch_op.create_check_constraint(
            "ck_monthly_tick_verified_requires_ref",
            _NEW_CONSTRAINT,
        )


def downgrade() -> None:
    """Safely restore 0009 CHECK constraint without mutating or promoting row data."""
    with op.batch_alter_table("monthly_index_tick_determinations") as batch_op:
        batch_op.drop_constraint("ck_monthly_tick_verified_requires_ref", type_="check")
        batch_op.create_check_constraint(
            "ck_monthly_tick_verified_requires_ref",
            _OLD_CONSTRAINT,
        )
