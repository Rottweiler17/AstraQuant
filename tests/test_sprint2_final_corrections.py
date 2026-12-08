"""Regression tests for final Sprint 2 Principal Architect corrections."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import polars as pl
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import CapabilityError, ImmutableBatchConflictError
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    InstrumentModel,
    ProviderEntitlementModel,
)
from backend.app.domain import (
    AggressorClassification,
    AggressorInferenceMethod,
    CapabilityTier,
    DataCapabilityProfile,
    EntitlementVerificationStatus,
    FeatureCapability,
    OptionChainSnapshotRecord,
)
from backend.app.domain.market_data import (
    BBOQuoteRecord,
    DataQualityFlag,
    L3OrderEventRecord,
    TickTradeRecord,
)
from backend.app.ingestion import (
    IngestionPipeline,
    SyntheticMarketDataAdapter,
    build_synthetic_instruments,
    build_synthetic_l3_fixture,
    build_synthetic_ohlcv_fixture,
    record_stream_resynchronization,
    run_bbo_qa,
    run_l3_qa,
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

    repo_root = Path(__file__).resolve().parent.parent
    alembic_cfg = Config(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")
    return db_url, parquet_dir


# ---------------------------------------------------------------------------
# 1. Sequence-Gap Stream Isolation & Scoped Resynchronization
# ---------------------------------------------------------------------------


def test_l1_trade_gap_does_not_invalidate_l2_or_l3_books() -> None:
    """An L1 trade sequence gap must invalidate trade features without blocking L2/L3 books."""
    src_id = uuid4()
    l3_with_trade_gap = DataCapabilityProfile(
        profile_id=uuid4(),
        source_id=src_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L3,
        trade_data_available=True,
        bbo_quotes_available=True,
        aggressor_side_available=True,
        depth_levels=20,
        order_event_stream_available=True,
        historical_depth_available=True,
        historical_trade_available=True,
        has_sequence_gaps=True,
        unresolved_gap_streams=("tick_trades",),
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )

    for trade_feat in (
        FeatureCapability.FOOTPRINT,
        FeatureCapability.DELTA_CVD,
        FeatureCapability.TICK_EXACT_VOLUME_PROFILE,
        FeatureCapability.LARGE_TRADES,
        FeatureCapability.DEPTH_BACKED_ABSORPTION,
    ):
        with pytest.raises(CapabilityError):
            l3_with_trade_gap.require(trade_feat)

    # Unrelated L2 depth, BBO spread, and L3 MBO book features MUST remain supported.
    l3_with_trade_gap.require(FeatureCapability.SPREAD_QUOTE_MONITORING)
    l3_with_trade_gap.require(FeatureCapability.L2_ORDERBOOK_ANALYTICS)
    l3_with_trade_gap.require(FeatureCapability.SNAPSHOT_LIQUIDITY_HEATMAP)
    l3_with_trade_gap.require(FeatureCapability.L3_BOOK_RECONSTRUCTION)
    l3_with_trade_gap.require(FeatureCapability.L3_ORDER_EVENT_REPLAY)


def test_simultaneous_l1_and_l3_gaps_same_source_and_symbol_resolve_independently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simultaneous L1 trade and L3 MBO gaps isolate invalidation & resync per stream."""
    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "simultaneous_l1_l3_gaps")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)

    base_l3 = build_synthetic_l3_fixture()
    src_id = base_l3.capability_profile.source_id
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)

    gapped_trades = [
        TickTradeRecord(
            ts_exchange_utc=t0,
            exchange_seq_id=1,
            trade_id="TR-1",
            canonical_symbol=sym,
            price=24100.0,
            qty=75,
            aggressor_side=AggressorClassification.BUY,
            aggressor_is_inferred=False,
            classification_method=AggressorInferenceMethod.OBSERVED,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=15),
            exchange_seq_id=4,  # L1 trade sequence gap (2, 3 missing)
            trade_id="TR-4",
            canonical_symbol=sym,
            price=24100.5,
            qty=75,
            aggressor_side=AggressorClassification.SELL,
            aggressor_is_inferred=False,
            classification_method=AggressorInferenceMethod.OBSERVED,
            source_id=src_id,
        ),
    ]
    gapped_l3 = [
        L3OrderEventRecord(
            ts_exchange_utc=t0,
            sequence_number=10,
            canonical_symbol=sym,
            event_type="NEW",
            side="BUY",
            price=24100.0,
            qty=75,
            order_id="ORD-10",
            source_id=src_id,
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=20),
            sequence_number=15,  # L3 MBO sequence gap (11..14 missing)
            canonical_symbol=sym,
            event_type="TRADE",
            side="BUY",
            price=24100.5,
            qty=75,
            order_id="ORD-15",
            source_id=src_id,
        ),
    ]

    adapter = SyntheticMarketDataAdapter(
        provider_name=base_l3.provider_name,
        profile=base_l3.capability_profile,
        entitlement=base_l3.entitlement,
        trades=gapped_trades,
        l3_events=gapped_l3,
    )

    with Session(engine) as session:
        pipeline = IngestionPipeline(session=session, parquet_store=store)
        pipeline.register_source_and_entitlement(adapter=adapter, entitlement=base_l3.entitlement)
        pipeline.ingest_adapter(adapter=adapter, as_of_date=date(2026, 12, 8), batch_seed="dual")

    client = TestClient(create_app())

    # Both L1 trade & L3 MBO previews must fail closed while both gaps are OPEN.
    cap_both = client.get("/api/v1/data-capabilities").json()["sources"][0]
    assert cap_both["has_unresolved_sequence_gaps"] is True
    gap_streams = {
        (s["dataset_type"], s["canonical_symbol"])
        for s in cap_both["unresolved_sequence_gap_streams"]
    }
    assert gap_streams == {("tick_trades", sym), ("l3_orderbook_events", sym)}
    feat_both = {f["feature"]: f for f in cap_both["features"]}
    assert feat_both["FOOTPRINT"]["status"] == "UNAVAILABLE"
    assert feat_both["L3_BOOK_RECONSTRUCTION"]["status"] == "UNAVAILABLE"

    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "tick_trades"},
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "l3_orderbook_events"},
        ).status_code
        == 422
    )

    # Resync ONLY L3 MBO stream -> must NEVER resolve the L1 trade gap!
    with Session(engine) as session:
        resolved_l3 = record_stream_resynchronization(
            session,
            source_id=src_id,
            dataset_type=DatasetType.L3_ORDERBOOK_EVENTS,
            canonical_symbol=sym,
            resync_ts_utc=t0 + timedelta(seconds=1),
            resync_ref="L3-RESYNC-ONLY",
        )
        assert resolved_l3 == 1

    cap_after_l3 = client.get("/api/v1/data-capabilities").json()["sources"][0]
    assert cap_after_l3["has_unresolved_sequence_gaps"] is True
    assert cap_after_l3["unresolved_sequence_gap_streams"] == [
        {"dataset_type": "tick_trades", "canonical_symbol": sym}
    ]
    feat_after_l3 = {f["feature"]: f for f in cap_after_l3["features"]}
    assert feat_after_l3["L3_BOOK_RECONSTRUCTION"]["status"] == "AVAILABLE_OBSERVED"
    assert feat_after_l3["L3_ORDER_EVENT_REPLAY"]["status"] == "AVAILABLE_OBSERVED"
    assert feat_after_l3["FOOTPRINT"]["status"] == "UNAVAILABLE"
    assert feat_after_l3["DELTA_CVD"]["status"] == "UNAVAILABLE"

    # L3 preview works now, L1 tick_trades preview STILL fails closed with 422.
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "l3_orderbook_events"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "tick_trades"},
        ).status_code
        == 422
    )

    # Independently resync L1 trade stream -> restores trade features & preserves full audit trail.
    with Session(engine) as session:
        resolved_l1 = record_stream_resynchronization(
            session,
            source_id=src_id,
            dataset_type=DatasetType.TICK_TRADES,
            canonical_symbol=sym,
            resync_ts_utc=t0 + timedelta(seconds=2),
            resync_ref="L1-TRADE-RESYNC",
        )
        assert resolved_l1 == 1

        events = session.execute(select(DataQualityEventModel)).scalars().all()
        seq_gaps = {e.dataset_type: e for e in events if e.event_type == "SEQ_GAP"}
        resyncs = {e.dataset_type: e for e in events if e.event_type == "RESYNC_COMPLETED"}
        assert set(seq_gaps.keys()) == {"l3_orderbook_events", "tick_trades"}
        assert set(resyncs.keys()) == {"l3_orderbook_events", "tick_trades"}
        assert seq_gaps["l3_orderbook_events"].resync_ref == "L3-RESYNC-ONLY"
        assert seq_gaps["tick_trades"].resync_ref == "L1-TRADE-RESYNC"

    cap_final = client.get("/api/v1/data-capabilities").json()["sources"][0]
    assert cap_final["has_unresolved_sequence_gaps"] is False
    feat_final = {f["feature"]: f for f in cap_final["features"]}
    assert feat_final["FOOTPRINT"]["status"] == "AVAILABLE_OBSERVED"
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "tick_trades"},
        ).status_code
        == 200
    )
    engine.dispose()


