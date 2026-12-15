"""Sprint 3B.1: rate selection gates, conversion, persistence, and migration 0012 tests.

All rate values below are explicit synthetic fixtures (``is_synthetic`` sources); no real RBI or
FBIL data is ingested.
"""

import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError
from backend.app.db.base import Base
from backend.app.db.models import DataSourceModel, MacroRateObservationModel
from backend.app.domain.capabilities import ProviderEntitlement
from backend.app.domain.enums import EntitlementApprovalStatus, VerificationStatus
from backend.app.domain.quant import (
    FBIL_METHODOLOGY_POST,
    FBIL_METHODOLOGY_PRE,
    MacroRateObservation,
    RateBenchmarkId,
    RatePolicy,
    fbil_earliest_publication_utc,
)
from backend.app.services.quant.rates import (
    RateSelectionService,
    load_published_rates,
    record_macro_rate,
    simple_yield_to_continuous,
)

RBI_SOURCE = uuid.UUID("00000000-0000-0000-0000-00000000b001")
FBIL_SOURCE = uuid.UUID("00000000-0000-0000-0000-00000000f001")
IST = timedelta(hours=5, minutes=30)


def _entitlement(
    source_id: uuid.UUID,
    *,
    status: EntitlementApprovalStatus = EntitlementApprovalStatus.APPROVED,
    agreement: str | None = "SYNTHETIC-TEST-AGREEMENT-001",
    storage: bool = True,
) -> ProviderEntitlement:
    return ProviderEntitlement(
        entitlement_id=uuid.uuid4(),
        source_id=source_id,
        data_product="REFERENCE_RATES",
        permitted_use="NON_COMMERCIAL_RESEARCH",
        permitted_storage=storage,
        agreement_reference=agreement,
        approval_status=status,
        effective_from=date(2020, 1, 1),
    )


def _rbi(
    obs: date, yield_pct: str = "6.5", published: datetime | None = None
) -> MacroRateObservation:
    # Synthetic Wednesday auction published 18:00 IST, effective next day.
    pub = published or datetime(obs.year, obs.month, obs.day, 12, 30, tzinfo=UTC)
    return MacroRateObservation(
        source_id=RBI_SOURCE,
        benchmark_id=RateBenchmarkId.RBI_TBILL_91D,
        raw_yield_pct=Decimal(yield_pct),
        tenor_days=91,
        observation_date=obs,
        effective_date=obs,
        publication_ts_utc=pub,
        methodology_version="RBI_TBILL_91D_CUTOFF_YIELD_V1",
        source_reference="SYNTHETIC_TEST_FIXTURE_RBI_DBIE",
        verification_status=VerificationStatus.UNVERIFIED,
    )


def _fbil(obs: date, yield_pct: str = "6.4") -> MacroRateObservation:
    return MacroRateObservation(
        source_id=FBIL_SOURCE,
        benchmark_id=RateBenchmarkId.FBIL_ON_MIBOR,
        raw_yield_pct=Decimal(yield_pct),
        tenor_days=1,
        observation_date=obs,
        effective_date=obs,
        publication_ts_utc=fbil_earliest_publication_utc(obs),
        methodology_version=(
            FBIL_METHODOLOGY_POST if obs >= date(2025, 8, 4) else FBIL_METHODOLOGY_PRE
        ),
        source_reference="SYNTHETIC_TEST_FIXTURE_FBIL",
    )


# ---------------------------------------------------------------------------- conversion


def test_simple_act365_to_continuous_exact() -> None:
    expected = (365.0 / 91.0) * math.log(1.0 + 0.065 * 91.0 / 365.0)
    assert simple_yield_to_continuous(Decimal("6.5"), 91) == pytest.approx(expected, abs=1e-12)
    assert simple_yield_to_continuous(Decimal("6.5"), 91) < 0.065  # continuous < simple
    with pytest.raises(ValueError):
        simple_yield_to_continuous(Decimal("6.5"), 0)


# ------------------------------------------------------------------------- RBI selection


def test_rbi_latest_published_selection_and_term_proxy_flags() -> None:
    svc = RateSelectionService()
    obs = [_rbi(date(2026, 12, 2), "6.40"), _rbi(date(2026, 12, 9), "6.55")]
    pricing = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
    prov = svc.select(
        RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
        pricing_ts_utc=pricing,
        contract_days=7,
        observations=obs,
        entitlement=_entitlement(RBI_SOURCE, agreement=None),
    )
    assert prov.benchmark_id == RateBenchmarkId.RBI_TBILL_91D
    assert prov.raw_yield_pct == Decimal("6.55")
    assert prov.rate_cc == pytest.approx(simple_yield_to_continuous(Decimal("6.55"), 91), abs=1e-15)
    assert prov.is_term_proxy is True and prov.is_term_matched is False
    assert prov.tenor_mismatch_days == 84
    assert prov.is_synthetic_or_manual is False

    matched = svc.select(
        RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
        pricing_ts_utc=pricing,
        contract_days=88,
        observations=obs,
        entitlement=_entitlement(RBI_SOURCE),
    )
    assert matched.is_term_matched is True and matched.tenor_mismatch_days == 3


