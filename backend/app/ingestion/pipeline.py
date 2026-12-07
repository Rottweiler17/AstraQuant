"""Deterministic ingestion pipeline connecting MarketDataPort, QA, TimescaleDB & Parquet."""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    DerivativesContractModel,
    ExchangeSessionModel,
    IngestionBatchModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    LotSizeHistoryModel,
    OhlcvBarModel,
    OptionChainSnapshotModel,
    ProviderEntitlementModel,
)
from backend.app.domain.capabilities import FeatureCapability, ProviderEntitlement
from backend.app.domain.enums import AssetClass, EntitlementVerificationStatus
from backend.app.ingestion.fixtures import (
    SyntheticMarketDataAdapter,
    build_synthetic_instruments,
    build_synthetic_l1_bbo_only_fixture,
    build_synthetic_l1_trades_fixture,
    build_synthetic_l2_fixture,
    build_synthetic_l3_fixture,
    build_synthetic_ohlcv_fixture,
    synthetic_uuid,
)
from backend.app.ingestion.port import MarketDataPort
from backend.app.ingestion.qa import (
    DataQualityReport,
    compute_sha256_bytes,
    compute_sha256_file,
    run_bbo_qa,
    run_l2_qa,
    run_l3_qa,
    run_ohlcv_qa,
    run_option_chain_qa,
    run_trade_qa,
)
from backend.app.storage.parquet_store import ParquetArchiveStore


@dataclass(frozen=True)
class BatchIngestResult:
    """Summary of an executed ingestion batch."""

    batch_id: UUID
    dataset_kind: str
    storage_backend: str
    row_count: int
    checksum_sha256: str
    quality_report: DataQualityReport


def _upsert_stmt(
    session: Session, model: type[Any], values: list[dict[str, Any]], pk_cols: list[str]
) -> Any:
    """Build dialect-aware ON CONFLICT DO NOTHING insert for idempotent deterministic loads."""
    dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
    if dialect == "postgresql":
        return (
            postgresql.insert(model)
            .values(values)
            .on_conflict_do_nothing(index_elements=pk_cols)
        )
    return sqlite.insert(model).values(values).on_conflict_do_nothing(index_elements=pk_cols)