# ---------------------------------------------------------------------------
# 2. Explicit Option-Chain Capability Enforcement
# ---------------------------------------------------------------------------


def test_option_chain_capability_not_inferred_from_tier_and_enforces_cadence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L3 tier must not imply option-chain availability; unsupported cadences/states fail closed."""
    l3_no_optchain = build_synthetic_l3_fixture().capability_profile
    assert l3_no_optchain.option_chain_available is False
    assert l3_no_optchain.supported_option_chain_cadences_sec == ()
    assert l3_no_optchain.supports(FeatureCapability.OPTION_CHAIN_SNAPSHOTS)[0] is False
    with pytest.raises(CapabilityError):
        l3_no_optchain.require_option_chain(cadence_sec=60)

    # Validation consistency checks
    with pytest.raises(ValueError, match="non-empty"):
        DataCapabilityProfile(
            profile_id=uuid4(),
            source_id=uuid4(),
            venue="NSE",
            segment="NFO",
            capability_tier=CapabilityTier.OHLCV,
            option_chain_available=True,
            supported_option_chain_cadences_sec=(),
            effective_from=date(2026, 1, 1),
            entitlement_status=EntitlementVerificationStatus.VERIFIED,
        )

    # Pipeline + read API enforcement
    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "optchain_explicit_cap")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)

    base_ohlcv = build_synthetic_ohlcv_fixture()
    src_id = base_ohlcv.capability_profile.source_id
    # Restrict profile to 60s and 300s only (NO 10s sub-minute!)
    restricted_profile = DataCapabilityProfile(
        profile_id=base_ohlcv.capability_profile.profile_id,
        source_id=src_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.OHLCV,
        option_chain_available=True,
        supported_option_chain_cadences_sec=(60, 300),
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    all_chain_rows = base_ohlcv.load_option_chain()
    rows_60s = [r for r in all_chain_rows if r.cadence_sec == 60]
    rows_10s = [r for r in all_chain_rows if r.cadence_sec == 10]

    bad_cadence_adapter = SyntheticMarketDataAdapter(
        provider_name=base_ohlcv.provider_name,
        profile=restricted_profile,
        entitlement=base_ohlcv.entitlement,
        option_chain=rows_10s,  # 10s not in (60, 300)
    )
    with pytest.raises(CapabilityError):
        bad_cadence_adapter.load_option_chain()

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
        pipeline.register_source_and_entitlement(
            adapter=SyntheticMarketDataAdapter(
                provider_name=base_ohlcv.provider_name,
                profile=restricted_profile,
                entitlement=base_ohlcv.entitlement,
            ),
            entitlement=base_ohlcv.entitlement,
        )
        # Bypass adapter load check via subclass to verify pipeline cadence enforcement
        class _BypassAdapter(SyntheticMarketDataAdapter):
            def load_option_chain(self) -> list[OptionChainSnapshotRecord]:
                return list(rows_10s)

        with pytest.raises(CapabilityError):
            pipeline.ingest_adapter(
                adapter=_BypassAdapter(
                    provider_name=base_ohlcv.provider_name,
                    profile=restricted_profile,
                    entitlement=base_ohlcv.entitlement,
                    option_chain=rows_10s,
                ),
                as_of_date=date(2026, 12, 8),
                batch_seed="bad_10s",
            )

        # Ingest supported 60s baseline cleanly
        pipeline.ingest_adapter(
            adapter=SyntheticMarketDataAdapter(
                provider_name=base_ohlcv.provider_name,
                profile=restricted_profile,
                entitlement=base_ohlcv.entitlement,
                option_chain=rows_60s,
            ),
            as_of_date=date(2026, 12, 8),
            batch_seed="ok_60s",
        )

    client = TestClient(create_app())
    # Capability coverage exposes explicit option-chain fields & cadences
    cov = client.get("/api/v1/data-capabilities").json()["sources"][0]
    assert cov["option_chain_available"] is True
    assert cov["supported_option_chain_cadences_sec"] == [60, 300]

    # Supported 60s succeeds, unsupported 10s fails closed (422)
    assert (
        client.get(
            "/api/v1/market-data/option-chain",
            params={"source_id": str(src_id), "cadence_sec": 60},
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/market-data/option-chain",
            params={"source_id": str(src_id), "cadence_sec": 10},
        ).status_code
        == 422
    )

    # Revoke capability verification while contractual approval stays APPROVED -> HTTP 422
    with Session(engine) as session:
        prof_row = session.execute(
            select(DataCapabilityProfileModel).where(
                DataCapabilityProfileModel.source_id == src_id
            )
        ).scalar_one()
        prof_row.entitlement_status = EntitlementVerificationStatus.REVOKED.value
        session.commit()

    revoked_resp = client.get(
        "/api/v1/market-data/option-chain",
        params={"source_id": str(src_id), "cadence_sec": 60},
    )
    assert revoked_resp.status_code == 422
    assert "REVOKED" in revoked_resp.json()["message"]

    assert (
        client.get(
            "/api/v1/market-data/option-chain",
            params={"source_id": str(src_id), "cadence_sec": 10},
        ).status_code
        == 422
    )

    # Restore VERIFIED for direct preview helper verification
    with pytest.raises(CapabilityError):
        DuckDBQueryEngine(store).query_dataset_preview(
            dataset_type=DatasetType.OPTION_CHAIN_SUBMINUTE,
            profile=l3_no_optchain,
        )
    with pytest.raises(CapabilityError):
        DuckDBQueryEngine(store).query_option_chain_subminute(
            cadence_sec=10, profile=restricted_profile
        )
    engine.dispose()


def test_option_chain_parquet_preview_enforces_cadence_verification_and_display(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Parquet preview filters/enforces supported option-chain cadences, verification & display."""
    from backend.app.ingestion import (
        build_synthetic_l1_bbo_only_fixture,
        build_synthetic_l1_trades_fixture,
        build_synthetic_l2_fixture,
        seed_synthetic_workspace,
    )

    db_url, parquet_dir = _setup_migrated_db(tmp_path, monkeypatch, "optchain_pq_preview")
    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)

    with Session(engine) as session:
        seed_synthetic_workspace(session=session, parquet_store=store)

    ohlcv_fx = build_synthetic_ohlcv_fixture()
    src_id = ohlcv_fx.capability_profile.source_id
    sample_10s = [r for r in ohlcv_fx.load_option_chain() if r.cadence_sec == 10][0]
    row_5s = OptionChainSnapshotRecord(
        instrument_id=sample_10s.instrument_id,
        underlying_id=sample_10s.underlying_id,
        canonical_symbol=sample_10s.canonical_symbol,
        source_id=src_id,
        cadence_sec=5,
        expiry_date=sample_10s.expiry_date,
        strike_price=sample_10s.strike_price,
        contract_type=sample_10s.contract_type,
        ts_exchange_utc=sample_10s.ts_exchange_utc,
        underlying_spot=sample_10s.underlying_spot,
        greeks_inferred=False,
        calculation_version="RAW_SNAPSHOT_ONLY",
    )
    # Historical 5s records exist on disk alongside seeded 10s records
    store.write_option_chain_subminute(
        records=[row_5s], venue="NSE", base_symbol="NIFTY", batch_id=uuid4()
    )

    client = TestClient(create_app())

    # 1. Profile supports 10s and 60s -> only those cadences allowed; 5s & 300s rejected
    with Session(engine) as session:
        prof = session.execute(
            select(DataCapabilityProfileModel).where(
                DataCapabilityProfileModel.source_id == src_id
            )
        ).scalar_one()
        prof.supported_option_chain_cadences_sec = [10, 60]
        session.commit()

    unfiltered = client.get(
        f"/api/v1/market-data/datasets/{src_id}/preview",
        params={"dataset_type": "option_chain_subminute"},
    )
    assert unfiltered.status_code == 200
    assert unfiltered.json()["row_count"] == 8
    assert {r["cadence_sec"] for r in unfiltered.json()["rows"]} == {10}

    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "option_chain_subminute", "cadence_sec": 10},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "option_chain_subminute", "cadence_sec": 60},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "option_chain_subminute", "cadence_sec": 5},
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "option_chain_subminute", "cadence_sec": 300},
        ).status_code
        == 422
    )

    # Existing OHLCV, L1, L2, and L3 previews/reads continue working
    assert client.get("/api/v1/market-data/ohlcv").status_code == 200
    bbo_id = build_synthetic_l1_bbo_only_fixture().capability_profile.source_id
    l1t_id = build_synthetic_l1_trades_fixture().capability_profile.source_id
    l2_id = build_synthetic_l2_fixture().capability_profile.source_id
    l3_id = build_synthetic_l3_fixture().capability_profile.source_id
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{bbo_id}/preview",
            params={"dataset_type": "bbo_quotes"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{l1t_id}/preview",
            params={"dataset_type": "tick_trades"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{l2_id}/preview",
            params={"dataset_type": "l2_orderbook_snapshots"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/market-data/datasets/{l3_id}/preview",
            params={"dataset_type": "l3_orderbook_events"},
        ).status_code
        == 200
    )

    # 2. Profile supports 60s and 300s -> stored 10s records MUST NOT be returned
    with Session(engine) as session:
        prof = session.execute(
            select(DataCapabilityProfileModel).where(
                DataCapabilityProfileModel.source_id == src_id
            )
        ).scalar_one()
        prof.supported_option_chain_cadences_sec = [60, 300]
        session.commit()

    filtered_empty = client.get(
        f"/api/v1/market-data/datasets/{src_id}/preview",
        params={"dataset_type": "option_chain_subminute"},
    )
    assert filtered_empty.status_code == 200
    assert filtered_empty.json()["row_count"] == 0
    assert filtered_empty.json()["rows"] == []

    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "option_chain_subminute", "cadence_sec": 10},
        ).status_code
        == 422
    )
    # Dedicated /option-chain endpoint remains enforced
    assert (
        client.get(
            "/api/v1/market-data/option-chain",
            params={"source_id": str(src_id), "cadence_sec": 60},
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/market-data/option-chain",
            params={"source_id": str(src_id), "cadence_sec": 10},
        ).status_code
        == 422
    )

    # 3. Disabled or REVOKED option-chain capability rejects preview
    with Session(engine) as session:
        prof = session.execute(
            select(DataCapabilityProfileModel).where(
                DataCapabilityProfileModel.source_id == src_id
            )
        ).scalar_one()
        prof.option_chain_available = False
        prof.supported_option_chain_cadences_sec = []
        session.commit()

    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "option_chain_subminute"},
        ).status_code
        == 422
    )

    with Session(engine) as session:
        prof = session.execute(
            select(DataCapabilityProfileModel).where(
                DataCapabilityProfileModel.source_id == src_id
            )
        ).scalar_one()
        prof.option_chain_available = True
        prof.supported_option_chain_cadences_sec = [10, 60, 300]
        prof.entitlement_status = EntitlementVerificationStatus.REVOKED.value
        session.commit()

    assert (
        client.get(
            f"/api/v1/market-data/datasets/{src_id}/preview",
            params={"dataset_type": "option_chain_subminute", "cadence_sec": 10},
        ).status_code
        == 422
    )

    # 4. Display entitlement denial rejects preview even when capability is restored
    with Session(engine) as session:
        prof = session.execute(
            select(DataCapabilityProfileModel).where(
                DataCapabilityProfileModel.source_id == src_id
            )
        ).scalar_one()
        prof.entitlement_status = EntitlementVerificationStatus.VERIFIED.value
        prof.option_chain_available = True
        prof.supported_option_chain_cadences_sec = [10, 60, 300]
        ent = session.execute(
            select(ProviderEntitlementModel).where(ProviderEntitlementModel.source_id == src_id)
        ).scalar_one()
        ent.permitted_display = False
        session.commit()

    denied = client.get(
        f"/api/v1/market-data/datasets/{src_id}/preview",
        params={"dataset_type": "option_chain_subminute", "cadence_sec": 10},
    )
    assert denied.status_code == 422
    assert denied.json()["error"] == "ENTITLEMENT_DISPLAY_PROHIBITED"
    engine.dispose()


