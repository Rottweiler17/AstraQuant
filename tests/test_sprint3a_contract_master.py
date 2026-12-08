"""Sprint 3A contract master, contract-specific lot transitions, strike provenance & NEATFO."""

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


def test_nse_faop_70616_contract_specific_lot_transitions() -> None:
    session = _sqlite_session()
    first = seed_nse_reference_rules(session)
    second = seed_nse_reference_rules(session)
    assert first["rules_inserted"] > 0
    assert second["rules_inserted"] == 0

    discovery = ContractDiscoveryService()

    # Pre-70616 boundaries: NSE/FAOP/64625 & NSE/FAOP/67372
    lot_bn_apr24 = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="BANKNIFTY",
        expiry_cycle="MONTHLY",
        expiry_date=date(2025, 4, 24),
        as_of_date=date(2025, 4, 24),
    )
    lot_bn_apr25 = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="BANKNIFTY",
        expiry_cycle="MONTHLY",
        expiry_date=date(2025, 5, 29),
        as_of_date=date(2025, 4, 25),
    )
    assert lot_bn_apr24 is not None and lot_bn_apr24.lot_size == 30
    assert lot_bn_apr25 is not None and lot_bn_apr25.lot_size == 35
    assert lot_bn_apr25.source_circular_ref == "NSE/FAOP/67372"

    # During December 2025 (on SAME date 2025-12-15), NSE/FAOP/70616 has simultaneous split lots:
    same_day = date(2025, 12, 15)
    nifty_dec23_wk = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="NIFTY",
        expiry_cycle="WEEKLY",
        expiry_date=date(2025, 12, 23),
        as_of_date=same_day,
    )
    nifty_jan06_wk = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="NIFTY",
        expiry_cycle="WEEKLY",
        expiry_date=date(2026, 1, 6),
        as_of_date=same_day,
    )
    nifty_dec30_mo = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="NIFTY",
        expiry_cycle="MONTHLY",
        expiry_date=date(2025, 12, 30),
        as_of_date=same_day,
    )
    nifty_jan27_mo = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="NIFTY",
        expiry_cycle="MONTHLY",
        expiry_date=date(2026, 1, 27),
        as_of_date=same_day,
    )
    bn_dec30_mo = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="BANKNIFTY",
        expiry_cycle="MONTHLY",
        expiry_date=date(2025, 12, 30),
        as_of_date=same_day,
    )
    bn_jan27_mo = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="BANKNIFTY",
        expiry_cycle="MONTHLY",
        expiry_date=date(2026, 1, 27),
        as_of_date=same_day,
    )
    assert nifty_dec23_wk is not None and nifty_dec23_wk.lot_size == 75
    assert nifty_jan06_wk is not None and nifty_jan06_wk.lot_size == 65
    assert nifty_dec30_mo is not None and nifty_dec30_mo.lot_size == 75
    assert nifty_jan27_mo is not None and nifty_jan27_mo.lot_size == 65
    assert bn_dec30_mo is not None and bn_dec30_mo.lot_size == 35
    assert bn_jan27_mo is not None and bn_jan27_mo.lot_size == 30

    # Underlying-wide lookup on 2025-12-15 must NOT flatten conflicting 75 vs 65 lots.
    ambiguous = discovery.resolve_contract_lot_size(
        session, venue="NSE", base_symbol="NIFTY", as_of_date=same_day
    )
    assert ambiguous is None

    # Existing quarterly contracts expiring 2026-03-31 retain old lot until 2025-12-30 EOD,
    # then transition to 65 (NIFTY) / 30 (BANKNIFTY) from 2025-12-31 onward.
    q_nifty_before = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="NIFTY",
        expiry_cycle="QUARTERLY",
        expiry_date=date(2026, 3, 31),
        as_of_date=date(2025, 12, 30),
    )
    q_nifty_after = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="NIFTY",
        expiry_cycle="QUARTERLY",
        expiry_date=date(2026, 3, 31),
        as_of_date=date(2025, 12, 31),
    )
    q_bn_before = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="BANKNIFTY",
        expiry_cycle="QUARTERLY",
        expiry_date=date(2026, 3, 31),
        as_of_date=date(2025, 12, 30),
    )
    q_bn_after = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="BANKNIFTY",
        expiry_cycle="QUARTERLY",
        expiry_date=date(2026, 3, 31),
        as_of_date=date(2025, 12, 31),
    )
    assert q_nifty_before is not None and q_nifty_before.lot_size == 75
    assert q_nifty_after is not None and q_nifty_after.lot_size == 65
    assert q_bn_before is not None and q_bn_before.lot_size == 35
    assert q_bn_after is not None and q_bn_after.lot_size == 30

    # Pre-2024-11-20 unverified gap fails closed without extrapolating newer rules backward.
    lot_pre_gap = discovery.resolve_contract_lot_size(
        session,
        venue="NSE",
        base_symbol="NIFTY",
        expiry_cycle="MONTHLY",
        expiry_date=date(2023, 6, 29),
        as_of_date=date(2023, 6, 15),
    )
    assert lot_pre_gap is None
    gap_res = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2023, 6, 15)
    )
    assert any("UNVERIFIED" in r for r in gap_res.unavailable_reasons)


