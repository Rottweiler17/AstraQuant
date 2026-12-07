"""Sprint 2 market-data tables (ohlcv_bars, option_chain_snapshots, is_synthetic flag).

Revision ID: 20261207_0002
Revises: 20261207_0001
Create Date: 2026-12-07 22:35:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261207_0002"
down_revision: str | Sequence[str] | None = "20261207_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add is_synthetic flag on data_sources and create OHLCV + Option Chain hypertables."""
    op.add_column(
        "data_sources",
        sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.create_table(
        "ohlcv_bars",
        sa.Column("ts_exchange_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ts_receipt_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("timeframe", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("raw_source_ref", sa.Text(), nullable=True),
        sa.Column("open", sa.Numeric(18, 6), nullable=False),
        sa.Column("high", sa.Numeric(18, 6), nullable=False),
        sa.Column("low", sa.Numeric(18, 6), nullable=False),
        sa.Column("close", sa.Numeric(18, 6), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        sa.Column("open_interest", sa.BigInteger(), nullable=True),
        sa.Column("vwap", sa.Numeric(18, 6), nullable=True),
        sa.Column("quality_flags", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("volume >= 0", name="ck_ohlcv_bars_volume_nonneg"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.instrument_id"]),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.source_id"]),
        sa.PrimaryKeyConstraint("instrument_id", "timeframe", "ts_exchange_utc", "source_id"),
    )

    op.create_table(
        "option_chain_snapshots",
        sa.Column("ts_exchange_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ts_receipt_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("underlying_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("cadence_sec", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("strike_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("contract_type", sa.Text(), nullable=False),
        sa.Column("underlying_spot", sa.Numeric(18, 6), nullable=False),
        sa.Column("synthetic_fut", sa.Numeric(18, 6), nullable=True),
        sa.Column("bid_px", sa.Numeric(18, 6), nullable=True),
        sa.Column("ask_px", sa.Numeric(18, 6), nullable=True),
        sa.Column("last_px", sa.Numeric(18, 6), nullable=True),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.Column("open_interest", sa.BigInteger(), nullable=True),
        sa.Column("iv", sa.Numeric(10, 6), nullable=True),
        sa.Column("delta", sa.Numeric(10, 6), nullable=True),
        sa.Column("gamma", sa.Numeric(12, 8), nullable=True),
        sa.Column("theta", sa.Numeric(12, 6), nullable=True),
        sa.Column("vega", sa.Numeric(12, 6), nullable=True),
        sa.Column("rho", sa.Numeric(12, 6), nullable=True),
        sa.Column("greeks_inferred", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "calculation_version",
            sa.Text(),
            nullable=False,
            server_default="RAW_SNAPSHOT_ONLY",
        ),
        sa.CheckConstraint("cadence_sec > 0", name="ck_option_chain_cadence_pos"),
        sa.CheckConstraint("contract_type IN ('CE', 'PE')", name="ck_option_chain_contract_type"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.instrument_id"]),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.source_id"]),
        sa.ForeignKeyConstraint(["underlying_id"], ["instruments.instrument_id"]),
        sa.PrimaryKeyConstraint("instrument_id", "cadence_sec", "ts_exchange_utc", "source_id"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "SELECT create_hypertable('ohlcv_bars', 'ts_exchange_utc', if_not_exists => TRUE)"
        )
        op.execute(
            "SELECT create_hypertable('option_chain_snapshots', 'ts_exchange_utc', "
            "if_not_exists => TRUE)"
        )


def downgrade() -> None:
    """Drop Sprint 2 market-data tables and is_synthetic column."""
    op.drop_table("option_chain_snapshots")
    op.drop_table("ohlcv_bars")
    op.drop_column("data_sources", "is_synthetic")
