"""Regression tests for Sprint 2 Principal Architect Review Corrections."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import CapabilityError, ImmutableBatchConflictError
from backend.app.db.models import DataQualityEventModel, IngestionBatchModel, OhlcvBarModel
from backend.app.db.session import get_engine, get_session_factory
from backend.app.domain import (
    AggressorClassification,
    AggressorInferenceMethod,
    BBOQuoteRecord,
    CapabilityTier,
    DataCapabilityProfile,
    DataQualityFlag,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    ProviderEntitlement,
    TickTradeRecord,
)
from backend.app.ingestion import (
    IngestionPipeline,
    LocalFileMarketDataAdapter,
    SyntheticMarketDataAdapter,
    build_synthetic_instruments,
    build_synthetic_l3_fixture,
    build_synthetic_ohlcv_fixture,
    record_stream_resynchronization,
    run_bbo_qa,
    run_l2_qa,
    run_l3_qa,
    run_ohlcv_qa,
    run_trade_qa,
)
from backend.app.main import create_app
from backend.app.storage import DatasetType, DuckDBQueryEngine, ParquetArchiveStore


def _setup_migrated_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> tuple[str, Path]:
    db_file = tmp_path / f"{name}.db"
    parquet_dir = tmp_path / f"{name}_parquet"
    db_url = f"sqlite:///{db_file}"

    monkeypatch.setenv("ASTRAQUANT_DATABASE_URL", db_url)
    monkeypatch.setenv("ASTRAQUANT_PARQUET_ROOT_DIR", str(parquet_dir))
    get_settings.cache_clear()
    get_session_factory.cache_clear()
    get_engine.cache_clear()

    repo_root = Path(__file__).resolve().parent.parent
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    return db_url, parquet_dir


# ---------------------------------------------------------------------------
# 1. Provider Entitlement Enforcement
# ---------------------------------------------------------------------------


def test_entitlement_blocks_mismatched_pending_denied_expired_and_no_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Denied, pending, expired, mismatched, or non-storage entitlements fail closed on ingest."""
    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "ent_ingest")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)
    base_adapter = build_synthetic_ohlcv_fixture()
    src_id = base_adapter.capability_profile.source_id
    today = date(2026, 12, 8)

    bad_cases = [
        ProviderEntitlement(
            entitlement_id=uuid4(),
            source_id=uuid4(),  # mismatch
            data_product="P",
            permitted_use="RESEARCH",
            approval_status=EntitlementApprovalStatus.APPROVED,
            effective_from=date(2026, 1, 1),
        ),
        ProviderEntitlement(
            entitlement_id=uuid4(),
            source_id=src_id,
            data_product="P",
            permitted_use="RESEARCH",
            approval_status=EntitlementApprovalStatus.PENDING_REVIEW,
            effective_from=date(2026, 1, 1),
        ),
        ProviderEntitlement(
            entitlement_id=uuid4(),
            source_id=src_id,
            data_product="P",
            permitted_use="RESEARCH",
            approval_status=EntitlementApprovalStatus.DENIED,
            effective_from=date(2026, 1, 1),
        ),
        ProviderEntitlement(
            entitlement_id=uuid4(),
            source_id=src_id,
            data_product="P",
            permitted_use="RESEARCH",
            approval_status=EntitlementApprovalStatus.APPROVED,
            effective_from=date(2025, 1, 1),
            effective_to=date(2025, 12, 31),  # expired
        ),
        ProviderEntitlement(
            entitlement_id=uuid4(),
            source_id=src_id,
            data_product="P",
            permitted_use="RESEARCH",
            permitted_storage=False,
            approval_status=EntitlementApprovalStatus.APPROVED,
            effective_from=date(2026, 1, 1),
        ),
    ]

    with Session(engine) as session:
        pipeline = IngestionPipeline(session=session, parquet_store=store)
        for bad_ent in bad_cases:
            with pytest.raises(CapabilityError):
                pipeline.ingest_adapter(
                    adapter=base_adapter,
                    entitlement=bad_ent,
                    as_of_date=today,
                )
        # Zero rows written to DB or Parquet
        assert session.execute(select(OhlcvBarModel)).scalars().all() == []
        assert session.execute(select(IngestionBatchModel)).scalars().all() == []
    engine.dispose()


