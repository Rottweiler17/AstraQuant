"""Deterministic point-in-time NSE F&O contract discovery engine."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError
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
    OhlcvBarModel,
    OptionChainSnapshotModel,
    StrikeSchemeModel,
    TickSizeHistoryModel,
)
from backend.app.domain.contracts import (
    AtmResolution,
    ContractDiscoveryResult,
    ContractSpecificationRule,
    ExpiryCalendarEntry,
    FuturesContractSpec,
    FuturesOptionsLinkage,
    LotSizeRevision,
    MonthlyTickDetermination,
    OptionsContractSpec,
    StrikeSchemeRule,
    TickSizeRule,
    UnderlyingIndexSpec,
)
from backend.app.domain.enums import (
    AssetClass,
    ContractType,
    ExpiryCycle,
    FuturesSeriesRole,
    VerificationStatus,
)

_IST = ZoneInfo("Asia/Kolkata")
_VALID_TRADING_SESSION_TYPES = frozenset({"REGULAR", "SPECIAL_MUHURAT", "TRADING"})
_TIERED_TICK_EFFECTIVE_START = date(2025, 4, 15)


def _as_of_utc_end(as_of_date: date) -> datetime:
    """Convert exchange-local end-of-day (23:59:59 IST) to UTC for point-in-time reads."""
    return datetime.combine(as_of_date, time(23, 59, 59), tzinfo=_IST).astimezone(UTC)


def _is_effective(effective_from: date, effective_to: date | None, as_of_date: date) -> bool:
    if effective_from > as_of_date:
        return False
    return effective_to is None or effective_to >= as_of_date


def _matches_contract_lot_rule(
    row: LotSizeHistoryModel,
    *,
    as_of_date: date,
    expiry_cycle: str | None,
    expiry_date: date | None,
) -> bool:
    if not _is_effective(row.effective_from, row.effective_to, as_of_date):
        return False
    if expiry_cycle is not None and row.expiry_cycle not in ("ALL", expiry_cycle):
        return False
    if expiry_date is not None:
        if row.contract_expiry_from is not None and expiry_date < row.contract_expiry_from:
            return False
        if row.contract_expiry_to is not None and expiry_date > row.contract_expiry_to:
            return False
    return True


def _derive_holiday_adjusted_expiry(
    session: Session,
    *,
    venue: str,
    scheduled_date: date,
    holiday_rule: str,
) -> tuple[date, bool, VerificationStatus, str | None]:
    """Fail-closed expiry validation requiring explicit verified exchange_sessions evidence.

    Never assumes a missing calendar date is a trading day and never invents a preceding
    trading day via weekday heuristics.
    """
    sessions = {
        row.session_date: row
        for row in session.execute(
            select(ExchangeSessionModel).where(
                ExchangeSessionModel.venue == venue,
                ExchangeSessionModel.session_date >= scheduled_date - timedelta(days=14),
                ExchangeSessionModel.session_date <= scheduled_date,
            )
        ).scalars()
    }
    sess = sessions.get(scheduled_date)
    if sess is None:
        return (
            scheduled_date,
            False,
            VerificationStatus.UNVERIFIED,
            f"UNAVAILABLE: Missing exchange_sessions record for scheduled expiry "
            f"{scheduled_date.isoformat()}; cannot confirm trading day vs holiday.",
        )

    sess_type = sess.session_type.upper()
    if sess_type in _VALID_TRADING_SESSION_TYPES:
        return (
            scheduled_date,
            False,
            VerificationStatus.VERIFIED,
            f"Verified trading session ({sess.session_type}) on {scheduled_date.isoformat()}.",
        )

    if sess_type != "HOLIDAY":
        return (
            scheduled_date,
            False,
            VerificationStatus.UNVERIFIED,
            f"UNVERIFIED session_type '{sess.session_type}' on {scheduled_date.isoformat()}.",
        )

    if holiday_rule != "PRECEDING_TRADING_DAY":
        return (
            scheduled_date,
            False,
            VerificationStatus.UNVERIFIED,
            f"UNAVAILABLE: Holiday adjustment rule '{holiday_rule}' cannot resolve.",
        )

    cursor = scheduled_date - timedelta(days=1)
    for _ in range(14):
        cand = sessions.get(cursor)
        if cand is None:
            return (
                scheduled_date,
                False,
                VerificationStatus.UNVERIFIED,
                f"UNAVAILABLE: Scheduled expiry {scheduled_date.isoformat()} is HOLIDAY, "
                f"but calendar record for preceding date {cursor.isoformat()} is missing.",
            )
        cand_type = cand.session_type.upper()
        if cand_type in _VALID_TRADING_SESSION_TYPES:
            return (
                cursor,
                True,
                VerificationStatus.VERIFIED,
                f"Holiday on {scheduled_date.isoformat()} ({sess.notes or 'HOLIDAY'}); "
                f"moved to verified preceding trading session {cursor.isoformat()} "
                f"({cand.session_type}).",
            )
        if cand_type == "HOLIDAY":
            cursor -= timedelta(days=1)
            continue
        return (
            scheduled_date,
            False,
            VerificationStatus.UNVERIFIED,
            f"UNVERIFIED session_type '{cand.session_type}' on {cursor.isoformat()}.",
        )

    return (
        scheduled_date,
        False,
        VerificationStatus.UNVERIFIED,
        f"UNAVAILABLE: No verified preceding trading session found within 14 days of "
        f"{scheduled_date.isoformat()}.",
    )


class ContractDiscoveryService:
    """Discovers current, next, and expired NIFTY/BANKNIFTY futures and CE/PE options."""

    def list_underlyings(
        self, session: Session, *, venue: str = "NSE"
    ) -> list[UnderlyingIndexSpec]:
        """Return all registered underlying index instruments for a venue."""
        rows = (
            session.execute(
                select(InstrumentModel)
                .where(
                    InstrumentModel.venue == venue.upper(),
                    InstrumentModel.asset_class == AssetClass.INDEX.value,
                )
                .order_by(InstrumentModel.base_symbol.asc())
            )
            .scalars()
            .all()
        )
        return [
            UnderlyingIndexSpec(
                instrument_id=r.instrument_id,
                canonical_symbol=r.canonical_symbol,
                venue=r.venue,
                segment=r.segment,
                base_symbol=r.base_symbol,
                quote_currency=r.quote_currency,
                is_active=r.is_active,
            )
            for r in rows
        ]

    def resolve_contract_lot_size(
        self,
        session: Session,
        *,
        venue: str,
        base_symbol: str,
        as_of_date: date,
        expiry_cycle: str | None = None,
        expiry_date: date | None = None,
        master_snapshot: InstrumentSnapshotModel | None = None,
    ) -> LotSizeRevision | None:
        """Resolve contract lot size respecting authoritative snapshot -> circular rule -> None."""
        # 1. Verified master snapshot on this exact contract is authoritative.
        if (
            master_snapshot is not None
            and master_snapshot.verification_status == VerificationStatus.VERIFIED.value
        ):
            eff = expiry_date or master_snapshot.as_of_date
            cyc = cast(
                Literal["ALL", "WEEKLY", "MONTHLY", "QUARTERLY", "HALF_YEARLY"],
                expiry_cycle or "ALL",
            )
            return LotSizeRevision(
                venue=venue.upper(),
                base_symbol=base_symbol.upper(),
                expiry_cycle=cyc,
                effective_from=master_snapshot.as_of_date,
                effective_to=master_snapshot.as_of_date,
                contract_expiry_from=eff,
                contract_expiry_to=eff,
                lot_size=master_snapshot.lot_size,
                source_circular_ref=master_snapshot.source_reference or master_snapshot.provider_id,
                verification_status=VerificationStatus.VERIFIED,
                lot_size_source="MASTER_SNAPSHOT",
                notes="Authoritative observed contract-master snapshot lot size.",
            )

        rows = (
            session.execute(
                select(LotSizeHistoryModel)
                .where(
                    LotSizeHistoryModel.venue == venue.upper(),
                    LotSizeHistoryModel.base_symbol == base_symbol.upper(),
                )
                .order_by(LotSizeHistoryModel.effective_from.desc())
            )
            .scalars()
            .all()
        )
        candidates = [
            r
            for r in rows
            if _matches_contract_lot_rule(
                r,
                as_of_date=as_of_date,
                expiry_cycle=expiry_cycle,
                expiry_date=expiry_date,
            )
            and r.source_circular_ref != "SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR"
        ]

        # When queried without specific expiry_cycle / expiry_date during a multi-lot transition,
        # never flatten conflicting active lot sizes into one wrong underlying-wide number.
        if (
            candidates
            and (expiry_cycle is None or expiry_date is None)
            and len({r.lot_size for r in candidates}) > 1
        ):
            return None

        if candidates:
            candidates.sort(
                key=lambda r: (
                    0 if r.verification_status == VerificationStatus.VERIFIED.value else 1,
                    0 if r.expiry_cycle != "ALL" else 1,
                    0 if r.contract_expiry_from is not None else 1,
                    -r.effective_from.toordinal(),
                )
            )
            chosen = candidates[0]
            return LotSizeRevision(
                venue=chosen.venue,
                base_symbol=chosen.base_symbol,
                expiry_cycle=cast(
                    Literal["ALL", "WEEKLY", "MONTHLY", "QUARTERLY", "HALF_YEARLY"],
                    chosen.expiry_cycle,
                ),
                effective_from=chosen.effective_from,
                effective_to=chosen.effective_to,
                contract_expiry_from=chosen.contract_expiry_from,
                contract_expiry_to=chosen.contract_expiry_to,
                lot_size=chosen.lot_size,
                source_circular_ref=chosen.source_circular_ref,
                verification_status=VerificationStatus(chosen.verification_status),
                lot_size_source="CIRCULAR_RULE",
                notes=chosen.notes,
            )

        # Preserve unverified snapshot lot when no circular rule exists, tagged UNVERIFIED.
        if master_snapshot is not None:
            cyc = cast(
                Literal["ALL", "WEEKLY", "MONTHLY", "QUARTERLY", "HALF_YEARLY"],
                expiry_cycle or "ALL",
            )
            return LotSizeRevision(
                venue=venue.upper(),
                base_symbol=base_symbol.upper(),
                expiry_cycle=cyc,
                effective_from=master_snapshot.as_of_date,
                effective_to=master_snapshot.as_of_date,
                contract_expiry_from=expiry_date,
                contract_expiry_to=expiry_date,
                lot_size=master_snapshot.lot_size,
                source_circular_ref=master_snapshot.source_reference or master_snapshot.provider_id,
                verification_status=VerificationStatus.UNVERIFIED,
                lot_size_source="MASTER_SNAPSHOT_UNVERIFIED",
                notes="Observed snapshot without verified circular corroboration.",
            )

        return None

    def resolve_effective_lot_size(
        self,
        session: Session,
        *,
        venue: str,
        base_symbol: str,
        as_of_date: date,
        expiry_cycle: str | None = None,
        expiry_date: date | None = None,
    ) -> LotSizeRevision | None:
        """Backward-compatible alias delegating to contract-specific lot-size resolution."""
        return self.resolve_contract_lot_size(
            session,
            venue=venue,
            base_symbol=base_symbol,
            as_of_date=as_of_date,
            expiry_cycle=expiry_cycle,
            expiry_date=expiry_date,
        )

    def resolve_futures_tick_determination(
        self,
        session: Session,
        *,
        venue: str,
        base_symbol: str,
        as_of_date: date,
    ) -> MonthlyTickDetermination | None:
        """Resolve NSE/FAOP/67135 monthly FUTIDX tick size from prior month-end index close.

        Never substitutes current-day spot price for a missing prior-month-end observation.
        """
        row = session.execute(
            select(MonthlyIndexTickDeterminationModel).where(
                MonthlyIndexTickDeterminationModel.venue == venue.upper(),
                MonthlyIndexTickDeterminationModel.base_symbol == base_symbol.upper(),
                MonthlyIndexTickDeterminationModel.applicable_year == as_of_date.year,
                MonthlyIndexTickDeterminationModel.applicable_month == as_of_date.month,
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return MonthlyTickDetermination(
            venue=row.venue,
            base_symbol=row.base_symbol,
            applicable_year=row.applicable_year,
            applicable_month=row.applicable_month,
            observation_date=row.observation_date,
            underlying_close_level=row.underlying_close_level,
            determined_tick_size=row.determined_tick_size,
            source_circular_ref=row.source_circular_ref,
            observation_source=row.observation_source,
            source_reference=row.source_reference,
            verification_status=VerificationStatus(row.verification_status),
            notes=row.notes,
        )

    def _resolve_reference_price(
        self,
        session: Session,
        *,
        underlying_id: UUID,
        as_of_date: date,
        explicit_reference_price: Decimal | None,
    ) -> tuple[Decimal | None, str]:
        if explicit_reference_price is not None:
            return explicit_reference_price, "EXPLICIT_QUERY_REFERENCE"

        cutoff_utc = _as_of_utc_end(as_of_date)
        latest_chain_spot = session.execute(
            select(OptionChainSnapshotModel.underlying_spot)
            .where(
                OptionChainSnapshotModel.underlying_id == underlying_id,
                OptionChainSnapshotModel.ts_exchange_utc <= cutoff_utc,
            )
            .order_by(OptionChainSnapshotModel.ts_exchange_utc.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest_chain_spot is not None:
            return latest_chain_spot, "POINT_IN_TIME_OPTION_CHAIN_SPOT"

        latest_bar_close = session.execute(
            select(OhlcvBarModel.close)
            .where(
                OhlcvBarModel.instrument_id == underlying_id,
                OhlcvBarModel.ts_exchange_utc <= cutoff_utc,
            )
            .order_by(OhlcvBarModel.ts_exchange_utc.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest_bar_close is not None:
            return latest_bar_close, "POINT_IN_TIME_UNDERLYING_OHLCV"

        return None, "UNAVAILABLE_NO_POINT_IN_TIME_REFERENCE_PRICE"

    def discover_contracts(
        self,
        session: Session,
        *,
        base_symbol: str,
        venue: str = "NSE",
        as_of_date: date | None = None,
        expiry_date: date | None = None,
        expiry_cycle: str | None = None,
        strikes_above: int = 2,
        strikes_below: int = 2,
        reference_price: Decimal | None = None,
        include_expired: bool = True,
    ) -> ContractDiscoveryResult:
        """Discover point-in-time futures and ATM +/- N options strictly from master."""
        normalized_venue = venue.strip().upper()
        normalized_symbol = base_symbol.strip().upper()
        query_date = as_of_date or datetime.now(UTC).astimezone(_IST).date()
        unavailable_reasons: list[str] = []

        underlying_row = session.execute(
            select(InstrumentModel).where(
                InstrumentModel.venue == normalized_venue,
                InstrumentModel.base_symbol == normalized_symbol,
                InstrumentModel.asset_class == AssetClass.INDEX.value,
            )
        ).scalar_one_or_none()
        if underlying_row is None:
            raise CapabilityError(
                f"Underlying index '{normalized_venue}:{normalized_symbol}' not found in master",
                code="UNDERLYING_NOT_FOUND",
            )

        underlying = UnderlyingIndexSpec(
            instrument_id=underlying_row.instrument_id,
            canonical_symbol=underlying_row.canonical_symbol,
            venue=underlying_row.venue,
            segment=underlying_row.segment,
            base_symbol=underlying_row.base_symbol,
            quote_currency=underlying_row.quote_currency,
            is_active=underlying_row.is_active,
        )

        # Load effective rules as of query_date.
        spec_rows = (
            session.execute(
                select(ContractSpecificationModel)
                .where(
                    ContractSpecificationModel.venue == normalized_venue,
                    ContractSpecificationModel.base_symbol == normalized_symbol,
                )
                .order_by(ContractSpecificationModel.effective_from.desc())
            )
            .scalars()
            .all()
        )
        active_spec: ContractSpecificationRule | None = None
        for r in spec_rows:
            if _is_effective(r.effective_from, r.effective_to, query_date):
                active_spec = ContractSpecificationRule(
                    venue=r.venue,
                    base_symbol=r.base_symbol,
                    effective_from=r.effective_from,
                    effective_to=r.effective_to,
                    expiry_weekday=cast(
                        Literal["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY"],
                        r.expiry_weekday,
                    ),
                    holiday_adjustment_rule=cast(
                        Literal["PRECEDING_TRADING_DAY", "NEXT_TRADING_DAY", "UNVERIFIED"],
                        r.holiday_adjustment_rule,
                    ),
                    weekly_enabled=r.weekly_enabled,
                    monthly_enabled=r.monthly_enabled,
                    quarterly_enabled=r.quarterly_enabled,
                    exercise_style=cast(Literal["EUROPEAN", "AMERICAN"], r.exercise_style),
                    source_circular_ref=r.source_circular_ref,
                    verification_status=VerificationStatus(r.verification_status),
                    notes=r.notes,
                )
                break
        if active_spec is None:
            unavailable_reasons.append(
                f"No verified ContractSpecificationRule found for {normalized_symbol} "
                f"on {query_date.isoformat()} (UNVERIFIED historical gap)."
            )

        all_lot_rows = (
            session.execute(
                select(LotSizeHistoryModel)
                .where(
                    LotSizeHistoryModel.venue == normalized_venue,
                    LotSizeHistoryModel.base_symbol == normalized_symbol,
                )
                .order_by(LotSizeHistoryModel.effective_from.asc())
            )
            .scalars()
            .all()
        )
        lot_history = [
            LotSizeRevision(
                venue=r.venue,
                base_symbol=r.base_symbol,
                expiry_cycle=cast(
                    Literal["ALL", "WEEKLY", "MONTHLY", "QUARTERLY", "HALF_YEARLY"],
                    r.expiry_cycle,
                ),
                effective_from=r.effective_from,
                effective_to=r.effective_to,
                contract_expiry_from=r.contract_expiry_from,
                contract_expiry_to=r.contract_expiry_to,
                lot_size=r.lot_size,
                source_circular_ref=r.source_circular_ref,
                verification_status=VerificationStatus(r.verification_status),
                lot_size_source="CIRCULAR_RULE",
                notes=r.notes,
            )
            for r in all_lot_rows
            if r.source_circular_ref != "SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR"
        ]
        active_lot = self.resolve_contract_lot_size(
            session,
            venue=normalized_venue,
            base_symbol=normalized_symbol,
            as_of_date=query_date,
            expiry_cycle=expiry_cycle,
            expiry_date=expiry_date,
        )
        if active_lot is None:
            matching_multi = [
                r
                for r in all_lot_rows
                if _is_effective(r.effective_from, r.effective_to, query_date)
                and r.source_circular_ref != "SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR"
            ]
            if matching_multi:
                unavailable_reasons.append(
                    f"Contract-specific lot sizes active on {query_date.isoformat()} "
                    "(NSE/FAOP/70616); select expiry_cycle & expiry_date or inspect rows."
                )
            else:
                unavailable_reasons.append(
                    f"Historical lot size UNVERIFIED for {normalized_symbol} "
                    f"on {query_date.isoformat()}."
                )
        elif active_lot.verification_status == VerificationStatus.UNVERIFIED:
            unavailable_reasons.append(
                f"Active lot size for {normalized_symbol} on {query_date.isoformat()} "
                "is marked UNVERIFIED."
            )

        tick_rows = (
            session.execute(
                select(TickSizeHistoryModel)
                .where(
                    TickSizeHistoryModel.venue == normalized_venue,
                    TickSizeHistoryModel.base_symbol == normalized_symbol,
                )
                .order_by(
                    TickSizeHistoryModel.contract_type.asc(),
                    TickSizeHistoryModel.min_underlying_level.asc(),
                )
            )
            .scalars()
            .all()
        )
        active_tick_rules = [
            TickSizeRule(
                venue=r.venue,
                base_symbol=r.base_symbol,
                contract_type=(
                    ContractType.CE if r.contract_type == "OPT" else ContractType(r.contract_type)
                ),
                effective_from=r.effective_from,
                effective_to=r.effective_to,
                min_underlying_level=r.min_underlying_level,
                max_underlying_level=r.max_underlying_level,
                tick_size=r.tick_size,
                source_circular_ref=r.source_circular_ref,
                verification_status=VerificationStatus(r.verification_status),
                notes=r.notes,
            )
            for r in tick_rows
            if _is_effective(r.effective_from, r.effective_to, query_date)
        ]

        monthly_fut_tick = self.resolve_futures_tick_determination(
            session,
            venue=normalized_venue,
            base_symbol=normalized_symbol,
            as_of_date=query_date,
        )
        if query_date >= _TIERED_TICK_EFFECTIVE_START and monthly_fut_tick is None:
            unavailable_reasons.append(
                f"FUTIDX monthly tick determination (NSE/FAOP/67135) UNAVAILABLE for "
                f"{normalized_symbol} {query_date.year}-{query_date.month:02d}: "
                "prior month-end closing index observation missing."
            )
        elif (
            monthly_fut_tick is not None
            and monthly_fut_tick.verification_status == VerificationStatus.UNVERIFIED
        ):
            unavailable_reasons.append(
                f"FUTIDX monthly tick determination for {normalized_symbol} "
                f"{query_date.year}-{query_date.month:02d} is UNVERIFIED."
            )

        scheme_rows = (
            session.execute(
                select(StrikeSchemeModel)
                .where(
                    StrikeSchemeModel.venue == normalized_venue,
                    StrikeSchemeModel.base_symbol == normalized_symbol,
                )
                .order_by(StrikeSchemeModel.expiry_cycle.asc())
            )
            .scalars()
            .all()
        )
        active_strike_schemes = [
            StrikeSchemeRule(
                venue=r.venue,
                base_symbol=r.base_symbol,
                expiry_cycle=ExpiryCycle(r.expiry_cycle),
                effective_from=r.effective_from,
                effective_to=r.effective_to,
                strike_interval=r.strike_interval,
                itm_count=r.itm_count,
                atm_count=r.atm_count,
                otm_count=r.otm_count,
                milestone_interval=r.milestone_interval,
                source_circular_ref=r.source_circular_ref,
                verification_status=VerificationStatus(r.verification_status),
                notes=r.notes,
            )
            for r in scheme_rows
            if _is_effective(r.effective_from, r.effective_to, query_date)
        ]
        if any(
            s.verification_status == VerificationStatus.UNVERIFIED
            for s in active_strike_schemes
        ):
            unavailable_reasons.append(
                "One or more active strike_schemes have UNVERIFIED historical effective circulars "
                "(REF-GAP-003); actual persisted contract-master strikes remain authoritative."
            )

        holiday_rule = (
            active_spec.holiday_adjustment_rule
            if active_spec is not None
            else "PRECEDING_TRADING_DAY"
        )
        cal_rows = (
            session.execute(
                select(ExpiryCalendarModel)
                .where(
                    ExpiryCalendarModel.venue == normalized_venue,
                    ExpiryCalendarModel.base_symbol == normalized_symbol,
                )
                .order_by(ExpiryCalendarModel.expiry_date.asc())
            )
            .scalars()
            .all()
        )
        expiry_calendar: list[ExpiryCalendarEntry] = []
        for cal_row in cal_rows:
            adjusted_date, was_adj, cal_verif, adj_reason = _derive_holiday_adjusted_expiry(
                session,
                venue=normalized_venue,
                scheduled_date=cal_row.scheduled_date,
                holiday_rule=holiday_rule,
            )
            if cal_verif == VerificationStatus.UNVERIFIED:
                unavailable_reasons.append(
                    adj_reason
                    or f"Calendar coverage UNVERIFIED for {cal_row.scheduled_date.isoformat()}."
                )
            resolved_expiry = adjusted_date if was_adj else cal_row.expiry_date
            expiry_calendar.append(
                ExpiryCalendarEntry(
                    venue=cal_row.venue,
                    base_symbol=cal_row.base_symbol,
                    expiry_date=resolved_expiry,
                    scheduled_date=cal_row.scheduled_date,
                    expiry_cycle=ExpiryCycle(cal_row.expiry_cycle),
                    is_holiday_adjusted=cal_row.is_holiday_adjusted or was_adj,
                    adjustment_reason=adj_reason or cal_row.adjustment_reason,
                    source_circular_ref=cal_row.source_circular_ref,
                    verification_status=cal_verif,
                )
            )

        deriv_rows = session.execute(
            select(DerivativesContractModel, InstrumentModel)
            .join(
                InstrumentModel,
                DerivativesContractModel.instrument_id == InstrumentModel.instrument_id,
            )
            .where(DerivativesContractModel.underlying_id == underlying.instrument_id)
            .order_by(
                DerivativesContractModel.expiry_date.asc(),
                DerivativesContractModel.contract_type.asc(),
                DerivativesContractModel.strike_price.asc(),
            )
        ).all()

        instr_ids = [d.instrument_id for d, _ in deriv_rows]
        latest_snap_by_id: dict[UUID, InstrumentSnapshotModel] = {}
        if instr_ids:
            snap_rows = (
                session.execute(
                    select(InstrumentSnapshotModel)
                    .where(
                        InstrumentSnapshotModel.instrument_id.in_(instr_ids),
                        InstrumentSnapshotModel.as_of_date <= query_date,
                    )
                    .order_by(InstrumentSnapshotModel.as_of_date.desc())
                )
                .scalars()
                .all()
            )
            for s in snap_rows:
                if s.instrument_id not in latest_snap_by_id:
                    latest_snap_by_id[s.instrument_id] = s

        raw_futures: list[
            tuple[DerivativesContractModel, InstrumentModel, InstrumentSnapshotModel]
        ] = []
        raw_options: list[
            tuple[DerivativesContractModel, InstrumentModel, InstrumentSnapshotModel]
        ] = []

        for deriv, inst in deriv_rows:
            snap = latest_snap_by_id.get(deriv.instrument_id)
            if snap is None:
                continue
            if deriv.listing_date is not None and deriv.listing_date > query_date:
                continue
            if deriv.contract_type == ContractType.FUT.value:
                raw_futures.append((deriv, inst, snap))
            else:
                raw_options.append((deriv, inst, snap))

        active_future_expiries = sorted(
            {d.expiry_date for d, _, _ in raw_futures if d.expiry_date >= query_date}
        )
        futures_contracts: list[FuturesContractSpec] = []
        futures_symbol_by_expiry: dict[date, str] = {}
        for deriv, inst, snap in raw_futures:
            is_exp = deriv.expiry_date < query_date
            if is_exp and not include_expired:
                continue
            if is_exp:
                role = FuturesSeriesRole.EXPIRED
            else:
                rank = active_future_expiries.index(deriv.expiry_date)
                role = (
                    FuturesSeriesRole.CURRENT
                    if rank == 0
                    else (FuturesSeriesRole.NEXT if rank == 1 else FuturesSeriesRole.FAR)
                )
            resolved_lot_rev = self.resolve_contract_lot_size(
                session,
                venue=inst.venue,
                base_symbol=inst.base_symbol,
                as_of_date=query_date,
                expiry_cycle=deriv.expiry_cycle,
                expiry_date=deriv.expiry_date,
                master_snapshot=snap,
            )
            lot = resolved_lot_rev.lot_size if resolved_lot_rev is not None else snap.lot_size
            tick = snap.tick_size
            is_synth = bool(snap.metadata_json.get("is_synthetic", False))

            # Compare observed snapshot tick against applicable monthly FUTIDX determination
            applicable_monthly = (
                monthly_fut_tick
                if (
                    not is_exp
                    or (
                        snap.as_of_date.year == query_date.year
                        and snap.as_of_date.month == query_date.month
                    )
                )
                else self.resolve_futures_tick_determination(
                    session,
                    venue=inst.venue,
                    base_symbol=inst.base_symbol,
                    as_of_date=snap.as_of_date,
                )
            )
            monthly_tick_val: Decimal | None = None
            alignment_status: Literal[
                "MATCHED_VERIFIED", "MISMATCH", "UNVERIFIED", "MONTHLY_UNAVAILABLE"
            ] = "MONTHLY_UNAVAILABLE"
            alignment_notes = (
                "No monthly NSE/FAOP/67135 determination found for applicable month."
            )
            if applicable_monthly is not None:
                monthly_tick_val = applicable_monthly.determined_tick_size
                if tick != monthly_tick_val:
                    alignment_status = "MISMATCH"
                    alignment_notes = (
                        f"Snapshot tick {tick} conflicts with monthly determination "
                        f"{monthly_tick_val}; observed snapshot preserved."
                    )
                    unavailable_reasons.append(
                        f"Tick size MISMATCH on {inst.canonical_symbol}: observed snapshot "
                        f"tick={tick} vs monthly NSE/FAOP/67135 determination={monthly_tick_val} "
                        "(snapshot preserved; agreement NOT verified)."
                    )
                elif (
                    snap.verification_status == VerificationStatus.VERIFIED.value
                    and applicable_monthly.verification_status == VerificationStatus.VERIFIED
                ):
                    alignment_status = "MATCHED_VERIFIED"
                    alignment_notes = (
                        "Observed verified snapshot tick matches verified monthly determination."
                    )
                else:
                    alignment_status = "UNVERIFIED"
                    alignment_notes = (
                        "Tick values numerically match, but snapshot or monthly determination "
                        "is UNVERIFIED."
                    )

            spec_fut = FuturesContractSpec(
                instrument_id=inst.instrument_id,
                underlying_id=deriv.underlying_id,
                canonical_symbol=inst.canonical_symbol,
                venue=inst.venue,
                segment=inst.segment,
                asset_class=AssetClass(inst.asset_class),
                base_symbol=inst.base_symbol,
                contract_type=ContractType.FUT,
                expiry_date=deriv.expiry_date,
                expiry_cycle=ExpiryCycle(deriv.expiry_cycle),
                strike_price=None,
                exercise_style=deriv.exercise_style,
                listing_date=deriv.listing_date,
                is_expired=is_exp,
                as_of_date=snap.as_of_date,
                provider_id=snap.provider_id,
                provider_token=snap.provider_token,
                lot_size=lot,
                tick_size=tick,
                source_reference=deriv.source_reference or snap.source_reference,
                verification_status=VerificationStatus(deriv.verification_status),
                is_synthetic=is_synth,
                series_role=role,
                monthly_determined_tick_size=monthly_tick_val,
                tick_size_alignment_status=alignment_status,
                tick_size_alignment_notes=alignment_notes,
            )
            futures_contracts.append(spec_fut)
            futures_symbol_by_expiry[deriv.expiry_date] = inst.canonical_symbol

        if not futures_contracts:
            unavailable_reasons.append(
                f"No futures contracts in instrument_snapshots <= {query_date.isoformat()} "
                f"for {normalized_symbol}."
            )

        all_option_expiries = sorted({d.expiry_date for d, _, _ in raw_options})
        filtered_expiries = [
            e for e in all_option_expiries if include_expired or e >= query_date
        ]
        selected_expiry: date | None = None
        if expiry_date is not None:
            if expiry_date in filtered_expiries:
                selected_expiry = expiry_date
            else:
                unavailable_reasons.append(
                    f"Requested option expiry {expiry_date.isoformat()} not found in "
                    f"contract master for {normalized_symbol} on {query_date.isoformat()}."
                )
        elif filtered_expiries:
            upcoming = [e for e in filtered_expiries if e >= query_date]
            selected_expiry = upcoming[0] if upcoming else filtered_expiries[-1]
        else:
            unavailable_reasons.append(
                f"No option expiries found in contract master <= {query_date.isoformat()} "
                f"for {normalized_symbol}."
            )

        expiry_options = (
            [item for item in raw_options if item[0].expiry_date == selected_expiry]
            if selected_expiry is not None
            else []
        )
        available_strikes = sorted(
            {
                d.strike_price
                for d, _, _ in expiry_options
                if d.strike_price is not None
            }
        )

        ref_price, ref_source = self._resolve_reference_price(
            session,
            underlying_id=underlying.instrument_id,
            as_of_date=query_date,
            explicit_reference_price=reference_price,
        )

        atm_strike: Decimal | None = None
        selected_strikes: list[Decimal] = []
        if available_strikes and ref_price is not None:
            atm_strike = min(
                available_strikes,
                key=lambda s: (abs(s - ref_price), s),
            )
            atm_idx = available_strikes.index(atm_strike)
            lo = max(0, atm_idx - strikes_below)
            hi = min(len(available_strikes), atm_idx + strikes_above + 1)
            selected_strikes = available_strikes[lo:hi]
            if atm_idx - strikes_below < 0 or atm_idx + strikes_above >= len(available_strikes):
                unavailable_reasons.append(
                    f"Master has fewer strikes than requested ATM -{strikes_below}/"
                    f"+{strikes_above}; returning {len(selected_strikes)} real master strike(s)."
                )
        elif available_strikes:
            unavailable_reasons.append(
                "No point-in-time underlying reference price available to compute ATM; "
                "provide reference_price or ingest underlying OHLCV/option-chain snapshots."
            )
            selected_strikes = []

        selected_strike_set = set(selected_strikes)
        ce_contracts: list[OptionsContractSpec] = []
        pe_contracts: list[OptionsContractSpec] = []
        matched_fut_sym = (
            futures_symbol_by_expiry.get(selected_expiry)
            if selected_expiry is not None
            else None
        )
        if matched_fut_sym is None and selected_expiry is not None and active_future_expiries:
            nearest_futs = [fe for fe in active_future_expiries if fe >= selected_expiry]
            if nearest_futs:
                matched_fut_sym = futures_symbol_by_expiry.get(nearest_futs[0])

        for deriv, inst, snap in expiry_options:
            if deriv.strike_price is None or deriv.strike_price not in selected_strike_set:
                continue
            resolved_lot_rev = self.resolve_contract_lot_size(
                session,
                venue=inst.venue,
                base_symbol=inst.base_symbol,
                as_of_date=query_date,
                expiry_cycle=deriv.expiry_cycle,
                expiry_date=deriv.expiry_date,
                master_snapshot=snap,
            )
            lot = resolved_lot_rev.lot_size if resolved_lot_rev is not None else snap.lot_size
            tick = snap.tick_size
            is_synth = bool(snap.metadata_json.get("is_synthetic", False))
            opt = OptionsContractSpec(
                instrument_id=inst.instrument_id,
                underlying_id=deriv.underlying_id,
                canonical_symbol=inst.canonical_symbol,
                venue=inst.venue,
                segment=inst.segment,
                asset_class=AssetClass(inst.asset_class),
                base_symbol=inst.base_symbol,
                contract_type=ContractType(deriv.contract_type),
                expiry_date=deriv.expiry_date,
                expiry_cycle=ExpiryCycle(deriv.expiry_cycle),
                strike_price=deriv.strike_price,
                exercise_style=deriv.exercise_style,
                listing_date=deriv.listing_date,
                is_expired=deriv.expiry_date < query_date,
                as_of_date=snap.as_of_date,
                provider_id=snap.provider_id,
                provider_token=snap.provider_token,
                lot_size=lot,
                tick_size=tick,
                source_reference=deriv.source_reference or snap.source_reference,
                verification_status=VerificationStatus(deriv.verification_status),
                is_synthetic=is_synth,
                matched_futures_symbol=matched_fut_sym,
            )
            if opt.contract_type == ContractType.CE:
                ce_contracts.append(opt)
            else:
                pe_contracts.append(opt)

        linkages: list[FuturesOptionsLinkage] = []
        if selected_expiry is not None and selected_strikes:
            link_rows = {
                r.strike_price: r
                for r in session.execute(
                    select(FuturesOptionsLinkModel).where(
                        FuturesOptionsLinkModel.underlying_id == underlying.instrument_id,
                        FuturesOptionsLinkModel.expiry_date == selected_expiry,
                        FuturesOptionsLinkModel.strike_price.in_(selected_strikes),
                    )
                ).scalars()
            }
            ce_by_strike = {c.strike_price: c for c in ce_contracts}
            pe_by_strike = {p.strike_price: p for p in pe_contracts}
            fut_id_by_sym = {f.canonical_symbol: f.instrument_id for f in futures_contracts}
            matched_fut_id = fut_id_by_sym.get(matched_fut_sym) if matched_fut_sym else None
            for strike in selected_strikes:
                ce_opt = ce_by_strike.get(strike)
                pe_opt = pe_by_strike.get(strike)
                db_link = link_rows.get(strike)
                cyc = (
                    ExpiryCycle(db_link.expiry_cycle)
                    if db_link is not None
                    else (
                        ce_opt.expiry_cycle
                        if ce_opt is not None
                        else (pe_opt.expiry_cycle if pe_opt else ExpiryCycle.MONTHLY)
                    )
                )
                linkages.append(
                    FuturesOptionsLinkage(
                        underlying_symbol=underlying.canonical_symbol,
                        expiry_date=selected_expiry,
                        expiry_cycle=cyc,
                        futures_instrument_id=(
                            db_link.futures_instrument_id if db_link else matched_fut_id
                        ),
                        futures_canonical_symbol=matched_fut_sym,
                        strike_price=strike,
                        ce_instrument_id=ce_opt.instrument_id if ce_opt else None,
                        ce_canonical_symbol=ce_opt.canonical_symbol if ce_opt else None,
                        pe_instrument_id=pe_opt.instrument_id if pe_opt else None,
                        pe_canonical_symbol=pe_opt.canonical_symbol if pe_opt else None,
                        verification_status=(
                            VerificationStatus(db_link.verification_status)
                            if db_link is not None
                            else VerificationStatus.VERIFIED
                        ),
                    )
                )

        matching_scheme_step = next(
            (s.strike_interval for s in active_strike_schemes),
            None,
        )
        return ContractDiscoveryResult(
            as_of_date=query_date,
            underlying=underlying,
            active_spec_rule=active_spec,
            active_lot_size=active_lot,
            monthly_fut_tick_determination=monthly_fut_tick,
            active_tick_rules=active_tick_rules,
            active_strike_schemes=active_strike_schemes,
            lot_size_history=lot_history,
            expiry_calendar=expiry_calendar,
            futures_contracts=futures_contracts,
            available_option_expiries=filtered_expiries,
            selected_option_expiry=selected_expiry,
            atm_resolution=AtmResolution(
                reference_price=ref_price,
                reference_source=ref_source,
                atm_strike=atm_strike,
                strike_step_used=matching_scheme_step,
                strikes_above=strikes_above,
                strikes_below=strikes_below,
                available_strikes_in_master=available_strikes,
                selected_strikes=selected_strikes,
            ),
            ce_contracts=ce_contracts,
            pe_contracts=pe_contracts,
            linkages=linkages,
            unavailable_reasons=unavailable_reasons,
        )