def test_rbi_unpublished_observation_is_never_used_lookahead_guard() -> None:
    svc = RateSelectionService()
    future_pub = _rbi(
        date(2026, 12, 9), "9.99", published=datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    )
    obs = [_rbi(date(2026, 12, 2), "6.40"), future_pub]
    prov = svc.select(
        RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
        pricing_ts_utc=datetime(2026, 12, 15, 6, 0, tzinfo=UTC),
        contract_days=30,
        observations=obs,
        entitlement=_entitlement(RBI_SOURCE),
    )
    assert prov.raw_yield_pct == Decimal("6.40")


def test_rbi_stale_missing_and_unentitled_fail_closed() -> None:
    svc = RateSelectionService()
    pricing = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
    with pytest.raises(CapabilityError) as stale:
        svc.select(
            RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
            pricing_ts_utc=pricing,
            contract_days=30,
            observations=[_rbi(date(2026, 11, 25))],
            entitlement=_entitlement(RBI_SOURCE),
        )
    assert stale.value.code == "RATE_BENCHMARK_STALE"

    # No silent substitution: FBIL data present but RBI policy selected -> UNAVAILABLE.
    with pytest.raises(CapabilityError) as missing:
        svc.select(
            RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
            pricing_ts_utc=pricing,
            contract_days=30,
            observations=[_fbil(date(2026, 12, 14))],
            entitlement=_entitlement(RBI_SOURCE),
        )
    assert missing.value.code == "RATE_BENCHMARK_UNAVAILABLE"
    assert missing.value.to_payload()["status"] == "UNAVAILABLE"

    with pytest.raises(CapabilityError) as no_ent:
        svc.select(
            RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
            pricing_ts_utc=pricing,
            contract_days=30,
            observations=[_rbi(date(2026, 12, 9))],
        )
    assert no_ent.value.code == "ENTITLEMENT_REQUIRED"

    with pytest.raises(CapabilityError) as wrong_source:
        svc.select(
            RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
            pricing_ts_utc=pricing,
            contract_days=30,
            observations=[_rbi(date(2026, 12, 9))],
            entitlement=_entitlement(FBIL_SOURCE),
        )
    assert wrong_source.value.code == "ENTITLEMENT_SOURCE_MISMATCH"


# ------------------------------------------------------------------------ FBIL gating


@pytest.mark.parametrize(
    ("entitlement", "code"),
    [
        (None, "ENTITLEMENT_REQUIRED"),
        (
            _entitlement(FBIL_SOURCE, status=EntitlementApprovalStatus.PENDING_REVIEW),
            "ENTITLEMENT_NOT_APPROVED",
        ),
        (_entitlement(FBIL_SOURCE, agreement=None), "ENTITLEMENT_REQUIRED"),
        (_entitlement(FBIL_SOURCE, agreement="  n/a "), "ENTITLEMENT_REQUIRED"),
    ],
)
def test_fbil_blocked_without_executed_license(
    entitlement: ProviderEntitlement | None, code: str
) -> None:
    with pytest.raises(CapabilityError) as exc:
        RateSelectionService().select(
            RatePolicy.FBIL_ON_MIBOR_LATEST_PUBLISHED,
            pricing_ts_utc=datetime(2026, 12, 15, 9, 0, tzinfo=UTC),
            contract_days=1,
            observations=[_fbil(date(2026, 12, 14))],
            entitlement=entitlement,
        )
    assert exc.value.code == code


def test_fbil_with_license_and_publication_time_cutover() -> None:
    svc = RateSelectionService()
    lic = _entitlement(FBIL_SOURCE)
    day = date(2026, 12, 15)
    obs = [_fbil(date(2026, 12, 14), "6.30"), _fbil(day, "6.45")]
    # 12:00 IST: today's fixing (published 12:45 IST post-2025-08-04) is not yet visible.
    before = datetime(2026, 12, 15, 12, 0, tzinfo=UTC) - IST
    after = datetime(2026, 12, 15, 12, 45, tzinfo=UTC) - IST
    p_before = svc.select(
        RatePolicy.FBIL_ON_MIBOR_LATEST_PUBLISHED,
        pricing_ts_utc=before,
        contract_days=1,
        observations=obs,
        entitlement=lic,
    )
    p_after = svc.select(
        RatePolicy.FBIL_ON_MIBOR_LATEST_PUBLISHED,
        pricing_ts_utc=after,
        contract_days=1,
        observations=obs,
        entitlement=lic,
    )
    assert p_before.raw_yield_pct == Decimal("6.30")
    assert p_after.raw_yield_pct == Decimal("6.45")
    assert p_after.methodology_version == FBIL_METHODOLOGY_POST
    assert p_after.is_term_matched is True


