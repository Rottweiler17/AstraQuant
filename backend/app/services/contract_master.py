"""NSE reference rules seeding and immutable NEATFO/CSV/JSON contract-master ingestion."""

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ImmutableBatchConflictError
from backend.app.db.models import (
    ContractSpecificationModel,
    DerivativesContractModel,
    ExpiryCalendarModel,
    FuturesOptionsLinkModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    LotSizeHistoryModel,
    StrikeSchemeModel,
    TickSizeHistoryModel,
)
from backend.app.domain.contracts import (
    InstrumentMasterSnapshotRecord,
    MasterIngestionSummary,
)
from backend.app.domain.enums import (
    AssetClass,
    ContractType,
    ExpiryCycle,
    VerificationStatus,
)
from backend.app.domain.instruments import InstrumentId

_NNF_EPOCH = date(1980, 1, 1)


def deterministic_instrument_uuid(canonical_symbol: str) -> UUID:
    """Derive a stable UUID5 for any canonical instrument symbol."""
    return uuid5(NAMESPACE_URL, f"astraquant:instrument:{canonical_symbol}")


def deterministic_snapshot_uuid(
    instrument_id: UUID, as_of_date: date, provider_id: str
) -> UUID:
    """Derive a stable UUID5 for an immutable (instrument, as_of_date, provider_id) snapshot."""
    return uuid5(
        NAMESPACE_URL,
        f"astraquant:snapshot:{instrument_id}:{as_of_date.isoformat()}:{provider_id}",
    )


def _deterministic_link_uuid(
    underlying_id: UUID, expiry_date: date, expiry_cycle: str, strike_price: Decimal
) -> UUID:
    return uuid5(
        NAMESPACE_URL,
        f"astraquant:folink:{underlying_id}:{expiry_date.isoformat()}:{expiry_cycle}:{strike_price}",
    )


def _ensure_underlying_index(session: Session, venue: str, segment: str, base_symbol: str) -> UUID:
    ident = InstrumentId(venue=venue, asset_class=AssetClass.INDEX, base_symbol=base_symbol)
    existing = session.execute(
        select(InstrumentModel).where(InstrumentModel.canonical_symbol == ident.canonical_symbol)
    ).scalar_one_or_none()
    if existing is not None:
        return existing.instrument_id

    inst_id = deterministic_instrument_uuid(ident.canonical_symbol)
    session.add(
        InstrumentModel(
            instrument_id=inst_id,
            canonical_symbol=ident.canonical_symbol,
            venue=venue,
            segment=segment,
            asset_class=AssetClass.INDEX.value,
            base_symbol=base_symbol,
            quote_currency="INR",
            tick_size=Decimal("0.05"),
            contract_multiplier=Decimal("1"),
            is_active=True,
        )
    )
    session.flush()
    return inst_id


