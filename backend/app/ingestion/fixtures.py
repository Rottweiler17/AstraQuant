"""Deterministic synthetic test datasets across OHLCV, L1 (BBO-only & Trades), L2, and L3."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid5

from backend.app.domain.capabilities import (
    DataCapabilityProfile,
    FeatureCapability,
    ProviderEntitlement,
)
from backend.app.domain.enums import (
    AggressorClassification,
    AggressorInferenceMethod,
    AssetClass,
    CapabilityTier,
    ContractType,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    ExpiryCycle,
)
from backend.app.domain.instruments import InstrumentId
from backend.app.domain.market_data import (
    BBOQuoteRecord,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    OptionChainSnapshotRecord,
    TickTradeRecord,
)
from backend.app.ingestion.port import MarketDataPort

_NS = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def synthetic_uuid(key: str) -> UUID:
    """Return a deterministic UUIDv5 for synthetic test entities."""
    return uuid5(_NS, f"astraquant.synthetic.{key}")


@dataclass(frozen=True)
class SyntheticInstrumentSpec:
    """Deterministic instrument master seed entry."""

    instrument_id: UUID
    identifier: InstrumentId
    segment: str
    tick_size: Decimal
    lot_size: int
    underlying_id: UUID | None = None
    contract_type: ContractType | None = None
    expiry_cycle: ExpiryCycle | None = None


def build_synthetic_instruments() -> list[SyntheticInstrumentSpec]:
    """Build deterministic NSE NIFTY & BANKNIFTY synthetic instrument seeds."""
    nifty_idx_id = synthetic_uuid("inst.nifty.index")
    bnf_idx_id = synthetic_uuid("inst.banknifty.index")
    exp = date(2026, 12, 31)
    return [
        SyntheticInstrumentSpec(
            instrument_id=nifty_idx_id,
            identifier=InstrumentId(venue="NSE", asset_class=AssetClass.INDEX, base_symbol="NIFTY"),
            segment="INDICES",
            tick_size=Decimal("0.05"),
            lot_size=1,
        ),
        SyntheticInstrumentSpec(
            instrument_id=bnf_idx_id,
            identifier=InstrumentId(
                venue="NSE", asset_class=AssetClass.INDEX, base_symbol="BANKNIFTY"
            ),
            segment="INDICES",
            tick_size=Decimal("0.05"),
            lot_size=1,
        ),
        SyntheticInstrumentSpec(
            instrument_id=synthetic_uuid("inst.nifty.fut.20261231"),
            identifier=InstrumentId(
                venue="NSE",
                asset_class=AssetClass.FUTURE,
                base_symbol="NIFTY",
                expiry_date=exp,
            ),
            segment="NFO",
            tick_size=Decimal("0.05"),
            lot_size=75,
            underlying_id=nifty_idx_id,
            contract_type=ContractType.FUT,
            expiry_cycle=ExpiryCycle.MONTHLY,
        ),
        SyntheticInstrumentSpec(
            instrument_id=synthetic_uuid("inst.banknifty.fut.20261231"),
            identifier=InstrumentId(
                venue="NSE",
                asset_class=AssetClass.FUTURE,
                base_symbol="BANKNIFTY",
                expiry_date=exp,
            ),
            segment="NFO",
            tick_size=Decimal("0.05"),
            lot_size=30,
            underlying_id=bnf_idx_id,
            contract_type=ContractType.FUT,
            expiry_cycle=ExpiryCycle.MONTHLY,
        ),
        SyntheticInstrumentSpec(
            instrument_id=synthetic_uuid("inst.nifty.opt.24000.ce"),
            identifier=InstrumentId(
                venue="NSE",
                asset_class=AssetClass.OPTION,
                base_symbol="NIFTY",
                expiry_date=exp,
                strike_price=Decimal("24000"),
                option_type="CE",
            ),
            segment="NFO",
            tick_size=Decimal("0.05"),
            lot_size=75,
            underlying_id=nifty_idx_id,
            contract_type=ContractType.CE,
            expiry_cycle=ExpiryCycle.MONTHLY,
        ),
        SyntheticInstrumentSpec(
            instrument_id=synthetic_uuid("inst.nifty.opt.24000.pe"),
            identifier=InstrumentId(
                venue="NSE",
                asset_class=AssetClass.OPTION,
                base_symbol="NIFTY",
                expiry_date=exp,
                strike_price=Decimal("24000"),
                option_type="PE",
            ),
            segment="NFO",
            tick_size=Decimal("0.05"),
            lot_size=75,
            underlying_id=nifty_idx_id,
            contract_type=ContractType.PE,
            expiry_cycle=ExpiryCycle.MONTHLY,
        ),
        SyntheticInstrumentSpec(
            instrument_id=synthetic_uuid("inst.banknifty.opt.52000.ce"),
            identifier=InstrumentId(
                venue="NSE",
                asset_class=AssetClass.OPTION,
                base_symbol="BANKNIFTY",
                expiry_date=exp,
                strike_price=Decimal("52000"),
                option_type="CE",
            ),
            segment="NFO",
            tick_size=Decimal("0.05"),
            lot_size=30,
            underlying_id=bnf_idx_id,
            contract_type=ContractType.CE,
            expiry_cycle=ExpiryCycle.MONTHLY,
        ),
    ]


class SyntheticMarketDataAdapter(MarketDataPort):
    """Deterministic synthetic fixture adapter implementing MarketDataPort."""

    def __init__(
        self,
        *,
        provider_name: str,
        profile: DataCapabilityProfile,
        entitlement: ProviderEntitlement,
        ohlcv: Sequence[OHLCVRecord] = (),
        option_chain: Sequence[OptionChainSnapshotRecord] = (),
        trades: Sequence[TickTradeRecord] = (),
        bbo_quotes: Sequence[BBOQuoteRecord] = (),
        l2_snapshots: Sequence[L2DepthSnapshotRecord] = (),
        l3_events: Sequence[L3OrderEventRecord] = (),
    ) -> None:
        self._provider_name = provider_name
        self._profile = profile
        self._entitlement = entitlement
        self._ohlcv = list(ohlcv)
        self._option_chain = list(option_chain)
        self._trades = list(trades)
        self._bbo_quotes = list(bbo_quotes)
        self._l2_snapshots = list(l2_snapshots)
        self._l3_events = list(l3_events)

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def is_synthetic(self) -> bool:
        return True

    @property
    def capability_profile(self) -> DataCapabilityProfile:
        return self._profile

    @property
    def entitlement(self) -> ProviderEntitlement:
        return self._entitlement

    def load_ohlcv(self) -> Sequence[OHLCVRecord]:
        return list(self._ohlcv)

    def load_option_chain(self) -> Sequence[OptionChainSnapshotRecord]:
        if not self._option_chain:
            return []
        self._profile.require_option_chain()
        for record in self._option_chain:
            self._profile.require_option_chain(cadence_sec=record.cadence_sec)
        return list(self._option_chain)

    def load_trades(self) -> Sequence[TickTradeRecord]:
        self._profile.require(FeatureCapability.TICK_EXACT_VOLUME_PROFILE)
        return list(self._trades)

    def load_bbo_quotes(self) -> Sequence[BBOQuoteRecord]:
        self._profile.require(FeatureCapability.SPREAD_QUOTE_MONITORING)
        return list(self._bbo_quotes)

    def load_l2_snapshots(self) -> Sequence[L2DepthSnapshotRecord]:
        self._profile.require(FeatureCapability.L2_ORDERBOOK_ANALYTICS)
        return list(self._l2_snapshots)

    def load_l3_events(self) -> Sequence[L3OrderEventRecord]:
        self._profile.require(FeatureCapability.L3_ORDER_EVENT_REPLAY)
        return list(self._l3_events)


def _base_ts() -> datetime:
    # 09:15 IST = 03:45 UTC
    return datetime(2026, 12, 7, 3, 45, 0, tzinfo=UTC)


def build_synthetic_ohlcv_fixture() -> SyntheticMarketDataAdapter:
    """Synthetic OHLCV + Option Chain (1m baseline, 5m, 10s sub-minute) fixture."""
    source_id = synthetic_uuid("source.synthetic.ohlcv")
    fut_id = synthetic_uuid("inst.nifty.fut.20261231")
    nifty_idx_id = synthetic_uuid("inst.nifty.index")
    ce_id = synthetic_uuid("inst.nifty.opt.24000.ce")
    pe_id = synthetic_uuid("inst.nifty.opt.24000.pe")
    fut_sym = "NSE:FUTURE:NIFTY:2026-12-31"
    ce_sym = "NSE:OPTION:NIFTY:2026-12-31:24000:CE"
    pe_sym = "NSE:OPTION:NIFTY:2026-12-31:24000:PE"
    t0 = _base_ts()

    ohlcv = [
        OHLCVRecord(
            instrument_id=fut_id,
            canonical_symbol=fut_sym,
            timeframe="1m",
            ts_exchange_utc=t0 + timedelta(minutes=i),
            ts_receipt_utc=t0 + timedelta(minutes=i, milliseconds=40),
            open=Decimal("24100.00") + Decimal(i * 5),
            high=Decimal("24112.50") + Decimal(i * 5),
            low=Decimal("24096.00") + Decimal(i * 5),
            close=Decimal("24108.00") + Decimal(i * 5),
            volume=15000 + i * 1200,
            open_interest=9800000 + i * 5000,
            vwap=Decimal("24104.25") + Decimal(i * 5),
            source_id=source_id,
            raw_source_ref=f"SYNTH_OHLCV_{i}",
        )
        for i in range(5)
    ]

    option_chain: list[OptionChainSnapshotRecord] = []
    # 1m baseline (60s), 5m (300s), and 10s sub-minute snapshots
    for cadence_sec, steps in ((60, 3), (300, 2), (10, 4)):
        for i in range(steps):
            ts_ex = t0 + timedelta(seconds=i * cadence_sec)
            for inst_id, sym, ct_str, base_px in (
                (ce_id, ce_sym, "CE", Decimal("245.50")),
                (pe_id, pe_sym, "PE", Decimal("185.25")),
            ):
                option_chain.append(
                    OptionChainSnapshotRecord(
                        instrument_id=inst_id,
                        underlying_id=nifty_idx_id,
                        canonical_symbol=sym,
                        source_id=source_id,
                        cadence_sec=cadence_sec,
                        expiry_date=date(2026, 12, 31),
                        strike_price=Decimal("24000"),
                        contract_type="CE" if ct_str == "CE" else "PE",
                        ts_exchange_utc=ts_ex,
                        ts_receipt_utc=ts_ex + timedelta(milliseconds=35),
                        underlying_spot=Decimal("24095.50") + Decimal(i),
                        bid_px=base_px + Decimal(i),
                        ask_px=base_px + Decimal(i) + Decimal("0.50"),
                        last_px=base_px + Decimal(i) + Decimal("0.25"),
                        volume=45000 + i * 1000,
                        open_interest=2500000 + i * 2500,
                        greeks_inferred=False,
                        calculation_version="RAW_SNAPSHOT_ONLY",
                    )
                )

    profile = DataCapabilityProfile(
        profile_id=synthetic_uuid("profile.synthetic.ohlcv"),
        source_id=source_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.OHLCV,
        option_chain_available=True,
        supported_option_chain_cadences_sec=(10, 60, 300),
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    entitlement = ProviderEntitlement(
        entitlement_id=synthetic_uuid("entitlement.synthetic.ohlcv"),
        source_id=source_id,
        data_product="SYNTHETIC_OHLCV_AND_OPTION_CHAIN",
        permitted_use="SYNTHETIC_TEST_AND_RESEARCH",
        permitted_storage=True,
        permitted_display=True,
        permitted_simulation=False,
        redistribution_allowed=False,
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2026, 1, 1),
    )
    return SyntheticMarketDataAdapter(
        provider_name="SYNTHETIC_OHLCV_FIXTURE",
        profile=profile,
        entitlement=entitlement,
        ohlcv=ohlcv,
        option_chain=option_chain,
    )


def build_synthetic_l1_bbo_only_fixture() -> SyntheticMarketDataAdapter:
    """Synthetic L1 BBO-only fixture (explicitly lacks trade prints & footprint)."""
    source_id = synthetic_uuid("source.synthetic.l1_bbo")
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = _base_ts()
    bbo = [
        BBOQuoteRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=i * 500),
            ts_receipt_utc=t0 + timedelta(milliseconds=i * 500 + 12),
            canonical_symbol=sym,
            bid_px=24100.0 + i * 0.05,
            bid_qty=150 + i * 75,
            ask_px=24100.5 + i * 0.05,
            ask_qty=225 + i * 75,
            source_id=source_id,
            raw_source_ref=f"SYNTH_BBO_{i}",
        )
        for i in range(6)
    ]
    profile = DataCapabilityProfile(
        profile_id=synthetic_uuid("profile.synthetic.l1_bbo"),
        source_id=source_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L1,
        trade_data_available=False,
        bbo_quotes_available=True,
        aggressor_side_available=False,
        depth_levels=1,
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    entitlement = ProviderEntitlement(
        entitlement_id=synthetic_uuid("entitlement.synthetic.l1_bbo"),
        source_id=source_id,
        data_product="SYNTHETIC_L1_BBO_ONLY",
        permitted_use="SYNTHETIC_TEST_AND_RESEARCH",
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2026, 1, 1),
    )
    return SyntheticMarketDataAdapter(
        provider_name="SYNTHETIC_L1_BBO_FIXTURE",
        profile=profile,
        entitlement=entitlement,
        bbo_quotes=bbo,
    )


def build_synthetic_l1_trades_fixture() -> SyntheticMarketDataAdapter:
    """Synthetic L1 trade-print + BBO fixture with INFERRED aggressor & UNKNOWN preserved."""
    source_id = synthetic_uuid("source.synthetic.l1_trades")
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = _base_ts()

    trades = [
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=100),
            ts_receipt_utc=t0 + timedelta(milliseconds=115),
            exchange_seq_id=1,
            trade_id="T-1",
            canonical_symbol=sym,
            price=24100.50,
            qty=150,
            aggressor_side=AggressorClassification.BUY,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            confidence=0.95,
            reference_bid=24100.00,
            reference_ask=24100.50,
            source_id=source_id,
            raw_source_ref="SYNTH_L1_T1",
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=250),
            ts_receipt_utc=t0 + timedelta(milliseconds=264),
            exchange_seq_id=2,
            trade_id="T-2",
            canonical_symbol=sym,
            price=24100.00,
            qty=75,
            aggressor_side=AggressorClassification.SELL,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            confidence=0.95,
            reference_bid=24100.00,
            reference_ask=24100.50,
            source_id=source_id,
            raw_source_ref="SYNTH_L1_T2",
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=400),
            ts_receipt_utc=t0 + timedelta(milliseconds=418),
            exchange_seq_id=3,
            trade_id="T-3",
            canonical_symbol=sym,
            price=24100.25,
            qty=300,
            aggressor_side=AggressorClassification.UNKNOWN,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            confidence=0.0,
            reference_bid=24100.00,
            reference_ask=24100.50,
            source_id=source_id,
            raw_source_ref="SYNTH_L1_T3_MIDPOINT_UNKNOWN",
        ),
    ]
    bbo = [
        BBOQuoteRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=90),
            ts_receipt_utc=t0 + timedelta(milliseconds=100),
            canonical_symbol=sym,
            bid_px=24100.00,
            bid_qty=300,
            ask_px=24100.50,
            ask_qty=450,
            source_id=source_id,
            raw_source_ref="SYNTH_L1_Q1",
        )
    ]

    profile = DataCapabilityProfile(
        profile_id=synthetic_uuid("profile.synthetic.l1_trades"),
        source_id=source_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L1,
        trade_data_available=True,
        bbo_quotes_available=True,
        aggressor_side_available=False,
        depth_levels=1,
        historical_trade_available=True,
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    entitlement = ProviderEntitlement(
        entitlement_id=synthetic_uuid("entitlement.synthetic.l1_trades"),
        source_id=source_id,
        data_product="SYNTHETIC_L1_TRADES_BBO",
        permitted_use="SYNTHETIC_TEST_AND_RESEARCH",
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2026, 1, 1),
    )
    return SyntheticMarketDataAdapter(
        provider_name="SYNTHETIC_L1_TRADES_FIXTURE",
        profile=profile,
        entitlement=entitlement,
        trades=trades,
        bbo_quotes=bbo,
    )


def build_synthetic_l2_fixture() -> SyntheticMarketDataAdapter:
    """Synthetic L2 MBP depth-snapshot fixture (5 levels, distinct from L3 MBO)."""
    source_id = synthetic_uuid("source.synthetic.l2")
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = _base_ts()

    snapshots = [
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=i * 250),
            ts_receipt_utc=t0 + timedelta(milliseconds=i * 250 + 14),
            canonical_symbol=sym,
            snapshot_type="FULL",
            depth_levels=5,
            snapshot_cadence_ms=250,
            bid_prices=[24100.00 - k * 0.05 for k in range(5)],
            bid_qtys=[300 + (i + k) * 75 for k in range(5)],
            ask_prices=[24100.25 + k * 0.05 for k in range(5)],
            ask_qtys=[375 + (i + k) * 75 for k in range(5)],
            checksum=f"l2-snap-{i}",
            source_id=source_id,
            raw_source_ref=f"SYNTH_L2_{i}",
        )
        for i in range(4)
    ]
    trades = [
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=120),
            ts_receipt_utc=t0 + timedelta(milliseconds=135),
            exchange_seq_id=101,
            trade_id="L2-T1",
            canonical_symbol=sym,
            price=24100.25,
            qty=150,
            aggressor_side=AggressorClassification.BUY,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            confidence=0.92,
            reference_bid=24100.00,
            reference_ask=24100.25,
            source_id=source_id,
            raw_source_ref="SYNTH_L2_T1",
        )
    ]
    profile = DataCapabilityProfile(
        profile_id=synthetic_uuid("profile.synthetic.l2"),
        source_id=source_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L2,
        trade_data_available=True,
        bbo_quotes_available=True,
        aggressor_side_available=False,
        depth_levels=5,
        snapshot_cadence_ms=250,
        order_event_stream_available=False,
        historical_depth_available=True,
        historical_trade_available=True,
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    entitlement = ProviderEntitlement(
        entitlement_id=synthetic_uuid("entitlement.synthetic.l2"),
        source_id=source_id,
        data_product="SYNTHETIC_L2_MBP_5LVL",
        permitted_use="SYNTHETIC_TEST_AND_RESEARCH",
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2026, 1, 1),
    )
    return SyntheticMarketDataAdapter(
        provider_name="SYNTHETIC_L2_MBP_FIXTURE",
        profile=profile,
        entitlement=entitlement,
        trades=trades,
        l2_snapshots=snapshots,
    )


def build_synthetic_l3_fixture() -> SyntheticMarketDataAdapter:
    """Synthetic L3 sequenced MBO event fixture (distinct from L2 depth snapshots)."""
    source_id = synthetic_uuid("source.synthetic.l3")
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = _base_ts()

    l3_events = [
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=10),
            ts_receipt_utc=t0 + timedelta(milliseconds=15),
            sequence_number=1,
            canonical_symbol=sym,
            event_type="NEW",
            side="BUY",
            price=24100.00,
            qty=150,
            order_id="ORD-1001",
            source_id=source_id,
            raw_source_ref="SYNTH_L3_1",
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=20),
            ts_receipt_utc=t0 + timedelta(milliseconds=25),
            sequence_number=2,
            canonical_symbol=sym,
            event_type="NEW",
            side="SELL",
            price=24100.25,
            qty=225,
            order_id="ORD-1002",
            source_id=source_id,
            raw_source_ref="SYNTH_L3_2",
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=30),
            ts_receipt_utc=t0 + timedelta(milliseconds=36),
            sequence_number=3,
            canonical_symbol=sym,
            event_type="TRADE",
            side="BUY",
            price=24100.25,
            qty=75,
            order_id="ORD-1003",
            source_id=source_id,
            raw_source_ref="SYNTH_L3_3",
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=40),
            ts_receipt_utc=t0 + timedelta(milliseconds=45),
            sequence_number=4,
            canonical_symbol=sym,
            event_type="CANCEL",
            side="BUY",
            price=24100.00,
            qty=150,
            order_id="ORD-1001",
            source_id=source_id,
            raw_source_ref="SYNTH_L3_4",
        ),
    ]
    trades = [
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=30),
            ts_receipt_utc=t0 + timedelta(milliseconds=36),
            exchange_seq_id=3,
            trade_id="L3-TRD-3",
            canonical_symbol=sym,
            price=24100.25,
            qty=75,
            aggressor_side=AggressorClassification.BUY,
            aggressor_is_inferred=False,
            classification_method=AggressorInferenceMethod.OBSERVED,
            confidence=1.0,
            reference_bid=24100.00,
            reference_ask=24100.25,
            source_id=source_id,
            raw_source_ref="SYNTH_L3_3",
        )
    ]
    profile = DataCapabilityProfile(
        profile_id=synthetic_uuid("profile.synthetic.l3"),
        source_id=source_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L3,
        trade_data_available=True,
        bbo_quotes_available=True,
        aggressor_side_available=True,
        depth_levels=20,
        snapshot_cadence_ms=0,
        order_event_stream_available=True,
        historical_depth_available=True,
        historical_trade_available=True,
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    entitlement = ProviderEntitlement(
        entitlement_id=synthetic_uuid("entitlement.synthetic.l3"),
        source_id=source_id,
        data_product="SYNTHETIC_L3_MBO_STREAM",
        permitted_use="SYNTHETIC_TEST_AND_RESEARCH",
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2026, 1, 1),
    )
    return SyntheticMarketDataAdapter(
        provider_name="SYNTHETIC_L3_MBO_FIXTURE",
        profile=profile,
        entitlement=entitlement,
        trades=trades,
        l3_events=l3_events,
    )