def test_fbil_methodology_and_lookahead_validation() -> None:
    assert fbil_earliest_publication_utc(date(2025, 8, 1)) == datetime(
        2025, 8, 1, 5, 15, tzinfo=UTC
    )
    assert fbil_earliest_publication_utc(date(2025, 8, 4)) == datetime(
        2025, 8, 4, 7, 15, tzinfo=UTC
    )
    base = _fbil(date(2025, 8, 4)).model_dump()
    with pytest.raises(ValidationError, match="methodology_version"):
        MacroRateObservation(**{**base, "methodology_version": FBIL_METHODOLOGY_PRE})
    with pytest.raises(ValidationError, match="lookahead"):
        MacroRateObservation(
            **{**base, "publication_ts_utc": datetime(2025, 8, 4, 5, 15, tzinfo=UTC)}
        )
    pre = _fbil(date(2025, 8, 1))
    assert pre.methodology_version == FBIL_METHODOLOGY_PRE
    rep = MacroRateObservation(**{**base, "is_fallback_repeat": True})
    prov = RateSelectionService().select(
        RatePolicy.FBIL_ON_MIBOR_LATEST_PUBLISHED,
        pricing_ts_utc=datetime(2025, 8, 4, 8, 0, tzinfo=UTC),
        contract_days=1,
        observations=[rep],
        entitlement=_entitlement(FBIL_SOURCE),
    )
    assert prov.is_fallback_repeat is True


def test_observation_contract_validation() -> None:
    base = _rbi(date(2026, 12, 9)).model_dump()
    with pytest.raises(ValidationError):
        MacroRateObservation(**{**base, "tenor_days": 90})
    with pytest.raises(ValidationError):
        MacroRateObservation(**{**base, "benchmark_id": RateBenchmarkId.USER_EXPLICIT_CONSTANT})
    with pytest.raises(ValidationError):
        MacroRateObservation(
            **{
                **base,
                "verification_status": VerificationStatus.VERIFIED,
                "source_reference": "NONE",
            }
        )
    with pytest.raises(ValidationError):
        MacroRateObservation(**{**base, "publication_ts_utc": datetime(2026, 12, 9, 12, 0)})


def test_explicit_constant_is_tagged_manual_and_validated() -> None:
    svc = RateSelectionService()
    prov = svc.select(
        RatePolicy.USER_EXPLICIT_CONSTANT,
        pricing_ts_utc=datetime(2026, 12, 15, tzinfo=UTC),
        contract_days=30,
        explicit_rate_cc=0.065,
    )
    assert prov.is_synthetic_or_manual is True
    assert prov.verification_status == VerificationStatus.UNVERIFIED
    assert prov.benchmark_id == RateBenchmarkId.USER_EXPLICIT_CONSTANT
    for bad in (None, float("nan"), 1.5):
        with pytest.raises(CapabilityError):
            svc.select(
                RatePolicy.USER_EXPLICIT_CONSTANT,
                pricing_ts_utc=datetime(2026, 12, 15, tzinfo=UTC),
                contract_days=30,
                explicit_rate_cc=bad,
            )
    with pytest.raises(CapabilityError):
        svc.select(
            RatePolicy.USER_EXPLICIT_CONSTANT,
            pricing_ts_utc=datetime(2026, 12, 15),
            contract_days=30,
            explicit_rate_cc=0.06,
        )


# ------------------------------------------------------------------------ persistence


def _session_with_sources(tmp_path: Path) -> Session:
    engine = create_engine(f"sqlite:///{tmp_path / 'rates.db'}")
    Base.metadata.create_all(engine)
    session = Session(engine)
    for sid, name in ((RBI_SOURCE, "SYNTHETIC_RBI_DBIE"), (FBIL_SOURCE, "SYNTHETIC_FBIL")):
        session.add(
            DataSourceModel(
                source_id=sid,
                provider_name=name,
                capability_tier="OHLCV",
                default_granularity="1d",
                is_synthetic=True,
            )
        )
    session.flush()
    return session


