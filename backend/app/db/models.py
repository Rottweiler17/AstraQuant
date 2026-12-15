"""SQLAlchemy ORM models for Sprint 1 foundational schema."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from backend.app.db.base import Base

JSON_VARIANT = JSON().with_variant(postgresql.JSONB(astext_type=Text()), "postgresql")
TSTZRANGE_VARIANT = Text().with_variant(postgresql.TSTZRANGE(), "postgresql")


class InstrumentModel(Base):
    """Canonical multi-asset instrument master table."""

    __tablename__ = "instruments"

    instrument_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    canonical_symbol: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    segment: Mapped[str] = mapped_column(Text, nullable=False)
    asset_class: Mapped[str] = mapped_column(Text, nullable=False)
    base_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    quote_currency: Mapped[str] = mapped_column(Text, nullable=False, default="INR")
    tick_size: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    contract_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("1")
    )
    valid_from_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        CheckConstraint(
            "asset_class IN ('INDEX', 'EQUITY', 'FUTURE', 'OPTION', "
            "'CURRENCY', 'COMMODITY', 'CRYPTO')",
            name="ck_instruments_asset_class",
        ),
    )


class InstrumentSnapshotModel(Base):
    """Historical point-in-time instrument master snapshots."""

    __tablename__ = "instrument_snapshots"

    snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    instrument_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=False
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    provider_id: Mapped[str] = mapped_column(Text, nullable=False)
    provider_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False)
    tick_size: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    source_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )

    __table_args__ = (
        CheckConstraint("lot_size > 0", name="ck_instrument_snapshots_lot_size_pos"),
        UniqueConstraint(
            "instrument_id", "as_of_date", "provider_id", name="uq_instrument_snapshots_key"
        ),
    )


class DerivativesContractModel(Base):
    """Derivatives contract metadata linked to canonical instruments."""

    __tablename__ = "derivatives_contracts"

    instrument_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), primary_key=True
    )
    underlying_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=False
    )
    contract_type: Mapped[str] = mapped_column(Text, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_cycle: Mapped[str] = mapped_column(Text, nullable=False)
    strike_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    exercise_style: Mapped[str] = mapped_column(Text, nullable=False, default="EUROPEAN")
    listing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_expired: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )

    __table_args__ = (
        CheckConstraint("contract_type IN ('FUT', 'CE', 'PE')", name="ck_deriv_contract_type"),
        CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')", name="ck_deriv_expiry_cycle"
        ),
    )


class LotSizeHistoryModel(Base):
    """Contract-specific & effective-dated historical lot sizes per venue and underlying."""

    __tablename__ = "lot_size_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    base_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    expiry_cycle: Mapped[str] = mapped_column(
        Text, nullable=False, default="ALL", server_default="ALL"
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    contract_expiry_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    contract_expiry_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False)
    source_circular_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    __table_args__ = (
        CheckConstraint("lot_size > 0", name="ck_lot_size_history_positive"),
        CheckConstraint(
            "expiry_cycle IN ('ALL', 'WEEKLY', 'MONTHLY', 'QUARTERLY', 'HALF_YEARLY')",
            name="ck_lot_size_expiry_cycle",
        ),
        UniqueConstraint(
            "venue",
            "base_symbol",
            "expiry_cycle",
            "effective_from",
            "contract_expiry_from",
            name="uq_lot_size_contract_rule",
        ),
    )


class ExchangeSessionModel(Base):
    """Exchange trading session calendar stored in UTC."""

    __tablename__ = "exchange_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    session_type: Mapped[str] = mapped_column(Text, nullable=False)
    preopen_start_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    regular_start_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    regular_end_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("venue", "session_date", name="uq_exchange_sessions_date"),)


class TickSizeHistoryModel(Base):
    """Effective-dated tick size rules supporting flat OPTIDX and tiered FUTIDX slabs."""

    __tablename__ = "tick_size_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    base_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    contract_type: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    min_underlying_level: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0")
    )
    max_underlying_level: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    tick_size: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    source_circular_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    __table_args__ = (
        CheckConstraint("tick_size > 0", name="ck_tick_size_history_positive"),
        CheckConstraint(
            "contract_type IN ('FUT', 'CE', 'PE', 'OPT')", name="ck_tick_contract_type"
        ),
        UniqueConstraint(
            "venue",
            "base_symbol",
            "contract_type",
            "effective_from",
            "min_underlying_level",
            name="uq_tick_size_effective",
        ),
    )


class MonthlyIndexTickDeterminationModel(Base):
    """Prior-month-end index closing observations determining next month FUTIDX tick size."""

    __tablename__ = "monthly_index_tick_determinations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    base_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    applicable_year: Mapped[int] = mapped_column(Integer, nullable=False)
    applicable_month: Mapped[int] = mapped_column(Integer, nullable=False)
    observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    underlying_close_level: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    determined_tick_size: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    source_circular_ref: Mapped[str] = mapped_column(
        Text, nullable=False, default="NSE/FAOP/67135"
    )
    observation_source: Mapped[str] = mapped_column(Text, nullable=False)
    source_reference: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="UNVERIFIED", server_default="UNVERIFIED"
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    __table_args__ = (
        CheckConstraint("applicable_month >= 1 AND applicable_month <= 12", name="ck_tick_month"),
        CheckConstraint("underlying_close_level > 0", name="ck_tick_obs_level_pos"),
        CheckConstraint("determined_tick_size > 0", name="ck_tick_obs_size_pos"),
        CheckConstraint(
            "verification_status IN ('VERIFIED', 'UNVERIFIED')",
            name="ck_monthly_tick_verif_status",
        ),
        CheckConstraint(
            "verification_status != 'VERIFIED' OR ("
            "source_reference IS NOT NULL "
            "AND observation_source IS NOT NULL "
            "AND LENGTH(TRIM(source_reference)) > 0 "
            "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE') "
            "AND LENGTH(TRIM(observation_source)) > 0 "
            "AND UPPER(TRIM(observation_source)) NOT IN ('UNKNOWN', 'N/A', 'NONE'))",
            name="ck_monthly_tick_verified_requires_ref",
        ),
        UniqueConstraint(
            "venue",
            "base_symbol",
            "applicable_year",
            "applicable_month",
            name="uq_monthly_tick_determination",
        ),
    )


class ContractSpecificationModel(Base):
    """Effective-dated exchange contract specification rules for expiry & weekly availability."""

    __tablename__ = "contract_specifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    base_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_weekday: Mapped[str] = mapped_column(Text, nullable=False)
    holiday_adjustment_rule: Mapped[str] = mapped_column(
        Text, nullable=False, default="PRECEDING_TRADING_DAY"
    )
    weekly_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    monthly_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    quarterly_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    exercise_style: Mapped[str] = mapped_column(Text, nullable=False, default="EUROPEAN")
    source_circular_ref: Mapped[str] = mapped_column(Text, nullable=False)
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    __table_args__ = (
        UniqueConstraint("venue", "base_symbol", "effective_from", name="uq_contract_spec_eff"),
    )


class ExpiryCalendarModel(Base):
    """Observed or resolved contract expiry calendar with exchange holiday adjustments."""

    __tablename__ = "expiry_calendar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    base_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    scheduled_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_cycle: Mapped[str] = mapped_column(Text, nullable=False)
    is_holiday_adjusted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    adjustment_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_circular_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )

    __table_args__ = (
        CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')",
            name="ck_expiry_cal_cycle",
        ),
        UniqueConstraint(
            "venue", "base_symbol", "expiry_date", "expiry_cycle", name="uq_expiry_calendar_key"
        ),
    )


class StrikeSchemeModel(Base):
    """Effective-dated exchange strike interval & strike-generation rules."""

    __tablename__ = "strike_schemes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    base_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    expiry_cycle: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    strike_interval: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    itm_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    atm_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    otm_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    milestone_interval: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    source_circular_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    __table_args__ = (
        CheckConstraint("strike_interval > 0", name="ck_strike_scheme_interval_pos"),
        CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')",
            name="ck_strike_scheme_cycle",
        ),
        UniqueConstraint(
            "venue", "base_symbol", "expiry_cycle", "effective_from", name="uq_strike_scheme_key"
        ),
    )


class FuturesOptionsLinkModel(Base):
    """Explicit linkage between underlying, matched futures contract, and CE/PE strikes."""

    __tablename__ = "futures_options_links"

    link_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    underlying_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=False
    )
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_cycle: Mapped[str] = mapped_column(Text, nullable=False)
    strike_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    futures_instrument_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=True
    )
    ce_instrument_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=True
    )
    pe_instrument_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=True
    )
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="VERIFIED", server_default="VERIFIED"
    )

    __table_args__ = (
        CheckConstraint(
            "expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')",
            name="ck_fo_link_expiry_cycle",
        ),
        UniqueConstraint(
            "underlying_id",
            "expiry_date",
            "expiry_cycle",
            "strike_price",
            name="uq_fo_link_strike_key",
        ),
    )


class DataSourceModel(Base):
    """Registered market-data sources with verified tier metadata."""

    __tablename__ = "data_sources"

    source_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    provider_name: Mapped[str] = mapped_column(Text, nullable=False)
    capability_tier: Mapped[str] = mapped_column(Text, nullable=False)
    default_granularity: Mapped[str] = mapped_column(Text, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        CheckConstraint(
            "capability_tier IN ('OHLCV', 'L1', 'L2', 'L3')",
            name="ck_data_sources_capability_tier",
        ),
    )


class DataCapabilityProfileModel(Base):
    """Persisted capability profile per source, venue, segment, and optional instrument."""

    __tablename__ = "data_capability_profiles"

    profile_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.source_id"), nullable=False
    )
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    segment: Mapped[str] = mapped_column(Text, nullable=False)
    instrument_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=True
    )
    capability_tier: Mapped[str] = mapped_column(Text, nullable=False)
    trade_data_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    bbo_quotes_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    aggressor_side_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    depth_levels: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_cadence_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    order_event_stream_avail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    option_chain_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supported_option_chain_cadences_sec: Mapped[list[int]] = mapped_column(
        JSON_VARIANT, nullable=False, default=list
    )
    historical_depth_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    historical_trade_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    entitlement_status: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "capability_tier IN ('OHLCV', 'L1', 'L2', 'L3')",
            name="ck_cap_profiles_tier",
        ),
        CheckConstraint(
            "entitlement_status IN ('VERIFIED', 'PENDING_VERIFICATION', 'REVOKED')",
            name="ck_cap_profiles_entitlement_status",
        ),
    )


class ProviderEntitlementModel(Base):
    """Contractual permissions and restrictions for a market-data provider."""

    __tablename__ = "provider_entitlements"

    entitlement_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.source_id"), nullable=False
    )
    data_product: Mapped[str] = mapped_column(Text, nullable=False)
    permitted_use: Mapped[str] = mapped_column(Text, nullable=False)
    permitted_storage: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    permitted_display: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    permitted_simulation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    redistribution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retention_limit_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agreement_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_status: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "approval_status IN ('APPROVED', 'PENDING_REVIEW', 'DENIED')",
            name="ck_provider_entitlements_approval_status",
        ),
    )


class IngestionBatchModel(Base):
    """Audit metadata for ingested TimescaleDB or Parquet batches."""

    __tablename__ = "ingestion_batches"

    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.source_id"), nullable=False
    )
    storage_backend: Mapped[str] = mapped_column(Text, nullable=False)
    storage_uri: Mapped[str] = mapped_column(Text, nullable=False)
    data_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    data_end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    row_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    publication_status: Mapped[str] = mapped_column(Text, nullable=False, default="COMMITTED")
    file_manifest: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON_VARIANT, nullable=False, default=list
    )
    quality_summary: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT, nullable=False, default=dict
    )
    ingested_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        CheckConstraint(
            "storage_backend IN ('TIMESCALEDB', 'PARQUET')",
            name="ck_ingestion_batches_backend",
        ),
        CheckConstraint(
            "publication_status IN ('STAGED', 'COMMITTED', 'ROLLED_BACK', 'ORPHANED')",
            name="ck_ingestion_batches_pub_status",
        ),
    )


class DataQualityEventModel(Base):
    """Audit trail for sequence gaps, stale quotes, disconnects, and invalid books."""

    __tablename__ = "data_quality_events"

    quality_event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.source_id"), nullable=False
    )
    instrument_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=True
    )
    dataset_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_symbol: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    affected_range: Mapped[str | None] = mapped_column(TSTZRANGE_VARIANT, nullable=True)
    recovery_status: Mapped[str] = mapped_column(Text, nullable=False, default="OPEN")
    resolved_ts_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resync_ref: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "severity IN ('INFO', 'WARN', 'ERROR', 'CRITICAL')",
            name="ck_data_quality_events_severity",
        ),
    )


class VirtualPortfolioModel(Base):
    """Isolated virtual-only portfolio header (execution_mode = 'VIRTUAL_ONLY')."""

    __tablename__ = "virtual_portfolios"

    portfolio_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    base_currency: Mapped[str] = mapped_column(Text, nullable=False, default="INR")
    initial_capital: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    execution_mode: Mapped[str] = mapped_column(Text, nullable=False, default="VIRTUAL_ONLY")
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        CheckConstraint("initial_capital > 0", name="ck_virtual_portfolios_capital_pos"),
        CheckConstraint("execution_mode = 'VIRTUAL_ONLY'", name="ck_virtual_portfolios_mode_only"),
    )


class SystemEventModel(Base):
    """System-level audit events (capability rejections, kill switches, diagnostics)."""

    __tablename__ = "system_events"

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    event_ts_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False, default=dict)


class OhlcvBarModel(Base):
    """Canonical OHLCV time-series bars (TimescaleDB hypertable on PostgreSQL)."""

    __tablename__ = "ohlcv_bars"

    ts_exchange_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    ts_receipt_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    instrument_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), primary_key=True
    )
    timeframe: Mapped[str] = mapped_column(Text, primary_key=True)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.source_id"), primary_key=True
    )
    raw_source_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    open_interest: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    vwap: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    quality_flags: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        CheckConstraint("volume >= 0", name="ck_ohlcv_bars_volume_nonneg"),
    )


class OptionChainSnapshotModel(Base):
    """Option-chain snapshots (1m baseline; supports 5m and sub-minute provenance)."""

    __tablename__ = "option_chain_snapshots"

    ts_exchange_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    ts_receipt_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    instrument_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), primary_key=True
    )
    underlying_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("instruments.instrument_id"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.source_id"), primary_key=True
    )
    cadence_sec: Mapped[int] = mapped_column(Integer, primary_key=True, default=60)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    strike_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    contract_type: Mapped[str] = mapped_column(Text, nullable=False)
    underlying_spot: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    synthetic_fut: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    bid_px: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    ask_px: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    last_px: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    open_interest: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    iv: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    delta: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    gamma: Mapped[Decimal | None] = mapped_column(Numeric(12, 8), nullable=True)
    theta: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    vega: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    rho: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    greeks_inferred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    calculation_version: Mapped[str] = mapped_column(
        Text, nullable=False, default="RAW_SNAPSHOT_ONLY"
    )

    __table_args__ = (
        CheckConstraint("cadence_sec > 0", name="ck_option_chain_cadence_pos"),
        CheckConstraint("contract_type IN ('CE', 'PE')", name="ck_option_chain_contract_type"),
    )


_MACRO_RATE_VERIFIED_REQUIRES_REF = (
    "verification_status != 'VERIFIED' OR ("
    "source_reference IS NOT NULL "
    "AND LENGTH(TRIM(source_reference)) > 0 "
    "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE'))"
)


class MacroRateObservationModel(Base):
    """Sprint 3B point-in-time published discount-rate benchmark observations (ADR-006)."""

    __tablename__ = "macro_rates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.source_id"), nullable=False
    )
    benchmark_id: Mapped[str] = mapped_column(Text, nullable=False)
    raw_yield_pct: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    rate_cc: Mapped[Decimal] = mapped_column(Numeric(18, 12), nullable=False)
    tenor_days: Mapped[int] = mapped_column(Integer, nullable=False)
    observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    publication_ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    methodology_version: Mapped[str] = mapped_column(Text, nullable=False)
    is_fallback_repeat: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_reference: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    verification_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="UNVERIFIED", server_default="UNVERIFIED"
    )
    ingested_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        CheckConstraint(
            "benchmark_id IN ('RBI_TBILL_91D', 'FBIL_ON_MIBOR')",
            name="ck_macro_rates_benchmark_id",
        ),
        CheckConstraint(
            "raw_yield_pct > -5 AND raw_yield_pct < 50", name="ck_macro_rates_yield_range"
        ),
        CheckConstraint("tenor_days > 0", name="ck_macro_rates_tenor_pos"),
        CheckConstraint(
            "effective_date >= observation_date", name="ck_macro_rates_effective_after_obs"
        ),
        CheckConstraint(
            "verification_status IN ('VERIFIED', 'UNVERIFIED')",
            name="ck_macro_rates_verif_status",
        ),
        CheckConstraint(_MACRO_RATE_VERIFIED_REQUIRES_REF, name="ck_macro_rates_verified_ref"),
        UniqueConstraint(
            "benchmark_id",
            "observation_date",
            "methodology_version",
            name="uq_macro_rates_benchmark_obs_method",
        ),
        Index("ix_macro_rates_benchmark_publication", "benchmark_id", "publication_ts_utc"),
    )


class QuantCalculationRunModel(Base):
    """Deterministic replay/audit record for expensive Sprint 3B calculations."""

    __tablename__ = "quant_calculation_runs"

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    calculation_kind: Mapped[str] = mapped_column(Text, nullable=False)
    calculation_version: Mapped[str] = mapped_column(Text, nullable=False)
    inputs_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    seed: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    result_summary: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        CheckConstraint("LENGTH(inputs_sha256) = 64", name="ck_quant_runs_sha256_len"),
        CheckConstraint("LENGTH(TRIM(calculation_kind)) > 0", name="ck_quant_runs_kind"),
        CheckConstraint("LENGTH(TRIM(calculation_version)) > 0", name="ck_quant_runs_version"),
        UniqueConstraint(
            "calculation_kind",
            "calculation_version",
            "inputs_sha256",
            name="uq_quant_runs_replay_key",
        ),
    )
