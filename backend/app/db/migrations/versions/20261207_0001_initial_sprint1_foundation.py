"""Initial Sprint 1 foundational schema (Instrument Master, Capabilities, Virtual Ledger).

Revision ID: 20261207_0001
Revises: None
Create Date: 2026-12-07 16:20:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261207_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_VARIANT = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
TSTZRANGE_VARIANT = sa.Text().with_variant(postgresql.TSTZRANGE(), "postgresql")


def upgrade() -> None:
    """Create initial Sprint 1 tables and enable TimescaleDB on PostgreSQL."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE")

    op.create_table(
        "instruments",
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("canonical_symbol", sa.Text(), nullable=False),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("segment", sa.Text(), nullable=False),
        sa.Column("asset_class", sa.Text(), nullable=False),
        sa.Column("base_symbol", sa.Text(), nullable=False),
        sa.Column("quote_currency", sa.Text(), nullable=False),
        sa.Column("tick_size", sa.Numeric(18, 8), nullable=False),
        sa.Column("contract_multiplier", sa.Numeric(18, 6), nullable=False),
        sa.Column("valid_from_date", sa.Date(), nullable=True),
        sa.Column("valid_to_date", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "asset_class IN ('INDEX', 'EQUITY', 'FUTURE', 'OPTION', "
            "'CURRENCY', 'COMMODITY', 'CRYPTO')",
            name="ck_instruments_asset_class",
        ),
        sa.PrimaryKeyConstraint("instrument_id"),
        sa.UniqueConstraint("canonical_symbol"),
    )

    op.create_table(
        "lot_size_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("base_symbol", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("source_circular_ref", sa.Text(), nullable=True),
        sa.CheckConstraint("lot_size > 0", name="ck_lot_size_history_positive"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("venue", "base_symbol", "effective_from", name="uq_lot_size_effective"),
    )

    op.create_table(
        "exchange_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("session_date", sa.Date(), nullable=False),
        sa.Column("session_type", sa.Text(), nullable=False),
        sa.Column("preopen_start_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("regular_start_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("regular_end_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("venue", "session_date", name="uq_exchange_sessions_date"),
    )

    op.create_table(
        "data_sources",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("provider_name", sa.Text(), nullable=False),
        sa.Column("capability_tier", sa.Text(), nullable=False),
        sa.Column("default_granularity", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "capability_tier IN ('OHLCV', 'L1', 'L2', 'L3')",
            name="ck_data_sources_capability_tier",
        ),
        sa.PrimaryKeyConstraint("source_id"),
    )

    op.create_table(
        "virtual_portfolios",
        sa.Column("portfolio_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("base_currency", sa.Text(), nullable=False),
        sa.Column("initial_capital", sa.Numeric(18, 2), nullable=False),
        sa.Column("execution_mode", sa.Text(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("initial_capital > 0", name="ck_virtual_portfolios_capital_pos"),
        sa.CheckConstraint(
            "execution_mode = 'VIRTUAL_ONLY'", name="ck_virtual_portfolios_mode_only"
        ),
        sa.PrimaryKeyConstraint("portfolio_id"),
        sa.UniqueConstraint("name"),
    )

    op.create_table(
        "system_events",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("event_ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("payload_json", JSON_VARIANT, nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
    )

    op.create_table(
        "instrument_snapshots",
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("provider_id", sa.Text(), nullable=False),
        sa.Column("provider_token", sa.Text(), nullable=True),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("tick_size", sa.Numeric(18, 8), nullable=False),
        sa.Column("metadata_json", JSON_VARIANT, nullable=False),
        sa.CheckConstraint("lot_size > 0", name="ck_instrument_snapshots_lot_size_pos"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.instrument_id"]),
        sa.PrimaryKeyConstraint("snapshot_id"),
        sa.UniqueConstraint(
            "instrument_id", "as_of_date", "provider_id", name="uq_instrument_snapshots_key"
        ),
    )

    op.create_table(
        "derivatives_contracts",
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("underlying_id", sa.Uuid(), nullable=False),
        sa.Column("contract_type", sa.Text(), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("expiry_cycle", sa.Text(), nullable=False),
        sa.Column("strike_price", sa.Numeric(18, 4), nullable=True),
        sa.Column("exercise_style", sa.Text(), nullable=False),
        sa.Column("listing_date", sa.Date(), nullable=True),
        sa.Column("is_expired", sa.Boolean(), nullable=False),
        sa.CheckConstraint("contract_type IN ('FUT', 'CE', 'PE')", name="ck_deriv_contract_type"),
        sa.CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')", name="ck_deriv_expiry_cycle"
        ),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.instrument_id"]),
        sa.ForeignKeyConstraint(["underlying_id"], ["instruments.instrument_id"]),
        sa.PrimaryKeyConstraint("instrument_id"),
    )

    op.create_table(
        "data_capability_profiles",
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("segment", sa.Text(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=True),
        sa.Column("capability_tier", sa.Text(), nullable=False),
        sa.Column("trade_data_available", sa.Boolean(), nullable=False),
        sa.Column("bbo_quotes_available", sa.Boolean(), nullable=False),
        sa.Column("aggressor_side_available", sa.Boolean(), nullable=False),
        sa.Column("depth_levels", sa.Integer(), nullable=False),
        sa.Column("snapshot_cadence_ms", sa.Integer(), nullable=True),
        sa.Column("order_event_stream_avail", sa.Boolean(), nullable=False),
        sa.Column("historical_depth_available", sa.Boolean(), nullable=False),
        sa.Column("historical_trade_available", sa.Boolean(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("entitlement_status", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "capability_tier IN ('OHLCV', 'L1', 'L2', 'L3')", name="ck_cap_profiles_tier"
        ),
        sa.CheckConstraint(
            "entitlement_status IN ('VERIFIED', 'PENDING_VERIFICATION', 'REVOKED')",
            name="ck_cap_profiles_entitlement_status",
        ),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.instrument_id"]),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.source_id"]),
        sa.PrimaryKeyConstraint("profile_id"),
    )

    op.create_table(
        "provider_entitlements",
        sa.Column("entitlement_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("data_product", sa.Text(), nullable=False),
        sa.Column("permitted_use", sa.Text(), nullable=False),
        sa.Column("permitted_storage", sa.Boolean(), nullable=False),
        sa.Column("permitted_display", sa.Boolean(), nullable=False),
        sa.Column("permitted_simulation", sa.Boolean(), nullable=False),
        sa.Column("redistribution_allowed", sa.Boolean(), nullable=False),
        sa.Column("retention_limit_days", sa.Integer(), nullable=True),
        sa.Column("agreement_reference", sa.Text(), nullable=True),
        sa.Column("approval_status", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.CheckConstraint(
            "approval_status IN ('APPROVED', 'PENDING_REVIEW', 'DENIED')",
            name="ck_provider_entitlements_approval_status",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.source_id"]),
        sa.PrimaryKeyConstraint("entitlement_id"),
    )

    op.create_table(
        "ingestion_batches",
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("storage_backend", sa.Text(), nullable=False),
        sa.Column("storage_uri", sa.Text(), nullable=False),
        sa.Column("data_start_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data_end_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("row_count", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.Text(), nullable=False),
        sa.Column("quality_summary", JSON_VARIANT, nullable=False),
        sa.Column("ingested_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "storage_backend IN ('TIMESCALEDB', 'PARQUET')",
            name="ck_ingestion_batches_backend",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.source_id"]),
        sa.PrimaryKeyConstraint("batch_id"),
    )

    op.create_table(
        "data_quality_events",
        sa.Column("quality_event_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=True),
        sa.Column("event_ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("affected_range", TSTZRANGE_VARIANT, nullable=True),
        sa.Column("recovery_status", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "severity IN ('INFO', 'WARN', 'ERROR', 'CRITICAL')",
            name="ck_data_quality_events_severity",
        ),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.instrument_id"]),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.source_id"]),
        sa.PrimaryKeyConstraint("quality_event_id"),
    )


def downgrade() -> None:
    """Drop Sprint 1 tables in reverse dependency order."""
    op.drop_table("data_quality_events")
    op.drop_table("ingestion_batches")
    op.drop_table("provider_entitlements")
    op.drop_table("data_capability_profiles")
    op.drop_table("derivatives_contracts")
    op.drop_table("instrument_snapshots")
    op.drop_table("system_events")
    op.drop_table("virtual_portfolios")
    op.drop_table("data_sources")
    op.drop_table("exchange_sessions")
    op.drop_table("lot_size_history")
    op.drop_table("instruments")
