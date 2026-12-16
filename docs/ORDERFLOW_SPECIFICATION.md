# AstraQuant — Order-Flow Specification

**Status:** **Conditionally accepted** by the project owner (decision D4, 2026-12-16) as the baseline for Sprint 4. Before any order-flow engine is implemented it must be clarified by `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` (to be independently reviewed, D-S3). Existing mathematical conventions in this document are not silently changed; any change is proposed explicitly in that specification. Order-match-derived aggressor side is `INFERRED` with its own classification method, never `OBSERVED` (D-S2).  
**Primary Initial Market:** NSE Index Futures & Options (`NIFTY`, `BANKNIFTY`)  
**Core Mandate:** Strictly separate **Observed** market microstructure signals from **Inferred** approximations across four distinct capability tiers (`OHLCV`, `L1`, `L2`, `L3`). Never fabricate unsupported metrics or coerce `UNKNOWN` volume.

---

## 1. Four-Tier Capability & Fidelity Matrix

Every order-flow computation validates the active dataset's `DataCapabilityProfile` before execution and emits `data_capability_level`, `is_inferred`, `inference_method`, and `calculation_version`.

| Capability Tier | Observed Feed Inputs | Trade Aggressor Side | Resting Depth / Book Events | Supported Features | Explicitly Unavailable (`UNAVAILABLE`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`OHLCV`** | Aggregated candles (`1s`/`1m`/`5m`/`1d`), volume, optional OI | Unavailable | Unavailable | Coarse bar-approximated Volume Profile (`INFERRED_COARSE`), price structure | Footprint, Delta/CVD, Large Trade prints, Sweeps, Absorption, Exhaustion, L2 OBI, Heatmaps, Queue analysis |
| **`L1`** | Individual trade prints and/or Best Bid/Ask (`BBO`) quotes | **Observed** only if natively supplied; quote-based aggressor classification must be labelled **`INFERRED`** with **`UNKNOWN`** preserved | BBO only (Level 1) | With **individual trade prints**: exact-tick Volume Profile, Footprint, Delta/CVD (`INFERRED` unless native), Large Trades, proxy Absorption/Exhaustion. **BBO quotes alone do not provide trade volume or a genuine footprint** (spread/quote analytics only). | L2 Depth Imbalance (`OBI`), Book Slope, Multi-level Liquidity Heatmap, Resting Add/Cancel tracking, Queue reconstruction (and Footprint/CVD/Profile disabled if trade prints are absent) |
| **`L2`** | Multi-level Market-by-Price (`MBP`) depth snapshots ($k$ levels) + trade prints | **Observed** (if flagged) or **Inferred** (`UNKNOWN` retained) | **Observed depth snapshots** (top $k$ price levels at snapshot cadence) | Everything in `L1` + Spread, $k$-level `OBI`, Microprice, Book Slope, **Snapshot-Based Liquidity Heatmap**, depth-backed Absorption (if cadence $\le 500\text{ms}$) | Order-by-order queue reconstruction, true inter-snapshot add/cancel tracking, individual order lifetime, L3 event replay |
| **`L3`** | Sequenced Market-by-Order (`MBO`) event stream (`NEW`/`MOD`/`CANCEL`/`TRADE`) + sequence IDs | **Observed** (exact match-event order arrival/side) | **Observed order-by-order events** | Full book reconstruction, queue & liquidity persistence, true additions/cancellations/pulling, **Event-Derived Liquidity Heatmap** & replay | Invalidated immediately if feed exhibits sequence gaps or incomplete licensing |

### Global Guardrails
1. **No Provider Presumption:** Do not assume any broker or vendor API supplies historical `L1` trades, `L2` snapshots, or `L3` events until its actual coverage, throttling, and license are verified.
2. **Preserve `UNKNOWN` Side:** Never silently convert unclassifiable (`UNKNOWN`) trade volume into buy or sell volume. Footprint bars and CVD series must preserve `buy_volume`, `sell_volume`, and `unknown_volume`.
3. **Sequence-Gap Invalidation:** If an `L3` (or sequenced `L2`) stream suffers a sequence gap, mark the reconstructed book degraded/invalidated until a verified snapshot resynchronization occurs.

---

## 2. Module Layout & Indian Index Derivatives Context (NSE NFO)

### 2.1 Recommended Module Layout (`services/orderflow/`)
```text
services/orderflow/
├── ingestion/        # trade_normalizer.py, book_normalizer.py, sequence_validator.py, data_quality.py
├── classification/   # aggressor_classifier.py, trade_size_classifier.py
├── footprint/        # footprint_builder.py, imbalance_detector.py, delta_calculator.py
├── volume_profile/   # profile_builder.py, value_area.py, poc.py, hvn_lvn.py
├── cvd/              # cvd_calculator.py, divergence_detector.py
├── absorption/       # absorption_detector.py, exhaustion_detector.py
├── liquidity/        # depth_analyzer.py, liquidity_tracker.py, heatmap_builder.py
├── large_trades/     # trade_anomaly_detector.py, cluster_detector.py
├── events/           # event_classifier.py, event_registry.py
└── tests/
```

### 2.2 NSE NFO Microstructure Rules
- **Tick Size:** Resolved dynamically from `InstrumentMaster` (e.g., ₹0.05 standard for NIFTY/BANKNIFTY futures/options; never hardcoded).
- **Lot Size:** Quantities are stored in units/shares and normalized by point-in-time historical `lot_size` (`lot_size_history`).
- **Trading Sessions (`Asia/Kolkata` displayed; UTC stored internally):**
  - Pre-open / Call Auction: 09:00–09:08 IST (excluded from continuous order-flow bars unless running auction studies).
  - Continuous Trading: 09:15–15:30 IST.
  - Closing VWAP window: 15:00–15:30 IST.
- **Contract Integrity:** Never mix distinct futures contracts or option strikes/expiries in a single Volume Profile or CVD series without an explicit, versioned aggregation/roll rule.

---

## 3. Component Specifications

### 3.1 Aggressor Side Classification (`BUY` / `SELL` / `UNKNOWN`)
1. **Observed (`OBSERVED`):** Feed explicitly emits initiator side or `L3` match events establish passive vs. aggressive order timestamps (`seq_id`).
2. **Inferred (`INFERRED_QUOTE_RULE` / `INFERRED_LEE_READY` / `INFERRED_TICK_RULE`):**
   - Quote-based aggressor classification (comparing trade prints to BBO quotes) must always be labelled **`INFERRED`** unless an exchange-native aggressor side is supplied.
   - *Quote Rule:* Trade price $\ge$ Best Ask $\implies$ `BUY`; Trade price $\le$ Best Bid $\implies$ `SELL`; midpoint/uncrossed ambiguity $\implies$ `LEE_READY` tick fallback or **`UNKNOWN`**.
   - *Tick Rule:* Uptick $\implies$ `BUY`; Downtick $\implies$ `SELL`; initial zero-tick or stale quote $\implies$ **`UNKNOWN`**.
   - **Mandatory Provenance:** Always preserve **`UNKNOWN`** classifications without converting them to buy/sell, and persist `aggressor_is_inferred = True`, `classification_method`, `confidence`, and `reference_bid`/`reference_ask`.

### 3.2 Footprint Bars (`L1` Individual Trade Prints Required)
- **Trade-Print Requirement:** **Individual trade prints are required for genuine footprint construction.** Best Bid/Ask (`BBO`) quotes alone do **not** provide trade volume or a genuine footprint and must fail closed (`CapabilityError` / `UNAVAILABLE`).
- 2D matrix per timeframe/aggregation bar mapping tick-aligned price steps $p$ to `bid_volume(p)` (sell-aggressor), `ask_volume(p)` (buy-aggressor), `unknown_volume(p)`, and `delta(p) = ask_volume(p) - bid_volume(p)`.
- **Imbalance & Stacked Imbalance:** Configurable ratio $R_{\text{imb}}$ (default `3.0`) and minimum volume threshold $V_{\min}$ comparing diagonal levels (`ask(p)` vs `bid(p - k·tick)`), flagging $\ge N_{\text{stack}}$ (default `3`) consecutive imbalanced levels.
- Every footprint bar references the exact source trades/events and records `classification_quality`, `source_coverage`, and `calculation_version`.

### 3.3 Bid/Ask Delta & Cumulative Volume Delta (`L1`+)
- Tracks `buy_volume`, `sell_volume`, `unknown_volume`, `bar_delta`, `session_cvd` (reset at session open `09:15 IST`), configurable `anchored_cvd`, delta ratio, CVD momentum/acceleration, and deterministic price-vs-CVD divergence flags.

### 3.4 Volume Profile & Auction Market Theory (`OHLCV` coarse / `L1`+ exact)
- **Scopes:** Session, Developing Session, Fixed Range, Composite, Previous Session, Weekly, Monthly.
- **Metrics:**
  - **POC:** Price level maximizing volume (deterministic tie-break closest to range midpoint).
  - **Value Area (`VAH`, `VAL`):** Configurable percentage (default `70%`) via standard iterative two-level expansion around POC; handles incomplete profiles deterministically.
  - **HVN / LVN:** Local maxima/minima of Gaussian-smoothed volume profile with prominence & percentile thresholds.
  - **Initial Balance & Value Area Migration:** Session opening range (configurable e.g. first 60m) and multi-session VA shift tracking.
  - **Single-Print / Low-Volume Zones:** Enabled only when tick/trade resolution (`L1`+) supports it.
- On `OHLCV` data, explicitly tag `profile_fidelity = INFERRED_COARSE`.

### 3.5 Large Trades & Clusters (`L1`+; Multi-Level Sweeps `L2`/`L3` or Sequenced `L1`)
- Adaptive thresholds: relative trade size, rolling percentile, time-of-day normalization, trade clusters, transaction intensity, and price impact—never a single fixed contract threshold across all instruments, and never claiming every large print is "institutional."

### 3.6 Absorption & Exhaustion (`L2`/`L3` full; `L1` proxy-only)
- **Absorption (Statistical Definition):** High directional aggressive flow at a price zone with compressed price progress, repeated trading, and (when `L2`/`L3` supports it) evidence of replenishing passive liquidity.
- **Exhaustion (Statistical Definition):** Declining aggressive participation, reduced follow-through, weakening intensity, and failed continuation near key auction levels.
- **Required Event Record:** `event_type`, `detection_timestamp`, `instrument_id`, `price_zone`, `evidence_json`, `threshold_config`, `data_capability_level`, `confidence`, `invalidation_condition`, and subsequent `order_flow_event_outcomes`. These are statistical event definitions, not proof of institutional intent.

### 3.7 Order-Book Analytics & Liquidity Heatmap (`L2` Snapshot vs `L3` Event)
- **Metrics (`L2`+):** Best bid/ask spread, $k$-level Depth Imbalance (`OBI`), bid/ask quantity distribution, depth-weighted mid-price, microprice (when required inputs exist), book slope/pressure, liquidity concentration, stale-book detection, and crossed/invalid-book detection. All derived metrics expose input data coverage and freshness.
- **Order-Count Distribution & True Pulling/Adding (`L3` or order-count-enabled `L2`):** Resting additions, cancellations, queue persistence, and order lifetime require `L3` sequenced events; `L2` snapshots only measure **net depth change between snapshots**.
- **Heatmap Distinction:** Snapshot-derived heatmaps (`L2`) and event-derived heatmaps (`L3`) must be labeled separately; un-sampled depth bands remain `UNOBSERVED`, and `OHLCV`/`L1` feeds disable heatmaps completely.

---

## 4. Order-Flow Acceptance Criteria (Pytest Verification Targets)

1. A known trade dataset produces deterministic footprint bars.
2. `buy_volume + sell_volume + unknown_volume == total_volume` reconciles across all footprint bars and CVD series.
3. CVD resets at session boundaries and anchors deterministically.
4. POC, VAH, and VAL match the documented algorithm (including tie-breaking and incomplete profiles).
5. Tick-size bucketing works consistently across instruments.
6. Stacked imbalance thresholds are configurable.
7. Heatmap snapshots display only observed liquidity and remain disabled on `OHLCV`/`L1`.
8. Book sequence gaps invalidate affected book state until resynchronization.
9. Absorption and exhaustion events are deterministically reproducible from stored `evidence_json`.
10. Provider disconnection and stale/missing feeds emit visible `data_quality_events` warnings and suspend affected event detection.
11. Unsupported features fail closed (`CapabilityError` / HTTP `422`) and render as `UNAVAILABLE`.
