"""Sprint 3A F&O discovery, ATM +/- N master filtering, holiday expiry & scanner tests."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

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
)
from backend.app.domain.market_data import OptionChainSnapshotRecord
from backend.app.main import create_app
from backend.app.services.contract_discovery import ContractDiscoveryService
from backend.app.services.contract_master import (
    ContractMasterIngestionService,
    deterministic_instrument_uuid,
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

    # Ingest historical expired, current, and next futures + sparse CE/PE options as of 2026-01-15
    records = [
        InstrumentMasterSnapshotRecord(
            base_symbol="NIFTY",
            contract_type=ContractType.FUT,
            expiry_date=date(2025, 12, 30),
            expiry_cycle=ExpiryCycle.MONTHLY,
            as_of_date=date(2025, 12, 20),
            provider_id="SYNTH_MASTER",
            provider_token="F_EXP",
            lot_size=75,
            tick_size=Decimal("0.10"),
            is_expired=True,
            is_synthetic=True,
            source_reference="SYNTH_MASTER_DEC",
        ),
        InstrumentMasterSnapshotRecord(
            base_symbol="NIFTY",
            contract_type=ContractType.FUT,
            expiry_date=date(2026, 1, 27),
            expiry_cycle=ExpiryCycle.MONTHLY,
            as_of_date=date(2026, 1, 15),
            provider_id="SYNTH_MASTER",
            provider_token="F_CUR",
            lot_size=65,
            tick_size=Decimal("0.10"),
            is_synthetic=True,
            source_reference="SYNTH_MASTER_JAN",
        ),
        InstrumentMasterSnapshotRecord(
            base_symbol="NIFTY",
            contract_type=ContractType.FUT,
            expiry_date=date(2026, 2, 24),
            expiry_cycle=ExpiryCycle.MONTHLY,
            as_of_date=date(2026, 1, 15),
            provider_id="SYNTH_MASTER",
            provider_token="F_NXT",
            lot_size=65,
            tick_size=Decimal("0.10"),
            is_synthetic=True,
            source_reference="SYNTH_MASTER_JAN",
        ),
    ]
    # Deliberately omit 24600 strike to prove discovery NEVER fabricates missing master strikes.
    for idx, strike in enumerate((Decimal("24400"), Decimal("24500"), Decimal("24700"))):
        for opt_type in (ContractType.CE, ContractType.PE):
            records.append(
                InstrumentMasterSnapshotRecord(
                    base_symbol="NIFTY",
                    contract_type=opt_type,
                    expiry_date=date(2026, 1, 27),
                    expiry_cycle=ExpiryCycle.MONTHLY,
                    strike_price=strike,
                    as_of_date=date(2026, 1, 15),
                    provider_id="SYNTH_MASTER",
                    provider_token=f"OPT_{opt_type.value}_{idx}",
                    lot_size=65,
                    tick_size=Decimal("0.05"),
                    is_synthetic=True,
                    source_reference="SYNTH_MASTER_JAN",
                )
            )
    svc.ingest_snapshot_records(session, [records[0]])
    svc.ingest_snapshot_records(session, records[1:])

    return {
        "ce_24500": "NSE:OPTION:NIFTY:2026-01-27:24500:CE",
        "pe_24500": "NSE:OPTION:NIFTY:2026-01-27:24500:PE",
    }


def test_discovery_futures_roles_atm_master_filter_and_holiday_adjustment() -> None:
    factory, meta = _build_fixture_db()
    with factory() as session:
        _populate_master_contracts(session)

        # Add exchange holiday on scheduled Tuesday expiry 2026-01-27 -> precedes to 2026-01-26.
        session.add_all(
            [
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 26),
                    session_type="REGULAR",
                    notes="Synthetic trading day preceding holiday",
                ),
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=date(2026, 1, 27),
                    session_type="HOLIDAY",
                    notes="Synthetic Holiday Override",
                ),
            ]
        )
        session.commit()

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

        # Futures roles preserve EXPIRED, CURRENT, and NEXT cleanly.
        roles = {f.expiry_date: f.series_role for f in res.futures_contracts}
        assert roles[date(2025, 12, 30)] == FuturesSeriesRole.EXPIRED
        assert roles[date(2026, 1, 27)] == FuturesSeriesRole.CURRENT
        assert roles[date(2026, 2, 24)] == FuturesSeriesRole.NEXT

        # ATM resolution uses nearest master strike (24500) and never invents missing 24600.
        assert res.atm_resolution.atm_strike == Decimal("24500")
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
        assert len(res.linkages) == 3

        # Holiday adjustment detected for 2026-01-27 -> 2026-01-26.
        cal_match = [e for e in res.expiry_calendar if e.scheduled_date == date(2026, 1, 27)]
        assert cal_match
        assert cal_match[0].is_holiday_adjusted is True
        assert cal_match[0].expiry_date == date(2026, 1, 26)

        # Unknown expiry fails explicitly without fabricating options.
        unknown_exp = discovery.discover_contracts(
            session,
            base_symbol="NIFTY",
            as_of_date=date(2026, 1, 15),
            expiry_date=date(2026, 12, 29),
            reference_price=Decimal("24520"),
        )
        assert unknown_exp.ce_contracts == []
        assert unknown_exp.pe_contracts == []
        assert any("not found" in r for r in unknown_exp.unavailable_reasons)

        # Exclude expired futures toggle works cleanly.
        active_only = discovery.discover_contracts(
            session,
            base_symbol="NIFTY",
            as_of_date=date(2026, 1, 15),
            reference_price=Decimal("24520"),
            include_expired=False,
        )
        assert all(not f.is_expired for f in active_only.futures_contracts)
    meta["engine"].dispose()


def test_option_chain_scanner_api_and_fail_closed_entitlement_gates(tmp_path: Path) -> None:
    factory, meta = _build_fixture_db()
    parquet_root = tmp_path / "parquet"
    parquet_root.mkdir()

    with factory() as session:
        syms = _populate_master_contracts(session)
        underlying_id = deterministic_instrument_uuid("NSE:INDEX:NIFTY")
        ce_id = deterministic_instrument_uuid(syms["ce_24500"])
        pe_id = deterministic_instrument_uuid(syms["pe_24500"])

        # Seed authorized verified source supporting 60s baseline + 5s sub-minute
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
        # Seed 60s baseline option-chain snapshot rows for both CE and PE at ATM 24500
        ts_exch = datetime(2026, 1, 15, 5, 30, tzinfo=UTC)
        ts_rcpt = datetime(2026, 1, 15, 5, 30, 1, tzinfo=UTC)
        session.add_all(
            [
                OptionChainSnapshotModel(
                    ts_exchange_utc=ts_exch,
                    ts_receipt_utc=ts_rcpt,
                    instrument_id=ce_id,
                    underlying_id=underlying_id,
                    source_id=auth_source_id,
                    cadence_sec=60,
                    expiry_date=date(2026, 1, 27),
                    strike_price=Decimal("24500"),
                    contract_type="CE",
                    underlying_spot=Decimal("24515"),
                    bid_px=Decimal("180.10"),
                    ask_px=Decimal("181.20"),
                    last_px=Decimal("180.50"),
                    volume=1200,
                    open_interest=54000,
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
                # Add a QA event on baseline so scanner flags GAP_AFFECTED explicitly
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
        session.commit()

        # Also write committed 5s sub-minute Parquet batch for Parquet/DuckDB scanner check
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
        from backend.app.db.models import IngestionBatchModel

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

    # Bind FastAPI TestClient cleanly
    app = create_app()

    def _override_db():
        with factory() as s:
            yield s

    def _override_settings() -> Settings:
        return Settings(parquet_root_dir=parquet_root)

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = _override_settings
    client = TestClient(app)

    # 1. Underlyings
    r_und = client.get("/api/v1/contracts/underlyings")
    assert r_und.status_code == 200
    assert {u["base_symbol"] for u in r_und.json()} >= {"BANKNIFTY", "NIFTY"}

    # 2. Discover + Futures + Rules
    r_disc = client.get(
        "/api/v1/contracts/discover?base_symbol=NIFTY&as_of_date=2026-01-15&strikes_above=1&strikes_below=1"
    )
    assert r_disc.status_code == 200
    disc_body = r_disc.json()
    assert disc_body["atm_resolution"]["atm_strike"] == "24500.0000"
    assert len(disc_body["ce_contracts"]) == 3
    assert len(disc_body["pe_contracts"]) == 3

    r_fut = client.get("/api/v1/contracts/futures?base_symbol=NIFTY&as_of_date=2026-01-15")
    assert r_fut.status_code == 200
    assert len(r_fut.json()) == 3

    r_rules = client.get("/api/v1/contracts/rules?base_symbol=NIFTY&as_of_date=2026-01-15")
    assert r_rules.status_code == 200
    assert r_rules.json()["active_lot_size"]["lot_size"] == 65

    # 3. Scanner 60s baseline returns CE+PE rows with lot=65, QA GAP_AFFECTED, no Greeks
    r_scan60 = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=60"
        f"&strikes_around_atm=1&source_id={auth_source_id}"
    )
    assert r_scan60.status_code == 200
    scan60 = r_scan60.json()
    assert scan60["total_rows"] == 2
    assert {row["contract_type"] for row in scan60["rows"]} == {"CE", "PE"}
    assert scan60["rows"][0]["historical_lot_size"] == 65
    assert scan60["rows"][0]["data_quality_status"] == "GAP_AFFECTED"
    for forbidden in ("iv", "delta", "gamma", "theta", "vega", "rho"):
        assert forbidden not in scan60["rows"][0]

    # 4. Scanner 5s sub-minute reads Parquet via DuckDB
    r_scan5 = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=5&source_id={auth_source_id}"
    )
    assert r_scan5.status_code == 200
    assert r_scan5.json()["total_rows"] == 1

    # 5. Unsupported cadence (1s) and denied source FAIL CLOSED with HTTP 422
    r_bad_cadence = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=1&source_id={auth_source_id}"
    )
    assert r_bad_cadence.status_code == 422

    r_denied = client.get(
        f"/api/v1/contracts/option-chain/scan?base_symbol=NIFTY&cadence_sec=60&source_id={denied_source_id}"
    )
    assert r_denied.status_code == 422

    meta["engine"].dispose()
