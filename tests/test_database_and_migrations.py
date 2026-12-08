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


def test_migration_0009_monthly_tick_default_backfill_constraint_and_downgrade(
    tmp_path: Path,
) -> None:
    """Verify forward-only migration 0009 default, blank-ref downgrade, constraint & downgrade."""
    db_file = tmp_path / "alembic_tick_0009.db"
    db_url = f"sqlite:///{db_file}"
    repo_root = Path(__file__).resolve().parent.parent

    alembic_cfg = Config(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # Start at 20261208_0008 (prior migration where verification_status defaulted to VERIFIED)
    command.upgrade(alembic_cfg, "20261208_0008")
    eng_0008 = create_engine(db_url)
    with Session(eng_0008) as session:
        # 1. Existing record with blank source_reference & VERIFIED under legacy 0008
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) "
                "VALUES ('NSE', 'NIFTY', 2025, 11, '2025-10-31', 24200, 0.10, "
                "'NSE/FAOP/67135', 'NSE_INDEX_CLOSE', '', 'VERIFIED')"
            )
        )
        # 2. Existing explicitly VERIFIED record with valid traceable source_reference
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) "
                "VALUES ('NSE', 'NIFTY', 2025, 12, '2025-11-28', 24500, 0.10, "
                "'NSE/FAOP/67135', 'NSE_INDEX_CLOSE', 'NSE_CM_CLS_20251128', 'VERIFIED')"
            )
        )
        # 3. Existing UNVERIFIED record with valid traceable source_reference (must NOT promote)
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) "
                "VALUES ('NSE', 'BANKNIFTY', 2025, 12, '2025-11-28', 51500, 0.20, "
                "'NSE/FAOP/67135', 'SYNTH_FEED', 'SYNTH_REF_20251128', 'UNVERIFIED')"
            )
        )
        session.commit()
    eng_0008.dispose()

    # Apply forward-only 20261208_0009
    command.upgrade(alembic_cfg, "head")
    eng_head = create_engine(db_url)
    with Session(eng_head) as session:
        rows = {
            (r[0], r[1], r[2]): r[3]
            for r in session.execute(
                text(
                    "SELECT base_symbol, applicable_year, applicable_month, verification_status "
                    "FROM monthly_index_tick_determinations"
                )
            ).all()
        }
        # Blank source_reference downgraded to UNVERIFIED
        assert rows[("NIFTY", 2025, 11)] == "UNVERIFIED"
        # Explicit VERIFIED with valid source_reference preserved
        assert rows[("NIFTY", 2025, 12)] == "VERIFIED"
        # Existing UNVERIFIED with valid source_reference NOT promoted
        assert rows[("BANKNIFTY", 2025, 12)] == "UNVERIFIED"

        # DB insertion without explicit verification_status MUST default to UNVERIFIED
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference) "
                "VALUES ('NSE', 'NIFTY', 2026, 1, '2025-12-31', 26100, 0.10, "
                "'NSE/FAOP/67135', 'NSE_INDEX_CLOSE', 'NSE_CM_CLS_20251231')"
            )
        )
        session.commit()
        inserted_status = session.execute(
            text(
                "SELECT verification_status FROM monthly_index_tick_determinations "
                "WHERE base_symbol = 'NIFTY' AND applicable_year = 2026 AND applicable_month = 1"
            )
        ).scalar_one()
        assert inserted_status == "UNVERIFIED"

        # DB-level CHECK constraint rejects VERIFIED row with blank source_reference
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO monthly_index_tick_determinations "
                    "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                    "underlying_close_level, determined_tick_size, source_circular_ref, "
                    "observation_source, source_reference, verification_status) "
                    "VALUES ('NSE', 'NIFTY', 2026, 2, '2026-01-30', 26200, 0.10, "
                    "'NSE/FAOP/67135', 'NSE_INDEX_CLOSE', '   ', 'VERIFIED')"
                )
            )
            session.commit()
        session.rollback()
    eng_head.dispose()

    # Safe downgrade restores pre-0009 schema cleanly while preserving existing rows intact
    command.downgrade(alembic_cfg, "20261208_0008")
    eng_down = create_engine(db_url)
    with Session(eng_down) as session:
        count = session.execute(
            text("SELECT COUNT(*) FROM monthly_index_tick_determinations")
        ).scalar_one()
        assert count == 4
        # Data integrity preserved (downgraded row stays UNVERIFIED)
        downgraded_status = session.execute(
            text(
                "SELECT verification_status FROM monthly_index_tick_determinations "
                "WHERE base_symbol = 'NIFTY' AND applicable_year = 2025 AND applicable_month = 11"
            )
        ).scalar_one()
        assert downgraded_status == "UNVERIFIED"
    eng_down.dispose()

    # Re-upgrade cleanly back to head
    command.upgrade(alembic_cfg, "head")