# ---------------------------------------------------------------------------
# 3. Preserve Authoritative Exchange Event Ordering
# ---------------------------------------------------------------------------


def test_l3_and_sequenced_trades_preserve_exchange_sequence_over_timestamps(
    tmp_path: Path,
) -> None:
    """When sequence and timestamps disagree, sequence order wins in Parquet & DuckDB."""
    store = ParquetArchiveStore(tmp_path / "parquet")
    src_id = uuid4()
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    t0 = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)

    # Sequence 1..4 with non-monotonic exchange timestamps (seq 2 < seq 1; seq 4 < seq 3)
    l3_events = [
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=30),
            ts_receipt_utc=t0 + timedelta(milliseconds=35),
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
            ts_exchange_utc=t0 + timedelta(milliseconds=10),  # TS regression vs seq 1
            ts_receipt_utc=t0 + timedelta(milliseconds=36),
            sequence_number=2,
            canonical_symbol=sym,
            event_type="MODIFY",
            side="BUY",
            price=24100.25,
            qty=75,
            order_id="O1",
            source_id=src_id,
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=40),
            ts_receipt_utc=t0 + timedelta(milliseconds=45),
            sequence_number=3,
            canonical_symbol=sym,
            event_type="NEW",
            side="SELL",
            price=24100.5,
            qty=75,
            order_id="O2",
            source_id=src_id,
        ),
        L3OrderEventRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=20),  # TS regression vs seq 3
            ts_receipt_utc=t0 + timedelta(milliseconds=46),
            sequence_number=4,
            canonical_symbol=sym,
            event_type="TRADE",
            side="SELL",
            price=24100.5,
            qty=75,
            order_id="O2",
            source_id=src_id,
        ),
    ]
    l3_qa = run_l3_qa(l3_events, src_id)
    assert l3_qa.out_of_order_count == 2
    assert l3_qa.per_record_flags == [
        0,
        int(DataQualityFlag.OUT_OF_ORDER),
        0,
        int(DataQualityFlag.OUT_OF_ORDER),
    ]

    l3_batch = uuid4()
    l3_write = store.write_l3_events(
        records=l3_events,
        venue="NSE",
        base_symbol="NIFTY",
        batch_id=l3_batch,
        record_flags=l3_qa.per_record_flags,
    )
    pq_l3 = pl.read_parquet(store.resolve_safe_path(l3_write.files[0].relative_path))
    assert pq_l3["sequence_number"].to_list() == [1, 2, 3, 4]

    l3_profile = DataCapabilityProfile(
        profile_id=uuid4(),
        source_id=src_id,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L3,
        trade_data_available=True,
        bbo_quotes_available=True,
        aggressor_side_available=True,
        depth_levels=20,
        order_event_stream_available=True,
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    duck = DuckDBQueryEngine(store)
    preview_l3 = duck.query_dataset_preview(
        dataset_type=DatasetType.L3_ORDERBOOK_EVENTS,
        profile=l3_profile,
        source_id=src_id,
    )
    assert [r["sequence_number"] for r in preview_l3] == [1, 2, 3, 4]

    # Same verification for sequenced L1 trades
    trades = [
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=50),
            ts_receipt_utc=t0 + timedelta(milliseconds=55),
            exchange_seq_id=101,
            trade_id="T101",
            canonical_symbol=sym,
            price=24100.0,
            qty=75,
            aggressor_side=AggressorClassification.BUY,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=10),  # TS regression vs seq 101
            ts_receipt_utc=t0 + timedelta(milliseconds=56),
            exchange_seq_id=102,
            trade_id="T102",
            canonical_symbol=sym,
            price=24100.5,
            qty=75,
            aggressor_side=AggressorClassification.SELL,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            source_id=src_id,
        ),
        TickTradeRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=20),
            ts_receipt_utc=t0 + timedelta(milliseconds=60),
            exchange_seq_id=103,
            trade_id="T103",
            canonical_symbol=sym,
            price=24100.25,
            qty=75,
            aggressor_side=AggressorClassification.UNKNOWN,
            aggressor_is_inferred=True,
            classification_method=AggressorInferenceMethod.INFERRED_QUOTE_RULE,
            source_id=src_id,
        ),
    ]
    tr_qa = run_trade_qa(trades, src_id)
    assert tr_qa.out_of_order_count == 2
    assert tr_qa.per_record_flags == [
        0,
        int(DataQualityFlag.OUT_OF_ORDER),
        int(DataQualityFlag.OUT_OF_ORDER),
    ]
    tr_write = store.write_tick_trades(
        records=trades,
        venue="NSE",
        base_symbol="NIFTY",
        batch_id=uuid4(),
        record_flags=tr_qa.per_record_flags,
    )
    pq_tr = pl.read_parquet(store.resolve_safe_path(tr_write.files[0].relative_path))
    assert pq_tr["exchange_seq_id"].to_list() == [101, 102, 103]
    preview_tr = duck.query_dataset_preview(
        dataset_type=DatasetType.TICK_TRADES,
        profile=l3_profile,
        source_id=src_id,
    )
    assert [r["exchange_seq_id"] for r in preview_tr] == [101, 102, 103]

    # Deterministic retry for unsequenced dataset (BBO quotes)
    bbo = [
        BBOQuoteRecord(
            ts_exchange_utc=t0 + timedelta(milliseconds=i * 10),
            canonical_symbol=sym,
            bid_px=24100.0,
            bid_qty=75,
            ask_px=24100.5,
            ask_qty=75,
            source_id=src_id,
        )
        for i in range(3)
    ]
    bbo_qa = run_bbo_qa(bbo, src_id)
    bbo_id = uuid4()
    w1 = store.write_bbo_quotes(
        records=bbo,
        venue="NSE",
        base_symbol="NIFTY",
        batch_id=bbo_id,
        record_flags=bbo_qa.per_record_flags,
    )
    w2 = store.write_bbo_quotes(
        records=bbo,
        venue="NSE",
        base_symbol="NIFTY",
        batch_id=bbo_id,
        record_flags=bbo_qa.per_record_flags,
    )
    assert w1.aggregate_sha256 == w2.aggregate_sha256


