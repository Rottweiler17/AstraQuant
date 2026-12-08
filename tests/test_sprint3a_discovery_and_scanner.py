"""Sprint 3A discovery, fail-closed calendar, monthly tick, ATM filter & scanner tests."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import Settings, get_settings
from backend.app.db.base import Base
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    ExchangeSessionModel,
    ExpiryCalendarModel,
    IngestionBatchModel,
    OptionChainSnapshotModel,
    ProviderEntitlementModel,
)
from backend.app.db.session import get_db
from backend.app.domain.contracts import InstrumentMasterSnapshotRecord
from backend.app.domain.enums import (
    CapabilityTier,
    ContractType,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    ExpiryCycle,
    FuturesSeriesRole,
    VerificationStatus,
)
from backend.app.domain.market_data import OptionChainSnapshotRecord
from backend.app.main import create_app
from backend.app.services.contract_discovery import (
    ContractDiscoveryService,
    _derive_holiday_adjusted_expiry,
)
from backend.app.services.contract_master import (
    ContractMasterIngestionService,
    deterministic_instrument_uuid,
    record_monthly_tick_determination,
    seed_nse_reference_rules,
)
from backend.app.storage.parquet_store import DatasetType, ParquetArchiveStore


def _build_fixture_db() -> tuple[sessionmaker[Session], dict[str, object]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return factory, {"engine": engine}


def _populate_master_contracts(session: Session) -> dict[str, str]:
    seed_nse_reference_rules(session)
    svc = ContractMasterIngestionService()

    # Ingest historical expired, current, and next futures + Dec 2025 & Jan 2026 options
    records = [
        InstrumentMasterSnapshotRecord(
            base_symbol="NIFTY",
            contract_type=ContractType.FUT,
            expiry_date=date(2025, 12, 30),
            expiry_cycle=ExpiryCycle.MONTHLY,
            as_of_date=date(2025, 12, 15),
            provider_id="SYNTH_MASTER",
            provider_token="F_DEC30",
            lot_size=75,
            tick_size=Decimal("0.10"),
            is_expired=False,
            is_synthetic=True,
            source_reference="SYNTH_MASTER_DEC",
            verification_status=VerificationStatus.VERIFIED,
        ),
        InstrumentMasterSnapshotRecord(
            base_symbol="NIFTY",
            contract_type=ContractType.FUT,
            expiry_date=date(2026, 1, 27),
            expiry_cycle=ExpiryCycle.MONTHLY,
            as_of_date=date(2025, 12, 15),
            provider_id="SYNTH_MASTER",
            provider_token="F_JAN27",
            lot_size=65,
            tick_size=Decimal("0.10"),
            is_synthetic=True,
            source_reference="SYNTH_MASTER_DEC",
            verification_status=VerificationStatus.VERIFIED,
        ),
        InstrumentMasterSnapshotRecord(
            base_symbol="NIFTY",
            contract_type=ContractType.FUT,
            expiry_date=date(2026, 2, 24),
            expiry_cycle=ExpiryCycle.MONTHLY,
            as_of_date=date(2026, 1, 15),
            provider_id="SYNTH_MASTER",
            provider_token="F_FEB24",
            lot_size=65,
            tick_size=Decimal("0.10"),
            is_synthetic=True,
            source_reference="SYNTH_MASTER_JAN",
            verification_status=VerificationStatus.VERIFIED,
        ),
        # Dec 30 monthly ATM 24500 CE (lot 75 under NSE/FAOP/70616)
        InstrumentMasterSnapshotRecord(
            base_symbol="NIFTY",
            contract_type=ContractType.CE,
            expiry_date=date(2025, 12, 30),
            expiry_cycle=ExpiryCycle.MONTHLY,
            strike_price=Decimal("24500"),
            as_of_date=date(2025, 12, 15),
            provider_id="SYNTH_MASTER",
            provider_token="OPT_CE_DEC30",
            lot_size=75,
            tick_size=Decimal("0.05"),
            is_synthetic=True,
            source_reference="SYNTH_MASTER_DEC",
            verification_status=VerificationStatus.VERIFIED,
        ),
    ]
    # Deliberately omit 24600 strike on 2026-01-27 to prove discovery NEVER fabricates strikes.
    for idx, strike in enumerate((Decimal("24400"), Decimal("24500"), Decimal("24700"))):
        for opt_type in (ContractType.CE, ContractType.PE):
            records.append(
                InstrumentMasterSnapshotRecord(
                    base_symbol="NIFTY",
                    contract_type=opt_type,
                    expiry_date=date(2026, 1, 27),
                    expiry_cycle=ExpiryCycle.MONTHLY,
                    strike_price=strike,
                    as_of_date=date(2025, 12, 15),
                    provider_id="SYNTH_MASTER",
                    provider_token=f"OPT_{opt_type.value}_{idx}",
                    lot_size=65,
                    tick_size=Decimal("0.05"),
                    is_synthetic=True,
                    source_reference="SYNTH_MASTER_JAN",
                    verification_status=VerificationStatus.VERIFIED,
                )
            )
    dec_recs = [r for r in records if r.as_of_date == date(2025, 12, 15)]
    jan_recs = [r for r in records if r.as_of_date == date(2026, 1, 15)]
    svc.ingest_snapshot_records(session, dec_recs)
    svc.ingest_snapshot_records(session, jan_recs)

    return {
        "ce_dec30_24500": "NSE:OPTION:NIFTY:2025-12-30:24500:CE",
        "ce_24500": "NSE:OPTION:NIFTY:2026-01-27:24500:CE",
        "pe_24500": "NSE:OPTION:NIFTY:2026-01-27:24500:PE",
    }


def test_fail_closed_expiry_holiday_validation_cases() -> None:
    factory, meta = _build_fixture_db()
    with factory() as session:
        seed_nse_reference_rules(session)
        session.add_all(
            [
                # Case 1: Verified normal trading day (2026-01-20)
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2026, 1, 20), session_type="REGULAR"
                ),
                # Case 2 & 3: Holiday with consecutive holidays resolved to Friday (2026-01-23)
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 23),
                    session_type="REGULAR",
                    notes="Verified trading session preceding consecutive holidays",
                ),
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 24),
                    session_type="HOLIDAY",
                    notes="Weekend Saturday",
                ),
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 25),
                    session_type="HOLIDAY",
                    notes="Weekend Sunday",
                ),
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 26),
                    session_type="HOLIDAY",
                    notes="Republic Day Holiday",
                ),
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 27),
                    session_type="HOLIDAY",
                    notes="Special Holiday",
                ),
                # Case 5: Holiday with missing preceding session record (Feb 24 holiday)
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 2, 24),
                    session_type="HOLIDAY",
                    notes="Holiday without preceding session record",
                ),
            ]
        )
        session.commit()

        # 1. Verified normal trading day -> VERIFIED, not adjusted
        exp1, adj1, ver1, reason1 = _derive_holiday_adjusted_expiry(
            session,
            venue="NSE",
            scheduled_date=date(2026, 1, 20),
            holiday_rule="PRECEDING_TRADING_DAY",
        )
        assert exp1 == date(2026, 1, 20)
        assert adj1 is False
        assert ver1 == VerificationStatus.VERIFIED
        assert reason1 is not None and "Verified trading session" in reason1

        # 2 & 3. Holiday + consecutive holidays -> skips 26/25/24 -> moves to verified 2026-01-23
        exp2, adj2, ver2, reason2 = _derive_holiday_adjusted_expiry(
            session,
            venue="NSE",
            scheduled_date=date(2026, 1, 27),
            holiday_rule="PRECEDING_TRADING_DAY",
        )
        assert exp2 == date(2026, 1, 23)
        assert adj2 is True
        assert ver2 == VerificationStatus.VERIFIED
        assert reason2 is not None and "2026-01-23" in reason2

        # 4. Missing scheduled-date calendar record -> MUST FAIL CLOSED (UNVERIFIED)
        exp_miss, adj_miss, ver_miss, reason_miss = _derive_holiday_adjusted_expiry(
            session,
            venue="NSE",
            scheduled_date=date(2026, 3, 31),
            holiday_rule="PRECEDING_TRADING_DAY",
        )
        assert exp_miss == date(2026, 3, 31)
        assert adj_miss is False
        assert ver_miss == VerificationStatus.UNVERIFIED
        assert reason_miss is not None and "Missing exchange_sessions" in reason_miss

        # 5. Holiday on scheduled date with missing preceding calendar record -> FAIL CLOSED
        _exp_gap, adj_gap, ver_gap, reason_gap = _derive_holiday_adjusted_expiry(
            session,
            venue="NSE",
            scheduled_date=date(2026, 2, 24),
            holiday_rule="PRECEDING_TRADING_DAY",
        )
        assert adj_gap is False
        assert ver_gap == VerificationStatus.UNVERIFIED
        assert reason_gap is not None and "missing" in reason_gap.lower()

        # Verify discover_contracts surfaces unverified calendar coverage explicitly
        session.add(
            ExpiryCalendarModel(
                venue="NSE",
                base_symbol="NIFTY",
                expiry_date=date(2026, 3, 31),
                scheduled_date=date(2026, 3, 31),
                expiry_cycle="QUARTERLY",
                verification_status="VERIFIED",
            )
        )
        session.commit()
        disc = ContractDiscoveryService().discover_contracts(
            session, base_symbol="NIFTY", as_of_date=date(2026, 1, 15)
        )
        assert disc.expiry_calendar[0].verification_status == VerificationStatus.UNVERIFIED
        assert any("Missing exchange_sessions" in r for r in disc.unavailable_reasons)
    meta["engine"].dispose()


def test_monthly_futures_tick_determination_and_missing_fail_closed() -> None:
    factory, meta = _build_fixture_db()
    with factory() as session:
        _populate_master_contracts(session)
        discovery = ContractDiscoveryService()

        # 1. Missing final-session calendar evidence fails closed (no Dec 2025 sessions yet)
        with pytest.raises(ValueError, match="Missing final-session"):
            record_monthly_tick_determination(
                session,
                base_symbol="NIFTY",
                applicable_year=2026,
                applicable_month=1,
                observation_date=date(2025, 12, 31),
                underlying_close_level=Decimal("29800"),
                observation_source="NSE_INDEX_CLOSE",
                source_reference="NSE_CM_CLOSE_20251231",
            )

        # Seed verified calendar sessions:
        # - Dec 2025: 30 REGULAR, 31 REGULAR -> final session = 2025-12-31
        # - Jan 2026: 30 REGULAR, 31 HOLIDAY (weekend) -> holiday-adjusted final = 2026-01-30
        # - Feb 2026: 27 REGULAR, 28 HOLIDAY (weekend) -> holiday-adjusted final = 2026-02-27
        # - Apr 2026: 29 REGULAR only (30 missing!) -> incomplete trailing calendar!
        session.add_all(
            [
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2025, 12, 30), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2025, 12, 31), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2026, 1, 30), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 31),
                    session_type="HOLIDAY",
                    notes="Saturday",
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2026, 2, 27), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 2, 28),
                    session_type="HOLIDAY",
                    notes="Saturday",
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2026, 4, 29), session_type="REGULAR"
                ),
            ]
        )
        session.commit()

        # 2. Reject intraday/same-month lookahead observation date
        with pytest.raises(ValueError, match="inside preceding month"):
            record_monthly_tick_determination(
                session,
                base_symbol="NIFTY",
                applicable_year=2026,
                applicable_month=1,
                observation_date=date(2026, 1, 15),
                underlying_close_level=Decimal("25000"),
                observation_source="INVALID_INTRAMONTH",
                source_reference="INVALID_REF",
            )

        # 3. Reject earlier-than-final-session observation (Dec 30 when Dec 31 is REGULAR)
        with pytest.raises(ValueError, match="actual final trading session"):
            record_monthly_tick_determination(
                session,
                base_symbol="NIFTY",
                applicable_year=2026,
                applicable_month=1,
                observation_date=date(2025, 12, 30),
                underlying_close_level=Decimal("29750"),
                observation_source="NSE_INDEX_CLOSE",
                source_reference="NSE_CM_CLOSE_20251230",
            )

        # 4. Reject incomplete trailing calendar evidence (Apr 29 regular, Apr 30 missing)
        with pytest.raises(ValueError, match="Incomplete trailing exchange_sessions"):
            record_monthly_tick_determination(
                session,
                base_symbol="NIFTY",
                applicable_year=2026,
                applicable_month=5,
                observation_date=date(2026, 4, 29),
                underlying_close_level=Decimal("24800"),
                observation_source="NSE_INDEX_CLOSE",
                source_reference="NSE_CM_CLOSE_20260429",
            )

        # 5. Reject blank observation_source or source_reference
        with pytest.raises(ValueError, match="observation_source"):
            record_monthly_tick_determination(
                session,
                base_symbol="NIFTY",
                applicable_year=2026,
                applicable_month=1,
                observation_date=date(2025, 12, 31),
                underlying_close_level=Decimal("29800"),
                observation_source="   ",
                source_reference="NSE_CM_CLOSE_20251231",
            )
        with pytest.raises(ValueError, match="source_reference"):
            record_monthly_tick_determination(
                session,
                base_symbol="NIFTY",
                applicable_year=2026,
                applicable_month=1,
                observation_date=date(2025, 12, 31),
                underlying_close_level=Decimal("29800"),
                observation_source="NSE_INDEX_CLOSE",
                source_reference="",
            )

        # 6. Default/UNVERIFIED observations MUST remain UNVERIFIED even when calendar is verified
        unver_row = record_monthly_tick_determination(
            session,
            base_symbol="BANKNIFTY",
            applicable_year=2026,
            applicable_month=1,
            observation_date=date(2025, 12, 31),
            underlying_close_level=Decimal("52100"),
            observation_source="SYNTHETIC_FEED",
            source_reference="SYNTH_REF_20251231",
        )
        assert unver_row.verification_status == VerificationStatus.UNVERIFIED.value
        assert unver_row.source_reference == "SYNTH_REF_20251231"
        bn_res = discovery.discover_contracts(
            session, base_symbol="BANKNIFTY", as_of_date=date(2026, 1, 15)
        )
        assert bn_res.monthly_fut_tick_determination is not None
        assert bn_res.monthly_fut_tick_determination.verification_status == (
            VerificationStatus.UNVERIFIED
        )
        assert any("UNVERIFIED" in r for r in bn_res.unavailable_reasons)

        # 7. Valid final-session + holiday-adjusted final-session observations succeed cleanly:
        # Jan 2026 based on 2025-12-31 close 29,800 -> 0.10
        # Feb 2026 based on holiday-adjusted final 2026-01-30 close 30,250 -> 0.20
        # Mar 2026 based on holiday-adjusted final 2026-02-27 close 14,900 -> 0.05
        record_monthly_tick_determination(
            session,
            base_symbol="NIFTY",
            applicable_year=2026,
            applicable_month=1,
            observation_date=date(2025, 12, 31),
            underlying_close_level=Decimal("29800"),
            observation_source="SYNTHETIC_MONTH_END",
            source_reference="SYNTH_CLS_20251231",
            verification_status=VerificationStatus.VERIFIED,
        )
        record_monthly_tick_determination(
            session,
            base_symbol="NIFTY",
            applicable_year=2026,
            applicable_month=2,
            observation_date=date(2026, 1, 30),
            underlying_close_level=Decimal("30250"),
            observation_source="SYNTHETIC_MONTH_END",
            source_reference="SYNTH_CLS_20260130",
            verification_status=VerificationStatus.VERIFIED,
        )
        record_monthly_tick_determination(
            session,
            base_symbol="NIFTY",
            applicable_year=2026,
            applicable_month=3,
            observation_date=date(2026, 2, 27),
            underlying_close_level=Decimal("14900"),
            observation_source="SYNTHETIC_MONTH_END",
            source_reference="SYNTH_CLS_20260227",
            verification_status=VerificationStatus.VERIFIED,
        )

        # Even if current spot reference_price=31000 on 2026-01-15, Jan tick stays 0.10!
        res_jan = discovery.discover_contracts(
            session,
            base_symbol="NIFTY",
            as_of_date=date(2026, 1, 15),
            reference_price=Decimal("31000"),
        )
        assert res_jan.monthly_fut_tick_determination is not None
        assert res_jan.monthly_fut_tick_determination.determined_tick_size == Decimal("0.10")
        assert res_jan.monthly_fut_tick_determination.observation_date == date(2025, 12, 31)
        assert res_jan.monthly_fut_tick_determination.source_reference == "SYNTH_CLS_20251231"
        assert (
            res_jan.monthly_fut_tick_determination.verification_status
            == VerificationStatus.VERIFIED
        )

        res_feb = discovery.discover_contracts(
            session,
            base_symbol="NIFTY",
            as_of_date=date(2026, 2, 10),
            reference_price=Decimal("24500"),
        )
        assert res_feb.monthly_fut_tick_determination is not None
        assert res_feb.monthly_fut_tick_determination.determined_tick_size == Decimal("0.20")

        res_mar = discovery.discover_contracts(
            session,
            base_symbol="NIFTY",
            as_of_date=date(2026, 3, 10),
            reference_price=Decimal("24500"),
        )
        assert res_mar.monthly_fut_tick_determination is not None
        assert res_mar.monthly_fut_tick_determination.determined_tick_size == Decimal("0.05")

        # Options tick rule remains uniform 0.05 (OPTIDX), separate from FUTIDX tier
        opt_rules = [r for r in res_feb.active_tick_rules if r.contract_type != ContractType.FUT]
        assert len(opt_rules) == 1
        assert opt_rules[0].tick_size == Decimal("0.05")

        # Missing month (Apr 2026) fails closed rather than falling back to spot price
        res_apr = discovery.discover_contracts(
            session,
            base_symbol="NIFTY",
            as_of_date=date(2026, 4, 10),
            reference_price=Decimal("25000"),
        )
        assert res_apr.monthly_fut_tick_determination is None
        assert any(
            "NSE/FAOP/67135" in r and "UNAVAILABLE" in r
            for r in res_apr.unavailable_reasons
        )
    meta["engine"].dispose()


def test_futures_snapshot_vs_monthly_tick_alignment_and_mismatch() -> None:
    factory, meta = _build_fixture_db()
    with factory() as session:
        seed_nse_reference_rules(session)
        svc = ContractMasterIngestionService()
        discovery = ContractDiscoveryService()

        session.add_all(
            [
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2025, 12, 31), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2026, 1, 30), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2026, 1, 31), session_type="HOLIDAY"
                ),
            ]
        )
        session.commit()

        # Verified monthly close on 2025-12-31 = 24,500 -> 0.10 for Jan 2026
        record_monthly_tick_determination(
            session,
            base_symbol="NIFTY",
            applicable_year=2026,
            applicable_month=1,
            observation_date=date(2025, 12, 31),
            underlying_close_level=Decimal("24500"),
            observation_source="SYNTHETIC_MONTH_END",
            source_reference="SYNTH_CLS_20251231",
            verification_status=VerificationStatus.VERIFIED,
        )
        # Monthly close on 2026-01-30 = 30,500 -> 0.20 for Feb 2026, kept UNVERIFIED for BN
        record_monthly_tick_determination(
            session,
            base_symbol="NIFTY",
            applicable_year=2026,
            applicable_month=2,
            observation_date=date(2026, 1, 30),
            underlying_close_level=Decimal("30500"),
            observation_source="SYNTHETIC_MONTH_END",
            source_reference="SYNTH_CLS_20260130",
            verification_status=VerificationStatus.VERIFIED,
        )
        record_monthly_tick_determination(
            session,
            base_symbol="BANKNIFTY",
            applicable_year=2026,
            applicable_month=1,
            observation_date=date(2025, 12, 31),
            underlying_close_level=Decimal("51000"),
            observation_source="SYNTHETIC_UNVERIFIED",
            source_reference="SYNTH_BN_20251231",
            verification_status=VerificationStatus.UNVERIFIED,
        )

        # Ingest matching Jan NIFTY FUT snapshot (0.10) vs conflicting Feb NIFTY FUT snapshot (0.05)
        svc.ingest_snapshot_records(
            session,
            [
                InstrumentMasterSnapshotRecord(
                    base_symbol="NIFTY",
                    contract_type=ContractType.FUT,
                    expiry_date=date(2026, 2, 24),
                    expiry_cycle=ExpiryCycle.MONTHLY,
                    as_of_date=date(2026, 1, 15),
                    provider_id="NSE_MASTER",
                    provider_token="FUT_JAN",
                    lot_size=65,
                    tick_size=Decimal("0.10"),
                    verification_status=VerificationStatus.VERIFIED,
                )
            ],
        )
        svc.ingest_snapshot_records(
            session,
            [
                InstrumentMasterSnapshotRecord(
                    base_symbol="NIFTY",
                    contract_type=ContractType.FUT,
                    expiry_date=date(2026, 2, 24),
                    expiry_cycle=ExpiryCycle.MONTHLY,
                    as_of_date=date(2026, 2, 5),
                    provider_id="NSE_MASTER",
                    provider_token="FUT_JAN",
                    lot_size=65,
                    tick_size=Decimal("0.05"),
                    verification_status=VerificationStatus.VERIFIED,
                )
            ],
        )
        svc.ingest_snapshot_records(
            session,
            [
                InstrumentMasterSnapshotRecord(
                    base_symbol="BANKNIFTY",
                    contract_type=ContractType.FUT,
                    expiry_date=date(2026, 1, 27),
                    expiry_cycle=ExpiryCycle.MONTHLY,
                    as_of_date=date(2026, 1, 15),
                    provider_id="NSE_MASTER",
                    provider_token="FUT_BN_JAN",
                    lot_size=30,
                    tick_size=Decimal("0.20"),
                    verification_status=VerificationStatus.VERIFIED,
                )
            ],
        )

        # 1. Verified agreement in Jan 2026
        res_match = discovery.discover_contracts(
            session, base_symbol="NIFTY", as_of_date=date(2026, 1, 15)
        )
        jan_fut = res_match.futures_contracts[0]
        assert jan_fut.tick_size == Decimal("0.10")
        assert jan_fut.monthly_determined_tick_size == Decimal("0.10")
        assert jan_fut.tick_size_alignment_status == "MATCHED_VERIFIED"
        assert not any("MISMATCH" in r for r in res_match.unavailable_reasons)

        # 2. Mismatch in Feb 2026 (snapshot 0.05 vs monthly 0.20): preserves BOTH values & flags!
        res_mismatch = discovery.discover_contracts(
            session, base_symbol="NIFTY", as_of_date=date(2026, 2, 5)
        )
        feb_fut = res_mismatch.futures_contracts[0]
        assert feb_fut.tick_size == Decimal("0.05")  # Snapshot preserved!
        assert feb_fut.monthly_determined_tick_size == Decimal("0.20")  # Monthly preserved!
        assert res_mismatch.monthly_fut_tick_determination is not None
        assert res_mismatch.monthly_fut_tick_determination.determined_tick_size == Decimal("0.20")
        assert feb_fut.tick_size_alignment_status == "MISMATCH"
        assert any("Tick size MISMATCH" in r for r in res_mismatch.unavailable_reasons)

        # 3. Matching numbers (0.20 == 0.20) with UNVERIFIED monthly determination NEVER verified!
        res_unver = discovery.discover_contracts(
            session, base_symbol="BANKNIFTY", as_of_date=date(2026, 1, 15)
        )
        bn_fut = res_unver.futures_contracts[0]
        assert bn_fut.tick_size == Decimal("0.20")
        assert bn_fut.tick_size_alignment_status == "UNVERIFIED"
    meta["engine"].dispose()


def test_discovery_futures_roles_atm_master_filter_and_scanner_contract_lots(
    tmp_path: Path,
) -> None:
    factory, meta = _build_fixture_db()
    parquet_root = tmp_path / "parquet"
    parquet_root.mkdir()

    with factory() as session:
        syms = _populate_master_contracts(session)
        session.add_all(
            [
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2025, 12, 30), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2025, 12, 31), session_type="REGULAR"
                ),
                ExchangeSessionModel(
                    venue="NSE", session_date=date(2026, 1, 27), session_type="REGULAR"
                ),
            ]
        )
        session.commit()
        record_monthly_tick_determination(
            session,
            base_symbol="NIFTY",
            applicable_year=2026,
            applicable_month=1,
            observation_date=date(2025, 12, 31),
            underlying_close_level=Decimal("24500"),
            observation_source="SYNTHETIC_MONTH_END",
            source_reference="SYNTH_CLS_20251231",
            verification_status=VerificationStatus.VERIFIED,
        )

        discovery = ContractDiscoveryService()
        res = discovery.discover_contracts(
            session,
            base_symbol="NIFTY",
            as_of_date=date(2026, 1, 15),
            expiry_date=date(2026, 1, 27),
            strikes_above=1,
            strikes_below=1,
            reference_price=Decimal("24520"),
            include_expired=True,
        )
        roles = {f.expiry_date: f.series_role for f in res.futures_contracts}
        assert roles[date(2025, 12, 30)] == FuturesSeriesRole.EXPIRED
        assert roles[date(2026, 1, 27)] == FuturesSeriesRole.CURRENT
        assert roles[date(2026, 2, 24)] == FuturesSeriesRole.NEXT
        assert res.atm_resolution.selected_strikes == [
            Decimal("24400"),
            Decimal("24500"),
            Decimal("24700"),
        ]
        assert len(res.ce_contracts) == 3
        assert len(res.pe_contracts) == 3
        assert all(
            c.matched_futures_symbol == "NSE:FUTURE:NIFTY:2026-01-27"
            for c in res.ce_contracts
        )

        # Scanner test: simultaneous Dec 30 (75) vs Jan 27 (65) on 2025-12-15!
        underlying_id = deterministic_instrument_uuid("NSE:INDEX:NIFTY")
        ce_dec30_id = deterministic_instrument_uuid(syms["ce_dec30_24500"])
        ce_id = deterministic_instrument_uuid(syms["ce_24500"])
        pe_id = deterministic_instrument_uuid(syms["pe_24500"])

        auth_source_id = deterministic_instrument_uuid("SRC_AUTH_OPTCHAIN")
        denied_source_id = deterministic_instrument_uuid("SRC_DENIED_OPTCHAIN")
        session.add_all(
            [
                DataSourceModel(
                    source_id=auth_source_id,
                    provider_name="SYNTH_AUTHORIZED_CHAIN",
                    capability_tier=CapabilityTier.L1.value,
                    default_granularity="60s",
                    is_synthetic=True,
                ),
                DataCapabilityProfileModel(
                    profile_id=deterministic_instrument_uuid("PROF_AUTH"),
                    source_id=auth_source_id,
                    venue="NSE",
                    segment="NFO",
                    instrument_id=None,
                    capability_tier=CapabilityTier.L1.value,
                    trade_data_available=True,
                    bbo_quotes_available=True,
                    aggressor_side_available=False,
                    depth_levels=0,
                    snapshot_cadence_ms=5000,
                    order_event_stream_avail=False,
                    option_chain_available=True,
                    supported_option_chain_cadences_sec=[60, 5],
                    historical_depth_available=False,
                    historical_trade_available=True,
                    effective_from=date(2025, 1, 1),
                    entitlement_status=EntitlementVerificationStatus.VERIFIED.value,
                ),
                ProviderEntitlementModel(
                    entitlement_id=deterministic_instrument_uuid("ENT_AUTH"),
                    source_id=auth_source_id,
                    data_product="NSE_OPTCHAIN_SYNTH",
                    permitted_use="RESEARCH",
                    permitted_storage=True,
                    permitted_display=True,
                    permitted_simulation=True,
                    redistribution_allowed=False,
                    agreement_reference="SYNTH_AGREEMENT",
                    approval_status=EntitlementApprovalStatus.APPROVED.value,
                    effective_from=date(2025, 1, 1),
                ),
                DataSourceModel(
                    source_id=denied_source_id,
                    provider_name="SYNTH_DENIED_CHAIN",
                    capability_tier=CapabilityTier.OHLCV.value,
                    default_granularity="60s",
                    is_synthetic=True,
                ),
                DataCapabilityProfileModel(
                    profile_id=deterministic_instrument_uuid("PROF_DENIED"),
                    source_id=denied_source_id,
                    venue="NSE",
                    segment="NFO",
                    instrument_id=None,
                    capability_tier=CapabilityTier.OHLCV.value,
                    trade_data_available=False,
                    bbo_quotes_available=False,
                    aggressor_side_available=False,
                    depth_levels=0,
                    snapshot_cadence_ms=None,
                    order_event_stream_avail=False,
                    option_chain_available=True,
                    supported_option_chain_cadences_sec=[60],
                    historical_depth_available=False,
                    historical_trade_available=False,
                    effective_from=date(2025, 1, 1),
                    entitlement_status=EntitlementVerificationStatus.VERIFIED.value,
                ),
                ProviderEntitlementModel(
                    entitlement_id=deterministic_instrument_uuid("ENT_DENIED"),
                    source_id=denied_source_id,
                    data_product="NSE_OPTCHAIN_DENIED",
                    permitted_use="NONE",
                    permitted_storage=True,
                    permitted_display=False,
                    permitted_simulation=False,
                    redistribution_allowed=False,
                    agreement_reference="DENIED_AGREEMENT",
                    approval_status=EntitlementApprovalStatus.DENIED.value,
                    effective_from=date(2025, 1, 1),
                ),
            ]
        )
        ts_dec = datetime(2025, 12, 15, 5, 30, tzinfo=UTC)
        ts_exch = datetime(2026, 1, 15, 5, 30, tzinfo=UTC)
        ts_rcpt = datetime(2026, 1, 15, 5, 30, 1, tzinfo=UTC)
        session.add_all(
            [
                OptionChainSnapshotModel(
                    ts_exchange_utc=ts_dec,
                    ts_receipt_utc=ts_dec,
                    instrument_id=ce_dec30_id,
                    underlying_id=underlying_id,
                    source_id=auth_source_id,
                    cadence_sec=60,
                    expiry_date=date(2025, 12, 30),
                    strike_price=Decimal("24500"),
                    contract_type="CE",
                    underlying_spot=Decimal("24515"),
                    bid_px=Decimal("190.00"),
                    ask_px=Decimal("191.00"),
                    last_px=Decimal("190.50"),
                    volume=1100,
                    open_interest=52000,
                ),
                OptionChainSnapshotModel(
                    ts_exchange_utc=ts_dec,
                    ts_receipt_utc=ts_dec,
                    instrument_id=ce_id,
                    underlying_id=underlying_id,
                    source_id=auth_source_id,
                    cadence_sec=60,
                    expiry_date=date(2026, 1, 27),
                    strike_price=Decimal("24500"),
                    contract_type="CE",
                    underlying_spot=Decimal("24515"),
                    bid_px=Decimal("280.00"),
                    ask_px=Decimal("281.00"),
                    last_px=Decimal("280.50"),
                    volume=800,
                    open_interest=41000,
                ),
                OptionChainSnapshotModel(
                    ts_exchange_utc=ts_exch,
                    ts_receipt_utc=ts_rcpt,
                    instrument_id=pe_id,
                    underlying_id=underlying_id,
                    source_id=auth_source_id,
                    cadence_sec=60,
                    expiry_date=date(2026, 1, 27),
                    strike_price=Decimal("24500"),
                    contract_type="PE",
                    underlying_spot=Decimal("24515"),
                    bid_px=Decimal("165.00"),
                    ask_px=Decimal("166.00"),
                    last_px=Decimal("165.50"),
                    volume=950,
                    open_interest=49000,
                ),
                DataQualityEventModel(
                    quality_event_id=deterministic_instrument_uuid("QA_GAP_OPTCHAIN"),
                    source_id=auth_source_id,
                    dataset_type="OPTION_CHAIN_BASELINE",
                    canonical_symbol=syms["ce_24500"],
                    event_ts_utc=ts_exch,
                    event_type="SEQ_GAP",
                    severity="WARN",
                    description="Test open gap alert for scanner provenance check",
                    recovery_status="OPEN",
                ),
            ]
        )
        store = ParquetArchiveStore(parquet_root)
        sub_rec = OptionChainSnapshotRecord(
            ts_exchange_utc=ts_exch,
            ts_receipt_utc=ts_rcpt,
            instrument_id=ce_id,
            underlying_id=underlying_id,
            canonical_symbol=syms["ce_24500"],
            source_id=auth_source_id,
            cadence_sec=5,
            expiry_date=date(2026, 1, 27),
            strike_price=Decimal("24500"),
            contract_type="CE",
            underlying_spot=Decimal("24515"),
            bid_px=Decimal("180.25"),
            ask_px=Decimal("181.00"),
            last_px=Decimal("180.75"),
            volume=1250,
            open_interest=54100,
        )
        batch_id = deterministic_instrument_uuid("BATCH_OPT5S")
        pq_res = store.write_option_chain_subminute(
            records=[sub_rec],
            venue="NSE",
            base_symbol="NIFTY",
            batch_id=batch_id,
        )
        session.add(
            IngestionBatchModel(
                batch_id=batch_id,
                source_id=auth_source_id,
                storage_backend="PARQUET",
                storage_uri=f"manifest://{DatasetType.OPTION_CHAIN_SUBMINUTE.value}/{batch_id}",
                data_start_utc=ts_exch,
                data_end_utc=ts_exch,
                row_count=1,
                checksum_sha256=pq_res.aggregate_sha256,
                file_manifest=pq_res.to_manifest_list(),
                publication_status="COMMITTED",
            )
        )
        session.commit()

    app = create_app()

    def _override_db():
        with factory() as s:
            yield s

    def _override_settings() -> Settings:
        return Settings(parquet_root_dir=parquet_root)

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = _override_settings
    client = TestClient(app)

    # Scan across Dec 15 timestamp shows BOTH Dec 30 (75) and Jan 27 (65) on same timestamp!
    r_scan_split = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=60"
        f"&source_id={auth_source_id}"
    )
    assert r_scan_split.status_code == 200
    rows_by_exp = {r["expiry_date"]: r for r in r_scan_split.json()["rows"]}
    assert rows_by_exp["2025-12-30"]["historical_lot_size"] == 75
    assert rows_by_exp["2026-01-27"]["historical_lot_size"] == 65
    assert rows_by_exp["2025-12-30"]["lot_size_source"] == "MASTER_SNAPSHOT"
    assert rows_by_exp["2025-12-30"]["data_quality_status"] == "GAP_AFFECTED"
    for forbidden in ("iv", "delta", "gamma", "theta", "vega", "rho"):
        assert forbidden not in rows_by_exp["2025-12-30"]

    # Sub-minute 5s DuckDB scan
    r_scan5 = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=5"
        f"&source_id={auth_source_id}"
    )
    assert r_scan5.status_code == 200
    assert r_scan5.json()["total_rows"] == 1
    assert r_scan5.json()["rows"][0]["historical_lot_size"] == 65

    # Unsupported cadence & denied entitlement FAIL CLOSED (422)
    r_bad = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=1"
        f"&source_id={auth_source_id}"
    )
    assert r_bad.status_code == 422

    r_denied = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=60"
        f"&source_id={denied_source_id}"
    )
    assert r_denied.status_code == 422

    meta["engine"].dispose()
