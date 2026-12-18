"""Owner-run command line for the read-only Angel One candle adapter (ADR-010, phase 1).

Usage (from the repository root, with Docker Postgres running)::

    uv run python -m backend.app.ingestion.angel_one_cli register
    uv run python -m backend.app.ingestion.angel_one_cli status
    uv run python -m backend.app.ingestion.angel_one_cli approve --agreement-reference "..."
    uv run python -m backend.app.ingestion.angel_one_cli master [--ingest]
    uv run python -m backend.app.ingestion.angel_one_cli fetch --symbol NIFTY \
        --expiry 2026-12-29 --interval ONE_MINUTE --start 2026-12-01 --end 2026-12-05 [--ingest]

``master`` and ``fetch`` refuse to contact Angel One until the owner has approved the
entitlement after reading the SmartAPI terms. The PIN and TOTP are typed at the prompt
(hidden) and never stored. This module is the only importer of ``angel_one``.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from typing import TextIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import CapabilityError
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    OhlcvBarModel,
    ProviderEntitlementModel,
)
from backend.app.domain.capabilities import ProviderEntitlement
from backend.app.domain.enums import (
    AssetClass,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    VerificationStatus,
)
from backend.app.domain.instruments import InstrumentId
from backend.app.domain.market_data import OHLCVRecord
from backend.app.ingestion.angel_one import (
    ANGEL_ENTITLEMENT_ID,
    ANGEL_PROFILE_ID,
    ANGEL_SOURCE_ID,
    DATA_PRODUCT,
    INTERVAL_TIMEFRAMES,
    IST,
    PERMITTED_USE,
    SCRIP_MASTER_PROVIDER_ID,
    SUPPORTED_BASE_SYMBOLS,
    AngelOneCandleAdapter,
    AngelOneClient,
    AngelOneCredentials,
    AngelOneError,
    BarGap,
    HttpTransport,
    angel_uuid,
    build_capability_profile,
    build_entitlement,
    decode_json,
    fetch_scrip_master,
    find_intraday_gaps,
    parse_candle_rows,
    parse_scrip_master_futures,
    session_window,
)

SessionFactory = Callable[[], Session]
SecretPrompt = Callable[[str], str]

_APPROVAL_WORD = "APPROVE"


class CliError(Exception):
    """User-facing CLI failure with a safe message."""


def _default_session_factory() -> Session:
    from backend.app.db.session import get_session_factory

    return get_session_factory()()


def _load_credentials() -> AngelOneCredentials:
    return AngelOneCredentials()  # values come from .env


def _require_approved(session: Session) -> None:
    ent = session.get(ProviderEntitlementModel, ANGEL_ENTITLEMENT_ID)
    prof = session.get(DataCapabilityProfileModel, ANGEL_PROFILE_ID)
    if ent is None or prof is None:
        raise CliError("Angel One source is not registered. Run 'register' first.")
    if (
        ent.approval_status != EntitlementApprovalStatus.APPROVED.value
        or prof.entitlement_status != EntitlementVerificationStatus.VERIFIED.value
    ):
        raise CliError(
            "Angel One entitlement is not approved (NOT_ENTITLED). Read the SmartAPI terms, "
            "then run 'approve --agreement-reference ...'."
        )
    _check_adr010_terms(ent)
    domain = ProviderEntitlement(
        entitlement_id=ent.entitlement_id,
        source_id=ent.source_id,
        data_product=ent.data_product,
        permitted_use=ent.permitted_use,
        permitted_storage=ent.permitted_storage,
        permitted_display=ent.permitted_display,
        permitted_simulation=ent.permitted_simulation,
        redistribution_allowed=ent.redistribution_allowed,
        retention_limit_days=ent.retention_limit_days,
        agreement_reference=ent.agreement_reference,
        approval_status=EntitlementApprovalStatus(ent.approval_status),
        effective_from=ent.effective_from,
        effective_to=ent.effective_to,
    )
    domain.require_active_approved(datetime.now(IST).date(), source_id=ANGEL_SOURCE_ID)


def _check_adr010_terms(ent: ProviderEntitlementModel) -> None:
    """The stored entitlement must still carry exactly the ADR-010 §5 permissions."""
    if (
        ent.source_id != ANGEL_SOURCE_ID
        or ent.data_product != DATA_PRODUCT
        or ent.permitted_use != PERMITTED_USE
        or ent.permitted_simulation
        or ent.redistribution_allowed
    ):
        raise CliError(
            "Stored Angel One entitlement differs from ADR-010 (use, simulation or "
            "redistribution). Not proceeding."
        )


def cmd_register(session: Session, out: TextIO, *, as_of: date) -> int:
    from backend.app.ingestion.pipeline import IngestionPipeline
    from backend.app.storage.parquet_store import ParquetArchiveStore

    profile = build_capability_profile(effective_from=as_of)
    entitlement = build_entitlement(effective_from=as_of)
    adapter = AngelOneCandleAdapter(profile=profile, ohlcv=[])
    store = ParquetArchiveStore(get_settings().parquet_root_dir)
    IngestionPipeline(session, store).register_source_and_entitlement(
        adapter=adapter, entitlement=entitlement
    )
    return cmd_status(session, out)


def cmd_status(session: Session, out: TextIO) -> int:
    ent = session.get(ProviderEntitlementModel, ANGEL_ENTITLEMENT_ID)
    prof = session.get(DataCapabilityProfileModel, ANGEL_PROFILE_ID)
    if ent is None or prof is None:
        out.write("Angel One source: NOT REGISTERED\n")
        return 1
    out.write(f"Angel One source id:    {ANGEL_SOURCE_ID}\n")
    out.write(f"Capability profile:     {prof.capability_tier} / {prof.venue} {prof.segment}\n")
    out.write(f"Profile status:         {prof.entitlement_status}\n")
    out.write(f"Entitlement:            {ent.data_product} ({ent.permitted_use})\n")
    out.write(f"Entitlement status:     {ent.approval_status}\n")
    out.write(
        f"Storage/display/simulation/redistribution: {ent.permitted_storage}/"
        f"{ent.permitted_display}/{ent.permitted_simulation}/{ent.redistribution_allowed}\n"
    )
    out.write(f"Agreement reference:    {ent.agreement_reference or '(none)'}\n")
    return 0


def cmd_approve(
    session: Session, out: TextIO, *, agreement_reference: str, confirm: Callable[[str], str]
) -> int:
    ref = agreement_reference.strip()
    if len(ref) < 10:
        raise CliError(
            "Agreement reference must name the SmartAPI terms document, version and date."
        )
    ent = session.get(ProviderEntitlementModel, ANGEL_ENTITLEMENT_ID)
    prof = session.get(DataCapabilityProfileModel, ANGEL_PROFILE_ID)
    if ent is None or prof is None:
        raise CliError("Angel One source is not registered. Run 'register' first.")
    out.write(
        "You are confirming that the Angel One SmartAPI terms you read allow personal research, "
        "local storage and derived analytics, with no redistribution.\n"
    )
    answer = confirm(f"Type {_APPROVAL_WORD} to approve: ")
    if answer.strip() != _APPROVAL_WORD:
        out.write("Not approved. Nothing changed.\n")
        return 1
    _check_adr010_terms(ent)
    approved_at = datetime.now(UTC).replace(microsecond=0).isoformat()
    ent.approval_status = EntitlementApprovalStatus.APPROVED.value
    ent.agreement_reference = f"{ref} | approved by owner via CLI at {approved_at}"[:1000]
    prof.entitlement_status = EntitlementVerificationStatus.VERIFIED.value
    session.commit()
    return cmd_status(session, out)


def cmd_master(
    session: Session,
    out: TextIO,
    *,
    as_of: date,
    ingest: bool,
    transport: HttpTransport | None = None,
) -> int:
    _require_approved(session)
    raw = fetch_scrip_master(transport)
    sha = hashlib.sha256(raw).hexdigest()
    entries = decode_json(raw)
    if not isinstance(entries, list):
        raise CliError("Scrip master is not a JSON list.")
    records = parse_scrip_master_futures(entries, as_of_date=as_of)
    out.write(f"Scrip master sha256: {sha}\n")
    out.write(f"{'SYMBOL':<10} {'EXPIRY':<11} {'TOKEN':>8} {'LOT':>5} {'TICK':>6} EXPIRED\n")
    for rec in records:
        out.write(
            f"{rec.base_symbol:<10} {rec.expiry_date.isoformat():<11} {rec.provider_token:>8} "
            f"{rec.lot_size:>5} {rec.tick_size!s:>6} {rec.is_expired}\n"
        )
    out.write(f"{len(records)} index-futures contracts (tick size and lot UNVERIFIED).\n")
    if ingest and records:
        from backend.app.services.contract_master import ContractMasterIngestionService

        summary = ContractMasterIngestionService().ingest_snapshot_records(
            session,
            records,
            source_sha256=sha,
            parser_compatibility_status=VerificationStatus.UNVERIFIED,
            parser_notes="Angel One OpenAPIScripMaster FUTIDX subset (ADR-010 phase 1)",
        )
        out.write(f"Stored contract snapshots: {summary}\n")
    return 0


def _resolve_contract(session: Session, symbol: str, expiry: date) -> tuple[InstrumentModel, str]:
    ident = InstrumentId(
        venue="NSE", asset_class=AssetClass.FUTURE, base_symbol=symbol, expiry_date=expiry
    )
    inst = session.execute(
        select(InstrumentModel).where(InstrumentModel.canonical_symbol == ident.canonical_symbol)
    ).scalar_one_or_none()
    if inst is None:
        raise CliError(f"{ident.canonical_symbol} is not stored. Run 'master --ingest' first.")
    snap = (
        session.execute(
            select(InstrumentSnapshotModel)
            .where(
                InstrumentSnapshotModel.instrument_id == inst.instrument_id,
                InstrumentSnapshotModel.provider_id == SCRIP_MASTER_PROVIDER_ID,
            )
            .order_by(InstrumentSnapshotModel.as_of_date.desc())
        )
        .scalars()
        .first()
    )
    if snap is None or not snap.provider_token:
        raise CliError(f"No Angel One token stored for {ident.canonical_symbol}.")
    return inst, snap.provider_token


def _find_revisions(
    session: Session, out: TextIO, records: Sequence[OHLCVRecord]
) -> list[datetime]:
    """Timestamps of stored bars that differ from re-fetched ones (stored bars are kept)."""
    if not records:
        return []
    first = records[0]
    stored = session.execute(
        select(OhlcvBarModel).where(
            OhlcvBarModel.source_id == ANGEL_SOURCE_ID,
            OhlcvBarModel.instrument_id == first.instrument_id,
            OhlcvBarModel.timeframe == first.timeframe,
            OhlcvBarModel.ts_exchange_utc >= records[0].ts_exchange_utc,
            OhlcvBarModel.ts_exchange_utc <= records[-1].ts_exchange_utc,
        )
    ).scalars()
    by_ts = {_as_utc(row.ts_exchange_utc): row for row in stored}
    revised: list[datetime] = []
    for rec in records:
        row = by_ts.get(rec.ts_exchange_utc)
        if row is None:
            continue
        if (row.open, row.high, row.low, row.close, row.volume) != (
            rec.open,
            rec.high,
            rec.low,
            rec.close,
            rec.volume,
        ):
            revised.append(rec.ts_exchange_utc)
            out.write(f"REVISED (kept stored value): {rec.ts_exchange_utc.isoformat()}\n")
    return revised


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def cmd_fetch(
    session: Session,
    out: TextIO,
    *,
    symbol: str,
    expiry: date,
    interval: str,
    start: date,
    end: date,
    ingest: bool,
    prompt_secret: SecretPrompt,
    credentials_factory: Callable[[], AngelOneCredentials] | None = None,
    transport: HttpTransport | None = None,
) -> int:
    symbol = symbol.upper()
    if symbol not in SUPPORTED_BASE_SYMBOLS:
        raise CliError(f"Symbol must be one of {sorted(SUPPORTED_BASE_SYMBOLS)}.")
    if interval not in INTERVAL_TIMEFRAMES:
        raise CliError(f"Interval must be one of {sorted(INTERVAL_TIMEFRAMES)}.")
    if end < start:
        raise CliError("--end must not be earlier than --start.")
    _require_approved(session)
    inst, token = _resolve_contract(session, symbol, expiry)
    try:
        credentials = (
            credentials_factory() if credentials_factory is not None else _load_credentials()
        )
    except Exception:  # pydantic ValidationError lists field names only, never values
        raise CliError(
            "ASTRAQUANT_ANGEL_API_KEY and ASTRAQUANT_ANGEL_CLIENT_CODE must be set in .env."
        ) from None

    client = AngelOneClient(credentials, transport=transport)
    pin = prompt_secret("Angel One PIN (hidden): ")
    totp = prompt_secret("Angel One TOTP code (hidden): ").strip()
    fetched_at = datetime.now(UTC)
    window_start, window_end = session_window(start, end, interval)
    try:
        client.login(pin=pin, totp=totp)
        del pin, totp
        rows = client.get_candles(
            symbol_token=token, interval=interval, start=window_start, end=window_end
        )
    finally:
        try:
            client.logout()
        except AngelOneError as exc:
            out.write(f"WARNING: logout did not complete ({exc.code}); the session expires.\n")

    raw_ref = f"angel_one:getCandleData:{token}:{interval}:{fetched_at.isoformat()}"
    records = parse_candle_rows(
        rows,
        instrument_id=inst.instrument_id,
        canonical_symbol=inst.canonical_symbol,
        interval=interval,
        raw_source_ref=raw_ref[:256],
    )
    out.write(f"{inst.canonical_symbol} {interval}: {len(records)} bars\n")
    if records:
        out.write(
            f"First bar (UTC): {records[0].ts_exchange_utc.isoformat()}  "
            f"Last bar (UTC): {records[-1].ts_exchange_utc.isoformat()}\n"
        )
        out.write(
            f"Low {min(r.low for r in records)}  High {max(r.high for r in records)}  "
            f"Total volume {sum(r.volume for r in records)}\n"
        )
    if not ingest or not records:
        return 0

    from backend.app.ingestion.pipeline import IngestionPipeline
    from backend.app.storage.parquet_store import ParquetArchiveStore

    revised = _find_revisions(session, out, records)
    gaps = find_intraday_gaps(records, interval)
    for gap in gaps:
        out.write(
            f"GAP: {gap.missing_bars} missing bar(s) between {gap.after_utc.isoformat()} and "
            f"{gap.before_utc.isoformat()}\n"
        )
    stored_profile = session.get(DataCapabilityProfileModel, ANGEL_PROFILE_ID)
    if stored_profile is None:
        raise CliError("Angel One source is not registered. Run 'register' first.")
    profile = build_capability_profile(
        effective_from=stored_profile.effective_from,
        entitlement_status=EntitlementVerificationStatus(stored_profile.entitlement_status),
    )
    adapter = AngelOneCandleAdapter(profile=profile, ohlcv=records)
    store = ParquetArchiveStore(get_settings().parquet_root_dir)
    results = IngestionPipeline(session, store).ingest_adapter(
        adapter=adapter,
        as_of_date=fetched_at.date(),
        base_symbol=symbol,
        batch_seed=(
            f"angel.{token}.{interval}.{start.isoformat()}.{end.isoformat()}"
            f".{fetched_at.isoformat()}"
        ),
    )
    batch_ref = str(results[0].batch_id) if results else "none"
    _record_quality_events(session, inst, interval, batch_ref=batch_ref, revised=revised, gaps=gaps)
    out.write(
        f"Ingested batches: {len(results)}; revised bars reported: {len(revised)}; "
        f"in-session gaps: {len(gaps)}\n"
    )
    return 0


def _record_quality_events(
    session: Session,
    inst: InstrumentModel,
    interval: str,
    *,
    batch_ref: str,
    revised: Sequence[datetime],
    gaps: Sequence[BarGap],
) -> None:
    """Persist revisions and in-session gaps as data_quality_events (ADR-010 checks)."""
    timeframe = INTERVAL_TIMEFRAMES[interval]
    for ts in revised:
        session.merge(
            DataQualityEventModel(
                quality_event_id=angel_uuid(f"dq.revised.{batch_ref}.{ts.isoformat()}"),
                source_id=ANGEL_SOURCE_ID,
                instrument_id=inst.instrument_id,
                dataset_type="OHLCV",
                canonical_symbol=inst.canonical_symbol,
                event_ts_utc=ts,
                event_type="BAR_REVISED",
                severity="WARN",
                description=(
                    f"Re-fetched {timeframe} bar differs from the stored bar; stored bar kept "
                    f"(batch {batch_ref})."
                ),
                recovery_status="OPEN",
                resync_ref=batch_ref,
            )
        )
    for gap in gaps:
        gap_id = angel_uuid(f"dq.gap.{inst.instrument_id}.{timeframe}.{gap.after_utc.isoformat()}")
        if session.get(DataQualityEventModel, gap_id) is not None:
            continue  # first report kept; a resolved gap is never reopened
        session.add(
            DataQualityEventModel(
                quality_event_id=gap_id,
                source_id=ANGEL_SOURCE_ID,
                instrument_id=inst.instrument_id,
                dataset_type="OHLCV",
                canonical_symbol=inst.canonical_symbol,
                event_ts_utc=gap.after_utc,
                event_type="MISSING_BARS",
                severity="WARN",
                description=(
                    f"{gap.missing_bars} missing {timeframe} bar(s) between "
                    f"{gap.after_utc.isoformat()} and {gap.before_utc.isoformat()} "
                    f"(batch {batch_ref})."
                ),
                recovery_status="OPEN",
                resync_ref=batch_ref,
            )
        )
    session.commit()


def _parse_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {raw!r}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="angel_one_cli", description="Read-only Angel One candle adapter (ADR-010)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register", help="Register source, pending entitlement and profile.")
    reg.add_argument("--as-of", type=_parse_date, default=None)
    sub.add_parser("status", help="Show registration and entitlement status.")
    appr = sub.add_parser("approve", help="Owner approval after reading the SmartAPI terms.")
    appr.add_argument("--agreement-reference", required=True)
    mst = sub.add_parser("master", help="Download the scrip master and list index futures.")
    mst.add_argument("--as-of", type=_parse_date, default=None)
    mst.add_argument("--ingest", action="store_true")
    fet = sub.add_parser("fetch", help="Fetch candles for one futures contract.")
    fet.add_argument("--symbol", required=True)
    fet.add_argument("--expiry", type=_parse_date, required=True)
    fet.add_argument("--interval", default="ONE_MINUTE", choices=sorted(INTERVAL_TIMEFRAMES))
    fet.add_argument("--start", type=_parse_date, required=True)
    fet.add_argument("--end", type=_parse_date, required=True)
    fet.add_argument("--ingest", action="store_true")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    session_factory: SessionFactory = _default_session_factory,
    out: TextIO = sys.stdout,
    prompt_secret: SecretPrompt = getpass.getpass,
    confirm: Callable[[str], str] = input,
) -> int:
    args = build_parser().parse_args(argv)
    today = datetime.now(IST).date()
    session = session_factory()
    try:
        if args.command == "register":
            return cmd_register(session, out, as_of=args.as_of or today)
        if args.command == "status":
            return cmd_status(session, out)
        if args.command == "approve":
            return cmd_approve(
                session, out, agreement_reference=args.agreement_reference, confirm=confirm
            )
        if args.command == "master":
            return cmd_master(session, out, as_of=args.as_of or today, ingest=args.ingest)
        return cmd_fetch(
            session,
            out,
            symbol=args.symbol,
            expiry=args.expiry,
            interval=args.interval,
            start=args.start,
            end=args.end,
            ingest=args.ingest,
            prompt_secret=prompt_secret,
        )
    except (CliError, AngelOneError, CapabilityError) as exc:
        out.write(f"ERROR: {exc}\n")
        return 2
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
