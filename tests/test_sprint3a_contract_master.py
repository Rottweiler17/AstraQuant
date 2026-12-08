"""Sprint 3A contract master ingestion, historical lot-size, and reference rule tests."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.exceptions import ImmutableBatchConflictError
from backend.app.db.base import Base
from backend.app.db.models import DerivativesContractModel, InstrumentSnapshotModel
from backend.app.domain.contracts import InstrumentMasterSnapshotRecord
from backend.app.domain.enums import ContractType, ExpiryCycle, VerificationStatus
from backend.app.services.contract_discovery import ContractDiscoveryService
from backend.app.services.contract_master import (
    ContractMasterIngestionService,
    parse_neatfo_contract_txt,
    seed_nse_reference_rules,
)


def _sqlite_session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return factory()


def test_seed_nse_reference_rules_and_boundary_history() -> None:
    session = _sqlite_session()
    first = seed_nse_reference_rules(session)
    second = seed_nse_reference_rules(session)
    assert first["rules_inserted"] > 0
    assert second["rules_inserted"] == 0

    discovery = ContractDiscoveryService()

    # NIFTY Circular boundary: NSE/FAOP/64625 (75) -> NSE/FAOP/70616 (65) after 2025-12-30
    lot_nifty_dec30 = discovery.resolve_effective_lot_size(
        session, venue="NSE", base_symbol="NIFTY", as_of_date=date(2025, 12, 30)
    )
    lot_nifty_dec31 = discovery.resolve_effective_lot_size(
        session, venue="NSE", base_symbol="NIFTY", as_of_date=date(2025, 12, 31)
    )
    assert lot_nifty_dec30 is not None
    assert lot_nifty_dec30.lot_size == 75
    assert lot_nifty_dec30.source_circular_ref == "NSE/FAOP/64625"
    assert lot_nifty_dec30.verification_status == VerificationStatus.VERIFIED

    assert lot_nifty_dec31 is not None
    assert lot_nifty_dec31.lot_size == 65
    assert lot_nifty_dec31.source_circular_ref == "NSE/FAOP/70616"

    # BANKNIFTY boundaries: 30 (64625) -> 35 (67372 on 2025-04-25) -> 30 (70616 on 2025-12-31)
    lot_bn_apr24 = discovery.resolve_effective_lot_size(
        session, venue="NSE", base_symbol="BANKNIFTY", as_of_date=date(2025, 4, 24)
    )
    lot_bn_apr25 = discovery.resolve_effective_lot_size(
        session, venue="NSE", base_symbol="BANKNIFTY", as_of_date=date(2025, 4, 25)
    )
    lot_bn_jan01 = discovery.resolve_effective_lot_size(
        session, venue="NSE", base_symbol="BANKNIFTY", as_of_date=date(2026, 1, 1)
    )
    assert lot_bn_apr24 is not None and lot_bn_apr24.lot_size == 30
    assert lot_bn_apr25 is not None and lot_bn_apr25.lot_size == 35
    assert lot_bn_apr25.source_circular_ref == "NSE/FAOP/67372"
    assert lot_bn_jan01 is not None and lot_bn_jan01.lot_size == 30

    # Pre-2024-11-20 unverified gap must return None + explicit UNVERIFIED reason.
    lot_pre_gap = discovery.resolve_effective_lot_size(
        session, venue="NSE", base_symbol="NIFTY", as_of_date=date(2023, 6, 15)
    )
    assert lot_pre_gap is None
    gap_res = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2023, 6, 15)
    )
    assert any("UNVERIFIED" in r for r in gap_res.unavailable_reasons)

    # Check tick & spec rules on 2026-01-15 vs 2025-06-01
    res_2026 = discovery.discover_contracts(
        session, base_symbol="BANKNIFTY", as_of_date=date(2026, 1, 15)
    )
    assert res_2026.active_spec_rule is not None
    assert res_2026.active_spec_rule.expiry_weekday == "TUESDAY"
    assert res_2026.active_spec_rule.weekly_enabled is False
    assert len(res_2026.active_tick_rules) == 4  # 3 FUTIDX tiers + 1 OPTIDX flat


def test_neatfo_parser_filters_nsetest_and_handles_epoch_or_iso() -> None:
    raw = "\n".join(
        [
            "NEATFO|01.02.03",
            "10001|FUTIDX|NIFTY|2026-01-27|0||65|0.10|MONTHLY",
            "10002|OPTIDX|NIFTY|2026-01-27|2450000|CE|65|0.05|MONTHLY",
            "10003|OPTIDX|BANKNIFTYNSETEST|2026-01-27|5200000|PE|30|0.05|MONTHLY",
            "10004|FUTIDX|BANKNIFTY|1454198400|0||30|0.20|MONTHLY",
        ]
    )
    records, filtered_test = parse_neatfo_contract_txt(
        raw,
        as_of_date=date(2026, 1, 15),
        provider_id="NSE_NEATFO_TEST",
        is_synthetic=True,
    )
    assert filtered_test == 1
    assert len(records) == 3
    assert records[0].contract_type == ContractType.FUT
    assert records[1].strike_price == Decimal("24500")
    assert records[1].contract_type == ContractType.CE
    assert records[2].base_symbol == "BANKNIFTY"
    assert records[2].expiry_date == date(2026, 1, 30)


def test_path_traversal_and_immutable_snapshots_preserved(tmp_path: Path) -> None:
    session = _sqlite_session()
    seed_nse_reference_rules(session)
    svc = ContractMasterIngestionService()

    outside_file = tmp_path.parent / "outside.txt"
    outside_file.write_text("NEATFO|1\n", encoding="utf-8")
    allowed = tmp_path / "allowed"
    allowed.mkdir()

    with pytest.raises(ValueError, match="outside allowed root"):
        svc.ingest_master_file(
            session,
            file_path=outside_file,
            allowed_root=allowed,
            as_of_date=date(2026, 1, 15),
            provider_id="LOCAL_TEST",
        )

    # Ingest historical Nov 2025 snapshot (lot=75) then Jan 2026 snapshot (lot=65) for same series
    snap_nov = InstrumentMasterSnapshotRecord(
        base_symbol="NIFTY",
        contract_type=ContractType.FUT,
        expiry_date=date(2026, 3, 31),
        expiry_cycle=ExpiryCycle.QUARTERLY,
        as_of_date=date(2025, 11, 15),
        provider_id="NSE_MASTER",
        provider_token="55001",
        lot_size=75,
        tick_size=Decimal("0.10"),
        source_reference="NSE/FAOP/64625",
    )
    snap_jan = InstrumentMasterSnapshotRecord(
        base_symbol="NIFTY",
        contract_type=ContractType.FUT,
        expiry_date=date(2026, 3, 31),
        expiry_cycle=ExpiryCycle.QUARTERLY,
        as_of_date=date(2026, 1, 5),
        provider_id="NSE_MASTER",
        provider_token="55001",
        lot_size=65,
        tick_size=Decimal("0.10"),
        source_reference="NSE/FAOP/70616",
    )

    s1 = svc.ingest_snapshot_records(session, [snap_nov])
    assert s1.snapshots_inserted == 1
    s2 = svc.ingest_snapshot_records(session, [snap_jan])
    assert s2.snapshots_inserted == 1

    # Idempotent replay succeeds cleanly.
    s1_retry = svc.ingest_snapshot_records(session, [snap_nov])
    assert s1_retry.snapshots_skipped_idempotent == 1

    # Conflicting snapshot mutation fails closed.
    conflicting = snap_nov.model_copy(update={"lot_size": 999})
    with pytest.raises(ImmutableBatchConflictError):
        svc.ingest_snapshot_records(session, [conflicting])

    # Both snapshots exist and point-in-time queries return historical truth.
    total_snaps = session.execute(select(InstrumentSnapshotModel)).scalars().all()
    assert len(total_snaps) == 2

    discovery = ContractDiscoveryService()
    res_nov = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2025, 11, 20)
    )
    res_jan = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2026, 1, 10)
    )
    assert res_nov.futures_contracts[0].lot_size == 75
    assert res_jan.futures_contracts[0].lot_size == 65
    assert len(session.execute(select(DerivativesContractModel)).scalars().all()) == 1