class IngestionPipeline:
    """Orchestrates capability-gated, QA-checked, deterministic ingestion."""

    def __init__(self, session: Session, parquet_store: ParquetArchiveStore) -> None:
        self._session = session
        self._parquet_store = parquet_store

    def register_source_and_entitlement(
        self,
        *,
        adapter: MarketDataPort,
        entitlement: ProviderEntitlement,
    ) -> None:
        """Persist DataSource, DataCapabilityProfile, and ProviderEntitlement idempotently."""
        profile = adapter.capability_profile
        existing_source = self._session.get(DataSourceModel, profile.source_id)
        if existing_source is None:
            self._session.add(
                DataSourceModel(
                    source_id=profile.source_id,
                    provider_name=adapter.provider_name,
                    capability_tier=profile.capability_tier.value,
                    default_granularity=(
                        "MBO"
                        if profile.order_event_stream_available
                        else (
                            f"MBP_{profile.depth_levels}"
                            if profile.depth_levels >= 2
                            else ("TICK" if profile.trade_data_available else "1m")
                        )
                    ),
                    is_synthetic=adapter.is_synthetic,
                    notes=(
                        "Deterministic synthetic test source (non-commercial)."
                        if adapter.is_synthetic
                        else "Local verified file source."
                    ),
                )
            )
            self._session.flush()
        if self._session.get(DataCapabilityProfileModel, profile.profile_id) is None:
            self._session.add(
                DataCapabilityProfileModel(
                    profile_id=profile.profile_id,
                    source_id=profile.source_id,
                    venue=profile.venue,
                    segment=profile.segment,
                    instrument_id=profile.instrument_id,
                    capability_tier=profile.capability_tier.value,
                    trade_data_available=profile.trade_data_available,
                    bbo_quotes_available=profile.bbo_quotes_available,
                    aggressor_side_available=profile.aggressor_side_available,
                    depth_levels=profile.depth_levels,
                    snapshot_cadence_ms=profile.snapshot_cadence_ms,
                    order_event_stream_avail=profile.order_event_stream_available,
                    historical_depth_available=profile.historical_depth_available,
                    historical_trade_available=profile.historical_trade_available,
                    effective_from=profile.effective_from,
                    effective_to=profile.effective_to,
                    entitlement_status=profile.entitlement_status.value,
                )
            )
        if self._session.get(ProviderEntitlementModel, entitlement.entitlement_id) is None:
            self._session.add(
                ProviderEntitlementModel(
                    entitlement_id=entitlement.entitlement_id,
                    source_id=entitlement.source_id,
                    data_product=entitlement.data_product,
                    permitted_use=entitlement.permitted_use,
                    permitted_storage=entitlement.permitted_storage,
                    permitted_display=entitlement.permitted_display,
                    permitted_simulation=entitlement.permitted_simulation,
                    redistribution_allowed=entitlement.redistribution_allowed,
                    retention_limit_days=entitlement.retention_limit_days,
                    agreement_reference=entitlement.agreement_reference,
                    approval_status=entitlement.approval_status.value,
                    effective_from=entitlement.effective_from,
                    effective_to=entitlement.effective_to,
                )
            )
        self._session.flush()

    def _record_batch_and_issues(
        self,
        *,
        batch_id: UUID,
        source_id: UUID,
        storage_backend: str,
        storage_uri: str,
        data_start_utc: datetime,
        data_end_utc: datetime,
        checksum_sha256: str,
        qa: DataQualityReport,
    ) -> None:
        if self._session.get(IngestionBatchModel, batch_id) is None:
            self._session.add(
                IngestionBatchModel(
                    batch_id=batch_id,
                    source_id=source_id,
                    storage_backend=storage_backend,
                    storage_uri=storage_uri,
                    data_start_utc=data_start_utc,
                    data_end_utc=data_end_utc,
                    row_count=qa.row_count,
                    checksum_sha256=checksum_sha256,
                    quality_summary=qa.to_summary_dict(),
                )
            )
        for idx, issue in enumerate(qa.issues):
            ev_id = synthetic_uuid(f"qa.{batch_id}.{idx}")
            if self._session.get(DataQualityEventModel, ev_id) is None:
                self._session.add(
                    DataQualityEventModel(
                        quality_event_id=ev_id,
                        source_id=issue.source_id,
                        event_ts_utc=issue.event_ts_utc,
                        event_type=issue.event_type,
                        severity=issue.severity,
                        description=issue.description,
                    )
                )
        self._session.flush()

    def ingest_adapter(
        self,
        *,
        adapter: MarketDataPort,
        venue: str = "NSE",
        base_symbol: str = "NIFTY",
        batch_seed: str = "default",
    ) -> list[BatchIngestResult]:
        """Ingest all supported datasets exposed by a MarketDataPort adapter."""
        profile = adapter.capability_profile
        if profile.entitlement_status != EntitlementVerificationStatus.VERIFIED:
            profile.require(FeatureCapability.COARSE_VOLUME_PROFILE)

        results: list[BatchIngestResult] = []

        # 1. OHLCV bars -> PostgreSQL / TimescaleDB
        ohlcv_rows = adapter.load_ohlcv()
        if ohlcv_rows:
            qa = run_ohlcv_qa(ohlcv_rows, profile.source_id)
            serialized = json.dumps(
                [r.model_dump(mode="json") for r in ohlcv_rows], sort_keys=True
            ).encode("utf-8")
            checksum = compute_sha256_bytes(serialized)
            batch_id = synthetic_uuid(f"batch.ohlcv.{profile.source_id}.{batch_seed}")
            db_values = [
                {
                    "ts_exchange_utc": r.ts_exchange_utc,
                    "ts_receipt_utc": r.ts_receipt_utc,
                    "instrument_id": r.instrument_id,
                    "timeframe": r.timeframe,
                    "source_id": r.source_id,
                    "raw_source_ref": r.raw_source_ref,
                    "open": r.open,
                    "high": r.high,
                    "low": r.low,
                    "close": r.close,
                    "volume": r.volume,
                    "open_interest": r.open_interest,
                    "vwap": r.vwap,
                    "quality_flags": r.quality_flags | qa.quality_flag_mask,
                }
                for r in ohlcv_rows
            ]
            self._session.execute(
                _upsert_stmt(
                    self._session,
                    OhlcvBarModel,
                    db_values,
                    ["instrument_id", "timeframe", "ts_exchange_utc", "source_id"],
                )
            )
            self._record_batch_and_issues(
                batch_id=batch_id,
                source_id=profile.source_id,
                storage_backend="TIMESCALEDB",
                storage_uri="table://ohlcv_bars",
                data_start_utc=min(r.ts_exchange_utc for r in ohlcv_rows),
                data_end_utc=max(r.ts_exchange_utc for r in ohlcv_rows),
                checksum_sha256=checksum,
                qa=qa,
            )
            results.append(
                BatchIngestResult(
                    batch_id=batch_id,
                    dataset_kind="ohlcv_bars",
                    storage_backend="TIMESCALEDB",
                    row_count=len(ohlcv_rows),
                    checksum_sha256=checksum,
                    quality_report=qa,
                )
            )

        # 2. Option-chain snapshots (>= 60s -> TimescaleDB, < 60s -> Parquet)
        chain_rows = adapter.load_option_chain()
        if chain_rows:
            ts_rows = [r for r in chain_rows if r.cadence_sec >= 60]
            pq_rows = [r for r in chain_rows if r.cadence_sec < 60]

            if ts_rows:
                qa_ts = run_option_chain_qa(ts_rows, profile.source_id)
                serialized = json.dumps(
                    [r.model_dump(mode="json") for r in ts_rows], sort_keys=True
                ).encode("utf-8")
                checksum = compute_sha256_bytes(serialized)
                batch_id = synthetic_uuid(f"batch.optchain.ts.{profile.source_id}.{batch_seed}")
                self._session.execute(
                    _upsert_stmt(
                        self._session,
                        OptionChainSnapshotModel,
                        [
                            {
                                "ts_exchange_utc": r.ts_exchange_utc,
                                "ts_receipt_utc": r.ts_receipt_utc,
                                "instrument_id": r.instrument_id,
                                "underlying_id": r.underlying_id,
                                "source_id": r.source_id,
                                "cadence_sec": r.cadence_sec,
                                "expiry_date": r.expiry_date,
                                "strike_price": r.strike_price,
                                "contract_type": r.contract_type,
                                "underlying_spot": r.underlying_spot,
                                "synthetic_fut": r.synthetic_fut,
                                "bid_px": r.bid_px,
                                "ask_px": r.ask_px,
                                "last_px": r.last_px,
                                "volume": r.volume,
                                "open_interest": r.open_interest,
                                "iv": r.iv,
                                "delta": r.delta,
                                "gamma": r.gamma,
                                "theta": r.theta,
                                "vega": r.vega,
                                "rho": r.rho,
                                "greeks_inferred": r.greeks_inferred,
                                "calculation_version": r.calculation_version,
                            }
                            for r in ts_rows
                        ],
                        ["instrument_id", "cadence_sec", "ts_exchange_utc", "source_id"],
                    )
                )
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="TIMESCALEDB",
                    storage_uri="table://option_chain_snapshots",
                    data_start_utc=min(r.ts_exchange_utc for r in ts_rows),
                    data_end_utc=max(r.ts_exchange_utc for r in ts_rows),
                    checksum_sha256=checksum,
                    qa=qa_ts,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="option_chain_snapshots",
                        storage_backend="TIMESCALEDB",
                        row_count=len(ts_rows),
                        checksum_sha256=checksum,
                        quality_report=qa_ts,
                    )
                )

            if pq_rows:
                qa_pq = run_option_chain_qa(pq_rows, profile.source_id)
                batch_id = synthetic_uuid(f"batch.optchain.pq.{profile.source_id}.{batch_seed}")
                paths = self._parquet_store.write_option_chain_subminute(
                    records=pq_rows, venue=venue, base_symbol=base_symbol, batch_id=batch_id
                )
                checksum = compute_sha256_file(paths[0])
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=paths[0].relative_to(self._parquet_store.root_dir).as_posix(),
                    data_start_utc=min(r.ts_exchange_utc for r in pq_rows),
                    data_end_utc=max(r.ts_exchange_utc for r in pq_rows),
                    checksum_sha256=checksum,
                    qa=qa_pq,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="option_chain_subminute",
                        storage_backend="PARQUET",
                        row_count=len(pq_rows),
                        checksum_sha256=checksum,
                        quality_report=qa_pq,
                    )
                )

        # 3. L1+ Trade prints -> Parquet
        if profile.supports(FeatureCapability.TICK_EXACT_VOLUME_PROFILE)[0]:
            trades = adapter.load_trades()
            if trades:
                qa = run_trade_qa(trades, profile.source_id)
                batch_id = synthetic_uuid(f"batch.trades.{profile.source_id}.{batch_seed}")
                paths = self._parquet_store.write_tick_trades(
                    records=trades, venue=venue, base_symbol=base_symbol, batch_id=batch_id
                )
                checksum = compute_sha256_file(paths[0])
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=paths[0].relative_to(self._parquet_store.root_dir).as_posix(),
                    data_start_utc=min(r.ts_exchange_utc for r in trades),
                    data_end_utc=max(r.ts_exchange_utc for r in trades),
                    checksum_sha256=checksum,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="tick_trades",
                        storage_backend="PARQUET",
                        row_count=len(trades),
                        checksum_sha256=checksum,
                        quality_report=qa,
                    )
                )

        # 4. L1+ BBO quotes -> Parquet
        if profile.supports(FeatureCapability.SPREAD_QUOTE_MONITORING)[0]:
            bbo = adapter.load_bbo_quotes()
            if bbo:
                qa = run_bbo_qa(bbo, profile.source_id)
                batch_id = synthetic_uuid(f"batch.bbo.{profile.source_id}.{batch_seed}")
                paths = self._parquet_store.write_bbo_quotes(
                    records=bbo, venue=venue, base_symbol=base_symbol, batch_id=batch_id
                )
                checksum = compute_sha256_file(paths[0])
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=paths[0].relative_to(self._parquet_store.root_dir).as_posix(),
                    data_start_utc=min(r.ts_exchange_utc for r in bbo),
                    data_end_utc=max(r.ts_exchange_utc for r in bbo),
                    checksum_sha256=checksum,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="bbo_quotes",
                        storage_backend="PARQUET",
                        row_count=len(bbo),
                        checksum_sha256=checksum,
                        quality_report=qa,
                    )
                )

        # 5. L2 MBP snapshots -> Parquet
        if profile.supports(FeatureCapability.L2_ORDERBOOK_ANALYTICS)[0]:
            l2_snaps = adapter.load_l2_snapshots()
            if l2_snaps:
                qa = run_l2_qa(l2_snaps, profile.source_id)
                batch_id = synthetic_uuid(f"batch.l2.{profile.source_id}.{batch_seed}")
                paths = self._parquet_store.write_l2_snapshots(
                    records=l2_snaps, venue=venue, base_symbol=base_symbol, batch_id=batch_id
                )
                checksum = compute_sha256_file(paths[0])
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=paths[0].relative_to(self._parquet_store.root_dir).as_posix(),
                    data_start_utc=min(r.ts_exchange_utc for r in l2_snaps),
                    data_end_utc=max(r.ts_exchange_utc for r in l2_snaps),
                    checksum_sha256=checksum,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="l2_orderbook_snapshots",
                        storage_backend="PARQUET",
                        row_count=len(l2_snaps),
                        checksum_sha256=checksum,
                        quality_report=qa,
                    )
                )

        # 6. L3 MBO order events -> Parquet
        if profile.supports(FeatureCapability.L3_ORDER_EVENT_REPLAY)[0]:
            l3_events = adapter.load_l3_events()
            if l3_events:
                qa = run_l3_qa(l3_events, profile.source_id)
                batch_id = synthetic_uuid(f"batch.l3.{profile.source_id}.{batch_seed}")
                paths = self._parquet_store.write_l3_events(
                    records=l3_events, venue=venue, base_symbol=base_symbol, batch_id=batch_id
                )
                checksum = compute_sha256_file(paths[0])
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=paths[0].relative_to(self._parquet_store.root_dir).as_posix(),
                    data_start_utc=min(r.ts_exchange_utc for r in l3_events),
                    data_end_utc=max(r.ts_exchange_utc for r in l3_events),
                    checksum_sha256=checksum,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="l3_orderbook_events",
                        storage_backend="PARQUET",
                        row_count=len(l3_events),
                        checksum_sha256=checksum,
                        quality_report=qa,
                    )
                )

        self._session.commit()
        return results