def test_entitlement_display_gate_blocks_read_apis_and_exposes_distinct_statuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verified capability + DENIED/no-display entitlement must fail closed on read APIs."""
    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "ent_display")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)

    l3_base = build_synthetic_l3_fixture()
    src_id = l3_base.capability_profile.source_id
    restricted_ent = ProviderEntitlement(
        entitlement_id=uuid4(),
        source_id=src_id,
        data_product="RESTRICTED_L3",
        permitted_use="STORAGE_ONLY",
        permitted_storage=True,
        permitted_display=False,
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2026, 1, 1),
    )

    with Session(engine) as session:
        pipeline = IngestionPipeline(session=session, parquet_store=store)
        pipeline.register_source_and_entitlement(adapter=l3_base, entitlement=restricted_ent)
        pipeline.ingest_adapter(
            adapter=l3_base,
            entitlement=restricted_ent,
            as_of_date=date(2026, 12, 8),
        )
    engine.dispose()

    client = TestClient(create_app())
    cap_resp = client.get("/api/v1/data-capabilities")
    assert cap_resp.status_code == 200
    src_view = cap_resp.json()["sources"][0]
    assert src_view["capability_verification_status"] == "VERIFIED"
    assert src_view["contractual_approval_status"] == "APPROVED"
    assert src_view["permitted_storage"] is True
    assert src_view["permitted_display"] is False

    preview_resp = client.get(
        f"/api/v1/market-data/datasets/{src_id}/preview",
        params={"dataset_type": "l3_orderbook_events"},
    )
    assert preview_resp.status_code == 422
    assert preview_resp.json()["error"] == "ENTITLEMENT_DISPLAY_PROHIBITED"


def test_entitlement_pending_or_expired_blocks_ohlcv_and_option_chain_apis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unapproved or expired entitlement on stored OHLCV/OptionChain blocks read APIs."""
    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "ent_read_ohlcv")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)
    ohlcv_fx = build_synthetic_ohlcv_fixture()
    src_id = ohlcv_fx.capability_profile.source_id

    # Seed instruments first
    from backend.app.db.models import InstrumentModel, ProviderEntitlementModel

    with Session(engine) as session:
        for spec in build_synthetic_instruments():
            session.add(
                InstrumentModel(
                    instrument_id=spec.instrument_id,
                    canonical_symbol=spec.identifier.canonical_symbol,
                    venue=spec.identifier.venue,
                    segment=spec.segment,
                    asset_class=spec.identifier.asset_class.value,
                    base_symbol=spec.identifier.base_symbol,
                    quote_currency="INR",
                    tick_size=spec.tick_size,
                    is_active=True,
                )
            )
        session.commit()
        pipeline = IngestionPipeline(session=session, parquet_store=store)
        pipeline.register_source_and_entitlement(adapter=ohlcv_fx, entitlement=ohlcv_fx.entitlement)
        pipeline.ingest_adapter(adapter=ohlcv_fx, as_of_date=date(2026, 12, 8))

        # Expire contractual entitlement in DB
        ent_row = session.execute(
            select(ProviderEntitlementModel).where(ProviderEntitlementModel.source_id == src_id)
        ).scalar_one()
        ent_row.effective_to = date(2026, 12, 1)
        session.commit()
    engine.dispose()

    client = TestClient(create_app())
    ohlcv_resp = client.get("/api/v1/market-data/ohlcv")
    assert ohlcv_resp.status_code == 422
    assert ohlcv_resp.json()["error"] == "ENTITLEMENT_EXPIRED_OR_INACTIVE"

    chain_resp = client.get("/api/v1/market-data/option-chain", params={"cadence_sec": 60})
    assert chain_resp.status_code == 422
    assert chain_resp.json()["error"] == "ENTITLEMENT_EXPIRED_OR_INACTIVE"


# ---------------------------------------------------------------------------
# 2. Sequence-Gap Invalidation & Explicit Resynchronization
# ---------------------------------------------------------------------------