def test_historical_strike_scheme_provenance_enforcement() -> None:
    session = _sqlite_session()
    seed_nse_reference_rules(session)
    discovery = ContractDiscoveryService()

    # BANKNIFTY 2023-2024 weekly scheme has exact circular NSE/FAOP/55756 -> VERIFIED.
    bn_2024 = discovery.discover_contracts(
        session, base_symbol="BANKNIFTY", as_of_date=date(2024, 6, 15)
    )
    wk_2024 = [s for s in bn_2024.active_strike_schemes if s.expiry_cycle == ExpiryCycle.WEEKLY]
    assert len(wk_2024) == 1
    assert wk_2024[0].verification_status == VerificationStatus.VERIFIED
    assert wk_2024[0].source_circular_ref == "NSE/FAOP/55756"

    # Current schemes without exact superseding effective circular IDs MUST be marked UNVERIFIED.
    nifty_2026 = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2026, 1, 15)
    )
    assert nifty_2026.active_strike_schemes
    assert all(
        s.verification_status == VerificationStatus.UNVERIFIED
        for s in nifty_2026.active_strike_schemes
    )
    assert any("strike_schemes" in r and "UNVERIFIED" in r for r in nifty_2026.unavailable_reasons)
    # Never fabricates strikes from unverified rules when no master option snapshots exist.
    assert nifty_2026.ce_contracts == []
    assert nifty_2026.pe_contracts == []


def test_neatfo_official_core_parser_and_malformed_validation() -> None:
    # Official core cols 0..9 + explicit trailing indices (unverified NNF offsets -> UNVERIFIED)
    # 2026-01-27 00:00:00 UTC epoch sec from 1980-01-01 = 1453939200
    exp_jan27_sec = str((date(2026, 1, 27) - date(1980, 1, 1)).days * 86400)
    assert exp_jan27_sec == "1453939200"

    raw = "\n".join(
        [
            "NEATFO|01.06.00",
            # Token|Asset|Inst|Symbol|Ser|ExpirySec|StrikePaise|Opt|Cat|CA|Lot(10)|Tick(11)
            f"10001|26000|FUTIDX|NIFTY|XX|{exp_jan27_sec}|0||1|0|65|0.10",
            f"10002|26000|OPTIDX|NIFTY|XX|{exp_jan27_sec}|2450000|CE|1|0|65|0.05",
            f"10003|26009|OPTIDX|BANKNIFTYNSETEST|XX|{exp_jan27_sec}|5200000|PE|1|0|30|0.05",
            f"10004|26009|FUTIDX|BANKNIFTY|XX|{exp_jan27_sec}|-1|XX|1|0|30|0.20",
            f"10005|2885|FUTSTK|RELIANCE|XX|{exp_jan27_sec}|0||1|0|250|0.05",
        ]
    )
    records, filtered_test, status, note = parse_neatfo_contract_txt(
        raw,
        as_of_date=date(2026, 1, 15),
        provider_id="NSE_NEATFO_SAMPLE",
        trailing_field_map={"lot_size": 10, "tick_size": 11},
        trailing_schema_verified=False,
        expiry_cycle_by_date={date(2026, 1, 27): ExpiryCycle.MONTHLY},
        is_synthetic=True,
    )
    assert filtered_test == 1  # NSETEST filtered
    assert len(records) == 3  # FUTSTK skipped; 3 index records kept
    assert status == VerificationStatus.UNVERIFIED  # Never claims production-ready
    assert "UNVERIFIED" in note
    assert records[0].contract_type == ContractType.FUT
    assert records[0].provider_token == "10001"
    assert records[1].strike_price == Decimal("24500")
    assert records[1].contract_type == ContractType.CE
    assert records[2].base_symbol == "BANKNIFTY"
    assert records[2].expiry_date == date(2026, 1, 27)
    assert records[2].lot_size == 30

    # Malformed / unverified calls fail closed
    with pytest.raises(ValueError, match="NEATFO header"):
        parse_neatfo_contract_txt(
            "BADHDR|1.0\n1|2|FUTIDX|NIFTY|XX|100|0||1|0|65|0.10",
            as_of_date=date(2026, 1, 15),
            provider_id="BAD",
            trailing_field_map={"lot_size": 10, "tick_size": 11},
        )
    with pytest.raises(ValueError, match="Unknown NEATFO InstrumentName"):
        parse_neatfo_contract_txt(
            f"NEATFO|1.0\n1|2|WEIRDIDX|NIFTY|XX|{exp_jan27_sec}|0||1|0|65|0.10",
            as_of_date=date(2026, 1, 15),
            provider_id="BAD",
            trailing_field_map={"lot_size": 10, "tick_size": 11},
        )
    with pytest.raises(ValueError, match="trailing_field_map"):
        parse_neatfo_contract_txt(
            f"NEATFO|1.0\n1|2|FUTIDX|NIFTY|XX|{exp_jan27_sec}|0||1|0|65|0.10",
            as_of_date=date(2026, 1, 15),
            provider_id="BAD",
        )
    with pytest.raises(ValueError, match="non-numeric Token"):
        parse_neatfo_contract_txt(
            f"NEATFO|1.0\nABC|2|FUTIDX|NIFTY|XX|{exp_jan27_sec}|0||1|0|65|0.10",
            as_of_date=date(2026, 1, 15),
            provider_id="BAD",
            trailing_field_map={"lot_size": 10, "tick_size": 11},
        )