def seed_nse_reference_rules(session: Session) -> dict[str, int]:
    """Idempotently seed official verified NSE circular rules & unverified historical gaps."""
    inserted = 0

    for placeholder in (
        session.execute(
            select(LotSizeHistoryModel).where(
                LotSizeHistoryModel.source_circular_ref
                == "SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR"
            )
        )
        .scalars()
        .all()
    ):
        placeholder.verification_status = VerificationStatus.UNVERIFIED.value

    for sym in ("NIFTY", "BANKNIFTY"):
        _ensure_underlying_index(session, "NSE", "CM", sym)

    lot_rows: list[dict[str, object]] = [
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "effective_from": date(2024, 11, 20),
            "effective_to": date(2025, 12, 30),
            "lot_size": 75,
            "source_circular_ref": "NSE/FAOP/64625",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Revised 25 -> 75 per NSE/FAOP/64625 (SEBI/HO/MRD/TPD/P/CIR/2024/132).",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "effective_from": date(2025, 12, 31),
            "effective_to": None,
            "lot_size": 65,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": (
                "Revised 75 -> 65 per NSE/FAOP/70616 (effective 2025-10-28 EOD for new series; "
                "all remaining quarterly/long series transition after 2025-12-30 EOD)."
            ),
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "effective_from": date(2024, 11, 20),
            "effective_to": date(2025, 4, 24),
            "lot_size": 30,
            "source_circular_ref": "NSE/FAOP/64625",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Revised 15 -> 30 per NSE/FAOP/64625 (effective 2024-11-20).",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "effective_from": date(2025, 4, 25),
            "effective_to": date(2025, 12, 30),
            "lot_size": 35,
            "source_circular_ref": "NSE/FAOP/67372",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Periodic review revised 30 -> 35 per NSE/FAOP/67372 (effective 2025-04-25).",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "effective_from": date(2025, 12, 31),
            "effective_to": None,
            "lot_size": 30,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": (
                "Revised 35 -> 30 per NSE/FAOP/70616 (effective 2025-10-28 EOD for new series; "
                "all series transitioned after 2025-12-30 EOD)."
            ),
        },
    ]
    for item in lot_rows:
        existing_lot = session.execute(
            select(LotSizeHistoryModel).where(
                LotSizeHistoryModel.venue == item["venue"],
                LotSizeHistoryModel.base_symbol == item["base_symbol"],
                LotSizeHistoryModel.effective_from == item["effective_from"],
            )
        ).scalar_one_or_none()
        if existing_lot is None:
            session.add(LotSizeHistoryModel(**item))
            inserted += 1

    spec_rows: list[dict[str, object]] = [
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "effective_from": date(2024, 11, 20),
            "effective_to": date(2025, 8, 31),
            "expiry_weekday": "THURSDAY",
            "holiday_adjustment_rule": "PRECEDING_TRADING_DAY",
            "weekly_enabled": True,
            "monthly_enabled": True,
            "quarterly_enabled": True,
            "exercise_style": "EUROPEAN",
            "source_circular_ref": "NSE/FAOP/64625 + SEBI/HO/MRD/TPD/P/CIR/2024/132",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": (
                "Benchmark weekly & monthly index contracts on Thursday prior to Sept 2025."
            ),
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "effective_from": date(2025, 9, 1),
            "effective_to": None,
            "expiry_weekday": "TUESDAY",
            "holiday_adjustment_rule": "PRECEDING_TRADING_DAY",
            "weekly_enabled": True,
            "monthly_enabled": True,
            "quarterly_enabled": True,
            "exercise_style": "EUROPEAN",
            "source_circular_ref": "NSE/FAOP/68589 / NSE/FAOP/68685 / NSE/FAOP/68747",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Aligned weekly, monthly, quarterly & half-yearly NIFTY expiry to Tuesday.",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "effective_from": date(2024, 11, 14),
            "effective_to": date(2025, 8, 31),
            "expiry_weekday": "THURSDAY",
            "holiday_adjustment_rule": "PRECEDING_TRADING_DAY",
            "weekly_enabled": False,
            "monthly_enabled": True,
            "quarterly_enabled": True,
            "exercise_style": "EUROPEAN",
            "source_circular_ref": "NSE/FAOP/64506",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Weekly contracts discontinued after 2024-11-13; monthly/quarterly retained.",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "effective_from": date(2025, 9, 1),
            "effective_to": None,
            "expiry_weekday": "TUESDAY",
            "holiday_adjustment_rule": "PRECEDING_TRADING_DAY",
            "weekly_enabled": False,
            "monthly_enabled": True,
            "quarterly_enabled": True,
            "exercise_style": "EUROPEAN",
            "source_circular_ref": "NSE/FAOP/64506 + NSE/FAOP/68747",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Monthly & quarterly BANKNIFTY expiry aligned to last Tuesday.",
        },
    ]
    for item in spec_rows:
        existing_spec = session.execute(
            select(ContractSpecificationModel).where(
                ContractSpecificationModel.venue == item["venue"],
                ContractSpecificationModel.base_symbol == item["base_symbol"],
                ContractSpecificationModel.effective_from == item["effective_from"],
            )
        ).scalar_one_or_none()
        if existing_spec is None:
            session.add(ContractSpecificationModel(**item))
            inserted += 1

    tick_rows: list[dict[str, object]] = []
    for sym in ("NIFTY", "BANKNIFTY"):
        tick_rows.extend(
            [
                {
                    "venue": "NSE",
                    "base_symbol": sym,
                    "contract_type": "FUT",
                    "effective_from": date(2024, 1, 1),
                    "effective_to": date(2025, 4, 14),
                    "min_underlying_level": Decimal("0"),
                    "max_underlying_level": None,
                    "tick_size": Decimal("0.05"),
                    "source_circular_ref": "REF-GAP-003 (UNVERIFIED_PRE_2025_CIRCULAR)",
                    "verification_status": VerificationStatus.UNVERIFIED.value,
                    "notes": "Pre-2025-04-15 circular number pending direct verification.",
                },
                {
                    "venue": "NSE",
                    "base_symbol": sym,
                    "contract_type": "FUT",
                    "effective_from": date(2025, 4, 15),
                    "effective_to": None,
                    "min_underlying_level": Decimal("0"),
                    "max_underlying_level": Decimal("15000"),
                    "tick_size": Decimal("0.05"),
                    "source_circular_ref": "NSE/FAOP/67135",
                    "verification_status": VerificationStatus.VERIFIED.value,
                    "notes": "FUTIDX Tier 1 (underlying month-end close <= 15,000).",
                },
                {
                    "venue": "NSE",
                    "base_symbol": sym,
                    "contract_type": "FUT",
                    "effective_from": date(2025, 4, 15),
                    "effective_to": None,
                    "min_underlying_level": Decimal("15000.0001"),
                    "max_underlying_level": Decimal("30000"),
                    "tick_size": Decimal("0.10"),
                    "source_circular_ref": "NSE/FAOP/67135",
                    "verification_status": VerificationStatus.VERIFIED.value,
                    "notes": "FUTIDX Tier 2 (> 15,000 to 30,000).",
                },
                {
                    "venue": "NSE",
                    "base_symbol": sym,
                    "contract_type": "FUT",
                    "effective_from": date(2025, 4, 15),
                    "effective_to": None,
                    "min_underlying_level": Decimal("30000.0001"),
                    "max_underlying_level": None,
                    "tick_size": Decimal("0.20"),
                    "source_circular_ref": "NSE/FAOP/67135",
                    "verification_status": VerificationStatus.VERIFIED.value,
                    "notes": "FUTIDX Tier 3 (> 30,000).",
                },
                {
                    "venue": "NSE",
                    "base_symbol": sym,
                    "contract_type": "OPT",
                    "effective_from": date(2025, 4, 15),
                    "effective_to": None,
                    "min_underlying_level": Decimal("0"),
                    "max_underlying_level": None,
                    "tick_size": Decimal("0.05"),
                    "source_circular_ref": "NSE/FAOP/67135",
                    "verification_status": VerificationStatus.VERIFIED.value,
                    "notes": "Uniform OPTIDX option tick size INR 0.05.",
                },
            ]
        )
    for item in tick_rows:
        existing_tick = session.execute(
            select(TickSizeHistoryModel).where(
                TickSizeHistoryModel.venue == item["venue"],
                TickSizeHistoryModel.base_symbol == item["base_symbol"],
                TickSizeHistoryModel.contract_type == item["contract_type"],
                TickSizeHistoryModel.effective_from == item["effective_from"],
                TickSizeHistoryModel.min_underlying_level == item["min_underlying_level"],
            )
        ).scalar_one_or_none()
        if existing_tick is None:
            session.add(TickSizeHistoryModel(**item))
            inserted += 1

    scheme_rows: list[dict[str, object]] = [
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": ExpiryCycle.WEEKLY.value,
            "effective_from": date(2024, 11, 20),
            "effective_to": None,
            "strike_interval": Decimal("50"),
            "itm_count": 35,
            "atm_count": 1,
            "otm_count": 35,
            "milestone_interval": None,
            "source_circular_ref": "NSE Index Derivatives Spec (REF-EXCH-001G)",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "NIFTY short-term weekly 50-point interval (35-1-35).",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": ExpiryCycle.MONTHLY.value,
            "effective_from": date(2024, 11, 20),
            "effective_to": None,
            "strike_interval": Decimal("50"),
            "itm_count": 35,
            "atm_count": 1,
            "otm_count": 35,
            "milestone_interval": None,
            "source_circular_ref": "NSE Index Derivatives Spec (REF-EXCH-001G)",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "NIFTY monthly 50-point interval (35-1-35).",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": ExpiryCycle.WEEKLY.value,
            "effective_from": date(2023, 3, 24),
            "effective_to": date(2024, 11, 13),
            "strike_interval": Decimal("100"),
            "itm_count": 12,
            "atm_count": 1,
            "otm_count": 12,
            "milestone_interval": None,
            "source_circular_ref": "NSE/FAOP/55756",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "BANKNIFTY weekly 100-point interval revised 25-1-25 -> 12-1-12.",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": ExpiryCycle.MONTHLY.value,
            "effective_from": date(2024, 11, 14),
            "effective_to": None,
            "strike_interval": Decimal("100"),
            "itm_count": 50,
            "atm_count": 1,
            "otm_count": 50,
            "milestone_interval": Decimal("500"),
            "source_circular_ref": "NSE Index Derivatives Spec (REF-EXCH-001G)",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "BANKNIFTY monthly 100-point interval (50-1-50) + 500 milestones (15-1-15).",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": ExpiryCycle.QUARTERLY.value,
            "effective_from": date(2024, 11, 14),
            "effective_to": None,
            "strike_interval": Decimal("1000"),
            "itm_count": 5,
            "atm_count": 1,
            "otm_count": 5,
            "milestone_interval": None,
            "source_circular_ref": "NSE Index Derivatives Spec (REF-EXCH-001G)",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "BANKNIFTY quarterly 1000-point interval (5-1-5).",
        },
    ]
    for item in scheme_rows:
        existing_scheme = session.execute(
            select(StrikeSchemeModel).where(
                StrikeSchemeModel.venue == item["venue"],
                StrikeSchemeModel.base_symbol == item["base_symbol"],
                StrikeSchemeModel.expiry_cycle == item["expiry_cycle"],
                StrikeSchemeModel.effective_from == item["effective_from"],
            )
        ).scalar_one_or_none()
        if existing_scheme is None:
            session.add(StrikeSchemeModel(**item))
            inserted += 1

    session.commit()
    return {"rules_inserted": inserted}


