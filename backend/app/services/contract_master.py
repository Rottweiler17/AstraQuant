"""NSE reference rules seeding and immutable NEATFO/CSV/JSON contract-master ingestion."""

import calendar
import hashlib
import json
from collections.abc import Mapping, Sequence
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
    ExchangeSessionModel,
    ExpiryCalendarModel,
    FuturesOptionsLinkModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    LotSizeHistoryModel,
    MonthlyIndexTickDeterminationModel,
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

_NNF_EPOCH_UTC = datetime(1980, 1, 1, 0, 0, 0, tzinfo=UTC)
_SUPPORTED_NEATFO_INSTRUMENTS = frozenset({"FUTIDX", "OPTIDX", "FUTSTK", "OPTSTK", "FUTIVX"})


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


def determine_futidx_tick_for_level(underlying_close_level: Decimal) -> Decimal:
    """Compute NSE/FAOP/67135 tiered FUTIDX tick size from prior month-end close level."""
    if underlying_close_level <= Decimal("15000"):
        return Decimal("0.05")
    if underlying_close_level <= Decimal("30000"):
        return Decimal("0.10")
    return Decimal("0.20")


_VALID_TRADING_SESSIONS = frozenset({"REGULAR", "SPECIAL_MUHURAT", "TRADING"})


def record_monthly_tick_determination(
    session: Session,
    *,
    venue: str = "NSE",
    base_symbol: str,
    applicable_year: int,
    applicable_month: int,
    observation_date: date,
    underlying_close_level: Decimal,
    observation_source: str,
    source_reference: str,
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED,
    source_circular_ref: str = "NSE/FAOP/67135",
    notes: str = "",
) -> MonthlyIndexTickDeterminationModel:
    """Persist a prior month-end close observation validated against exchange_sessions.

    Enforces:
      - Non-empty observation_source, source_reference, and source_circular_ref.
      - Complete exchange_sessions evidence for the preceding month's final trading session.
      - observation_date strictly equals that preceding month's actual final trading session.
      - Caller observations default to UNVERIFIED (never auto-promoted to VERIFIED).
    """
    norm_source = observation_source.strip()
    norm_ref = source_reference.strip()
    norm_circular = source_circular_ref.strip()
    if not norm_source or norm_source.upper() in ("UNKNOWN", "N/A", "NONE"):
        raise ValueError("observation_source must be a non-empty traceable source name")
    if not norm_ref or norm_ref.upper() in ("UNKNOWN", "N/A", "NONE"):
        raise ValueError("source_reference must be a non-empty traceable reference")
    if not norm_circular:
        raise ValueError("source_circular_ref must be non-empty")

    prev_year, prev_month = (
        (applicable_year - 1, 12)
        if applicable_month == 1
        else (applicable_year, applicable_month - 1)
    )
    prev_start = date(prev_year, prev_month, 1)
    prev_end = date(prev_year, prev_month, calendar.monthrange(prev_year, prev_month)[1])
    if not (prev_start <= observation_date <= prev_end):
        raise ValueError(
            f"NSE/FAOP/67135 requires observation_date ({observation_date.isoformat()}) inside "
            f"preceding month [{prev_start.isoformat()}, {prev_end.isoformat()}]"
        )

    norm_venue = venue.strip().upper()
    prev_sessions = {
        row.session_date: row
        for row in session.execute(
            select(ExchangeSessionModel).where(
                ExchangeSessionModel.venue == norm_venue,
                ExchangeSessionModel.session_date >= prev_start,
                ExchangeSessionModel.session_date <= prev_end,
            )
        ).scalars()
    }
    trading_dates = sorted(
        d
        for d, row in prev_sessions.items()
        if row.session_type.upper() in _VALID_TRADING_SESSIONS
    )
    if not trading_dates:
        raise ValueError(
            f"UNAVAILABLE: Missing final-session exchange_sessions calendar evidence for "
            f"{norm_venue} {prev_year}-{prev_month:02d}."
        )

    final_trading_day = trading_dates[-1]
    # Prove every day strictly after final_trading_day through prev_end is explicitly HOLIDAY.
    cursor = final_trading_day + timedelta(days=1)
    while cursor <= prev_end:
        trailing = prev_sessions.get(cursor)
        if trailing is None or trailing.session_type.upper() != "HOLIDAY":
            raise ValueError(
                f"UNAVAILABLE: Incomplete trailing exchange_sessions calendar coverage after "
                f"{final_trading_day.isoformat()} on {cursor.isoformat()} in "
                f"{prev_year}-{prev_month:02d}."
            )
        cursor += timedelta(days=1)

    if observation_date != final_trading_day:
        raise ValueError(
            f"Rejected observation_date {observation_date.isoformat()}: NSE/FAOP/67135 requires "
            f"the actual final trading session ({final_trading_day.isoformat()}) of "
            f"{prev_year}-{prev_month:02d}."
        )

    tick_size = determine_futidx_tick_for_level(underlying_close_level)
    existing = session.execute(
        select(MonthlyIndexTickDeterminationModel).where(
            MonthlyIndexTickDeterminationModel.venue == norm_venue,
            MonthlyIndexTickDeterminationModel.base_symbol == base_symbol.upper(),
            MonthlyIndexTickDeterminationModel.applicable_year == applicable_year,
            MonthlyIndexTickDeterminationModel.applicable_month == applicable_month,
        )
    ).scalar_one_or_none()
    if existing is not None:
        if (
            existing.observation_date != observation_date
            or existing.underlying_close_level != underlying_close_level
            or existing.source_reference != norm_ref
        ):
            raise ValueError(
                f"Conflicting monthly tick determination already recorded for "
                f"{base_symbol.upper()} {applicable_year}-{applicable_month:02d}"
            )
        return existing

    row = MonthlyIndexTickDeterminationModel(
        venue=norm_venue,
        base_symbol=base_symbol.upper(),
        applicable_year=applicable_year,
        applicable_month=applicable_month,
        observation_date=observation_date,
        underlying_close_level=underlying_close_level,
        determined_tick_size=tick_size,
        source_circular_ref=norm_circular,
        observation_source=norm_source,
        source_reference=norm_ref,
        verification_status=verification_status.value,
        notes=notes,
    )
    session.add(row)
    session.commit()
    return row


