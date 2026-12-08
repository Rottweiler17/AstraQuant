"""Deterministic local file/CSV/Parquet MarketDataPort adapter."""

import csv
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID

import polars as pl

from backend.app.domain.capabilities import DataCapabilityProfile, FeatureCapability
from backend.app.domain.market_data import (
    BBOQuoteRecord,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    OptionChainSnapshotRecord,
    TickTradeRecord,
)
from backend.app.ingestion.port import MarketDataPort


class LocalFileMarketDataAdapter(MarketDataPort):
    """Loads deterministic local CSV/Parquet files behind verified capability gates."""

    def __init__(
        self,
        *,
        provider_name: str,
        capability_profile: DataCapabilityProfile,
        allowed_root: Path,
        instrument_map: dict[str, UUID],
        is_synthetic: bool = False,
        ohlcv_path: Path | None = None,
        option_chain_path: Path | None = None,
        trades_path: Path | None = None,
        bbo_path: Path | None = None,
        l2_path: Path | None = None,
        l3_path: Path | None = None,
    ) -> None:
        self._provider_name = provider_name
        self._profile = capability_profile
        self._allowed_root = allowed_root.resolve()
        self._instrument_map = instrument_map
        self._is_synthetic = is_synthetic
        self._ohlcv_path = self._guard_path(ohlcv_path)
        self._option_chain_path = self._guard_path(option_chain_path)
        self._trades_path = self._guard_path(trades_path)
        self._bbo_path = self._guard_path(bbo_path)
        self._l2_path = self._guard_path(l2_path)
        self._l3_path = self._guard_path(l3_path)

    def _guard_path(self, path: Path | None) -> Path | None:
        if path is None:
            return None
        resolved = path.resolve()
        if not resolved.is_relative_to(self._allowed_root):
            raise ValueError(f"Path traversal blocked outside allowed root: {resolved}")
        return resolved

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def is_synthetic(self) -> bool:
        return self._is_synthetic

    @property
    def capability_profile(self) -> DataCapabilityProfile:
        return self._profile

    def _read_tabular(self, path: Path) -> list[dict[str, object]]:
        if path.suffix.lower() == ".parquet":
            return pl.read_parquet(path).to_dicts()
        if path.suffix.lower() == ".csv":
            with path.open("r", encoding="utf-8", newline="") as handle:
                return [dict(row) for row in csv.DictReader(handle)]
        raise ValueError(f"Unsupported deterministic file extension: '{path.suffix}'")

    def load_ohlcv(self) -> Sequence[OHLCVRecord]:
        if self._ohlcv_path is None:
            return []
        self._profile.require(FeatureCapability.COARSE_VOLUME_PROFILE)
        rows = self._read_tabular(self._ohlcv_path)
        records: list[OHLCVRecord] = []
        for row in rows:
            sym = str(row["canonical_symbol"])
            inst_id = self._instrument_map[sym]
            tf_raw = str(row["timeframe"])
            tf: Literal["1s", "1m", "5m", "15m", "1h", "1d"] = tf_raw  # type: ignore[assignment]
            ts_ex = datetime.fromisoformat(str(row["ts_exchange_utc"]))
            ts_rx_raw = row.get("ts_receipt_utc")
            ts_rx = datetime.fromisoformat(str(ts_rx_raw)) if ts_rx_raw else None
            oi_raw = row.get("open_interest")
            vwap_raw = row.get("vwap")
            records.append(
                OHLCVRecord(
                    instrument_id=inst_id,
                    canonical_symbol=sym,
                    timeframe=tf,
                    ts_exchange_utc=ts_ex,
                    ts_receipt_utc=ts_rx,
                    open=Decimal(str(row["open"])),
                    high=Decimal(str(row["high"])),
                    low=Decimal(str(row["low"])),
                    close=Decimal(str(row["close"])),
                    volume=int(str(row["volume"])),
                    open_interest=int(str(oi_raw)) if oi_raw not in (None, "") else None,
                    vwap=Decimal(str(vwap_raw)) if vwap_raw not in (None, "") else None,
                    source_id=self._profile.source_id,
                    raw_source_ref=str(row.get("raw_source_ref") or self._ohlcv_path.name),
                )
            )
        return records

    def load_option_chain(self) -> Sequence[OptionChainSnapshotRecord]:
        if self._option_chain_path is None:
            return []
        self._profile.require_option_chain()
        rows = self._read_tabular(self._option_chain_path)
        records: list[OptionChainSnapshotRecord] = []
        for row in rows:
            sym = str(row["canonical_symbol"])
            underlying_sym = str(row["underlying_symbol"])
            inst_id = self._instrument_map[sym]
            underlying_id = self._instrument_map[underlying_sym]
            ts_ex = datetime.fromisoformat(str(row["ts_exchange_utc"]))
            ts_rx_raw = row.get("ts_receipt_utc")
            ts_rx = datetime.fromisoformat(str(ts_rx_raw)) if ts_rx_raw else None
            ct_raw = str(row["contract_type"]).strip().upper()
            if ct_raw not in ("CE", "PE"):
                raise ValueError(
                    f"Unsupported option contract_type '{row['contract_type']}'; expected CE or PE"
                )
            ct: Literal["CE", "PE"] = "CE" if ct_raw == "CE" else "PE"
            cadence_sec = int(str(row.get("cadence_sec") or 60))
            self._profile.require_option_chain(cadence_sec=cadence_sec)
            records.append(
                OptionChainSnapshotRecord(
                    instrument_id=inst_id,
                    underlying_id=underlying_id,
                    canonical_symbol=sym,
                    source_id=self._profile.source_id,
                    cadence_sec=cadence_sec,
                    expiry_date=datetime.fromisoformat(str(row["expiry_date"])).date(),
                    strike_price=Decimal(str(row["strike_price"])),
                    contract_type=ct,
                    ts_exchange_utc=ts_ex,
                    ts_receipt_utc=ts_rx,
                    underlying_spot=Decimal(str(row["underlying_spot"])),
                    bid_px=Decimal(str(row["bid_px"])) if row.get("bid_px") else None,
                    ask_px=Decimal(str(row["ask_px"])) if row.get("ask_px") else None,
                    last_px=Decimal(str(row["last_px"])) if row.get("last_px") else None,
                    volume=int(str(row["volume"])) if row.get("volume") else None,
                    open_interest=(
                        int(str(row["open_interest"])) if row.get("open_interest") else None
                    ),
                    greeks_inferred=False,
                    calculation_version="RAW_SNAPSHOT_ONLY",
                )
            )
        return records

    def load_trades(self) -> Sequence[TickTradeRecord]:
        self._profile.require(FeatureCapability.TICK_EXACT_VOLUME_PROFILE)
        if self._trades_path is None:
            return []
        rows = self._read_tabular(self._trades_path)
        return [TickTradeRecord.model_validate(r) for r in rows]

    def load_bbo_quotes(self) -> Sequence[BBOQuoteRecord]:
        self._profile.require(FeatureCapability.SPREAD_QUOTE_MONITORING)
        if self._bbo_path is None:
            return []
        rows = self._read_tabular(self._bbo_path)
        return [BBOQuoteRecord.model_validate(r) for r in rows]

    def load_l2_snapshots(self) -> Sequence[L2DepthSnapshotRecord]:
        self._profile.require(FeatureCapability.L2_ORDERBOOK_ANALYTICS)
        if self._l2_path is None:
            return []
        rows = self._read_tabular(self._l2_path)
        return [L2DepthSnapshotRecord.model_validate(r) for r in rows]

    def load_l3_events(self) -> Sequence[L3OrderEventRecord]:
        self._profile.require(FeatureCapability.L3_ORDER_EVENT_REPLAY)
        if self._l3_path is None:
            return []
        rows = self._read_tabular(self._l3_path)
        return [L3OrderEventRecord.model_validate(r) for r in rows]
