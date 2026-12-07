"""Database connectivity, schema constraint, and Alembic migration tests."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.session import check_database_health

_EXPECTED_SPRINT1_TABLES = {
    "instruments",
    "instrument_snapshots",
    "derivatives_contracts",
    "lot_size_history",
    "exchange_sessions",
    "data_sources",
    "data_capability_profiles",
    "provider_entitlements",
    "ingestion_batches",
    "data_quality_events",
    "virtual_portfolios",
    "system_events",
    "ohlcv_bars",
    "option_chain_snapshots",
}


def test_alembic_upgrade_downgrade_roundtrip_on_clean_database(tmp_path: Path) -> None:
    """Run Alembic upgrade -> downgrade -> upgrade on a clean database."""
    db_file = tmp_path / "alembic_smoke.db"
    db_url = f"sqlite:///{db_file}"
    repo_root = Path(__file__).resolve().parent.parent

    alembic_cfg = Config(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(alembic_cfg, "head")

    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    assert _EXPECTED_SPRINT1_TABLES.issubset(tables)

    health = check_database_health(engine=engine)
    assert health["status"] == "ok"

    # Verify DB-level CHECK constraint enforces execution_mode = 'VIRTUAL_ONLY'
    with Session(engine) as session:
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO virtual_portfolios "
                    "(portfolio_id, name, base_currency, initial_capital, "
                    "execution_mode, created_at_utc) "
                    "VALUES ('00000000-0000-0000-0000-000000000001', 'bad', 'INR', "
                    ":cap, 'LIVE', CURRENT_TIMESTAMP)"
                ),
                {"cap": 100000.00},
            )
            session.commit()
        session.rollback()

    engine.dispose()

    command.downgrade(alembic_cfg, "base")
    engine_after_down = create_engine(db_url)
    assert _EXPECTED_SPRINT1_TABLES.isdisjoint(set(inspect(engine_after_down).get_table_names()))
    engine_after_down.dispose()

    command.upgrade(alembic_cfg, "head")


def test_initial_migration_enables_timescaledb_on_postgresql() -> None:
    """Confirm the initial migration contains the PostgreSQL TimescaleDB extension setup."""
    migration_file = (
        Path(__file__).resolve().parent.parent
        / "backend/app/db/migrations/versions/20261207_0001_initial_sprint1_foundation.py"
    )
    content = migration_file.read_text(encoding="utf-8")
    assert "CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE" in content
