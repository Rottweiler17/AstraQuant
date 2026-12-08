"""Sprint 3A review corrections: contract-specific lot rules & monthly FUTIDX tick observations.

Revision ID: 20261208_0007
Revises: 20261208_0006
Create Date: 2026-12-08 16:45:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0007"
down_revision: str | Sequence[str] | None = "20261208_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Extend lot_size_history for contract-specific transitions & add monthly FUTIDX tick table."""
    with op.batch_alter_table("lot_size_history") as batch_op:
        batch_op.add_column(
            sa.Column(
                "expiry_cycle",
                sa.Text(),
                nullable=False,
                server_default="ALL",
            )
        )
        batch_op.add_column(sa.Column("contract_expiry_from", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("contract_expiry_to", sa.Date(), nullable=True))
        batch_op.drop_constraint("uq_lot_size_effective", type_="unique")
        batch_op.create_unique_constraint(
            "uq_lot_size_contract_rule",
            [
                "venue",
                "base_symbol",
                "expiry_cycle",
                "effective_from",
                "contract_expiry_from",
            ],
        )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.create_check_constraint(
            "ck_lot_size_expiry_cycle",
            "lot_size_history",
            "expiry_cycle IN ('ALL', 'WEEKLY', 'MONTHLY', 'QUARTERLY', 'HALF_YEARLY')",
        )

    op.create_table(
        "monthly_index_tick_determinations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("base_symbol", sa.Text(), nullable=False),
        sa.Column("applicable_year", sa.Integer(), nullable=False),
        sa.Column("applicable_month", sa.Integer(), nullable=False),
        sa.Column("observation_date", sa.Date(), nullable=False),
        sa.Column("underlying_close_level", sa.Numeric(18, 4), nullable=False),
        sa.Column("determined_tick_size", sa.Numeric(18, 8), nullable=False),
        sa.Column(
            "source_circular_ref",
            sa.Text(),
            nullable=False,
            server_default="NSE/FAOP/67135",
        ),
        sa.Column("observation_source", sa.Text(), nullable=False),
        sa.Column(
            "verification_status",
            sa.Text(),
            nullable=False,
            server_default="VERIFIED",
        ),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.CheckConstraint(
            "applicable_month >= 1 AND applicable_month <= 12",
            name="ck_tick_month",
        ),
        sa.CheckConstraint("underlying_close_level > 0", name="ck_tick_obs_level_pos"),
        sa.CheckConstraint("determined_tick_size > 0", name="ck_tick_obs_size_pos"),
        sa.UniqueConstraint(
            "venue",
            "base_symbol",
            "applicable_year",
            "applicable_month",
            name="uq_monthly_tick_determination",
        ),
    )


def downgrade() -> None:
    """Revert monthly tick table and contract-specific lot columns."""
    op.drop_table("monthly_index_tick_determinations")
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint("ck_lot_size_expiry_cycle", "lot_size_history", type_="check")
    with op.batch_alter_table("lot_size_history") as batch_op:
        batch_op.drop_constraint("uq_lot_size_contract_rule", type_="unique")
        batch_op.create_unique_constraint(
            "uq_lot_size_effective",
            ["venue", "base_symbol", "effective_from"],
        )
        batch_op.drop_column("contract_expiry_to")
        batch_op.drop_column("contract_expiry_from")
        batch_op.drop_column("expiry_cycle")