def test_sequence_gap_invalidates_l3_until_explicit_resync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SEQ_GAP invalidates L3; clean subsequent batches do NOT restore until explicit resync."""
    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "seq_gap_lifecycle")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)

    base_l3 = build_synthetic_l3_fixture()
    src_id = base_l3.capability_profile.source_id
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)

    gapped_events = [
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
            sequence_number=5,  # GAP (2, 3, 4 missing)
            canonical_symbol=sym,
            event_type="TRADE",
            side="BUY",
            price=24100.25,
            qty=75,
            order_id="O2",
            source_id=src_id,
        ),
    ]
    gapped_adapter = SyntheticMarketDataAdapter(
        provider_name=base_l3.provider_name,
        profile=base_l3.capability_profile,
        entitlement=base_l3.entitlement,
        l3_events=gapped_events,
    )

    with Session(engine) as session:
        pipeline = IngestionPipeline(session=session, parquet_store=store)
        pipeline.register_source_and_entitlement(
            adapter=gapped_adapter, entitlement=base_l3.entitlement
        )
        pipeline.ingest_adapter(
            adapter=gapped_adapter, as_of_date=date(2026, 12, 8), batch_seed="gapped"
        )

    client = TestClient(create_app())
    cap1 = client.get("/api/v1/data-capabilities").json()["sources"][0]
    assert cap1["has_unresolved_sequence_gaps"] is True
    assert cap1["unresolved_sequence_gap_symbols"] == [sym]
    f1 = {f["feature"]: f for f in cap1["features"]}
    assert f1["L3_BOOK_RECONSTRUCTION"]["status"] == "UNAVAILABLE"
    assert "unresolved sequence gap" in f1["L3_BOOK_RECONSTRUCTION"]["reason"].lower()

    prev1 = client.get(
        f"/api/v1/market-data/datasets/{src_id}/preview",
        params={"dataset_type": "l3_orderbook_events"},
    )
    assert prev1.status_code == 422

    # Ingest a subsequent CLEAN batch without explicit resynchronization -> MUST STAY INVALIDATED
    clean_events = [
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(seconds=1),
            sequence_number=10,
            canonical_symbol=sym,
            event_type="NEW",
            side="SELL",
            price=24100.5,
            qty=75,
            order_id="O3",
            source_id=src_id,
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(seconds=1, milliseconds=10),
            sequence_number=11,
            canonical_symbol=sym,
            event_type="CANCEL",
            side="SELL",
            price=24100.5,
            qty=75,
            order_id="O3",
            source_id=src_id,
        ),
    ]
    clean_adapter = SyntheticMarketDataAdapter(
        provider_name=base_l3.provider_name,
        profile=base_l3.capability_profile,
        entitlement=base_l3.entitlement,
        l3_events=clean_events,
    )
    with Session(engine) as session:
        pipeline = IngestionPipeline(session=session, parquet_store=store)
        pipeline.ingest_adapter(
            adapter=clean_adapter, as_of_date=date(2026, 12, 8), batch_seed="clean_after_gap"
        )

    cap2 = client.get("/api/v1/data-capabilities").json()["sources"][0]
    assert cap2["has_unresolved_sequence_gaps"] is True
    assert client.get(
        f"/api/v1/market-data/datasets/{src_id}/preview",
        params={"dataset_type": "l3_orderbook_events"},
    ).status_code == 422

    # Explicit resynchronization -> restores L3 while preserving original SEQ_GAP + recovery history
    resync_ts = t0 + timedelta(seconds=2)
    from backend.app.storage import DatasetType

    with Session(engine) as session:
        resolved_count = record_stream_resynchronization(
            session,
            source_id=src_id,
            dataset_type=DatasetType.L3_ORDERBOOK_EVENTS,
            canonical_symbol=sym,
            resync_ts_utc=resync_ts,
            resync_ref="SNAP-RESYNC-001",
        )
        assert resolved_count == 1
        qa_rows = session.execute(select(DataQualityEventModel)).scalars().all()
        by_type = {r.event_type: r for r in qa_rows}
        assert "SEQ_GAP" in by_type
        assert "RESYNC_COMPLETED" in by_type
        assert by_type["SEQ_GAP"].recovery_status == "RESYNCHRONIZED"
        assert by_type["SEQ_GAP"].resync_ref == "SNAP-RESYNC-001"
        assert by_type["SEQ_GAP"].resolved_ts_utc is not None

    cap3 = client.get("/api/v1/data-capabilities").json()["sources"][0]
    assert cap3["has_unresolved_sequence_gaps"] is False
    f3 = {f["feature"]: f for f in cap3["features"]}
    assert f3["L3_BOOK_RECONSTRUCTION"]["status"] == "AVAILABLE_OBSERVED"

    prev3 = client.get(
        f"/api/v1/market-data/datasets/{src_id}/preview",
        params={"dataset_type": "l3_orderbook_events"},
    )
    assert prev3.status_code == 200
    assert prev3.json()["row_count"] == 4
    engine.dispose()


# ---------------------------------------------------------------------------
# 3. Parquet Multi-Day Batch Manifests, Checksums & Immutability
# ---------------------------------------------------------------------------


def test_parquet_multiday_manifest_idempotent_retry_and_conflict_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify multi-day partitions, aggregate checksum, idempotent retry & overwrite conflict."""
    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "pq_immut")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)

    src_id = uuid4()
    batch_id = uuid4()
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    day1 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)
    day2 = datetime(2026, 12, 8, 4, 0, tzinfo=UTC)

    records = [
        TickTradeRecord(
            ts_exchange_utc=day1,
            exchange_seq_id=1,
            trade_id="D1-1",
            canonical_symbol=sym,
            price=24100.0,
            qty=75,
            aggressor_side=AggressorClassification.BUY,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=day1 + timedelta(seconds=1),
            exchange_seq_id=2,
            trade_id="D1-2",
            canonical_symbol=sym,
            price=24100.5,
            qty=150,
            aggressor_side=AggressorClassification.UNKNOWN,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=day2,
            exchange_seq_id=3,
            trade_id="D2-1",
            canonical_symbol=sym,
            price=24150.0,
            qty=75,
            aggressor_side=AggressorClassification.SELL,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            source_id=src_id,
        ),
    ]

    res1 = store.write_tick_trades(
        records=records, venue="NSE", base_symbol="NIFTY", batch_id=batch_id
    )
    assert len(res1.files) == 2
    assert res1.total_row_count == 3
    assert {f.day_key for f in res1.files} == {"2026-12-07", "2026-12-08"}
    assert sum(f.row_count for f in res1.files) == 3

    # Idempotent retry with identical content succeeds and preserves aggregate SHA-256
    res2 = store.write_tick_trades(
        records=records, venue="NSE", base_symbol="NIFTY", batch_id=batch_id
    )
    assert res2.aggregate_sha256 == res1.aggregate_sha256

    # Conflicting content for same immutable batch_id must be rejected
    conflicting = [
        records[0],
        TickTradeRecord(
            ts_exchange_utc=day1 + timedelta(seconds=1),
            exchange_seq_id=2,
            trade_id="D1-2-MUTATED",
            canonical_symbol=sym,
            price=24999.0,  # altered price
            qty=150,
            aggressor_side=AggressorClassification.UNKNOWN,
            source_id=src_id,
        ),
        records[2],
    ]
    with pytest.raises(ImmutableBatchConflictError):
        store.write_tick_trades(
            records=conflicting, venue="NSE", base_symbol="NIFTY", batch_id=batch_id
        )

    # Also verify DuckDB reads all 3 rows across both date partitions
    profile = DataCapabilityProfile(
        profile_id=uuid4(),
        source_id=src_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L1,
        trade_data_available=True,
        bbo_quotes_available=True,
        historical_trade_available=True,
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    duck = DuckDBQueryEngine(store, published_batches=[res1])
    rows = duck.query_dataset_preview(
        dataset_type=DatasetType.TICK_TRADES,
        profile=profile,
        source_id=src_id,
    )
    assert len(rows) == 3
    engine.dispose()


# ---------------------------------------------------------------------------
# 4. Data-Quality Stream Isolation & Per-Record Flagging
# ---------------------------------------------------------------------------


def test_qa_interleaved_multistream_no_false_out_of_order_and_isolated_flags() -> None:
    """Interleaved symbols must not trigger false OUT_OF_ORDER; flags apply per-record only."""
    src_id = uuid4()
    nifty_id = uuid4()
    bnf_id = uuid4()
    t0 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)

    # Interleaved OHLCV: NIFTY at 04:01, then BANKNIFTY at 04:00 (each stream monotonic!)
    ohlcv_interleaved = [
        OHLCVRecord(
            instrument_id=nifty_id,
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
            instrument_id=bnf_id,
            canonical_symbol="NSE:FUTURE:BANKNIFTY:2026-12-31",
            timeframe="1m",
            ts_exchange_utc=t0,
            open=Decimal("52000"),
            high=Decimal("52050"),
            low=Decimal("51980"),
            close=Decimal("52020"),
            volume=200,
            source_id=src_id,
        ),
    ]
    assert run_ohlcv_qa(ohlcv_interleaved, src_id).is_clean is True

    # Interleaved TickTrades with 1 sequence gap ONLY on record index 2 (BANKNIFTY seq 1 -> 3)
    trades = [
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=50),
            exchange_seq_id=1,
            canonical_symbol="NSE:FUTURE:NIFTY:2026-12-31",
            price=24100.0,
            qty=75,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=10),  # earlier than NIFTY, valid for BNF
            exchange_seq_id=1,
            canonical_symbol="NSE:FUTURE:BANKNIFTY:2026-12-31",
            price=52000.0,
            qty=30,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=20),
            exchange_seq_id=3,  # SEQ GAP on BNF only
            canonical_symbol="NSE:FUTURE:BANKNIFTY:2026-12-31",
            price=52005.0,
            qty=30,
            source_id=src_id,
        ),
    ]
    tr_qa = run_trade_qa(trades, src_id)
    assert tr_qa.out_of_order_count == 0
    assert tr_qa.sequence_gap_count == 1
    assert tr_qa.per_record_flags == [0, 0, int(DataQualityFlag.SEQUENCE_GAP)]

    # Interleaved BBO & L2 & L3 checks
    bbo = [
        BBOQuoteRecord(
            ts_exchange_utc=t0 + timedelta(seconds=1),
            canonical_symbol="NSE:FUTURE:NIFTY:2026-12-31",
            bid_px=24100.0,
            bid_qty=100,
            ask_px=24100.5,
            ask_qty=100,
            source_id=src_id,
        ),
        BBOQuoteRecord(
            ts_exchange_utc=t0,
            canonical_symbol="NSE:FUTURE:BANKNIFTY:2026-12-31",
            bid_px=52000.0,
            bid_qty=100,
            ask_px=52001.0,
            ask_qty=100,
            source_id=src_id,
        ),
    ]
    assert run_bbo_qa(bbo, src_id).is_clean is True

    l2 = [
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0 + timedelta(seconds=1),
            canonical_symbol="NSE:FUTURE:NIFTY:2026-12-31",
            depth_levels=2,
            snapshot_cadence_ms=250,
            bid_prices=[24100.0, 24099.5],
            bid_qtys=[100, 200],
            ask_prices=[24100.5, 24101.0],
            ask_qtys=[100, 200],
            source_id=src_id,
        ),
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0,
            canonical_symbol="NSE:FUTURE:BANKNIFTY:2026-12-31",
            depth_levels=2,
            snapshot_cadence_ms=250,
            bid_prices=[52000.0, 51999.0],
            bid_qtys=[60, 90],
            ask_prices=[52001.0, 52002.0],
            ask_qtys=[60, 90],
            source_id=src_id,
        ),
    ]
    assert run_l2_qa(l2, src_id).is_clean is True

    l3 = [
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=20),
            sequence_number=1,
            canonical_symbol="NSE:FUTURE:NIFTY:2026-12-31",
            event_type="NEW",
            side="BUY",
            price=24100.0,
            qty=75,
            order_id="N1",
            source_id=src_id,
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0,
            sequence_number=1,
            canonical_symbol="NSE:FUTURE:BANKNIFTY:2026-12-31",
            event_type="NEW",
            side="SELL",
            price=52001.0,
            qty=30,
            order_id="B1",
            source_id=src_id,
        ),
    ]
    assert run_l3_qa(l3, src_id).is_clean is True


