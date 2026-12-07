"""Tests for MarketDataPort, local file adapter, QA framework, and synthetic fixtures."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from backend.app.core.exceptions import CapabilityError
from backend.app.domain import (
    AggressorClassification,
    AggressorInferenceMethod,
    BBOQuoteRecord,
    CapabilityTier,
    DataCapabilityProfile,
    EntitlementVerificationStatus,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    TickTradeRecord,
)
from backend.app.ingestion import (
    LocalFileMarketDataAdapter,
    build_synthetic_l1_bbo_only_fixture,
    build_synthetic_l1_trades_fixture,
    build_synthetic_l2_fixture,
    build_synthetic_l3_fixture,
    build_synthetic_ohlcv_fixture,
    compute_sha256_bytes,
    run_bbo_qa,
    run_l2_qa,
    run_l3_qa,
    run_ohlcv_qa,
    run_trade_qa,
)


def test_qa_detects_out_of_order_duplicates_and_sha256_determinism() -> None:
    """QA must catch non-monotonic UTC timestamps, duplicates, and compute stable SHA-256."""
    src_id = uuid4()
    inst_id = uuid4()
    t0 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)
    bars = [
        OHLCVRecord(
            instrument_id=inst_id,
            canonical_symbol="NSE:FUTURE:NIFTY:2026-12-31",
            timeframe="1m",
            ts_exchange_utc=t0 + timedelta(minutes=1),
            open=Decimal("24100"),
            high=Decimal("24110"),
            low=Decimal("24095"),
            close=Decimal("24105"),
            volume=100,
            source_id=src_id,
        ),
        OHLCVRecord(
            instrument_id=inst_id,
            canonical_symbol="NSE:FUTURE:NIFTY:2026-12-31",
            timeframe="1m",
            ts_exchange_utc=t0,  # out of order
            open=Decimal("24090"),
            high=Decimal("24100"),
            low=Decimal("24085"),
            close=Decimal("24098"),
            volume=120,
            source_id=src_id,
        ),
        OHLCVRecord(
            instrument_id=inst_id,
            canonical_symbol="NSE:FUTURE:NIFTY:2026-12-31",
            timeframe="1m",
            ts_exchange_utc=t0 + timedelta(minutes=1),  # duplicate of bar 1
            open=Decimal("24100"),
            high=Decimal("24110"),
            low=Decimal("24095"),
            close=Decimal("24105"),
            volume=100,
            source_id=src_id,
        ),
    ]
    report = run_ohlcv_qa(bars, src_id)
    assert not report.is_clean
    assert report.out_of_order_count == 1
    assert report.duplicate_count == 1
    assert compute_sha256_bytes(b"astraquant-qa") == compute_sha256_bytes(b"astraquant-qa")


def test_qa_detects_sequence_gaps_crossed_and_stale_books() -> None:
    """QA framework must flag sequence gaps on L1/L3 and crossed/stale quotes on BBO/L2."""
    src_id = uuid4()
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)

    trades = [
        TickTradeRecord(
            ts_exchange_utc=t0,
            exchange_seq_id=10,
            canonical_symbol=sym,
            price=24100.0,
            qty=75,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=50),
            exchange_seq_id=13,  # gap from 10 to 13
            canonical_symbol=sym,
            price=24100.5,
            qty=75,
            source_id=src_id,
        ),
    ]
    trade_report = run_trade_qa(trades, src_id)
    assert trade_report.sequence_gap_count == 1

    bbo = [
        BBOQuoteRecord(
            ts_exchange_utc=t0,
            canonical_symbol=sym,
            bid_px=24100.5,
            bid_qty=100,
            ask_px=24100.0,  # crossed book
            ask_qty=100,
            source_id=src_id,
        ),
        BBOQuoteRecord(
            ts_exchange_utc=t0 + timedelta(seconds=12),  # stale quote gap > 5s
            canonical_symbol=sym,
            bid_px=24100.0,
            bid_qty=100,
            ask_px=24100.5,
            ask_qty=100,
            source_id=src_id,
        ),
    ]
    bbo_report = run_bbo_qa(bbo, src_id, max_staleness_ms=5000)
    assert bbo_report.crossed_book_count == 1
    assert bbo_report.stale_quote_count == 1

    l2 = [
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0,
            canonical_symbol=sym,
            depth_levels=2,
            snapshot_cadence_ms=250,
            bid_prices=[24101.0, 24100.0],
            bid_qtys=[100, 100],
            ask_prices=[24100.5, 24101.5],  # crossed top of book
            ask_qtys=[100, 100],
            source_id=src_id,
        )
    ]
    assert run_l2_qa(l2, src_id).crossed_book_count == 1

    l3 = [
        L3OrderEventRecord(
            ts_exchange_utc=t0,
            sequence_number=1,
            canonical_symbol=sym,
            event_type="NEW",
            side="BUY",
            price=24100.0,
            qty=75,
            order_id="O1",
            source_id=src_id,
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=10),
            sequence_number=4,  # gap
            canonical_symbol=sym,
            event_type="NEW",
            side="SELL",
            price=24100.5,
            qty=75,
            order_id="O2",
            source_id=src_id,
        ),
    ]
    assert run_l3_qa(l3, src_id).sequence_gap_count == 1


def test_synthetic_fixtures_preserve_tier_boundaries_and_unknown_side() -> None:
    """Verify synthetic OHLCV, L1 BBO-only, L1 trades, L2, and L3 capability boundaries."""
    ohlcv_fx = build_synthetic_ohlcv_fixture()
    assert ohlcv_fx.is_synthetic is True
    assert len(ohlcv_fx.load_ohlcv()) == 5
    cadences = {r.cadence_sec for r in ohlcv_fx.load_option_chain()}
    assert cadences == {10, 60, 300}
    with pytest.raises(CapabilityError):
        ohlcv_fx.load_trades()

    bbo_fx = build_synthetic_l1_bbo_only_fixture()
    assert len(bbo_fx.load_bbo_quotes()) == 6
    with pytest.raises(CapabilityError):
        bbo_fx.load_trades()

    l1_trades_fx = build_synthetic_l1_trades_fixture()
    trades = l1_trades_fx.load_trades()
    assert any(t.aggressor_side == AggressorClassification.UNKNOWN for t in trades)
    assert all(
        t.aggressor_is_inferred
        and t.classification_method == AggressorInferenceMethod.INFERRED_QUOTE_RULE
        for t in trades
    )

    l2_fx = build_synthetic_l2_fixture()
    assert len(l2_fx.load_l2_snapshots()) == 4
    with pytest.raises(CapabilityError):
        l2_fx.load_l3_events()

    l3_fx = build_synthetic_l3_fixture()
    assert len(l3_fx.load_l3_events()) == 4
    assert l3_fx.load_trades()[0].aggressor_is_inferred is False


def test_local_file_adapter_loads_csv_and_blocks_path_traversal(tmp_path: Path) -> None:
    """Verify file-based MarketDataPort loads valid CSV and blocks path traversal."""
    allowed = tmp_path / "inputs"
    allowed.mkdir()
    outside = tmp_path / "secret.csv"
    outside.write_text("bad", encoding="utf-8")

    src_id = uuid4()
    inst_id = uuid4()
    csv_file = allowed / "ohlcv.csv"
    csv_file.write_text(
        "canonical_symbol,timeframe,ts_exchange_utc,ts_receipt_utc,open,high,low,close,volume\n"
        "NSE:FUTURE:NIFTY:2026-12-31,1m,2026-12-07T03:45:00+00:00,"
        "2026-12-07T03:45:00.050000+00:00,24100,24110,24095,24105,500\n",
        encoding="utf-8",
    )

    profile = DataCapabilityProfile(
        profile_id=uuid4(),
        source_id=src_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.OHLCV,
        effective_from=datetime(2026, 1, 1, tzinfo=UTC).date(),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )

    with pytest.raises(ValueError, match="Path traversal"):
        LocalFileMarketDataAdapter(
            provider_name="LOCAL_CSV",
            capability_profile=profile,
            allowed_root=allowed,
            instrument_map={"NSE:FUTURE:NIFTY:2026-12-31": inst_id},
            ohlcv_path=outside,
        )

    adapter = LocalFileMarketDataAdapter(
        provider_name="LOCAL_CSV",
        capability_profile=profile,
        allowed_root=allowed,
        instrument_map={"NSE:FUTURE:NIFTY:2026-12-31": inst_id},
        ohlcv_path=csv_file,
    )
    loaded = adapter.load_ohlcv()
    assert len(loaded) == 1
    assert loaded[0].raw_source_ref == "ohlcv.csv"
