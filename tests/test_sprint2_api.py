"""Integration tests for Sprint 2 read-only API endpoints."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.session import get_engine, get_session_factory
from backend.app.ingestion import (
    build_synthetic_l1_bbo_only_fixture,
    build_synthetic_l2_fixture,
    seed_synthetic_workspace,
)
from backend.app.main import create_app
from backend.app.storage import ParquetArchiveStore


@pytest.fixture()
def seeded_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    """Create a TestClient backed by a freshly migrated & synthetically seeded database."""
    db_file = tmp_path / "api_sprint2.db"
    parquet_dir = tmp_path / "parquet"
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

    engine = create_engine(db_url)
    store = ParquetArchiveStore(parquet_dir)
    with Session(engine) as session:
        seed_synthetic_workspace(session=session, parquet_store=store)
    engine.dispose()

    return TestClient(create_app())


def test_data_health_and_capability_endpoints(seeded_client: TestClient) -> None:
    """Verify /data-health and /data-capabilities return real DB + DuckDB + synthetic flags."""
    health_resp = seeded_client.get("/api/v1/data-health")
    assert health_resp.status_code == 200
    health_body = health_resp.json()
    assert health_body["status"] == "ok"
    assert health_body["contains_synthetic_data"] is True
    assert health_body["total_batches"] >= 7
    assert all(b["is_synthetic"] is True for b in health_body["batches"])
    assert len(health_body["parquet_datasets"]) == 5

    cap_resp = seeded_client.get("/api/v1/data-capabilities")
    assert cap_resp.status_code == 200
    sources = {s["provider_name"]: s for s in cap_resp.json()["sources"]}
    assert set(sources.keys()) == {
        "SYNTHETIC_OHLCV_FIXTURE",
        "SYNTHETIC_L1_BBO_FIXTURE",
        "SYNTHETIC_L1_TRADES_FIXTURE",
        "SYNTHETIC_L2_MBP_FIXTURE",
        "SYNTHETIC_L3_MBO_FIXTURE",
    }

    bbo_features = {f["feature"]: f for f in sources["SYNTHETIC_L1_BBO_FIXTURE"]["features"]}
    assert bbo_features["SPREAD_QUOTE_MONITORING"]["status"] == "AVAILABLE_OBSERVED"
    assert bbo_features["FOOTPRINT"]["status"] == "UNAVAILABLE"

    l1_trades_features = {
        f["feature"]: f for f in sources["SYNTHETIC_L1_TRADES_FIXTURE"]["features"]
    }
    assert l1_trades_features["FOOTPRINT"]["status"] == "AVAILABLE_INFERRED"
    assert l1_trades_features["L2_ORDERBOOK_ANALYTICS"]["status"] == "UNAVAILABLE"


def test_instruments_and_market_data_endpoints(seeded_client: TestClient) -> None:
    """Verify /instruments, /ohlcv, /option-chain, and capability-gated preview endpoints."""
    inst_resp = seeded_client.get("/api/v1/instruments", params={"base_symbol": "NIFTY"})
    assert inst_resp.status_code == 200
    inst_body = inst_resp.json()
    assert len(inst_body["instruments"]) == 4
    assert all(i["is_synthetic"] is True for i in inst_body["instruments"])
    assert len(inst_body["lot_size_history"]) == 2
    assert len(inst_body["exchange_sessions"]) == 1

    ohlcv_resp = seeded_client.get("/api/v1/market-data/ohlcv", params={"timeframe": "1m"})
    assert ohlcv_resp.status_code == 200
    assert len(ohlcv_resp.json()) == 5

    # Baseline 1m option chain (TimescaleDB) + 10s sub-minute (Parquet/DuckDB)
    chain_1m = seeded_client.get("/api/v1/market-data/option-chain", params={"cadence_sec": 60})
    assert chain_1m.status_code == 200
    assert len(chain_1m.json()) == 6
    assert all(row["storage_backend"] == "TIMESCALEDB" for row in chain_1m.json())

    chain_10s = seeded_client.get("/api/v1/market-data/option-chain", params={"cadence_sec": 10})
    assert chain_10s.status_code == 200
    assert len(chain_10s.json()) == 8
    assert all(row["storage_backend"] == "PARQUET" for row in chain_10s.json())

    # Fail-closed 422 checks on Parquet preview endpoint
    bbo_src = str(build_synthetic_l1_bbo_only_fixture().capability_profile.source_id)
    bad_trade_preview = seeded_client.get(
        f"/api/v1/market-data/datasets/{bbo_src}/preview",
        params={"dataset_type": "tick_trades"},
    )
    assert bad_trade_preview.status_code == 422
    assert bad_trade_preview.json()["status"] == "UNAVAILABLE"

    l2_src = str(build_synthetic_l2_fixture().capability_profile.source_id)
    bad_l3_preview = seeded_client.get(
        f"/api/v1/market-data/datasets/{l2_src}/preview",
        params={"dataset_type": "l3_orderbook_events"},
    )
    assert bad_l3_preview.status_code == 422

    ok_l2_preview = seeded_client.get(
        f"/api/v1/market-data/datasets/{l2_src}/preview",
        params={"dataset_type": "l2_orderbook_snapshots"},
    )
    assert ok_l2_preview.status_code == 200
    assert ok_l2_preview.json()["row_count"] == 4