# ---------------------------------------------------------------------------
# 5. Contract Validation Negative Tests
# ---------------------------------------------------------------------------


def test_file_adapter_rejects_unsupported_option_contract_type(tmp_path: Path) -> None:
    """Unsupported option contract_type (e.g. CALL/XX) must raise ValueError, never map to PE."""
    csv_file = tmp_path / "bad_chain.csv"
    csv_file.write_text(
        "canonical_symbol,underlying_symbol,cadence_sec,expiry_date,strike_price,"
        "contract_type,ts_exchange_utc,underlying_spot\n"
        "NSE:OPTION:NIFTY:2026-12-31:24000:CE,NSE:INDEX:NIFTY,60,2026-12-31,24000,"
        "CALL,2026-12-07T03:45:00+00:00,24100\n",
        encoding="utf-8",
    )
    src_id = uuid4()
    profile = DataCapabilityProfile(
        profile_id=uuid4(),
        source_id=src_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.OHLCV,
        option_chain_available=True,
        supported_option_chain_cadences_sec=(60,),
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    adapter = LocalFileMarketDataAdapter(
        provider_name="CSV",
        capability_profile=profile,
        allowed_root=tmp_path,
        instrument_map={
            "NSE:OPTION:NIFTY:2026-12-31:24000:CE": uuid4(),
            "NSE:INDEX:NIFTY": uuid4(),
        },
        option_chain_path=csv_file,
    )
    with pytest.raises(ValueError, match="Unsupported option contract_type"):
        adapter.load_option_chain()


def test_l2_depth_snapshot_contract_negative_validations() -> None:
    """L2DepthSnapshotRecord must reject bad prices, quantities, ordering & depth mismatch."""
    src_id = uuid4()
    t0 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)
    sym = "NSE:FUTURE:NIFTY:2026-12-31"

    # Declared depth_levels != len(levels)
    with pytest.raises(ValidationError):
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0,
            canonical_symbol=sym,
            depth_levels=5,
            snapshot_cadence_ms=250,
            bid_prices=[24100.0, 24099.5],
            bid_qtys=[100, 100],
            ask_prices=[24100.5, 24101.0],
            ask_qtys=[100, 100],
            source_id=src_id,
        )

    # Non-descending bid_prices
    with pytest.raises(ValidationError):
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0,
            canonical_symbol=sym,
            depth_levels=2,
            snapshot_cadence_ms=250,
            bid_prices=[24099.5, 24100.0],
            bid_qtys=[100, 100],
            ask_prices=[24100.5, 24101.0],
            ask_qtys=[100, 100],
            source_id=src_id,
        )

    # Non-ascending ask_prices
    with pytest.raises(ValidationError):
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0,
            canonical_symbol=sym,
            depth_levels=2,
            snapshot_cadence_ms=250,
            bid_prices=[24100.0, 24099.5],
            bid_qtys=[100, 100],
            ask_prices=[24101.0, 24100.5],
            ask_qtys=[100, 100],
            source_id=src_id,
        )

    # Non-positive price
    with pytest.raises(ValidationError):
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0,
            canonical_symbol=sym,
            depth_levels=2,
            snapshot_cadence_ms=250,
            bid_prices=[24100.0, 0.0],
            bid_qtys=[100, 100],
            ask_prices=[24100.5, 24101.0],
            ask_qtys=[100, 100],
            source_id=src_id,
        )

    # Negative qty
    with pytest.raises(ValidationError):
        L2DepthSnapshotRecord(
            ts_exchange_utc=t0,
            canonical_symbol=sym,
            depth_levels=2,
            snapshot_cadence_ms=250,
            bid_prices=[24100.0, 24099.5],
            bid_qtys=[100, -5],
            ask_prices=[24100.5, 24101.0],
            ask_qtys=[100, 100],
            source_id=src_id,
        )
