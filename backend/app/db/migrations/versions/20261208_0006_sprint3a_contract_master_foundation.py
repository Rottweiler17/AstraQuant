"""Sprint 3A NSE contract master foundation, effective-dated rules, and linkage schema.

Revision ID: 20261208_0006
Revises: 20261208_0005
Create Date: 2026-12-08 16:15:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0006"
down_revision: str | Sequence[str] | None = "20261208_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add provenance columns and Sprint 3A effective-dated rule/linkage tables."""
    op.add_column("instrument_snapshots", sa.Column("source_sha256", sa.Text(), nullable=True))
    op.add_column("instrument_snapshots", sa.Column("source_reference", sa.Text(), nullable=True))
    op.add_column(
        "instrument_snapshots",
        sa.Column(
            "verification_status",
            sa.Text(),
            nullable=False,
            server_default="VERIFIED",
        ),
    )

    op.add_column("derivatives_contracts", sa.Column("source_reference", sa.Text(), nullable=True))
    op.add_column(
        "derivatives_contracts",
        sa.Column(
            "verification_status",
            sa.Text(),
            nullable=False,
            server_default="VERIFIED",
        ),
    )

    op.add_column(
        "lot_size_history",
        sa.Column(
            "verification_status",
            sa.Text(),
            nullable=False,
            server_default="VERIFIED",
        ),
    )
    op.add_column(
        "lot_size_history",
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
    )

    op.create_table(
        "tick_size_history",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("base_symbol", sa.Text(), nullable=False),
        sa.Column("contract_type", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("min_underlying_level", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("max_underlying_level", sa.Numeric(18, 4), nullable=True),
        sa.Column("tick_size", sa.Numeric(18, 8), nullable=False),
        sa.Column("source_circular_ref", sa.Text(), nullable=True),
        sa.Column("verification_status", sa.Text(), nullable=False, server_default="VERIFIED"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.CheckConstraint("tick_size > 0", name="ck_tick_size_history_positive"),
        sa.CheckConstraint(
            "contract_type IN ('FUT', 'CE', 'PE', 'OPT')",
            name="ck_tick_contract_type",
        ),
        sa.UniqueConstraint(
            "venue",
            "base_symbol",
            "contract_type",
            "effective_from",
            "min_underlying_level",
            name="uq_tick_size_effective",
        ),
    )

    op.create_table(
        "contract_specifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("base_symbol", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("expiry_weekday", sa.Text(), nullable=False),
        sa.Column(
            "holiday_adjustment_rule",
            sa.Text(),
            nullable=False,
            server_default="PRECEDING_TRADING_DAY",
        ),
        sa.Column("weekly_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("monthly_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("quarterly_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("exercise_style", sa.Text(), nullable=False, server_default="EUROPEAN"),
        sa.Column("source_circular_ref", sa.Text(), nullable=False),
        sa.Column("verification_status", sa.Text(), nullable=False, server_default="VERIFIED"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.UniqueConstraint("venue", "base_symbol", "effective_from", name="uq_contract_spec_eff"),
    )

    op.create_table(
        "expiry_calendar",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("base_symbol", sa.Text(), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("scheduled_date", sa.Date(), nullable=False),
        sa.Column("expiry_cycle", sa.Text(), nullable=False),
        sa.Column("is_holiday_adjusted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("adjustment_reason", sa.Text(), nullable=True),
        sa.Column("source_circular_ref", sa.Text(), nullable=True),
        sa.Column("verification_status", sa.Text(), nullable=False, server_default="VERIFIED"),
        sa.CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')",
            name="ck_expiry_cal_cycle",
        ),
        sa.UniqueConstraint(
            "venue",
            "base_symbol",
            "expiry_date",
            "expiry_cycle",
            name="uq_expiry_calendar_key",
        ),
    )

    op.create_table(
        "strike_schemes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("base_symbol", sa.Text(), nullable=False),
        sa.Column("expiry_cycle", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("strike_interval", sa.Numeric(18, 4), nullable=False),
        sa.Column("itm_count", sa.Integer(), nullable=True),
        sa.Column("atm_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("otm_count", sa.Integer(), nullable=True),
        sa.Column("milestone_interval", sa.Numeric(18, 4), nullable=True),
        sa.Column("source_circular_ref", sa.Text(), nullable=True),
        sa.Column("verification_status", sa.Text(), nullable=False, server_default="VERIFIED"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.CheckConstraint("strike_interval > 0", name="ck_strike_scheme_interval_pos"),
        sa.CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')",
            name="ck_strike_scheme_cycle",
        ),
        sa.UniqueConstraint(
            "venue",
            "base_symbol",
            "expiry_cycle",
            "effective_from",
            name="uq_strike_scheme_key",
        ),
    )

    op.create_table(
        "futures_options_links",
        sa.Column("link_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "underlying_id",
            sa.Uuid(),
            sa.ForeignKey("instruments.instrument_id"),
            nullable=False,
        ),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("expiry_cycle", sa.Text(), nullable=False),
        sa.Column("strike_price", sa.Numeric(18, 4), nullable=False),
        sa.Column(
            "futures_instrument_id",
            sa.Uuid(),
            sa.ForeignKey("instruments.instrument_id"),
            nullable=True,
        ),
        sa.Column(
            "ce_instrument_id",
            sa.Uuid(),
            sa.ForeignKey("instruments.instrument_id"),
            nullable=True,
        ),
        sa.Column(
            "pe_instrument_id",
            sa.Uuid(),
            sa.ForeignKey("instruments.instrument_id"),
            nullable=True,
        ),
        sa.Column("verification_status", sa.Text(), nullable=False, server_default="VERIFIED"),
        sa.CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')",
            name="ck_fo_link_expiry_cycle",
        ),
        sa.UniqueConstraint(
            "underlying_id",
            "expiry_date",
            "expiry_cycle",
            "strike_price",
            name="uq_fo_link_strike_key",
        ),
    )

    op.create_index(
        "ix_instrument_snapshots_instr_date",
        "instrument_snapshots",
        ["instrument_id", "as_of_date"],
    )
    op.create_index(
        "ix_derivatives_underlying_expiry",
        "derivatives_contracts",
        ["underlying_id", "expiry_date"],
    )


def downgrade() -> None:
    """Drop Sprint 3A rule/linkage tables and provenance columns cleanly."""
    op.drop_index("ix_derivatives_underlying_expiry", table_name="derivatives_contracts")
    op.drop_index("ix_instrument_snapshots_instr_date", table_name="instrument_snapshots")
    op.drop_table("futures_options_links")
    op.drop_table("strike_schemes")
    op.drop_table("expiry_calendar")
    op.drop_table("contract_specifications")
    op.drop_table("tick_size_history")

    op.drop_column("lot_size_history", "notes")
    op.drop_column("lot_size_history", "verification_status")
    op.drop_column("derivatives_contracts", "verification_status")
    op.drop_column("derivatives_contracts", "source_reference")
    op.drop_column("instrument_snapshots", "verification_status")
    op.drop_column("instrument_snapshots", "source_reference")
    op.drop_column("instrument_snapshots", "source_sha256")