def test_path_traversal_and_verified_master_snapshot_authoritative(tmp_path: Path) -> None:
    session = _sqlite_session()
    seed_nse_reference_rules(session)
    svc = ContractMasterIngestionService()

    outside_file = tmp_path.parent / "outside.txt"
    outside_file.write_text("NEATFO|1.0\n", encoding="utf-8")
    allowed = tmp_path / "allowed"
    allowed.mkdir()

    with pytest.raises(ValueError, match="outside allowed root"):
        svc.ingest_master_file(
            session,
            file_path=outside_file,
            allowed_root=allowed,
            as_of_date=date(2026, 1, 15),
            provider_id="LOCAL_TEST",
            trailing_field_map={"lot_size": 10, "tick_size": 11},
        )

    # Verified master snapshot observed lot_size=75 on quarterly 2026-03-31 as of 2025-11-15,
    # then observed lot_size=65 as of 2026-01-05 -> snapshot lot is authoritative on each date.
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
        source_reference="NSE_VERIFIED_SNAPSHOT_NOV",
        verification_status=VerificationStatus.VERIFIED,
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
        source_reference="NSE_VERIFIED_SNAPSHOT_JAN",
        verification_status=VerificationStatus.VERIFIED,
    )
    # Verified contract snapshot on 2024-06-15 (pre-circular gap) must still be honored.
    snap_2024_verified = InstrumentMasterSnapshotRecord(
        base_symbol="NIFTY",
        contract_type=ContractType.FUT,
        expiry_date=date(2024, 6, 27),
        expiry_cycle=ExpiryCycle.MONTHLY,
        as_of_date=date(2024, 6, 15),
        provider_id="NSE_MASTER",
        provider_token="44001",
        lot_size=25,
        tick_size=Decimal("0.05"),
        source_reference="NSE_VERIFIED_HISTORICAL_MASTER",
        verification_status=VerificationStatus.VERIFIED,
    )

    s1 = svc.ingest_snapshot_records(session, [snap_nov])
    assert s1.snapshots_inserted == 1
    s2 = svc.ingest_snapshot_records(session, [snap_jan])
    assert s2.snapshots_inserted == 1
    svc.ingest_snapshot_records(session, [snap_2024_verified])

    # Idempotent replay succeeds cleanly.
    s1_retry = svc.ingest_snapshot_records(session, [snap_nov])
    assert s1_retry.snapshots_skipped_idempotent == 1

    # Conflicting snapshot mutation fails closed.
    conflicting = snap_nov.model_copy(update={"lot_size": 999})
    with pytest.raises(ImmutableBatchConflictError):
        svc.ingest_snapshot_records(session, [conflicting])

    total_snaps = session.execute(select(InstrumentSnapshotModel)).scalars().all()
    assert len(total_snaps) == 3

    discovery = ContractDiscoveryService()
    res_2024 = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2024, 6, 15)
    )
    assert res_2024.futures_contracts[0].lot_size == 25  # Authoritative snapshot preserved!

    res_nov = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2025, 11, 20)
    )
    res_jan = discovery.discover_contracts(
        session, base_symbol="NIFTY", as_of_date=date(2026, 1, 10)
    )
    nov_q = [f for f in res_nov.futures_contracts if f.expiry_date == date(2026, 3, 31)][0]
    jan_q = [f for f in res_jan.futures_contracts if f.expiry_date == date(2026, 3, 31)][0]
    assert nov_q.lot_size == 75
    assert jan_q.lot_size == 65
    assert len(session.execute(select(DerivativesContractModel)).scalars().all()) == 2
