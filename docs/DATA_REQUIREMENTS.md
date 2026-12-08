# AstraQuant — Data Requirements Specification

**Status:** Updated through Sprint 3A (`20261208_0006`; Sprint 0, Sprint 1 & Sprint 2 Approved; Sprint 3A Reference & Contract Master Implemented)  
**Scope:** Feature-to-Data Contracts, Four-Tier Capabilities (`OHLCV`, `L1`, `L2`, `L3`), Option-Chain Cadence Baseline, and Data Quality Rules

---

## 1. Core Principle: Vendor-Independence & Explicit Provenance

AstraQuant defines canonical data requirements independently of any single broker or vendor. Before integrating any provider, its actual historical coverage, granularity, sequence guarantees, API limits, and licensing must be verified.

Every incoming record preserves: `provider_id`, `exchange` (`venue`), `instrument_id`, `ts_exchange_utc`, `ts_receipt_utc`, `sequence_number` (if supplied), `data_type`, `data_quality_status`, and `raw_source_reference`.

Every dataset distinguishes:
- **Observed Data:** Directly emitted by the exchange or verified feed (e.g., trade price, trade size, exchange timestamp, sequence ID, L2 depth levels, L3 order events, open interest, settlement price).
- **Inferred / Derived Data:** Computed post-ingestion (e.g., heuristic aggressor side, coarse OHLCV volume profiles, Black-76 implied volatility, computed Greeks, synthetic futures price).

---

## 2. Feature-to-Data Capability Matrix

| Feature Group | Specific Feature | Minimum Tier | Required Observed Fields | Inferred / Derived Fields | Granularity & Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Instrument Master** | Futures & Options Contract Specs | Reference Master | `venue`, `segment`, `symbol`, `token`, `instrument_type`, `expiry_date`, `strike`, `tick_size`, `lot_size`, `calendar`, `validity_dates` | Continuous roll map, configurable expiry & ATM $\pm N$ strike selection | Daily updates; archived `instrument_snapshots` & `lot_size_history` |
| **Order Flow (Core)** | Footprint, Delta, CVD | `L1` **with individual trade prints** / `L2` / `L3` | `ts_exchange_utc`, `price`, `qty` (+ `bbo` or native `aggressor_side`) | Quote-based `aggressor_side` must be labelled **`INFERRED`** unless natively supplied (**`UNKNOWN` preserved**); imbalances | **Individual trade prints required**; **BBO quotes alone** do not provide trade volume or a genuine footprint; never reconstructed from `OHLCV` |
| **Order Flow (Profile)** | POC, VAH, VAL, HVN, LVN, IB | `OHLCV` (coarse) / `L1`+ (exact) | `ts_exchange_utc`, `price`, `qty` (or `high`, `low`, `volume`) | Kernel smoothing, VA bounds, `INFERRED_COARSE` bin allocation | Tick trades preferred; `1m` OHLCV tagged `INFERRED_COARSE` |
| **Order Flow (Events)** | Large Trades & Clusters | `L1`+ | `ts_exchange_utc`, `price`, `qty`, optional `exchange_seq_id` | Rolling percentile / TOD-normalized size threshold | Individual prints; sweep grouping needs `seq_id` / `L2`+ |
| **Order Flow (Events)** | Absorption & Exhaustion | `L2` (depth-backed) / `L1` (proxy) | Trades + `L2` `bid_qty[0..k]`, `ask_qty[0..k]` | Statistical evidence score, compression ratio | Depth-backed requires $\le 500\text{ms}$ `L2` snapshots or `L3` |
| **Order Book** | Spread, `OBI`, Microprice, Snapshot Heatmap | `L2` | `ts_exchange_utc`, `bid_px[0..k]`, `bid_qty[0..k]`, `ask_px[0..k]`, `ask_qty[0..k]` | `OBI`, microprice, book slope, net depth delta | Snapshot cadence recorded; no queue/inter-snapshot cancel claims |
| **Order Book** | Book Reconstruction, Queue & Event Heatmap | `L3` | `order_id`, `sequence_number`, `event_type`, `side`, `price`, `qty`, `ts_exchange_utc` | Queue position, order lifetime, resting persistence | Full sequenced `MBO` feed; invalidated on sequence gaps |
| **Options & Quant** | Option Chain, Black-76 IV, Greeks, F&O Divergence | `OPTION_CHAIN_SNAP` + `OHLCV` | `ts_utc`, `instrument_id`, `expiry`, `strike`, `CE`/`PE`, `bid`/`ask`/`ltp`, `volume`, `oi`, `spot`/`fut` | `synthetic_fut`, `implied_vol`, `delta`, `gamma`, `theta`, `vega`, `rho` | **Baseline `1m` snapshots**; schema supports `5m` and sub-minute |
| **Quant & ML** | Stats, Hurst, Monte Carlo, VaR/ES, Backtesting, ML | `OHLCV` (`1m`/`1d`) to `L3` | Survivorship-bias-free expired contracts + point-in-time prices | Log returns, factors, Hurst $H$, VaR/ES, purged labels | Multi-year across volatility regimes |

