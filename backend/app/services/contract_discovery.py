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


def _as_of_utc_end(as_of_date: date) -> datetime:
    """Convert exchange-local end-of-day (23:59:59 IST) to UTC for point-in-time reads."""
    return datetime.combine(as_of_date, time(23, 59, 59), tzinfo=_IST).astimezone(UTC)


def _is_effective(effective_from: date, effective_to: date | None, as_of_date: date) -> bool:
    if effective_from > as_of_date:
        return False
    return effective_to is None or effective_to >= as_of_date


def _derive_holiday_adjusted_expiry(
    session: Session,
    *,
    venue: str,
    scheduled_date: date,
    holiday_rule: str,
) -> tuple[date, bool, str | None]:
    """Adjust scheduled expiry date against exchange_sessions holidays."""
    sessions = {
        row.session_date: row
        for row in session.execute(
            select(ExchangeSessionModel).where(
                ExchangeSessionModel.venue == venue,
                ExchangeSessionModel.session_date >= scheduled_date - timedelta(days=7),
                ExchangeSessionModel.session_date <= scheduled_date + timedelta(days=7),
            )
        ).scalars()
    }
    sess = sessions.get(scheduled_date)
    if sess is None or sess.session_type.upper() != "HOLIDAY":
        return scheduled_date, False, None

    if holiday_rule == "PRECEDING_TRADING_DAY":
        cursor = scheduled_date - timedelta(days=1)
        for _ in range(10):
            cand = sessions.get(cursor)
            if cand is not None and cand.session_type.upper() != "HOLIDAY":
                return (
                    cursor,
                    True,
                    f"Holiday on {scheduled_date.isoformat()} ({sess.notes or 'HOLIDAY'}); "
                    f"moved to preceding trading day {cursor.isoformat()}",
                )
            if cand is None and cursor.weekday() < 5:
                return (
                    cursor,
                    True,
                    f"Holiday on {scheduled_date.isoformat()} ({sess.notes or 'HOLIDAY'}); "
                    f"moved to preceding weekday {cursor.isoformat()}",
                )
            cursor -= timedelta(days=1)
    return scheduled_date, False, None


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

    def resolve_effective_lot_size(
        self,
        session: Session,
        *,
        venue: str,
        base_symbol: str,
        as_of_date: date,
    ) -> LotSizeRevision | None:
        """Resolve effective historical lot size as-of date, preferring VERIFIED circular rules."""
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
            if _is_effective(r.effective_from, r.effective_to, as_of_date)
            and r.source_circular_ref != "SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR"
        ]
        if not candidates:
            candidates = [
                r for r in rows if _is_effective(r.effective_from, r.effective_to, as_of_date)
            ]
        if not candidates:
            return None
        # Prefer verified circular rules over unverified/placeholder seed rows.
        candidates.sort(
            key=lambda r: (
                0 if r.verification_status == VerificationStatus.VERIFIED.value else 1,
                -r.effective_from.toordinal(),
            )
        )
        chosen = candidates[0]
        return LotSizeRevision(
            venue=chosen.venue,
            base_symbol=chosen.base_symbol,
            effective_from=chosen.effective_from,
            effective_to=chosen.effective_to,
            lot_size=chosen.lot_size,
            source_circular_ref=chosen.source_circular_ref,
            verification_status=VerificationStatus(chosen.verification_status),
            notes=chosen.notes,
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
                effective_from=r.effective_from,
                effective_to=r.effective_to,
                lot_size=r.lot_size,
                source_circular_ref=r.source_circular_ref,
                verification_status=VerificationStatus(r.verification_status),
                notes=r.notes,
            )
            for r in all_lot_rows
            if r.source_circular_ref != "SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR"
        ]
        active_lot = self.resolve_effective_lot_size(
            session, venue=normalized_venue, base_symbol=normalized_symbol, as_of_date=query_date
        )
        if active_lot is None:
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
            adjusted_date, was_adj, adj_reason = _derive_holiday_adjusted_expiry(
                session,
                venue=normalized_venue,
                scheduled_date=cal_row.scheduled_date,
                holiday_rule=holiday_rule,
            )
            resolved_expiry = (
                adjusted_date
                if (was_adj and not cal_row.is_holiday_adjusted)
                else cal_row.expiry_date
            )
            expiry_calendar.append(
                ExpiryCalendarEntry(
                    venue=cal_row.venue,
                    base_symbol=cal_row.base_symbol,
                    expiry_date=resolved_expiry,
                    scheduled_date=cal_row.scheduled_date,
                    expiry_cycle=ExpiryCycle(cal_row.expiry_cycle),
                    is_holiday_adjusted=cal_row.is_holiday_adjusted or was_adj,
                    adjustment_reason=cal_row.adjustment_reason or adj_reason,
                    source_circular_ref=cal_row.source_circular_ref,
                    verification_status=VerificationStatus(cal_row.verification_status),
                )
            )

        # Load latest snapshot <= query_date per derivative instrument belonging to this underlying.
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

        # Map latest snapshot with as_of_date <= query_date per instrument_id.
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

        # Build futures contracts and categorize series role relative to query_date.
        raw_futures: list[
            tuple[DerivativesContractModel, InstrumentModel, InstrumentSnapshotModel | None]
        ] = []
        raw_options: list[
            tuple[DerivativesContractModel, InstrumentModel, InstrumentSnapshotModel | None]
        ] = []

        for deriv, inst in deriv_rows:
            snap = latest_snap_by_id.get(deriv.instrument_id)
            # Only discover contracts known to master as of query_date (listed <= query_date).
            if snap is None and deriv.listing_date is not None and deriv.listing_date > query_date:
                continue
            if snap is None and not deriv_rows:
                continue
            # Require at least one immutable snapshot <= query_date.
            if snap is None:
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
            lot = snap.lot_size if snap is not None else int(inst.contract_multiplier)
            tick = snap.tick_size if snap is not None else inst.tick_size
            is_synth = bool(snap and snap.metadata_json.get("is_synthetic", False))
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
                as_of_date=snap.as_of_date if snap else None,
                provider_id=snap.provider_id if snap else None,
                provider_token=snap.provider_token if snap else None,
                lot_size=lot,
                tick_size=tick,
                source_reference=(
                    deriv.source_reference or (snap.source_reference if snap else None)
                ),
                verification_status=VerificationStatus(deriv.verification_status),
                is_synthetic=is_synth,
                series_role=role,
            )
            futures_contracts.append(spec_fut)
            futures_symbol_by_expiry[deriv.expiry_date] = inst.canonical_symbol

        if not futures_contracts:
            unavailable_reasons.append(
                f"No futures contracts in instrument_snapshots <= {query_date.isoformat()} "
                f"for {normalized_symbol}."
            )

        # Determine available option expiries from master as of query_date.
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

        # Filter options strictly to selected_expiry & resolve ATM +/- N against master strikes.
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
            # Nearest actual strike in master; deterministic tie-breaker uses smaller strike first.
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
            # Link weekly expiry to nearest futures expiry >= option expiry.
            nearest_futs = [fe for fe in active_future_expiries if fe >= selected_expiry]
            if nearest_futs:
                matched_fut_sym = futures_symbol_by_expiry.get(nearest_futs[0])

        for deriv, inst, snap in expiry_options:
            if deriv.strike_price is None or deriv.strike_price not in selected_strike_set:
                continue
            lot = snap.lot_size if snap is not None else int(inst.contract_multiplier)
            tick = snap.tick_size if snap is not None else inst.tick_size
            is_synth = bool(snap and snap.metadata_json.get("is_synthetic", False))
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
                as_of_date=snap.as_of_date if snap else None,
                provider_id=snap.provider_id if snap else None,
                provider_token=snap.provider_token if snap else None,
                lot_size=lot,
                tick_size=tick,
                source_reference=(
                    deriv.source_reference or (snap.source_reference if snap else None)
                ),
                verification_status=VerificationStatus(deriv.verification_status),
                is_synthetic=is_synth,
                matched_futures_symbol=matched_fut_sym,
            )
            if opt.contract_type == ContractType.CE:
                ce_contracts.append(opt)
            else:
                pe_contracts.append(opt)

        # Build linkage list for selected strikes (backed by futures_options_links where persisted).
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
