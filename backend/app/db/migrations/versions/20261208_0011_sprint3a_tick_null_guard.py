"""Forward-only explicit NULL guard on VERIFIED monthly_index_tick_determinations CHECK.

Revision ID: 20261208_0011
Revises: 20261208_0010
Create Date: 2026-12-08 19:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0011"
down_revision: str | Sequence[str] | None = "20261208_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT_0010 = (
    "verification_status != 'VERIFIED' OR ("
    "LENGTH(TRIM(source_reference)) > 0 "
    "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE') "
    "AND LENGTH(TRIM(observation_source)) > 0 "
    "AND UPPER(TRIM(observation_source)) NOT IN ('UNKNOWN', 'N/A', 'NONE'))"
)

_CONSTRAINT_0011 = (
    "verification_status != 'VERIFIED' OR ("
    "source_reference IS NOT NULL "
    "AND observation_source IS NOT NULL "
    "AND LENGTH(TRIM(source_reference)) > 0 "
    "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE') "
    "AND LENGTH(TRIM(observation_source)) > 0 "
    "AND UPPER(TRIM(observation_source)) NOT IN ('UNKNOWN', 'N/A', 'NONE'))"
)


def upgrade() -> None:
    """Downgrade any invalid VERIFIED rows and enforce explicit IS NOT NULL in CHECK."""
    op.execute(
        sa.text(
            """
            UPDATE monthly_index_tick_determinations
            SET verification_status = 'UNVERIFIED'
            WHERE verification_status = 'VERIFIED'
              AND (
                  source_reference IS NULL
                  OR observation_source IS NULL
                  OR LENGTH(TRIM(source_reference)) = 0
                  OR UPPER(TRIM(source_reference)) IN ('UNKNOWN', 'N/A', 'NONE')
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
            _CONSTRAINT_0011,
        )


def downgrade() -> None:
    """Safely restore 20261208_0010 CHECK constraint without deleting or promoting rows."""
    with op.batch_alter_table("monthly_index_tick_determinations") as batch_op:
        batch_op.drop_constraint("ck_monthly_tick_verified_requires_ref", type_="check")
        batch_op.create_check_constraint(
            "ck_monthly_tick_verified_requires_ref",
            _CONSTRAINT_0010,
        )
