"""Tests for partitioned Parquet storage, DuckDB queries, and deterministic ingestion."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError
from backend.app.db.models import IngestionBatchModel, OhlcvBarModel, OptionChainSnapshotModel
from backend.app.ingestion import (
    build_synthetic_l1_bbo_only_fixture,
    build_synthetic_l1_trades_fixture,
    build_synthetic_l2_fixture,
    build_synthetic_l3_fixture,
    seed_synthetic_workspace,
)
from backend.app.storage import DatasetType, DuckDBQueryEngine, ParquetArchiveStore


def _migrate_clean_sqlite(db_path: Path) -> str:
    db_url = f"sqlite:///{db_path}"
    repo_root = Path(__file__).resolve().parent.parent
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    return db_url


def test_parquet_store_blocks_path_traversal(tmp_path: Path) -> None:
    """ParquetArchiveStore must reject paths escaping root_dir."""
    store = ParquetArchiveStore(tmp_path / "parquet")
    with pytest.raises(ValueError, match="Path traversal"):
        store.resolve_safe_path("..", "escape.parquet")


def test_deterministic_seed_and_parquet_duckdb_roundtrip(tmp_path: Path) -> None:
    """Verify full DB + Parquet ingestion, idempotency, DuckDB queries, and capability gates."""
    db_url = _migrate_clean_sqlite(tmp_path / "sprint2_roundtrip.db")
    engine = create_engine(db_url)
    parquet_root = tmp_path / "parquet"
    store = ParquetArchiveStore(parquet_root)

    with Session(engine) as session:
        first_run = seed_synthetic_workspace(session=session, parquet_store=store)
        second_run = seed_synthetic_workspace(session=session, parquet_store=store)
        assert len(first_run) > 0
        assert len(second_run) == len(first_run)

        batches = session.execute(select(IngestionBatchModel)).scalars().all()
        ohlcv_count = len(session.execute(select(OhlcvBarModel)).scalars().all())
        chain_ts = session.execute(select(OptionChainSnapshotModel)).scalars().all()
        assert len(batches) == len(first_run)
        assert ohlcv_count == 5
        assert {r.cadence_sec for r in chain_ts} == {60, 300}

        duck = DuckDBQueryEngine(store, session=session)
        summaries = {s["dataset_type"]: s for s in duck.summarize_all_datasets()}
        assert summaries["tick_trades"]["row_count"] == 5
        assert summaries["bbo_quotes"]["row_count"] == 7
        assert summaries["l2_orderbook_snapshots"]["row_count"] == 4
        assert summaries["l3_orderbook_events"]["row_count"] == 4
        assert summaries["option_chain_subminute"]["row_count"] == 8

        # Query sub-minute option chain via DuckDB
        submin = duck.query_option_chain_subminute(cadence_sec=10)
        assert len(submin) == 8

        # Verify tick provenance summary preserves BUY, SELL, UNKNOWN, observed vs inferred
        l1_trades = build_synthetic_l1_trades_fixture()
        prov = duck.summarize_tick_provenance(
            profile=l1_trades.capability_profile,
            source_id=l1_trades.capability_profile.source_id,
        )
        assert prov == {
            "total": 3,
            "buy": 1,
            "sell": 1,
            "unknown": 1,
            "observed": 0,
            "inferred": 3,
        }

        # Verify fail-closed capability enforcement on DuckDB queries
        bbo_only = build_synthetic_l1_bbo_only_fixture()
        with pytest.raises(CapabilityError):
            duck.query_dataset_preview(
                dataset_type=DatasetType.TICK_TRADES,
                profile=bbo_only.capability_profile,
            )

        l2_fx = build_synthetic_l2_fixture()
        with pytest.raises(CapabilityError):
            duck.query_dataset_preview(
                dataset_type=DatasetType.L3_ORDERBOOK_EVENTS,
                profile=l2_fx.capability_profile,
            )

        l3_fx = build_synthetic_l3_fixture()
        l3_rows = duck.query_dataset_preview(
            dataset_type=DatasetType.L3_ORDERBOOK_EVENTS,
            profile=l3_fx.capability_profile,
            source_id=l3_fx.capability_profile.source_id,
        )
        assert len(l3_rows) == 4
    engine.dispose()