---

## 3. Option-Chain Snapshot Architecture

- **Configurable Cadence:** `cadence_sec` parameter supports **`60` (`1m` — initial research baseline)**, **`300` (`5m`)**, and **sub-minute** (`< 60s`) cadences wherever licensed data permits.
- **Configurable Strike & Expiry Coverage:** Supports configurable expiry selection (near/next/far weekly and monthly) and configurable ATM $\pm N$ surrounding strikes.
- **Mandatory Provenance Fields:** Every snapshot preserves `instrument_id`, `underlying_id`, `expiry_date`, `strike_price`, `contract_type` (`CE` or `PE`), `ts_exchange_utc`, `ts_receipt_utc`, and `source_id`.
- **No Unverified Aggregations:** Do not collapse multiple strikes or expiries into a single option order-flow series, and never treat option volume or OI alone as directional buyer/seller intent.

---

## 4. NSE NIFTY & BANKNIFTY Historical Integrity

- **Zero Survivorship Bias:** Archive all expired weekly and monthly contracts alongside active contracts.
- **Contract-Specific Historical Lot-Size Provenance (`NSE/FAOP/64625`, `67372`, `70616`):** Lot size transitions under `NSE/FAOP/70616` (`2025-10-28` EOD) are scoped by `expiry_cycle` (`WEEKLY`, `MONTHLY`, `QUARTERLY`, `HALF_YEARLY`) and `contract_expiry` bounds so Dec-2025 contracts (`NIFTY 75` / `BANKNIFTY 35`), new Jan-2026+ weekly/monthly contracts (`65` / `30`), and quarterly series rolling over on `2025-12-30` EOD are never collapsed onto a single date lookup. Verified contract-master `instrument_snapshots` remain authoritative over generic rule lookups, and missing pre-`2024-11-20` history stays `UNVERIFIED`.
- **Fail-Closed Holiday Calendar & Monthly `FUTIDX` Tick Rules (`NSE/FAOP/68589`/`68685`/`68747`, `NSE/FAOP/67135`):** Expiry holiday adjustments require explicit verified `exchange_sessions` records for both the scheduled date and any preceding trading day (missing coverage returns `UNVERIFIED`/`UNAVAILABLE`, never assuming a trading day via weekday heuristics). Monthly `FUTIDX` tick slabs (`0.05`/`0.10`/`0.20`) depend strictly on prior month-end close observations in `monthly_index_tick_determinations` (never substituted with current-day prices), while `OPTIDX` remains `0.05`.
- **Pricing Reference (Deferred to Sprint 3B):** Use matched-expiry futures or put-call-parity synthetic forward $F$ + historical RBI T-Bill/MIBOR risk-free curve (`macro_rates`) for Black-76 IV/Greeks (zero pricing math or Greeks computed in Sprint 3A).

---

## 5. Data Quality, Reliability & Validation Rules

1. **Temporal & Sequence Integrity:** Non-decreasing `ts_exchange_utc`; detect duplicate events, out-of-order packets, clock/timestamp drift, and sequence gaps (`data_quality_events`).
2. **Book & Quote Integrity:** Detect crossed/locked books (`bid >= ask`) and stale quotes (age exceeding configurable threshold); block new virtual entries on stale/gapped feeds.
3. **Price, Tick & Instrument Mapping Integrity:** Positive prices; warn on off-tick prints; validate canonical instrument token mapping prior to persistence.
4. **Disconnect, Missing-Trade & Replay Integrity:** Log provider disconnects, measurable missing-trade windows, and checksums (`checksum_sha256`) so historical replays remain deterministically verifiable.
5. **Session Separation:** Isolate pre-open/post-close auctions from continuous trading.
6. **Immutable Raw Storage:** Raw normalized records are immutable; derived calculations record `calculation_version`.
