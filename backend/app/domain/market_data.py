"""Canonical Sprint 2 market-data contracts across OHLCV, L1, L2, L3, and Option Chains."""

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import IntFlag
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.domain.enums import (
    AggressorClassification,
    AggressorInferenceMethod,
    ContractType,
)


class DataQualityFlag(IntFlag):
    """Bitmask flags recorded during deterministic QA checks."""

    NONE = 0
    OUT_OF_ORDER = 1 << 0
    DUPLICATE = 1 << 1
    SEQUENCE_GAP = 1 << 2
    CROSSED_BOOK = 1 << 3
    STALE_QUOTE = 1 << 4
    MISSING_BARS = 1 << 5
    OFF_TICK = 1 << 6


# Per-trade unknown reasons allowed on canonical records (Sprint 4 math spec §9, DC-2).
TRADE_UNKNOWN_REASONS = frozenset(
    {
        "AUCTION",
        "MISSING_ORDER",
        "STOP_ORDER",
        "SPREAD_ORDER",
        "TIE",
        "NO_TRIGGER_EVENT",
        "SEQUENCE_UNCERTAIN",
        "STALE_QUOTE",
        "ONE_SIDED_QUOTE",
        "CROSSED_BOOK",
        "ZERO_TICK_START",
        "NO_AGGRESSOR_SOURCE",
    }
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("Timestamps must be timezone-aware UTC datetimes")
    return dt.astimezone(UTC)


class OHLCVRecord(BaseModel):
    """Canonical OHLCV bar record (OHLCV tier)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: UUID
    canonical_symbol: str = Field(min_length=3, max_length=128)
    timeframe: Literal["1s", "1m", "5m", "15m", "1h", "1d"]
    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None = None
    open: Decimal = Field(gt=Decimal("0"))
    high: Decimal = Field(gt=Decimal("0"))
    low: Decimal = Field(gt=Decimal("0"))
    close: Decimal = Field(gt=Decimal("0"))
    volume: int = Field(ge=0)
    open_interest: int | None = Field(default=None, ge=0)
    vwap: Decimal | None = Field(default=None, gt=Decimal("0"))
    source_id: UUID
    raw_source_ref: str | None = Field(default=None, max_length=256)
    quality_flags: int = Field(default=0, ge=0)

    @field_validator("ts_exchange_utc", "ts_receipt_utc")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None

    @model_validator(mode="after")
    def validate_ohlc_bounds(self) -> "OHLCVRecord":
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("OHLCV high must be >= open, close, and low")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("OHLCV low must be <= open, close, and high")
        return self


class OptionChainSnapshotRecord(BaseModel):
    """Canonical option-chain snapshot (1m baseline; supports 5m and sub-minute)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: UUID
    underlying_id: UUID
    canonical_symbol: str = Field(min_length=3, max_length=128)
    source_id: UUID
    cadence_sec: int = Field(default=60, gt=0, le=3600)
    expiry_date: date
    strike_price: Decimal = Field(gt=Decimal("0"))
    contract_type: Literal["CE", "PE"]
    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None = None
    underlying_spot: Decimal = Field(gt=Decimal("0"))
    synthetic_fut: Decimal | None = Field(default=None, gt=Decimal("0"))
    bid_px: Decimal | None = Field(default=None, ge=Decimal("0"))
    ask_px: Decimal | None = Field(default=None, ge=Decimal("0"))
    last_px: Decimal | None = Field(default=None, ge=Decimal("0"))
    volume: int | None = Field(default=None, ge=0)
    open_interest: int | None = Field(default=None, ge=0)
    iv: Decimal | None = Field(default=None, ge=Decimal("0"))
    delta: Decimal | None = None
    gamma: Decimal | None = None
    theta: Decimal | None = None
    vega: Decimal | None = None
    rho: Decimal | None = None
    greeks_inferred: bool = False
    calculation_version: str = Field(default="RAW_SNAPSHOT_ONLY", min_length=1, max_length=64)

    @field_validator("ts_exchange_utc", "ts_receipt_utc")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None

    @model_validator(mode="after")
    def validate_contract_type(self) -> "OptionChainSnapshotRecord":
        if self.contract_type not in (ContractType.CE.value, ContractType.PE.value):
            raise ValueError("OptionChainSnapshotRecord contract_type must be CE or PE")
        return self


class TickTradeRecord(BaseModel):
    """Canonical individual trade print (L1 trades, L2+trades, or L3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None = None
    exchange_seq_id: int | None = Field(default=None, ge=0)
    trade_id: str | None = Field(default=None, max_length=128)
    canonical_symbol: str = Field(min_length=3, max_length=128)
    price: float = Field(gt=0.0)
    qty: int = Field(gt=0)
    aggressor_side: AggressorClassification = AggressorClassification.UNKNOWN
    aggressor_is_inferred: bool = False
    classification_method: AggressorInferenceMethod | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    reference_bid: float | None = Field(default=None, gt=0.0)
    reference_ask: float | None = Field(default=None, gt=0.0)
    source_id: UUID
    raw_source_ref: str | None = Field(default=None, max_length=256)
    quality_flags: int = Field(default=0, ge=0)
    # Sprint 4 additions (DEC-2026-12-17-S41). All optional, so existing producers are unchanged.
    # DC-5: exact price; when present it must agree with the float ``price``.
    price_exact: Decimal | None = Field(default=None, gt=Decimal("0"))
    # DC-2: order-match lineage and a stable ordering key for sources without sequence numbers.
    buy_order_id: str | None = Field(default=None, min_length=1, max_length=128)
    sell_order_id: str | None = Field(default=None, min_length=1, max_length=128)
    unknown_reason: str | None = Field(default=None, min_length=1, max_length=64)
    raw_exchange_time: int | None = Field(default=None, ge=0)
    source_stream_id: str | None = Field(default=None, min_length=1, max_length=64)
    record_offset: int | None = Field(default=None, ge=0)

    @field_validator("ts_exchange_utc", "ts_receipt_utc")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None

    @model_validator(mode="after")
    def validate_exact_price(self) -> "TickTradeRecord":
        if self.price_exact is not None and float(self.price_exact) != self.price:
            raise ValueError("price_exact must agree with price")
        return self

    @model_validator(mode="after")
    def validate_aggressor_provenance(self) -> "TickTradeRecord":
        if self.unknown_reason is not None and self.unknown_reason not in TRADE_UNKNOWN_REASONS:
            raise ValueError("unknown_reason must be one of the spec §9 codes")
        if self.unknown_reason is not None and (
            self.aggressor_side != AggressorClassification.UNKNOWN
        ):
            raise ValueError("unknown_reason is only allowed for UNKNOWN aggressor side")
        if self.classification_method == AggressorInferenceMethod.NONE and (
            self.aggressor_side != AggressorClassification.UNKNOWN or self.aggressor_is_inferred
        ):
            raise ValueError("classification_method NONE requires UNKNOWN side, not inferred")
        if self.classification_method == AggressorInferenceMethod.INFERRED_ORDER_MATCH and (
            not self.aggressor_is_inferred
        ):
            raise ValueError("INFERRED_ORDER_MATCH is always inferred, never observed (D-S2)")
        if self.aggressor_side == AggressorClassification.UNKNOWN:
            return self
        if not self.aggressor_is_inferred and (
            self.classification_method not in (None, AggressorInferenceMethod.OBSERVED)
        ):
            raise ValueError(
                "Observed aggressor classification cannot use an inferred classification_method"
            )
        if self.aggressor_is_inferred and self.classification_method in (
            None,
            AggressorInferenceMethod.OBSERVED,
        ):
            raise ValueError(
                "Inferred aggressor classification must specify an INFERRED_* classification_method"
            )
        return self


class BBOQuoteRecord(BaseModel):
    """Best Bid/Ask quote record (L1 BBO-only; does not provide trade volume or footprint)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None = None
    canonical_symbol: str = Field(min_length=3, max_length=128)
    bid_px: float = Field(gt=0.0)
    bid_qty: int = Field(ge=0)
    ask_px: float = Field(gt=0.0)
    ask_qty: int = Field(ge=0)
    source_id: UUID
    raw_source_ref: str | None = Field(default=None, max_length=256)
    quality_flags: int = Field(default=0, ge=0)
    # DC-5 (DEC-2026-12-17-S41): optional exact prices; when present they must agree.
    bid_px_exact: Decimal | None = Field(default=None, gt=Decimal("0"))
    ask_px_exact: Decimal | None = Field(default=None, gt=Decimal("0"))

    @field_validator("ts_exchange_utc", "ts_receipt_utc")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None

    @model_validator(mode="after")
    def validate_exact_prices(self) -> "BBOQuoteRecord":
        if self.bid_px_exact is not None and float(self.bid_px_exact) != self.bid_px:
            raise ValueError("bid_px_exact must agree with bid_px")
        if self.ask_px_exact is not None and float(self.ask_px_exact) != self.ask_px:
            raise ValueError("ask_px_exact must agree with ask_px")
        return self


class L2DepthSnapshotRecord(BaseModel):
    """Market-by-Price multi-level depth snapshot (L2; distinct from L3 order events)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None = None
    canonical_symbol: str = Field(min_length=3, max_length=128)
    snapshot_type: Literal["FULL", "DELTA_SNAPSHOT"] = "FULL"
    depth_levels: int = Field(ge=2)
    snapshot_cadence_ms: int = Field(ge=0)
    bid_prices: list[float]
    bid_qtys: list[int]
    ask_prices: list[float]
    ask_qtys: list[int]
    checksum: str | None = Field(default=None, max_length=128)
    source_id: UUID
    raw_source_ref: str | None = Field(default=None, max_length=256)
    quality_flags: int = Field(default=0, ge=0)

    @field_validator("ts_exchange_utc", "ts_receipt_utc")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None

    @model_validator(mode="after")
    def validate_depth_arrays(self) -> "L2DepthSnapshotRecord":
        if not (
            len(self.bid_prices)
            == len(self.bid_qtys)
            == len(self.ask_prices)
            == len(self.ask_qtys)
        ):
            raise ValueError("L2 bid/ask price and quantity arrays must have equal length")
        if len(self.bid_prices) != self.depth_levels:
            raise ValueError(
                f"L2 depth array length ({len(self.bid_prices)}) must match declared "
                f"depth_levels ({self.depth_levels})"
            )
        if any(p <= 0.0 for p in self.bid_prices) or any(p <= 0.0 for p in self.ask_prices):
            raise ValueError("L2 bid and ask prices must be strictly positive")
        if any(q < 0 for q in self.bid_qtys) or any(q < 0 for q in self.ask_qtys):
            raise ValueError("L2 bid and ask quantities must be non-negative")
        for idx in range(len(self.bid_prices) - 1):
            if self.bid_prices[idx] <= self.bid_prices[idx + 1]:
                raise ValueError("L2 bid_prices must be strictly descending from best bid")
            if self.ask_prices[idx] >= self.ask_prices[idx + 1]:
                raise ValueError("L2 ask_prices must be strictly ascending from best ask")
        return self


class L3OrderEventRecord(BaseModel):
    """Sequenced Market-by-Order event (L3 only; distinct from L2 snapshots)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None = None
    sequence_number: int = Field(ge=1)
    canonical_symbol: str = Field(min_length=3, max_length=128)
    event_type: Literal["NEW", "MODIFY", "CANCEL", "TRADE"]
    side: Literal["BUY", "SELL"]
    price: float = Field(gt=0.0)
    qty: int = Field(ge=0)
    order_id: str = Field(min_length=1, max_length=128)
    source_id: UUID
    raw_source_ref: str | None = Field(default=None, max_length=256)
    quality_flags: int = Field(default=0, ge=0)

    @field_validator("ts_exchange_utc", "ts_receipt_utc")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None