def test_migration_0010_sentinel_backfill_and_provenance_check_constraints(
    tmp_path: Path,
) -> None:
    """Verify forward-only migration 0010 backfills sentinel observation_source & enforces CHECK."""
    db_file = tmp_path / "alembic_tick_0010.db"
    db_url = f"sqlite:///{db_file}"
    repo_root = Path(__file__).resolve().parent.parent

    alembic_cfg = Config(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # At 20261208_0009, observation_source sentinel values like 'UNKNOWN'/'N/A'/'NONE' could still
    # exist on VERIFIED rows (when source_reference was non-sentinel).
    command.upgrade(alembic_cfg, "20261208_0009")
    eng_0009 = create_engine(db_url)
    with Session(eng_0009) as session:
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) VALUES "
                "('NSE', 'NIFTY', 2025, 10, '2025-09-30', 24000, 0.10, 'NSE/FAOP/67135', "
                "'UNKNOWN', 'NSE_REF_1', 'VERIFIED'), "
                "('NSE', 'NIFTY', 2025, 11, '2025-10-31', 24200, 0.10, 'NSE/FAOP/67135', "
                "'n/a', 'NSE_REF_2', 'VERIFIED'), "
                "('NSE', 'NIFTY', 2025, 12, '2025-11-28', 24500, 0.10, 'NSE/FAOP/67135', "
                "'NONE', 'NSE_REF_3', 'VERIFIED'), "
                "('NSE', 'BANKNIFTY', 2025, 11, '2025-10-31', 51200, 0.20, 'NSE/FAOP/67135', "
                "'NSE_INDEX_CLOSE', 'NSE_BN_REF', 'VERIFIED'), "
                "('NSE', 'BANKNIFTY', 2025, 12, '2025-11-28', 51500, 0.20, 'NSE/FAOP/67135', "
                "'NSE_INDEX_CLOSE', 'NSE_BN_UNVER', 'UNVERIFIED')"
            )
        )
        session.commit()
    eng_0009.dispose()

    # Apply forward-only 20261208_0010
    command.upgrade(alembic_cfg, "head")
    eng_head = create_engine(db_url)
    with Session(eng_head) as session:
        rows = {
            (r[0], r[1], r[2]): r[3]
            for r in session.execute(
                text(
                    "SELECT base_symbol, applicable_year, applicable_month, verification_status "
                    "FROM monthly_index_tick_determinations"
                )
            ).all()
        }
        # Sentinel observation_source rows downgraded to UNVERIFIED
        assert rows[("NIFTY", 2025, 10)] == "UNVERIFIED"
        assert rows[("NIFTY", 2025, 11)] == "UNVERIFIED"
        assert rows[("NIFTY", 2025, 12)] == "UNVERIFIED"
        # Valid VERIFIED row preserved; valid UNVERIFIED row never promoted
        assert rows[("BANKNIFTY", 2025, 11)] == "VERIFIED"
        assert rows[("BANKNIFTY", 2025, 12)] == "UNVERIFIED"

        # Test all DB-level CHECK constraint cases:
        bad_cases = [
            ("UNKNOWN", "NSE_REF_VALID", "2026-01", "2025-12-31"),
            ("N/A", "NSE_REF_VALID", "2026-02", "2026-01-30"),
            ("NSE_INDEX_CLOSE", "NONE", "2026-03", "2026-02-27"),
            ("NSE_INDEX_CLOSE", "   ", "2026-04", "2026-03-31"),
        ]
        for obs_src, src_ref, ym, obs_dt in bad_cases:
            yr, mo = (int(x) for x in ym.split("-"))
            with pytest.raises(IntegrityError):
                session.execute(
                    text(
                        "INSERT INTO monthly_index_tick_determinations "
                        "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                        "underlying_close_level, determined_tick_size, source_circular_ref, "
                        "observation_source, source_reference, verification_status) "
                        "VALUES ('NSE', 'NIFTY', :yr, :mo, :dt, 25000, 0.10, "
                        "'NSE/FAOP/67135', :obs, :ref, 'VERIFIED')"
                    ),
                    {"yr": yr, "mo": mo, "dt": obs_dt, "obs": obs_src, "ref": src_ref},
                )
                session.commit()
            session.rollback()

        # Valid VERIFIED record accepted cleanly
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) "
                "VALUES ('NSE', 'NIFTY', 2026, 5, '2026-04-30', 25100, 0.10, "
                "'NSE/FAOP/67135', 'NSE_INDEX_CLOSE', 'NSE_CM_CLS_20260430', 'VERIFIED')"
            )
        )
        # UNVERIFIED record accepted even when sources are unavailable/sentinel
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) "
                "VALUES ('NSE', 'NIFTY', 2026, 6, '2026-05-29', 25200, 0.10, "
                "'NSE/FAOP/67135', 'UNKNOWN', 'N/A', 'UNVERIFIED')"
            )
        )
        session.commit()
    eng_head.dispose()

    # Safe downgrade restores 20261208_0009 without deleting or promoting rows
    command.downgrade(alembic_cfg, "20261208_0009")
    eng_down = create_engine(db_url)
    with Session(eng_down) as session:
        cnt = session.execute(
            text("SELECT COUNT(*) FROM monthly_index_tick_determinations")
        ).scalar_one()
        assert cnt == 7
        downgraded_ver = session.execute(
            text(
                "SELECT verification_status FROM monthly_index_tick_determinations "
                "WHERE base_symbol = 'NIFTY' AND applicable_year = 2025 AND applicable_month = 10"
            )
        ).scalar_one()
        assert downgraded_ver == "UNVERIFIED"
    eng_down.dispose()
    command.upgrade(alembic_cfg, "head")