def seed_synthetic_workspace(
    session: Session, parquet_store: ParquetArchiveStore
) -> list[BatchIngestResult]:
    """Seed deterministic synthetic instruments and OHLCV/L1/L2/L3 fixtures idempotently."""
    for spec in build_synthetic_instruments():
        if session.get(InstrumentModel, spec.instrument_id) is None:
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
            session.flush()
            session.add(
                InstrumentSnapshotModel(
                    snapshot_id=synthetic_uuid(f"snap.{spec.instrument_id}"),
                    instrument_id=spec.instrument_id,
                    as_of_date=date(2026, 12, 7),
                    provider_id="SYNTHETIC_MASTER_SEED",
                    provider_token=f"SYNTH-{spec.identifier.base_symbol}",
                    lot_size=spec.lot_size,
                    tick_size=spec.tick_size,
                    metadata_json={"is_synthetic": True},
                )
            )
        if (
            spec.identifier.asset_class in (AssetClass.FUTURE, AssetClass.OPTION)
            and spec.underlying_id is not None
            and spec.contract_type is not None
            and spec.expiry_cycle is not None
            and spec.identifier.expiry_date is not None
            and session.get(DerivativesContractModel, spec.instrument_id) is None
        ):
            session.add(
                DerivativesContractModel(
                    instrument_id=spec.instrument_id,
                    underlying_id=spec.underlying_id,
                    contract_type=spec.contract_type.value,
                    expiry_date=spec.identifier.expiry_date,
                    expiry_cycle=spec.expiry_cycle.value,
                    strike_price=spec.identifier.strike_price,
                    exercise_style="EUROPEAN",
                    listing_date=date(2026, 10, 1),
                    is_expired=False,
                )
            )

    for sym, lot in (("NIFTY", 75), ("BANKNIFTY", 30)):
        existing_lot = session.execute(
            select(LotSizeHistoryModel).where(
                LotSizeHistoryModel.venue == "NSE",
                LotSizeHistoryModel.base_symbol == sym,
                LotSizeHistoryModel.effective_from == date(2026, 1, 1),
            )
        ).scalar_one_or_none()
        if existing_lot is None:
            session.add(
                LotSizeHistoryModel(
                    venue="NSE",
                    base_symbol=sym,
                    effective_from=date(2026, 1, 1),
                    lot_size=lot,
                    source_circular_ref="SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR",
                )
            )

    existing_sess = session.execute(
        select(ExchangeSessionModel).where(
            ExchangeSessionModel.venue == "NSE",
            ExchangeSessionModel.session_date == date(2026, 12, 7),
        )
    ).scalar_one_or_none()
    if existing_sess is None:
        session.add(
            ExchangeSessionModel(
                venue="NSE",
                session_date=date(2026, 12, 7),
                session_type="REGULAR",
                preopen_start_utc=datetime(2026, 12, 7, 3, 30, tzinfo=UTC),
                regular_start_utc=datetime(2026, 12, 7, 3, 45, tzinfo=UTC),
                regular_end_utc=datetime(2026, 12, 7, 10, 0, tzinfo=UTC),
                notes="Synthetic IST 09:15-15:30 converted to UTC",
            )
        )
    session.commit()

    pipeline = IngestionPipeline(session=session, parquet_store=parquet_store)
    adapters: list[SyntheticMarketDataAdapter] = [
        build_synthetic_ohlcv_fixture(),
        build_synthetic_l1_bbo_only_fixture(),
        build_synthetic_l1_trades_fixture(),
        build_synthetic_l2_fixture(),
        build_synthetic_l3_fixture(),
    ]
    all_results: list[BatchIngestResult] = []
    for adapter in adapters:
        pipeline.register_source_and_entitlement(adapter=adapter, entitlement=adapter.entitlement)
        all_results.extend(
            pipeline.ingest_adapter(
                adapter=adapter, venue="NSE", base_symbol="NIFTY", batch_seed="v1"
            )
        )

    # Also log one deterministic synthetic QA notice if none exist yet so Data Health UI shows
    # QA diagnostics clearly without breaking clean batch assertions
    session.commit()
    return all_results