# ---------------------------------------------------------------------------
# 4. Atomic Multi-Date Parquet Batches
# ---------------------------------------------------------------------------


def test_multidate_parquet_conflict_in_later_partition_leaves_zero_partial_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deliberate conflict in Day 2 prevents Day 1 promotion and leaves zero staging files."""
    parquet_root = tmp_path / "atomic_parquet"
    store = ParquetArchiveStore(parquet_root)
    src_id = uuid4()
    sym = "NSE:FUTURE:NIFTY:2026-12-31"
    batch_id = uuid4()

    day1_rec = BBOQuoteRecord(
        ts_exchange_utc=datetime(2026, 12, 7, 4, 0, tzinfo=UTC),
        canonical_symbol=sym,
        bid_px=24100.0,
        bid_qty=75,
        ask_px=24100.5,
        ask_qty=75,
        source_id=src_id,
    )
    day2_orig = BBOQuoteRecord(
        ts_exchange_utc=datetime(2026, 12, 8, 4, 0, tzinfo=UTC),
        canonical_symbol=sym,
        bid_px=24200.0,
        bid_qty=75,
        ask_px=24200.5,
        ask_qty=75,
        source_id=src_id,
    )
    day2_conflicting = BBOQuoteRecord(
        ts_exchange_utc=datetime(2026, 12, 8, 4, 0, tzinfo=UTC),
        canonical_symbol=sym,
        bid_px=24999.0,  # Conflicting content under same batch_id!
        bid_qty=75,
        ask_px=24999.5,
        ask_qty=75,
        source_id=src_id,
    )

    # Pre-seed Day 2 ONLY with batch_id
    seeded = store.write_bbo_quotes(
        records=[day2_orig], venue="NSE", base_symbol="NIFTY", batch_id=batch_id
    )
    day2_path = store.resolve_safe_path(seeded.files[0].relative_path)
    orig_day2_bytes = day2_path.read_bytes()

    # Attempt multi-date write spanning Day 1 (brand new) + Day 2 (deliberate conflict)
    with pytest.raises(ImmutableBatchConflictError):
        store.write_bbo_quotes(
            records=[day1_rec, day2_conflicting],
            venue="NSE",
            base_symbol="NIFTY",
            batch_id=batch_id,
        )

    # Day 1 must NOT exist, Day 2 stays byte-identical, and ZERO staging files remain.
    day1_dir = store.partition_dir(
        DatasetType.BBO_QUOTES, "NSE", "NIFTY", datetime(2026, 12, 7, tzinfo=UTC)
    )
    assert not any(day1_dir.rglob("*.parquet")) if day1_dir.exists() else True
    assert day2_path.read_bytes() == orig_day2_bytes
    assert list(parquet_root.rglob(".staging-*")) == []

    # Also test simulated promotion OSError on 2nd partition -> Day 1 promotion is rolled back!
    rollback_batch = uuid4()
    orig_replace = Path.replace
    calls = 0

    def _fail_second_replace(self_path: Path, target: Path) -> Path:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("Simulated I/O error on second partition promote")
        return orig_replace(self_path, target)

    monkeypatch.setattr(Path, "replace", _fail_second_replace)
    with pytest.raises(OSError, match="Simulated I/O error"):
        store.write_bbo_quotes(
            records=[
                BBOQuoteRecord(
                    ts_exchange_utc=datetime(2026, 12, 9, 4, 0, tzinfo=UTC),
                    canonical_symbol=sym,
                    bid_px=24300.0,
                    bid_qty=75,
                    ask_px=24300.5,
                    ask_qty=75,
                    source_id=src_id,
                ),
                BBOQuoteRecord(
                    ts_exchange_utc=datetime(2026, 12, 10, 4, 0, tzinfo=UTC),
                    canonical_symbol=sym,
                    bid_px=24400.0,
                    bid_qty=75,
                    ask_px=24400.5,
                    ask_qty=75,
                    source_id=src_id,
                ),
            ],
            venue="NSE",
            base_symbol="NIFTY",
            batch_id=rollback_batch,
        )

    monkeypatch.undo()
    # Neither 2026-12-09 nor 2026-12-10 partition files nor staging files may remain.
    assert [p for p in parquet_root.rglob("*.parquet") if str(rollback_batch) in p.name] == []
    assert list(parquet_root.rglob(".staging-*")) == []

    # Verify fresh multi-date write + identical retry idempotency works cleanly.
    ok_batch = uuid4()
    multi = [
        BBOQuoteRecord(
            ts_exchange_utc=datetime(2026, 12, 9, 4, 0, tzinfo=UTC),
            canonical_symbol=sym,
            bid_px=24300.0,
            bid_qty=75,
            ask_px=24300.5,
            ask_qty=75,
            source_id=src_id,
        ),
        BBOQuoteRecord(
            ts_exchange_utc=datetime(2026, 12, 10, 4, 0, tzinfo=UTC),
            canonical_symbol=sym,
            bid_px=24400.0,
            bid_qty=75,
            ask_px=24400.5,
            ask_qty=75,
            source_id=src_id,
        ),
    ]
    r1 = store.write_bbo_quotes(records=multi, venue="NSE", base_symbol="NIFTY", batch_id=ok_batch)
    r2 = store.write_bbo_quotes(records=multi, venue="NSE", base_symbol="NIFTY", batch_id=ok_batch)
    assert len(r1.files) == 2
    assert r1.aggregate_sha256 == r2.aggregate_sha256
    assert r1.files == r2.files