def test_migration_0011_explicit_null_and_sentinel_provenance_guards(
    tmp_path: Path,
) -> None:
    """Verify forward-only migration 0011 enforces explicit IS NOT NULL and full sentinel checks."""
    db_file = tmp_path / "alembic_tick_0011.db"
    db_url = f"sqlite:///{db_file}"
    repo_root = Path(__file__).resolve().parent.parent

    alembic_cfg = Config(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # Seed baseline rows at 20261208_0010 before upgrading to 20261208_0011
    command.upgrade(alembic_cfg, "20261208_0010")
    eng_0010 = create_engine(db_url)
    with Session(eng_0010) as session:
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) VALUES "
                "('NSE', 'NIFTY', 2025, 11, '2025-10-31', 24200, 0.10, 'NSE/FAOP/67135', "
                "'NSE_INDEX_CLOSE', 'NSE_CM_CLS_20251031', 'VERIFIED'), "
                "('NSE', 'BANKNIFTY', 2025, 11, '2025-10-31', 51200, 0.20, 'NSE/FAOP/67135', "
                "'UNKNOWN', 'N/A', 'UNVERIFIED')"
            )
        )
        session.commit()
    eng_0010.dispose()

    command.upgrade(alembic_cfg, "head")
    eng_head = create_engine(db_url)

    # Confirm the CHECK constraint SQL explicitly includes IS NOT NULL guards
    checks = inspect(eng_head).get_check_constraints("monthly_index_tick_determinations")
    ref_check = next(
        c for c in checks if c["name"] == "ck_monthly_tick_verified_requires_ref"
    )
    sqltext_upper = str(ref_check["sqltext"]).upper()
    assert "SOURCE_REFERENCE IS NOT NULL" in sqltext_upper
    assert "OBSERVATION_SOURCE IS NOT NULL" in sqltext_upper

    with Session(eng_head) as session:
        rows = {
            r[0]: r[1]
            for r in session.execute(
                text(
                    "SELECT base_symbol, verification_status "
                    "FROM monthly_index_tick_determinations"
                )
            ).all()
        }
        assert rows["NIFTY"] == "VERIFIED"
        assert rows["BANKNIFTY"] == "UNVERIFIED"  # Never auto-promoted

        # Reject all forbidden VERIFIED cases: NULL, blank, UNKNOWN, N/A, NONE in either column
        rejected_cases: list[tuple[str | None, str | None, int]] = [
            (None, "NSE_REF_VALID", 1),
            ("NSE_INDEX_CLOSE", None, 2),
            ("   ", "NSE_REF_VALID", 3),
            ("NSE_INDEX_CLOSE", "   ", 4),
            ("UNKNOWN", "NSE_REF_VALID", 5),
            ("N/A", "NSE_REF_VALID", 6),
            ("NONE", "NSE_REF_VALID", 7),
            ("NSE_INDEX_CLOSE", "UNKNOWN", 8),
            ("NSE_INDEX_CLOSE", "n/a", 9),
            ("NSE_INDEX_CLOSE", "none", 10),
        ]
        for obs_src, src_ref, mo in rejected_cases:
            with pytest.raises(IntegrityError):
                session.execute(
                    text(
                        "INSERT INTO monthly_index_tick_determinations "
                        "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                        "underlying_close_level, determined_tick_size, source_circular_ref, "
                        "observation_source, source_reference, verification_status) "
                        "VALUES ('NSE', 'NIFTY', 2026, :mo, '2026-01-30', 25000, 0.10, "
                        "'NSE/FAOP/67135', :obs, :ref, 'VERIFIED')"
                    ),
                    {"mo": mo, "obs": obs_src, "ref": src_ref},
                )
                session.commit()
            session.rollback()

        # Valid VERIFIED record accepted
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) "
                "VALUES ('NSE', 'NIFTY', 2026, 11, '2026-10-30', 25500, 0.10, "
                "'NSE/FAOP/67135', 'NSE_INDEX_CLOSE', 'NSE_CM_CLS_20261030', 'VERIFIED')"
            )
        )
        # UNVERIFIED record accepted with unavailable/blank source values
        session.execute(
            text(
                "INSERT INTO monthly_index_tick_determinations "
                "(venue, base_symbol, applicable_year, applicable_month, observation_date, "
                "underlying_close_level, determined_tick_size, source_circular_ref, "
                "observation_source, source_reference, verification_status) "
                "VALUES ('NSE', 'NIFTY', 2026, 12, '2026-11-30', 25600, 0.10, "
                "'NSE/FAOP/67135', 'UNKNOWN', '', 'UNVERIFIED')"
            )
        )
        session.commit()
    eng_head.dispose()

    # Safe downgrade to 20261208_0010 preserves all rows without deleting or promoting data
    command.downgrade(alembic_cfg, "20261208_0010")
    eng_down = create_engine(db_url)
    with Session(eng_down) as session:
        cnt = session.execute(
            text("SELECT COUNT(*) FROM monthly_index_tick_determinations")
        ).scalar_one()
        assert cnt == 4
        unver_bn = session.execute(
            text(
                "SELECT verification_status FROM monthly_index_tick_determinations "
                "WHERE base_symbol = 'BANKNIFTY'"
            )
        ).scalar_one()
        assert unver_bn == "UNVERIFIED"
    eng_down.dispose()
    command.upgrade(alembic_cfg, "head")