def _parse_neatfo_expiry(raw_expiry: str) -> date:
    cleaned = raw_expiry.strip()
    if cleaned.isdigit():
        return (
            datetime(1980, 1, 1, tzinfo=UTC) + timedelta(seconds=int(cleaned))
        ).date()
    return date.fromisoformat(cleaned)


def parse_neatfo_contract_txt(
    raw_text: str,
    *,
    as_of_date: date,
    provider_id: str,
    source_reference: str = "NEATFO contract.txt",
    strike_divisor: int = 100,
    is_synthetic: bool = False,
) -> tuple[list[InstrumentMasterSnapshotRecord], int]:
    """Parse NSE NEATFO pipe-delimited contract master text, filtering out NSETEST symbols."""
    records: list[InstrumentMasterSnapshotRecord] = []
    filtered_test = 0
    for idx, line in enumerate(raw_text.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        fields = [part.strip() for part in stripped.split("|")]
        if idx == 0 and fields[0].upper() == "NEATFO":
            continue
        if len(fields) < 9:
            raise ValueError(
                f"NEATFO contract line {idx + 1} expected >= 9 pipe fields, got {len(fields)}"
            )
        token, inst_type, symbol, raw_expiry, raw_strike, opt_type, raw_lot, raw_tick = fields[:8]
        cycle_raw = fields[8].upper() if fields[8] else "MONTHLY"

        if symbol.upper().endswith("NSETEST"):
            filtered_test += 1
            continue

        inst_type_upper = inst_type.upper()
        if inst_type_upper not in ("FUTIDX", "OPTIDX"):
            continue

        expiry_date = _parse_neatfo_expiry(raw_expiry)
        expiry_cycle = ExpiryCycle(cycle_raw)
        if inst_type_upper == "FUTIDX":
            contract_type = ContractType.FUT
            strike_price: Decimal | None = None
        else:
            contract_type = ContractType(opt_type.upper())
            strike_price = (
                Decimal(raw_strike) / Decimal(strike_divisor)
                if "." not in raw_strike
                else Decimal(raw_strike)
            )

        records.append(
            InstrumentMasterSnapshotRecord(
                venue="NSE",
                segment="NFO",
                base_symbol=symbol.upper(),
                contract_type=contract_type,
                expiry_date=expiry_date,
                expiry_cycle=expiry_cycle,
                strike_price=strike_price,
                as_of_date=as_of_date,
                provider_id=provider_id,
                provider_token=token,
                lot_size=int(raw_lot),
                tick_size=Decimal(raw_tick),
                is_expired=expiry_date < as_of_date,
                is_synthetic=is_synthetic,
                source_reference=source_reference,
                verification_status=(
                    VerificationStatus.UNVERIFIED
                    if is_synthetic
                    else VerificationStatus.VERIFIED
                ),
            )
        )
    return records, filtered_test


class ContractMasterIngestionService:
    """Immutable point-in-time contract master ingestion & F&O linkage builder."""

    def ingest_master_file(
        self,
        session: Session,
        *,
        file_path: Path,
        allowed_root: Path,
        as_of_date: date,
        provider_id: str,
        file_format: str = "NEATFO_TXT",
        is_synthetic: bool = False,
    ) -> MasterIngestionSummary:
        """Load and ingest a contract master file after strict path-traversal validation."""
        resolved_root = allowed_root.resolve()
        resolved_file = file_path.resolve()
        if not resolved_file.is_relative_to(resolved_root):
            raise ValueError(
                f"Rejected contract master path outside allowed root: '{resolved_file}'"
            )
        raw_bytes = resolved_file.read_bytes()
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        text = raw_bytes.decode("utf-8")

        filtered_test = 0
        if file_format.upper() == "NEATFO_TXT":
            records, filtered_test = parse_neatfo_contract_txt(
                text,
                as_of_date=as_of_date,
                provider_id=provider_id,
                source_reference=resolved_file.name,
                is_synthetic=is_synthetic,
            )
        elif file_format.upper() == "JSON":
            payload = json.loads(text)
            records = [InstrumentMasterSnapshotRecord.model_validate(item) for item in payload]
        else:
            raise ValueError(f"Unsupported contract master format: '{file_format}'")

        return self.ingest_snapshot_records(
            session,
            records,
            source_sha256=sha256,
            records_filtered_test=filtered_test,
        )

    def ingest_snapshot_records(
        self,
        session: Session,
        records: Sequence[InstrumentMasterSnapshotRecord],
        *,
        source_sha256: str | None = None,
        records_filtered_test: int = 0,
    ) -> MasterIngestionSummary:
        """Persist immutable contract-master snapshots and rebuild F&O linkages."""
        if not records:
            raise ValueError("Cannot ingest empty contract master snapshot batch")

        computed_sha = source_sha256 or hashlib.sha256(
            json.dumps([r.model_dump(mode="json") for r in records], sort_keys=True).encode("utf-8")
        ).hexdigest()

        as_of_date = records[0].as_of_date
        provider_id = records[0].provider_id

        instruments_created = 0
        snapshots_inserted = 0
        snapshots_skipped_idempotent = 0

        # Track futures and option IDs by (underlying_id, expiry_date, expiry_cycle) for linkage.
        futures_by_key: dict[tuple[UUID, date, str], UUID] = {}
        options_by_strike: dict[
            tuple[UUID, date, str, Decimal], dict[str, UUID | None]
        ] = {}

        for rec in records:
            if rec.as_of_date != as_of_date or rec.provider_id != provider_id:
                raise ValueError("All records in one master batch must share as_of_date & provider")

            underlying_id = _ensure_underlying_index(
                session, rec.venue, "CM", rec.base_symbol
            )
            asset_class = (
                AssetClass.FUTURE
                if rec.contract_type == ContractType.FUT
                else AssetClass.OPTION
            )
            ident = InstrumentId(
                venue=rec.venue,
                asset_class=asset_class,
                base_symbol=rec.base_symbol,
                expiry_date=rec.expiry_date,
                strike_price=rec.strike_price,
                option_type=(
                    rec.contract_type.value
                    if rec.contract_type in (ContractType.CE, ContractType.PE)
                    else None
                ),
            )
            inst_row = session.execute(
                select(InstrumentModel).where(
                    InstrumentModel.canonical_symbol == ident.canonical_symbol
                )
            ).scalar_one_or_none()
            if inst_row is None:
                inst_id = deterministic_instrument_uuid(ident.canonical_symbol)
                inst_row = InstrumentModel(
                    instrument_id=inst_id,
                    canonical_symbol=ident.canonical_symbol,
                    venue=rec.venue,
                    segment=rec.segment,
                    asset_class=asset_class.value,
                    base_symbol=rec.base_symbol,
                    quote_currency="INR",
                    tick_size=rec.tick_size,
                    contract_multiplier=Decimal(rec.lot_size),
                    valid_from_date=rec.listing_date,
                    valid_to_date=rec.expiry_date,
                    is_active=not rec.is_expired,
                )
                session.add(inst_row)
                session.flush()
                instruments_created += 1
            else:
                inst_id = inst_row.instrument_id

            existing_snap = session.execute(
                select(InstrumentSnapshotModel).where(
                    InstrumentSnapshotModel.instrument_id == inst_id,
                    InstrumentSnapshotModel.as_of_date == rec.as_of_date,
                    InstrumentSnapshotModel.provider_id == rec.provider_id,
                )
            ).scalar_one_or_none()
            if existing_snap is not None:
                same_lot = existing_snap.lot_size == rec.lot_size
                same_tick = existing_snap.tick_size == rec.tick_size
                same_tok = existing_snap.provider_token == rec.provider_token
                if not (same_lot and same_tick and same_tok):
                    raise ImmutableBatchConflictError(
                        f"Immutable snapshot conflict for {ident.canonical_symbol} "
                        f"on {rec.as_of_date} from {rec.provider_id}"
                    )
                snapshots_skipped_idempotent += 1
            else:
                session.add(
                    InstrumentSnapshotModel(
                        snapshot_id=deterministic_snapshot_uuid(
                            inst_id, rec.as_of_date, rec.provider_id
                        ),
                        instrument_id=inst_id,
                        as_of_date=rec.as_of_date,
                        provider_id=rec.provider_id,
                        provider_token=rec.provider_token,
                        lot_size=rec.lot_size,
                        tick_size=rec.tick_size,
                        source_sha256=computed_sha,
                        source_reference=rec.source_reference,
                        verification_status=rec.verification_status.value,
                        metadata_json={
                            "is_synthetic": rec.is_synthetic,
                            "expiry_cycle": rec.expiry_cycle.value,
                            "source_reference": rec.source_reference,
                        },
                    )
                )
                snapshots_inserted += 1

            existing_deriv = session.get(DerivativesContractModel, inst_id)
            if existing_deriv is None:
                session.add(
                    DerivativesContractModel(
                        instrument_id=inst_id,
                        underlying_id=underlying_id,
                        contract_type=rec.contract_type.value,
                        expiry_date=rec.expiry_date,
                        expiry_cycle=rec.expiry_cycle.value,
                        strike_price=rec.strike_price,
                        exercise_style=rec.exercise_style,
                        listing_date=rec.listing_date,
                        is_expired=rec.is_expired,
                        source_reference=rec.source_reference,
                        verification_status=rec.verification_status.value,
                    )
                )
            elif rec.expiry_date < rec.as_of_date and not existing_deriv.is_expired:
                existing_deriv.is_expired = True

            # Record observed expiry in expiry_calendar if absent.
            existing_exp = session.execute(
                select(ExpiryCalendarModel).where(
                    ExpiryCalendarModel.venue == rec.venue,
                    ExpiryCalendarModel.base_symbol == rec.base_symbol,
                    ExpiryCalendarModel.expiry_date == rec.expiry_date,
                    ExpiryCalendarModel.expiry_cycle == rec.expiry_cycle.value,
                )
            ).scalar_one_or_none()
            if existing_exp is None:
                session.add(
                    ExpiryCalendarModel(
                        venue=rec.venue,
                        base_symbol=rec.base_symbol,
                        expiry_date=rec.expiry_date,
                        scheduled_date=rec.expiry_date,
                        expiry_cycle=rec.expiry_cycle.value,
                        is_holiday_adjusted=False,
                        source_circular_ref=rec.source_reference,
                        verification_status=rec.verification_status.value,
                    )
                )

            if rec.contract_type == ContractType.FUT:
                futures_by_key[(underlying_id, rec.expiry_date, rec.expiry_cycle.value)] = inst_id
            elif rec.strike_price is not None:
                strike_key = (
                    underlying_id,
                    rec.expiry_date,
                    rec.expiry_cycle.value,
                    rec.strike_price,
                )
                bucket = options_by_strike.setdefault(strike_key, {"CE": None, "PE": None})
                bucket[rec.contract_type.value] = inst_id

        # Also pull existing futures contracts already in derivatives_contracts.
        for underlying_id, exp_date, exp_cycle, _strike_price in options_by_strike:
            if (underlying_id, exp_date, exp_cycle) not in futures_by_key:
                existing_fut = session.execute(
                    select(DerivativesContractModel.instrument_id).where(
                        DerivativesContractModel.underlying_id == underlying_id,
                        DerivativesContractModel.expiry_date == exp_date,
                        DerivativesContractModel.contract_type == "FUT",
                    )
                ).scalar_one_or_none()
                if existing_fut is not None:
                    futures_by_key[(underlying_id, exp_date, exp_cycle)] = existing_fut

        linkages_upserted = 0
        for (underlying_id, exp_date, exp_cycle, strike_price), bucket in options_by_strike.items():
            fut_id = futures_by_key.get((underlying_id, exp_date, exp_cycle))
            if fut_id is None:
                # Link weekly options to nearest futures expiry >= option expiry.
                fut_id = session.execute(
                    select(DerivativesContractModel.instrument_id)
                    .where(
                        DerivativesContractModel.underlying_id == underlying_id,
                        DerivativesContractModel.contract_type == "FUT",
                        DerivativesContractModel.expiry_date >= exp_date,
                    )
                    .order_by(DerivativesContractModel.expiry_date.asc())
                    .limit(1)
                ).scalar_one_or_none()
            existing_link = session.execute(
                select(FuturesOptionsLinkModel).where(
                    FuturesOptionsLinkModel.underlying_id == underlying_id,
                    FuturesOptionsLinkModel.expiry_date == exp_date,
                    FuturesOptionsLinkModel.expiry_cycle == exp_cycle,
                    FuturesOptionsLinkModel.strike_price == strike_price,
                )
            ).scalar_one_or_none()
            if existing_link is None:
                session.add(
                    FuturesOptionsLinkModel(
                        link_id=_deterministic_link_uuid(
                            underlying_id, exp_date, exp_cycle, strike_price
                        ),
                        underlying_id=underlying_id,
                        expiry_date=exp_date,
                        expiry_cycle=exp_cycle,
                        strike_price=strike_price,
                        futures_instrument_id=fut_id,
                        ce_instrument_id=bucket["CE"],
                        pe_instrument_id=bucket["PE"],
                        verification_status=records[0].verification_status.value,
                    )
                )
                linkages_upserted += 1
            else:
                if fut_id is not None and existing_link.futures_instrument_id is None:
                    existing_link.futures_instrument_id = fut_id
                if bucket["CE"] is not None:
                    existing_link.ce_instrument_id = bucket["CE"]
                if bucket["PE"] is not None:
                    existing_link.pe_instrument_id = bucket["PE"]
                linkages_upserted += 1

        session.commit()
        return MasterIngestionSummary(
            as_of_date=as_of_date,
            provider_id=provider_id,
            source_sha256=computed_sha,
            records_total=len(records),
            records_filtered_test=records_filtered_test,
            instruments_created=instruments_created,
            snapshots_inserted=snapshots_inserted,
            snapshots_skipped_idempotent=snapshots_skipped_idempotent,
            linkages_upserted=linkages_upserted,
        )