def test_record_macro_rate_idempotent_conflict_and_point_in_time_load(tmp_path: Path) -> None:
    session = _session_with_sources(tmp_path)
    ent = _entitlement(RBI_SOURCE)
    first = _rbi(date(2026, 12, 2), "6.40")
    second = _rbi(date(2026, 12, 9), "6.55")
    row = record_macro_rate(session, first, ent)
    assert Decimal(row.rate_cc) == Decimal(
        repr(simple_yield_to_continuous(Decimal("6.40"), 91))
    ).quantize(Decimal("1e-12"))
    assert record_macro_rate(session, first, ent).id == row.id  # identical retry
    record_macro_rate(session, second, ent)
    with pytest.raises(CapabilityError) as conflict:
        record_macro_rate(session, _rbi(date(2026, 12, 9), "7.00"), ent)
    assert conflict.value.code == "IMMUTABLE_RATE_CONFLICT"

    loaded = load_published_rates(
        session, RateBenchmarkId.RBI_TBILL_91D, datetime(2026, 12, 5, tzinfo=UTC)
    )
    assert [o.raw_yield_pct for o in loaded] == [Decimal("6.400000")]
    assert loaded[0].publication_ts_utc.tzinfo is not None

    with pytest.raises(CapabilityError) as no_store:
        record_macro_rate(session, _rbi(date(2026, 12, 3)), _entitlement(RBI_SOURCE, storage=False))
    assert no_store.value.code == "ENTITLEMENT_STORAGE_PROHIBITED"
    with pytest.raises(CapabilityError) as fbil:
        record_macro_rate(
            session, _fbil(date(2026, 12, 14)), _entitlement(FBIL_SOURCE, agreement=None)
        )
    assert fbil.value.code == "ENTITLEMENT_REQUIRED"
    session.close()


# ------------------------------------------------------------------------- migration 0012


def _alembic(db_url: str) -> Config:
    repo_root = Path(__file__).resolve().parent.parent
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_migration_0012_tables_constraints_and_roundtrip(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'm0012.db'}"
    cfg = _alembic(db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    assert {"macro_rates", "quant_calculation_runs"}.issubset(tables)
    checks = {c["name"] for c in inspect(engine).get_check_constraints("macro_rates")}
    assert {"ck_macro_rates_benchmark_id", "ck_macro_rates_verified_ref"}.issubset(checks)

    insert = text(
        "INSERT INTO macro_rates (source_id, benchmark_id, raw_yield_pct, rate_cc, tenor_days, "
        "observation_date, effective_date, publication_ts_utc, methodology_version, "
        "is_fallback_repeat, source_reference, verification_status, ingested_at_utc) VALUES "
        "(:sid, :bench, 6.5, 0.064, 91, '2026-12-09', '2026-12-09', '2026-12-09 12:30:00', "
        "'V1', 0, :ref, :ver, CURRENT_TIMESTAMP)"
    )
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO data_sources (source_id, provider_name, capability_tier, "
                "default_granularity, is_synthetic, notes) "
                "VALUES (:sid, 'SYN', 'OHLCV', '1d', 1, '')"
            ),
            {"sid": RBI_SOURCE.hex},
        )
        session.commit()
        bad_rows = [
            {"bench": "USER_EXPLICIT_CONSTANT", "ref": "x", "ver": "UNVERIFIED"},
            {"bench": "RBI_TBILL_91D", "ref": "N/A", "ver": "VERIFIED"},
            {"bench": "RBI_TBILL_91D", "ref": "", "ver": "VERIFIED"},
        ]
        for row in bad_rows:
            with pytest.raises(IntegrityError):
                session.execute(insert, {"sid": RBI_SOURCE.hex, **row})
            session.rollback()
        session.execute(
            insert,
            {"sid": RBI_SOURCE.hex, "bench": "RBI_TBILL_91D", "ref": "RBI DBIE", "ver": "VERIFIED"},
        )
        session.commit()
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO quant_calculation_runs (run_id, calculation_kind, "
                    "calculation_version, inputs_sha256, status, result_summary, created_at_utc) "
                    "VALUES (:rid, 'IV', 'S3B_CORE_V1', 'abc', 'VALID', '{}', CURRENT_TIMESTAMP)"
                ),
                {"rid": uuid.uuid4().hex},
            )
        session.rollback()
    engine.dispose()

    command.downgrade(cfg, "20261208_0011")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    assert "macro_rates" not in tables and "quant_calculation_runs" not in tables
    assert "monthly_index_tick_determinations" in tables  # Sprint 3A data untouched
    engine.dispose()
    command.upgrade(cfg, "head")


def test_orm_model_matches_migration_check_names() -> None:
    names = {c.name for c in MacroRateObservationModel.__table__.constraints if c.name}
    assert {
        "ck_macro_rates_benchmark_id",
        "ck_macro_rates_yield_range",
        "ck_macro_rates_verified_ref",
        "uq_macro_rates_benchmark_obs_method",
    }.issubset(names)
