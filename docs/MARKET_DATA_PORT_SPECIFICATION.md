# AstraQuant — MarketDataPort Specification

**Status:** Implemented (Sprint 2 — Aligned with Principal Architect Review)  
**Authoritative Architecture:** [MASTER_ARCHITECTURE.md](MASTER_ARCHITECTURE.md)  
**Related ADR:** [ADR-001](ADR/001-market-data-abstraction.md)

---

## 1. Purpose & Vendor Independence

`MarketDataPort` (`backend/app/ingestion/port.py`) decouples AstraQuant's canonical ingestion pipeline from any specific broker API, commercial vendor SDK, or local file layout. No external broker or live market-data vendor is integrated or committed prior to verifying actual capabilities, historical coverage, API limits, and contractual licensing.

---

## 2. Port Interface Contract

Every adapter implementing `MarketDataPort` must expose:
- `provider_name: str`
- `is_synthetic: bool` (must be `True` for all synthetic test/demo fixtures)
- `capability_profile: DataCapabilityProfile` (`OHLCV`, `L1`, `L2`, or `L3`)
- `load_ohlcv() -> Sequence[OHLCVRecord]`
- `load_option_chain() -> Sequence[OptionChainSnapshotRecord]`
- `load_trades() -> Sequence[TickTradeRecord]`
- `load_bbo_quotes() -> Sequence[BBOQuoteRecord]`
- `load_l2_snapshots() -> Sequence[L2DepthSnapshotRecord]`
- `load_l3_events() -> Sequence[L3OrderEventRecord]`

### Mandatory Fail-Closed & Provenance Rules
1. **Individual Trade Prints vs. BBO-Only:** `load_trades()` requires `trade_data_available=True` (`L1` trade prints, `L2`, or `L3`). A `BBO`-only `L1` source fails closed with `CapabilityError`.
2. **L2 Snapshots vs. L3 Order Events:** `load_l2_snapshots()` requires `L2`+ (`depth_levels >= 2`); `load_l3_events()` requires `L3` (`order_event_stream_available=True`).
3. **Explicit Option-Chain Capability (`option_chain_available` & `supported_option_chain_cadences_sec`):** Option-chain support is **never inferred** from `OHLCV`/`L1`/`L2`/`L3` tiers. `DataCapabilityProfile.require_option_chain(cadence_sec)` enforces `entitlement_status == "VERIFIED"`, `option_chain_available == True`, and exact `cadence_sec` membership (`60`, `300`, sub-minute `< 60`) before both ingestion (`load_option_chain()`, `IngestionPipeline.ingest_adapter()`) and TimescaleDB/Parquet read APIs (`/api/v1/market-data/option-chain`, `DuckDBQueryEngine`).
4. **Strict Option Contract Validation:** `LocalFileMarketDataAdapter` (`backend/app/ingestion/file_adapter.py`) rejects any `contract_type` not strictly equal to `CE` or `PE`—unknown values are never coerced to `PE`.
5. **L2 Contract Sanity:** `L2DepthSnapshotRecord` validates `len(bid_prices) == len(bid_qtys) == len(ask_prices) == len(ask_qtys) == depth_levels`, positive prices, non-negative quantities, strictly descending `bid_prices`, and strictly ascending `ask_prices`.
6. **Path Safety:** `LocalFileMarketDataAdapter` validates all file paths against `allowed_root` to prevent directory traversal.
7. **Contractual Entitlement Gate:** `IngestionPipeline.ingest_adapter()` validates `ProviderEntitlement.validate_matches_source()`, `approval_status == "APPROVED"`, active `[effective_from, effective_to]` date window, and `permitted_storage == True` before persisting any row to PostgreSQL or Parquet; read endpoints similarly enforce `permitted_display == True` alongside technical capability verification.

---

## 3. Implemented Adapters (Sprint 2 Scope)

- **`LocalFileMarketDataAdapter`** (`backend/app/ingestion/file_adapter.py`): Deterministic local CSV/Parquet reader behind capability and path-traversal guards.
- **`SyntheticMarketDataAdapter`** (`backend/app/ingestion/fixtures.py`): Deterministic synthetic fixture provider across `OHLCV`, `L1` BBO-only, `L1` trades+BBO (preserving `INFERRED_QUOTE_RULE` and `UNKNOWN`), `L2` 5-level snapshots, and `L3` sequenced MBO events—strictly flagged `is_synthetic=True`.
