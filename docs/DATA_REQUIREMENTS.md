# AstraQuant — Data Requirements Specification

**Status:** Draft (Sprint 0 — Awaiting Review & Approval)  
**Scope:** Mapping every AstraQuant analytical feature to exact required inputs, granularity, historical retention, and observed-vs-inferred provenance.

---

## 1. Core Principle: No Data, No Fake Signal

Every feature in AstraQuant declares a **Data Contract**. Before any query, backtest, or UI panel runs, the system checks whether the selected dataset satisfies the contract's minimum fields and granularity.

We distinguish two data classes everywhere:
- **Observed Data:** Directly emitted by the exchange or verified vendor feed (e.g., executed trade price, trade size, exchange timestamp, L2/L3 resting depth levels, official settlement price, open interest).
- **Inferred / Derived Data:** Computed post-ingestion via mathematical models or heuristics (e.g., Lee-Ready aggressor side, Black-Scholes implied volatility, synthetic futures price, OHLCV-interpolated volume profile).

---

## 2. Feature-to-Data Matrix

| Feature Group | Specific Feature | Minimum Data Tier | Required Observed Fields | Inferred / Derived Fields | Minimum Granularity & History |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Instrument Master** | NIFTY / BANKNIFTY Futures & Options Metadata | Reference Master | `symbol`, `instrument_type`, `expiry_date`, `strike`, `tick_size`, `lot_size`, `exchange_calendar` | Continuous roll map, ATM strike series | Daily updates; full historical lot-size & expiry shifts |
| **Order Flow (Core)** | Footprint Bars | `L1_TRADE` (degraded) / `L2_MBP` / `L3_MBO` | `ts_utc`, `price`, `qty` (+ `bbo` or `aggressor_side` for observed/quote-rule) | `aggressor_side` (if absent), `level_imbalance` | Individual trades or sub-second prints; $\ge$ 3–6 months for microstructure stats |
| **Order Flow (Core)** | Bid/Ask Delta & CVD | `L1_TRADE`+ | `ts_utc`, `price`, `qty`, `session_id` | `aggressor_side` (if absent), cumulative sum | Individual trades |
| **Order Flow (Profile)** | POC, VAH, VAL, HVN, LVN | `L1_TRADE` (exact) / `OHLCV_1M` (coarse) | `ts_utc`, `price`, `qty` (or `high`, `low`, `volume`) | Kernel density smoothing, value area bounds, coarse bin allocation | Tick trades preferred; `1m` OHLCV acceptable only with `INFERRED_COARSE` tag |
| **Order Flow (Events)** | Large Trades & Sweeps | `L1_TRADE` (large) / `L2_MBP`+ (sweeps) | `ts_utc_ms/us`, `exchange_seq_id`, `price`, `qty` | Rolling percentile size threshold, multi-fill sweep grouping | Individual prints with monotonic sequence IDs |
| **Order Flow (Events)** | Absorption & Exhaustion | `L2_MBP` (full) / `L1_TRADE` (proxy) | Trades + L2 resting `bid_qty[0..k]`, `ask_qty[0..k]` | Absorption score, price/volume compression ratio | $\le 500\text{ms}$ L2 snapshots + trades |
| **Order Book** | OBI, Microprice, Slope, Liquidity Heatmap | `L2_MBP` / `L3_MBO` | `ts_utc`, `bid_px[0..k]`, `bid_qty[0..k]`, `ask_px[0..k]`, `ask_qty[0..k]` | OBI, microprice, book slope, depth delta | $\le 250\text{ms}$–$1\text{s}$ L2 depth snapshots; $k \ge 5$ (ideally $20+$) |
| **Order Book** | Order Lifetime / True Cancel Rate | `L3_MBO` only | `order_id`, `event_type` (`NEW`/`MOD`/`CANCEL`/`TRADE`), `ts_ns/us` | Queue position estimates | Full NSE TBT / MBO event log |
| **Derivatives & Quant** | Black-Scholes, IV Surface, Greeks | `OPTION_CHAIN_SNAP` + `OHLCV_1M` | `spot_px` / `fut_px`, `strike`, `expiry`, `opt_type`, `bid`/`ask` or `ltp`, `oi` | `implied_vol`, `delta`, `gamma`, `theta`, `vega`, `rho`, `synthetic_fut` | `1m` or `5m` chain snapshots; $\ge$ 2–5 years for vol regime studies |
| **Quant Research** | Stats, Regression, Factors, Hurst, MC, VaR/ES | `OHLCV_1M` / `OHLCV_1D` | `ts_utc`, `open`, `high`, `low`, `close`, `volume`, `oi` | Log returns, rolling factors, Hurst $H$, VaR/ES | `1m` (intraday) & `1d` (multi-year: $\ge$ 5–10 years) |
| **Backtesting & ML** | Event Studies, Walk-Forward, ML Models | Task-dependent (`OHLCV_1M` to `L2_MBP`) | Survivorship-bias-free expired contracts + point-in-time quotes/bars | Technical/microstructure features, purged labels | Minimum 2+ years across multiple volatility regimes |
| **Virtual Portfolio** | Virtual Positions, MTM, Cost Simulation | `OHLCV_1M` + `L1_BBO` (for realistic fills) | Reference mark price, bid/ask spread, lot size, fee schedule | Virtual slippage, statutory taxes (STT, stamp duty, exchange fees) | Matches backtest/replay cadence |