def seed_nse_reference_rules(session: Session) -> dict[str, int]:
    """Idempotently seed official NSE rules and explicit UNVERIFIED historical gaps."""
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

    # Contract-specific & expiry-cycle-specific lot transitions (NSE/FAOP/64625, 67372, 70616)
    lot_rows: list[dict[str, object]] = [
        # NIFTY pre-70616 general window
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "ALL",
            "effective_from": date(2024, 11, 20),
            "effective_to": date(2025, 10, 28),
            "contract_expiry_from": None,
            "contract_expiry_to": None,
            "lot_size": 75,
            "source_circular_ref": "NSE/FAOP/64625",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Revised 25 -> 75 effective 2024-11-20 prior to NSE/FAOP/70616.",
        },
        # NIFTY NSE/FAOP/70616 transition (effective 2025-10-28 EOD -> trading from 2025-10-29)
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "WEEKLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": date(2025, 12, 30),
            "contract_expiry_from": date(2025, 10, 29),
            "contract_expiry_to": date(2025, 12, 30),
            "lot_size": 75,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Existing weekly NIFTY contracts expiring <= 2025-12-30 retain 75.",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "MONTHLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": date(2025, 12, 30),
            "contract_expiry_from": date(2025, 10, 29),
            "contract_expiry_to": date(2025, 12, 30),
            "lot_size": 75,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Existing monthly NIFTY contracts expiring <= 2025-12-30 retain 75.",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "WEEKLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": None,
            "contract_expiry_from": date(2025, 12, 31),
            "contract_expiry_to": None,
            "lot_size": 65,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "New Jan-2026+ weekly NIFTY contracts carry revised 65 from 2025-10-28 EOD.",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "MONTHLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": None,
            "contract_expiry_from": date(2025, 12, 31),
            "contract_expiry_to": None,
            "lot_size": 65,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "New Jan-2026+ monthly NIFTY contracts carry revised 65 from 2025-10-28 EOD.",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "QUARTERLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": date(2025, 12, 30),
            "contract_expiry_from": None,
            "contract_expiry_to": None,
            "lot_size": 75,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Existing quarterly NIFTY contracts retain 75 until 2025-12-30 EOD rollover.",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "HALF_YEARLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": date(2025, 12, 30),
            "contract_expiry_from": None,
            "contract_expiry_to": None,
            "lot_size": 75,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Existing half-yearly NIFTY contracts retain 75 until 2025-12-30 EOD.",
        },
        {
            "venue": "NSE",
            "base_symbol": "NIFTY",
            "expiry_cycle": "ALL",
            "effective_from": date(2025, 12, 31),
            "effective_to": None,
            "contract_expiry_from": date(2025, 12, 31),
            "contract_expiry_to": None,
            "lot_size": 65,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": (
                "All remaining quarterly/half-yearly NIFTY series rolled to 65 at "
                "2025-12-30 EOD."
            ),
        },
        # BANKNIFTY pre-70616 windows
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": "ALL",
            "effective_from": date(2024, 11, 20),
            "effective_to": date(2025, 4, 24),
            "contract_expiry_from": None,
            "contract_expiry_to": None,
            "lot_size": 30,
            "source_circular_ref": "NSE/FAOP/64625",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Revised 15 -> 30 per NSE/FAOP/64625 (effective 2024-11-20).",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": "ALL",
            "effective_from": date(2025, 4, 25),
            "effective_to": date(2025, 10, 28),
            "contract_expiry_from": None,
            "contract_expiry_to": None,
            "lot_size": 35,
            "source_circular_ref": "NSE/FAOP/67372",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Periodic review revised 30 -> 35 per NSE/FAOP/67372 (effective 2025-04-25).",
        },
        # BANKNIFTY NSE/FAOP/70616 transition (effective 2025-10-28 EOD -> trading from 2025-10-29)
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": "MONTHLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": date(2025, 12, 30),
            "contract_expiry_from": date(2025, 10, 29),
            "contract_expiry_to": date(2025, 12, 30),
            "lot_size": 35,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Existing monthly BANKNIFTY contracts expiring <= 2025-12-30 retain 35.",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": "MONTHLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": None,
            "contract_expiry_from": date(2025, 12, 31),
            "contract_expiry_to": None,
            "lot_size": 30,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "New Jan-2026+ monthly BANKNIFTY contracts carry 30 from 2025-10-28 EOD.",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": "QUARTERLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": date(2025, 12, 30),
            "contract_expiry_from": None,
            "contract_expiry_to": None,
            "lot_size": 35,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Existing quarterly BANKNIFTY series retain 35 until 2025-12-30 EOD.",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": "HALF_YEARLY",
            "effective_from": date(2025, 10, 29),
            "effective_to": date(2025, 12, 30),
            "contract_expiry_from": None,
            "contract_expiry_to": None,
            "lot_size": 35,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": "Existing half-yearly BANKNIFTY series retain 35 until 2025-12-30 EOD.",
        },
        {
            "venue": "NSE",
            "base_symbol": "BANKNIFTY",
            "expiry_cycle": "ALL",
            "effective_from": date(2025, 12, 31),
            "effective_to": None,
            "contract_expiry_from": date(2025, 12, 31),
            "contract_expiry_to": None,
            "lot_size": 30,
            "source_circular_ref": "NSE/FAOP/70616",
            "verification_status": VerificationStatus.VERIFIED.value,
            "notes": (
                "All remaining quarterly/half-yearly BANKNIFTY rolled to 30 at 2025-12-30 EOD."
            ),
        },
    ]

    for item in lot_rows:
        existing_lot = session.execute(
            select(LotSizeHistoryModel).where(
                LotSizeHistoryModel.venue == item["venue"],
                LotSizeHistoryModel.base_symbol == item["base_symbol"],
                LotSizeHistoryModel.expiry_cycle == item["expiry_cycle"],
                LotSizeHistoryModel.effective_from == item["effective_from"],
                LotSizeHistoryModel.contract_expiry_from == item["contract_expiry_from"],
            )
        ).scalar_one_or_none()
        if existing_lot is None:
            # Handle upgrading any prior unsplit Sprint 3A row cleanly before inserting
            prior_unsplit = session.execute(
                select(LotSizeHistoryModel).where(
                    LotSizeHistoryModel.venue == item["venue"],
                    LotSizeHistoryModel.base_symbol == item["base_symbol"],
                    LotSizeHistoryModel.expiry_cycle == item["expiry_cycle"],
                    LotSizeHistoryModel.effective_from == item["effective_from"],
                    LotSizeHistoryModel.contract_expiry_from.is_(None),
                )
            ).scalar_one_or_none()
            if prior_unsplit is not None and item["contract_expiry_from"] is not None:
                prior_unsplit.effective_to = item["effective_to"]  # type: ignore[assignment]
                prior_unsplit.contract_expiry_from = item["contract_expiry_from"]  # type: ignore[assignment]
                prior_unsplit.contract_expiry_to = item["contract_expiry_to"]  # type: ignore[assignment]
                prior_unsplit.lot_size = int(item["lot_size"])  # type: ignore[call-overload]
                prior_unsplit.source_circular_ref = str(item["source_circular_ref"])
                prior_unsplit.verification_status = str(item["verification_status"])
                prior_unsplit.notes = str(item["notes"])
            else:
                session.add(LotSizeHistoryModel(**item))
                inserted += 1
        else:
            existing_lot.effective_to = item["effective_to"]  # type: ignore[assignment]
            existing_lot.contract_expiry_to = item["contract_expiry_to"]  # type: ignore[assignment]
            existing_lot.lot_size = int(item["lot_size"])  # type: ignore[call-overload]
            existing_lot.source_circular_ref = str(item["source_circular_ref"])
            existing_lot.verification_status = str(item["verification_status"])
            existing_lot.notes = str(item["notes"])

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
            "notes": "Benchmark weekly & monthly index contracts on Thursday prior to Sept 2025.",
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
                    "notes": "Pre-2025-04-15 circular number unverified.",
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
                    "notes": "FUTIDX Tier 1 (prior month-end close <= 15,000).",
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
                    "notes": "FUTIDX Tier 2 (prior month-end close > 15,000 to 30,000).",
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
                    "notes": "FUTIDX Tier 3 (prior month-end close > 30,000).",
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

    # Strike Schemes: mark rows without primary historical circular effective dates UNVERIFIED
    scheme_rows: list[dict[str, object]] = [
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
            "base_symbol": "NIFTY",
            "expiry_cycle": ExpiryCycle.WEEKLY.value,
            "effective_from": date(2024, 11, 20),
            "effective_to": None,
            "strike_interval": Decimal("50"),
            "itm_count": 35,
            "atm_count": 1,
            "otm_count": 35,
            "milestone_interval": None,
            "source_circular_ref": (
                "REF-GAP-003 (Current NSE Spec Observed; Effective Circular Unverified)"
            ),
            "verification_status": VerificationStatus.UNVERIFIED.value,
            "notes": (
                "Current NSE contract spec shows 50 interval (35-1-35); exact historical "
                "effective circular number not verified (REF-GAP-003)."
            ),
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
            "source_circular_ref": (
                "REF-GAP-003 (Current NSE Spec Observed; Effective Circular Unverified)"
            ),
            "verification_status": VerificationStatus.UNVERIFIED.value,
            "notes": (
                "Current NSE contract spec shows 50 interval (35-1-35); exact historical "
                "effective circular number not verified (REF-GAP-003)."
            ),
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
            "source_circular_ref": "REF-GAP-003 (Current NSE Spec Observed; Transition Unverified)",
            "verification_status": VerificationStatus.UNVERIFIED.value,
            "notes": (
                "Current NSE contract spec shows 100 interval (50-1-50) + 500 milestones; exact "
                "circular superseding NSE/FAOP/55756 (12-1-12) is unverified (REF-GAP-003)."
            ),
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
            "source_circular_ref": "REF-GAP-003 (Current NSE Spec Observed; Transition Unverified)",
            "verification_status": VerificationStatus.UNVERIFIED.value,
            "notes": (
                "Current NSE contract spec shows 1000 quarterly interval (5-1-5); exact "
                "historical effective circular number not verified (REF-GAP-003)."
            ),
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
        else:
            existing_scheme.verification_status = str(item["verification_status"])
            existing_scheme.source_circular_ref = str(item["source_circular_ref"])
            existing_scheme.notes = str(item["notes"])

    session.commit()
    return {"rules_inserted": inserted}


def _parse_nnf_expiry_seconds(raw_expiry: str) -> date:
    cleaned = raw_expiry.strip()
    if not cleaned.isdigit():
        raise ValueError(
            f"Official NEATFO ExpiryDate must be integer seconds from 1980-01-01, "
            f"got '{raw_expiry}'"
        )
    return (_NNF_EPOCH_UTC + timedelta(seconds=int(cleaned))).date()


def parse_neatfo_contract_txt(
    raw_text: str,
    *,
    as_of_date: date,
    provider_id: str,
    trailing_field_map: Mapping[str, int] | None = None,
    trailing_schema_verified: bool = False,
    expiry_cycle_by_date: Mapping[date, ExpiryCycle] | None = None,
    default_expiry_cycle: ExpiryCycle = ExpiryCycle.MONTHLY,
    source_reference: str = "NEATFO contract.txt",
    strike_divisor: int = 100,
    is_synthetic: bool = False,
) -> tuple[list[InstrumentMasterSnapshotRecord], int, VerificationStatus, str]:
    """Parse NSE NEATFO pipe-delimited contract.txt honoring core field positions 0..9.

    Verified core columns (NSE NEATFO spec):
      0: Token (LONG)
      1: AssetToken (LONG)
      2: InstrumentName (FUTIDX/OPTIDX/FUTSTK/OPTSTK/FUTIVX)
      3: Symbol (underlying; trailing NSETEST filtered)
      4: Series (CHAR)
      5: ExpiryDate (LONG seconds since 1980-01-01 00:00:00 UTC)
      6: StrikePrice (LONG paise -> divide by 100)
      7: OptionType (CE/PE or blank/XX for FUT)
      8: Category (1 regular, 2 extended)
      9: CALevel (SHORT)

    Trailing fields (indices >= 10, including BoardLotQuantity/MinimumLotQuantity and TickSize)
    vary by NNF VV.RR.SS version and are marked UNVERIFIED unless trailing_schema_verified=True.
    """
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError("Empty NEATFO contract master input")

    header_parts = [p.strip() for p in lines[0].split("|")]
    if header_parts[0].upper() != "NEATFO" or len(header_parts) < 2 or not header_parts[1]:
        raise ValueError(
            f"Invalid NEATFO header record: expected 'NEATFO|<VV.RR.SS>', got '{lines[0]}'"
        )

    if (
        trailing_field_map is None
        or "lot_size" not in trailing_field_map
        or "tick_size" not in trailing_field_map
    ):
        raise ValueError(
            "Explicit trailing_field_map with 'lot_size' and 'tick_size' column indices (>= 10) "
            "is required because NNF protocol field offsets >= 10 vary across versions"
        )

    lot_idx = trailing_field_map["lot_size"]
    tick_idx = trailing_field_map["tick_size"]
    if lot_idx < 10 or tick_idx < 10:
        raise ValueError("Trailing NEATFO field indices for lot_size/tick_size must be >= 10")

    min_cols = max(10, lot_idx + 1, tick_idx + 1)
    compatibility_status = (
        VerificationStatus.VERIFIED
        if (trailing_schema_verified and not is_synthetic)
        else VerificationStatus.UNVERIFIED
    )
    trail_state = "verified" if trailing_schema_verified else "UNVERIFIED"
    parser_note = (
        f"Header NEATFO|{header_parts[1]} core cols 0..9 verified; trailing offsets "
        f"lot={lot_idx}, tick={tick_idx} ({trail_state})"
    )

    records: list[InstrumentMasterSnapshotRecord] = []
    filtered_test = 0
    cycle_lookup = expiry_cycle_by_date or {}

    for line_no, stripped in enumerate(lines[1:], start=2):
        fields = [part.strip() for part in stripped.split("|")]
        if len(fields) < min_cols:
            raise ValueError(
                f"Malformed NEATFO line {line_no}: expected >= {min_cols} pipe fields, "
                f"got {len(fields)}"
            )

        (
            token,
            asset_token,
            inst_type,
            symbol,
            _series,
            raw_expiry,
            raw_strike,
            raw_opt,
            _cat,
            _ca,
        ) = fields[:10]
        if not token.isdigit():
            raise ValueError(f"Malformed NEATFO line {line_no}: non-numeric Token '{token}'")
        if asset_token and not asset_token.lstrip("-").isdigit():
            raise ValueError(
                f"Malformed NEATFO line {line_no}: non-numeric AssetToken '{asset_token}'"
            )

        inst_upper = inst_type.upper()
        if inst_upper not in _SUPPORTED_NEATFO_INSTRUMENTS:
            raise ValueError(
                f"Unknown NEATFO InstrumentName '{inst_type}' on line {line_no}"
            )

        sym_upper = symbol.upper()
        if not sym_upper:
            raise ValueError(f"Malformed NEATFO line {line_no}: blank Symbol")
        if sym_upper.endswith("NSETEST"):
            filtered_test += 1
            continue

        # Target index derivatives (FUTIDX, OPTIDX); skip equity/vix contracts cleanly.
        if inst_upper not in ("FUTIDX", "OPTIDX"):
            continue

        expiry_date = _parse_nnf_expiry_seconds(raw_expiry)
        opt_upper = raw_opt.upper()

        if inst_upper == "FUTIDX":
            if opt_upper not in ("", "XX"):
                raise ValueError(
                    f"Malformed NEATFO line {line_no}: FUTIDX cannot have OptionType '{raw_opt}'"
                )
            if raw_strike not in ("0", "-1", ""):
                raise ValueError(
                    f"Malformed NEATFO line {line_no}: FUTIDX expected strike 0/-1, "
                    f"got '{raw_strike}'"
                )
            contract_type = ContractType.FUT
            strike_price: Decimal | None = None
        else:
            if opt_upper not in ("CE", "PE"):
                raise ValueError(
                    f"Malformed NEATFO line {line_no}: OPTIDX invalid OptionType '{raw_opt}'"
                )
            if not raw_strike.isdigit() or int(raw_strike) <= 0:
                raise ValueError(
                    f"Malformed NEATFO line {line_no}: OPTIDX invalid StrikePrice '{raw_strike}'"
                )
            contract_type = ContractType(opt_upper)
            strike_price = Decimal(raw_strike) / Decimal(strike_divisor)

        raw_lot = fields[lot_idx]
        raw_tick = fields[tick_idx]
        if not raw_lot.isdigit() or int(raw_lot) <= 0:
            raise ValueError(
                f"Malformed NEATFO line {line_no}: invalid lot_size '{raw_lot}' at col {lot_idx}"
            )
        try:
            tick_val = Decimal(raw_tick)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(
                f"Malformed NEATFO line {line_no}: invalid tick_size '{raw_tick}' at col {tick_idx}"
            ) from exc

        records.append(
            InstrumentMasterSnapshotRecord(
                venue="NSE",
                segment="NFO",
                base_symbol=sym_upper,
                contract_type=contract_type,
                expiry_date=expiry_date,
                expiry_cycle=cycle_lookup.get(expiry_date, default_expiry_cycle),
                strike_price=strike_price,
                as_of_date=as_of_date,
                provider_id=provider_id,
                provider_token=token,
                lot_size=int(raw_lot),
                tick_size=tick_val,
                is_expired=expiry_date < as_of_date,
                is_synthetic=is_synthetic,
                source_reference=f"{source_reference} ({parser_note})",
                verification_status=compatibility_status,
            )
        )
    return records, filtered_test, compatibility_status, parser_note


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
        trailing_field_map: Mapping[str, int] | None = None,
        trailing_schema_verified: bool = False,
        expiry_cycle_by_date: Mapping[date, ExpiryCycle] | None = None,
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
        parser_status = VerificationStatus.VERIFIED
        parser_notes = "Structured JSON contract master"
        if file_format.upper() == "NEATFO_TXT":
            records, filtered_test, parser_status, parser_notes = parse_neatfo_contract_txt(
                text,
                as_of_date=as_of_date,
                provider_id=provider_id,
                trailing_field_map=trailing_field_map,
                trailing_schema_verified=trailing_schema_verified,
                expiry_cycle_by_date=expiry_cycle_by_date,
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
            parser_compatibility_status=parser_status,
            parser_notes=parser_notes,
        )

    def ingest_snapshot_records(
        self,
        session: Session,
        records: Sequence[InstrumentMasterSnapshotRecord],
        *,
        source_sha256: str | None = None,
        records_filtered_test: int = 0,
        parser_compatibility_status: VerificationStatus = VerificationStatus.VERIFIED,
        parser_notes: str = "Typed Pydantic snapshot ingestion",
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
            parser_compatibility_status=parser_compatibility_status,
            parser_notes=parser_notes,
        )
