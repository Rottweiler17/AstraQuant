"""Sprint 3A canonical NSE F&O contract master, rule, discovery, and scanner models."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.domain.enums import (
    AssetClass,
    ContractType,
    ExpiryCycle,
    FuturesSeriesRole,
    VerificationStatus,
)


class UnderlyingIndexSpec(BaseModel):
    """Canonical definition of a supported underlying equity index (e.g., NIFTY, BANKNIFTY)."""

    model_config = ConfigDict(frozen=True)

    instrument_id: UUID
    canonical_symbol: str = Field(min_length=3, max_length=64)
    venue: str = Field(min_length=2, max_length=16)
    segment: str = Field(min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    quote_currency: str = Field(default="INR", min_length=3, max_length=8)
    is_active: bool = True


class ContractSpecificationRule(BaseModel):
    """Effective-dated exchange contract specification without hardcoded rules."""

    model_config = ConfigDict(frozen=True)

    venue: str = Field(min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    effective_from: date
    effective_to: date | None = None
    expiry_weekday: Literal["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY"]
    holiday_adjustment_rule: Literal["PRECEDING_TRADING_DAY", "NEXT_TRADING_DAY", "UNVERIFIED"] = (
        "PRECEDING_TRADING_DAY"
    )
    weekly_enabled: bool
    monthly_enabled: bool = True
    quarterly_enabled: bool = True
    exercise_style: Literal["EUROPEAN", "AMERICAN"] = "EUROPEAN"
    source_circular_ref: str = Field(min_length=2, max_length=128)
    verification_status: VerificationStatus = VerificationStatus.VERIFIED
    notes: str = ""

    @model_validator(mode="after")
    def _validate_effective_window(self) -> "ContractSpecificationRule":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be >= effective_from")
        return self


class LotSizeRevision(BaseModel):
    """Contract-cycle and effective-dated historical lot size rule backed by circular proof."""

    model_config = ConfigDict(frozen=True)

    venue: str = Field(min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    expiry_cycle: Literal["ALL", "WEEKLY", "MONTHLY", "QUARTERLY", "HALF_YEARLY"] = "ALL"
    effective_from: date
    effective_to: date | None = None
    contract_expiry_from: date | None = None
    contract_expiry_to: date | None = None
    lot_size: int = Field(gt=0)
    source_circular_ref: str | None = None
    verification_status: VerificationStatus = VerificationStatus.VERIFIED
    lot_size_source: str = "CIRCULAR_RULE"
    notes: str = ""

    @model_validator(mode="after")
    def _validate_effective_window(self) -> "LotSizeRevision":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be >= effective_from")
        if (
            self.contract_expiry_from is not None
            and self.contract_expiry_to is not None
            and self.contract_expiry_to < self.contract_expiry_from
        ):
            raise ValueError("contract_expiry_to must be >= contract_expiry_from")
        return self


class TickSizeRule(BaseModel):
    """Effective-dated tick size rule supporting tiered FUTIDX levels and OPTIDX steps."""

    model_config = ConfigDict(frozen=True)

    venue: str = Field(min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    contract_type: ContractType
    effective_from: date
    effective_to: date | None = None
    min_underlying_level: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    max_underlying_level: Decimal | None = None
    tick_size: Decimal = Field(gt=Decimal("0"))
    source_circular_ref: str | None = None
    verification_status: VerificationStatus = VerificationStatus.VERIFIED
    notes: str = ""

    @model_validator(mode="after")
    def _validate_bounds(self) -> "TickSizeRule":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be >= effective_from")
        if (
            self.max_underlying_level is not None
            and self.max_underlying_level < self.min_underlying_level
        ):
            raise ValueError("max_underlying_level must be >= min_underlying_level")
        return self


class MonthlyTickDetermination(BaseModel):
    """Prior-month-end index closing observation governing next month's FUTIDX tick size."""

    model_config = ConfigDict(frozen=True)

    venue: str = Field(min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    applicable_year: int = Field(ge=2020, le=2100)
    applicable_month: int = Field(ge=1, le=12)
    observation_date: date
    underlying_close_level: Decimal = Field(gt=Decimal("0"))
    determined_tick_size: Decimal = Field(gt=Decimal("0"))
    source_circular_ref: str = "NSE/FAOP/67135"
    observation_source: str
    source_reference: str
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    notes: str = ""


class StrikeSchemeRule(BaseModel):
    """Effective-dated exchange strike interval and strike-generation scheme."""

    model_config = ConfigDict(frozen=True)

    venue: str = Field(min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    expiry_cycle: ExpiryCycle
    effective_from: date
    effective_to: date | None = None
    strike_interval: Decimal = Field(gt=Decimal("0"))
    itm_count: int | None = Field(default=None, ge=0)
    atm_count: int = Field(default=1, ge=1)
    otm_count: int | None = Field(default=None, ge=0)
    milestone_interval: Decimal | None = Field(default=None, gt=Decimal("0"))
    source_circular_ref: str | None = None
    verification_status: VerificationStatus = VerificationStatus.VERIFIED
    notes: str = ""

    @model_validator(mode="after")
    def _validate_effective_window(self) -> "StrikeSchemeRule":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be >= effective_from")
        return self


class ExpiryCalendarEntry(BaseModel):
    """Observed or resolved contract expiry date with exchange-holiday adjustment provenance."""

    model_config = ConfigDict(frozen=True)

    venue: str = Field(min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    expiry_date: date
    scheduled_date: date
    expiry_cycle: ExpiryCycle
    is_holiday_adjusted: bool = False
    adjustment_reason: str | None = None
    source_circular_ref: str | None = None
    verification_status: VerificationStatus = VerificationStatus.VERIFIED


class DerivativeContractSpec(BaseModel):
    """Canonical futures or option contract discovered from persisted master snapshots."""

    model_config = ConfigDict(frozen=True)

    instrument_id: UUID
    underlying_id: UUID
    canonical_symbol: str = Field(min_length=4, max_length=128)
    venue: str = Field(min_length=2, max_length=16)
    segment: str = Field(min_length=2, max_length=16)
    asset_class: AssetClass
    base_symbol: str = Field(min_length=2, max_length=32)
    contract_type: ContractType
    expiry_date: date
    expiry_cycle: ExpiryCycle
    strike_price: Decimal | None = None
    exercise_style: str = "EUROPEAN"
    listing_date: date | None = None
    is_expired: bool = False
    as_of_date: date | None = None
    provider_id: str | None = None
    provider_token: str | None = None
    lot_size: int = Field(gt=0)
    tick_size: Decimal = Field(gt=Decimal("0"))
    source_reference: str | None = None
    verification_status: VerificationStatus = VerificationStatus.VERIFIED
    is_synthetic: bool = False


class FuturesContractSpec(DerivativeContractSpec):
    """Futures contract specification with relative series role and tick alignment check."""

    series_role: FuturesSeriesRole
    monthly_determined_tick_size: Decimal | None = None
    tick_size_alignment_status: Literal[
        "MATCHED_VERIFIED",
        "MISMATCH",
        "UNVERIFIED",
        "MONTHLY_UNAVAILABLE",
    ] = "MONTHLY_UNAVAILABLE"
    tick_size_alignment_notes: str = ""

    @field_validator("contract_type")
    @classmethod
    def _require_fut(cls, v: ContractType) -> ContractType:
        if v != ContractType.FUT:
            raise ValueError("FuturesContractSpec requires contract_type == FUT")
        return v


class OptionsContractSpec(DerivativeContractSpec):
    """Option contract specification retaining separate CE/PE identity and strike price."""

    strike_price: Decimal = Field(gt=Decimal("0"))
    matched_futures_symbol: str | None = None

    @field_validator("contract_type")
    @classmethod
    def _require_option(cls, v: ContractType) -> ContractType:
        if v not in (ContractType.CE, ContractType.PE):
            raise ValueError("OptionsContractSpec requires contract_type in ('CE', 'PE')")
        return v


class InstrumentMasterSnapshotRecord(BaseModel):
    """Normalized record parsed from an NSE contract master (`contract.txt` or JSON/CSV)."""

    model_config = ConfigDict(frozen=True)

    venue: str = Field(default="NSE", min_length=2, max_length=16)
    segment: str = Field(default="NFO", min_length=2, max_length=16)
    base_symbol: str = Field(min_length=2, max_length=32)
    contract_type: ContractType
    expiry_date: date
    expiry_cycle: ExpiryCycle = ExpiryCycle.MONTHLY
    strike_price: Decimal | None = None
    as_of_date: date
    provider_id: str = Field(min_length=2, max_length=64)
    provider_token: str = Field(min_length=1, max_length=64)
    lot_size: int = Field(gt=0)
    tick_size: Decimal = Field(gt=Decimal("0"))
    exercise_style: Literal["EUROPEAN", "AMERICAN"] = "EUROPEAN"
    listing_date: date | None = None
    is_expired: bool = False
    is_synthetic: bool = False
    source_reference: str | None = None
    verification_status: VerificationStatus = VerificationStatus.VERIFIED

    @model_validator(mode="after")
    def _validate_strike(self) -> "InstrumentMasterSnapshotRecord":
        if self.contract_type == ContractType.FUT and self.strike_price is not None:
            raise ValueError("FUT snapshot must not carry a strike_price")
        if self.contract_type in (ContractType.CE, ContractType.PE) and (
            self.strike_price is None or self.strike_price <= Decimal("0")
        ):
            raise ValueError("CE/PE snapshot must carry a positive strike_price")
        return self


class FuturesOptionsLinkage(BaseModel):
    """Explicit canonical mapping between underlying, expiry futures, and CE/PE contracts."""

    model_config = ConfigDict(frozen=True)

    underlying_symbol: str
    expiry_date: date
    expiry_cycle: ExpiryCycle
    futures_instrument_id: UUID | None = None
    futures_canonical_symbol: str | None = None
    strike_price: Decimal = Field(gt=Decimal("0"))
    ce_instrument_id: UUID | None = None
    ce_canonical_symbol: str | None = None
    pe_instrument_id: UUID | None = None
    pe_canonical_symbol: str | None = None
    verification_status: VerificationStatus = VerificationStatus.VERIFIED


class MasterIngestionSummary(BaseModel):
    """Deterministic audit summary for an immutable contract-master snapshot ingestion run."""

    model_config = ConfigDict(frozen=True)

    as_of_date: date
    provider_id: str
    source_sha256: str
    records_total: int = Field(ge=0)
    records_filtered_test: int = Field(ge=0)
    instruments_created: int = Field(ge=0)
    snapshots_inserted: int = Field(ge=0)
    snapshots_skipped_idempotent: int = Field(ge=0)
    linkages_upserted: int = Field(ge=0)
    parser_compatibility_status: VerificationStatus = VerificationStatus.UNVERIFIED
    parser_notes: str = ""


class AtmResolution(BaseModel):
    """Audit metadata explaining how ATM and ATM +/- N strikes were determined from master data."""

    model_config = ConfigDict(frozen=True)

    reference_price: Decimal | None = None
    reference_source: str
    atm_strike: Decimal | None = None
    strike_step_used: Decimal | None = None
    strikes_above: int = Field(ge=0)
    strikes_below: int = Field(ge=0)
    available_strikes_in_master: list[Decimal] = Field(default_factory=list)
    selected_strikes: list[Decimal] = Field(default_factory=list)


class ContractDiscoveryResult(BaseModel):
    """Complete point-in-time futures and options contract discovery response for an underlying."""

    model_config = ConfigDict(frozen=True)

    as_of_date: date
    underlying: UnderlyingIndexSpec
    active_spec_rule: ContractSpecificationRule | None = None
    active_lot_size: LotSizeRevision | None = None
    monthly_fut_tick_determination: MonthlyTickDetermination | None = None
    active_tick_rules: list[TickSizeRule] = Field(default_factory=list)
    active_strike_schemes: list[StrikeSchemeRule] = Field(default_factory=list)
    lot_size_history: list[LotSizeRevision] = Field(default_factory=list)
    expiry_calendar: list[ExpiryCalendarEntry] = Field(default_factory=list)
    futures_contracts: list[FuturesContractSpec] = Field(default_factory=list)
    available_option_expiries: list[date] = Field(default_factory=list)
    selected_option_expiry: date | None = None
    atm_resolution: AtmResolution
    ce_contracts: list[OptionsContractSpec] = Field(default_factory=list)
    pe_contracts: list[OptionsContractSpec] = Field(default_factory=list)
    linkages: list[FuturesOptionsLinkage] = Field(default_factory=list)
    unavailable_reasons: list[str] = Field(default_factory=list)


class OptionChainScanRow(BaseModel):
    """Capability-gated option-chain row without Greeks/IV/signals (Sprint 3A)."""

    model_config = ConfigDict(frozen=True)

    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None = None
    underlying_symbol: str
    canonical_symbol: str
    expiry_date: date
    strike_price: Decimal
    contract_type: Literal["CE", "PE"]
    underlying_spot: Decimal
    bid_px: Decimal | None = None
    ask_px: Decimal | None = None
    last_px: Decimal | None = None
    volume: int | None = None
    open_interest: int | None = None
    source_id: UUID
    source_name: str
    cadence_sec: int = Field(gt=0)
    data_quality_status: Literal["CLEAN", "DEGRADED", "STALE", "GAP_AFFECTED"]
    quality_notes: str = ""
    historical_lot_size: int | None = None
    lot_size_source: str = "UNVERIFIED"
    expiry_cycle: ExpiryCycle | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    is_synthetic: bool = False


class OptionChainScanResult(BaseModel):
    """Paginated/bounded option-chain scanner response with full provenance."""

    model_config = ConfigDict(frozen=True)

    underlying_symbol: str
    expiry_date: date | None = None
    cadence_sec: int = Field(gt=0)
    source_id: UUID | None = None
    source_name: str | None = None
    total_rows: int = Field(ge=0)
    unavailable_reason: str | None = None
    rows: list[OptionChainScanRow] = Field(default_factory=list)