---

## 3. NSE NIFTY & BANKNIFTY Specific Data Requirements

### 3.1 Survivorship-Bias-Free Derivatives History
- Historical options and futures research **must** include **all expired weekly and monthly contracts**, not just active contracts.
- **Contract Metadata Needed:**
  - Exact listing date and expiry timestamp (accounting for NSE expiry-day shifts, e.g., BANKNIFTY Wednesday vs. Thursday changes, NIFTY/NSE holiday pre-ponements).
  - Historical lot-size table with effective dates (e.g., NIFTY lot size transitions: 75 $\to$ 50 $\to$ 25 $\to$ 75; BANKNIFTY: 25 $\to$ 15 $\to$ 30 etc.—exact historical dates must be ingested from official NSE circulars, never guessed).
  - Underlying Spot Index series (`NIFTY 50`, `NIFTY BANK`) synchronized to futures and options timestamps.

### 3.2 Timestamp & Synchronization Standards
- All timestamps stored internally in **UTC (`timestamptz` / int64 nanoseconds)** alongside an explicit exchange session/IST display helper (`Asia/Kolkata`).
- Exchange-emitted timestamp (`ts_exchange`) must be stored separately from ingestion/receipt timestamp (`ts_receipt`) whenever both exist, enabling latency & stale-quote diagnostics.

### 3.3 Options Pricing Inputs
- **Underlying Reference:** For NSE European index options, use **synthetic futures price** ($F = K + e^{rT}(C - P)$ at ATM) or matched-expiry futures price where available, rather than spot index alone, to eliminate dividend/basis distortion in IV calculation.
- **Risk-Free Rate ($r$):** Configurable benchmark curve (e.g., RBI 91-day T-Bill / MIBOR historical series stored in a `macro_rates` reference table) rather than a hardcoded constant.

---

## 4. Data Quality & Acceptance Rules

Every ingestion pipeline must enforce deterministic checks and record anomalies in `quality_flags`:
1. **Temporal Integrity:** Strictly non-decreasing timestamps per instrument stream; flag out-of-order packets or duplicate `exchange_seq_id`.
2. **Price & Tick Sanity:** Positive prices (for equities/index derivatives); price increments conform to instrument `tick_size` (with explicit exception handling for index spot or weighted VWAP prices).
3. **Volume & OI Consistency:** Non-negative trade quantities; cumulative daily volume monotonic within a session; option `bid <= ask` (flag crossed/locked books rather than silently dropping them).
4. **Session Boundary Enforcement:** Separate pre-open auction prints (09:00–09:08 IST) and post-close prints from continuous trading (09:15–15:30 IST).
5. **Gap Detection:** Record missing intervals exceeding threshold (e.g., $> 5\text{s}$ during active liquid hours on NIFTY futures) in ingestion audit logs.
