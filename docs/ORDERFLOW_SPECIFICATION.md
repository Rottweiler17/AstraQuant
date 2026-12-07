# AstraQuant — Order-Flow Specification

**Status:** Draft (Sprint 0 — Awaiting Review & Approval)  
**Primary Initial Market:** NSE Index Futures & Options (`NIFTY`, `BANKNIFTY`)  
**Core Mandate:** Strictly separate **Observed** market microstructure signals from **Inferred** approximations. Never fabricate unsupported metrics.

---

## 1. Data Fidelity Tiers & Capability Gating

Every order-flow computation in AstraQuant takes an explicit `DataFidelityTier` and outputs provenance metadata alongside its numeric result.

| Fidelity Tier | Typical Source | Trade Prints | Aggressor Side | Resting Depth | Supported Order-Flow Features |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`L3_MBO`** | Exchange TBT / MBO historical dumps (e.g., NSE TBT) | Full individual fills + seq IDs | **Observed** (order arrival/match side) | **Observed** (individual order add/mod/cancel) | All features at `FULL_OBSERVED` fidelity |
| **`L2_MBP`** | Authorized L2 market-by-price feed + tick trades | Individual or sub-second trades | **Observed** (if flagged) or **Inferred** (quote/tick rule) | **Observed** (top $N$ price levels, e.g. 5 or 20 levels) | Footprint, Delta/CVD, Volume Profile, L2 OBI/Slope, Heatmap (within $N$ levels), Absorption (depth-backed if cadence $\le$ 500ms) |
| **`L1_TRADE`** | Tick trade + BBO quotes (no depth book) | Individual or batched trades | **Inferred** (Lee-Ready / Quote / Tick rule) | BBO only (Level 1) | Volume Profile, Inferred Footprint/Delta/CVD (flagged `is_inferred=True`), Large Trade prints; **Heatmap & L2 OBI disabled** |
| **`OHLCV_1S` / `OHLCV_1M`** | Standard bar archives / retail broker history | None (aggregated bars) | Unavailable | Unavailable | Bar-approximated Volume Profile (`INFERRED_COARSE`); **Footprint, Delta, CVD, Absorption, Exhaustion, Large Trades, L2 Analytics, Heatmap disabled** |

### Global Rule on Broker Feeds
Retail broker APIs frequently throttle WebSocket depth snapshots (e.g., 1-second snapshots of top 5 levels) and omit historical trade prints or historical L2 depth entirely. Where a source only provides throttled snapshots or aggregated bars, AstraQuant automatically restricts the UI and research engine to the verified tier.

---

## 2. Indian Index Derivatives Microstructure Context (NSE NFO)

Order-flow calculations for `NIFTY` and `BANKNIFTY` must respect exchange-specific mechanics:
- **Tick Size:** Standard ₹0.05 (configurable per instrument and date via `InstrumentMaster`).
- **Lot Size:** Quantity is measured in **units/shares** internally and normalized by historical contract **lot size** (which NSE periodically revises) when computing contract counts and large-trade thresholds.
- **Trading Sessions (IST / `Asia/Kolkata`):**
  - Pre-open / Call Auction: 09:00–09:08 (excluded from continuous order-flow bars unless explicitly requested for auction studies).
  - Continuous Trading: 09:15–15:30.
  - Closing Session / Settlement computation window (15:00–15:30 VWAP effects on expiry days).
- **Contract Rollover:** Continuous futures order-flow charts must explicitly specify roll methodology (front-month unadjusted vs. ratio/back-adjusted price with raw unadjusted volume/delta) and reset or tag CVD across roll boundaries.

---

## 3. Component Specifications

### 3.1 Aggressor Side Classification (Foundation for Footprint, Delta, CVD)
1. **Observed (`OBSERVED`):** Used when the data feed explicitly provides buyer/seller-initiated side or reconstructs exact match events from L3 MBO order IDs (`buyer_order_id` timestamp vs `seller_order_id` timestamp).
2. **Inferred (`INFERRED_QUOTE_RULE` / `INFERRED_LEE_READY` / `INFERRED_TICK_RULE`):**
   - *Quote Rule (requires synchronized BBO):* Trade price $\ge$ Best Ask $\implies$ Buy-initiated (`+1`); Trade price $\le$ Best Bid $\implies$ Sell-initiated (`-1`); midpoint trades fall back to Tick Rule.
   - *Tick Rule (fallback when BBO unavailable):* Uptick ($\Delta P > 0$) $\implies$ Buy; Downtick ($\Delta P < 0$) $\implies$ Sell; zero-tick inherits last non-zero tick direction.
   - **Mandatory Flag:** Output records carry `aggressor_is_inferred = True` and `aggressor_method`.

### 3.2 Footprint Bars
- **Definition:** A 2D matrix per time/volume/tick bar partitioning volume by discrete price level $p$ (or configurable tick-aggregation step $k \times \text{tick\_size}$) into `bid_volume(p)` (sell-aggressor fills hitting bids) and `ask_volume(p)` (buy-aggressor fills lifting offers).
- **Derived Metrics per Level:**
  - `level_total_volume(p) = bid_volume(p) + ask_volume(p)`
  - `level_delta(p) = ask_volume(p) - bid_volume(p)`
  - **Diagonal Imbalance:** Compares `ask_volume(p)` against `bid_volume(p - k·tick)` (and `bid_volume(p)` against `ask_volume(p + k·tick)`). Flagged when ratio $\ge R_{\text{imb}}$ (default `3.0`) and minimum volume threshold $V_{\min}$ is met.
  - **Stacked Imbalance:** $\ge N_{\text{stack}}$ (default `3`) consecutive price levels exhibiting same-direction diagonal imbalance.
- **Minimum Tier:** `L1_TRADE` (with inferred warning) or `L2_MBP`/`L3_MBO`.

### 3.3 Bid/Ask Delta & Cumulative Volume Delta (CVD)
- **Bar Delta:** $\Delta_t = \sum_p (\text{ask\_volume}_t(p) - \text{bid\_volume}_t(p))$.
- **Cumulative Volume Delta:** $\text{CVD}_t = \text{CVD}_{t-1} + \Delta_t$, with explicit session reset policy (`DAILY_SESSION_RESET` default at 09:15 IST, or `CONTINUOUS_CONTRACT`).
- **Delta Ratio / Normalized Delta:** $\Delta_t / V_t \in [-1, 1]$.
- **CVD Divergence Flags:** Deterministic comparison of local price swing highs/lows vs. CVD swing highs/lows over a lookback window $W$.
- **Minimum Tier:** `L1_TRADE` (flagged inferred if aggressor is classified by heuristic).

### 3.4 Volume Profile (POC, VAH, VAL, HVN, LVN)
- **Histogram Construction:** Aggregates volume across price bins $p_i$ over a defined scope (session, composite $N$-day, swing, or fixed bar range).
  - *Exact:* Summed from tick trades (`L1_TRADE`+).
  - *Coarse Approximation (`OHLCV_1S` / `OHLCV_1M`):* Uniform or triangular distribution across $[L, H]$ of each bar—explicitly tagged `profile_fidelity = INFERRED_COARSE`.
- **Point of Control (POC):** $p_{\text{POC}} = \arg\max_{p_i} V(p_i)$ (tie-broken by proximity to profile midpoint).
- **Value Area (VAH / VAL):** Standard 70% Value Area expansion algorithm:
  1. Start with $S = \{p_{\text{POC}}\}$, cumulative volume $V_S = V(p_{\text{POC}})$.
  2. Iteratively compare the combined volume of the next two price levels above the current upper bound vs. the next two price levels below the current lower bound; add whichever side has greater volume (or single level at boundary).
  3. Stop when $V_S \ge 0.70 \times V_{\text{total}}$.
  4. $\text{VAL} = \min(S)$, $\text{VAH} = \max(S)$.
- **High Volume Nodes (HVN) & Low Volume Nodes (LVN):**
  - Smooth $V(p)$ using a Gaussian kernel (bandwidth parameterized in ticks) to suppress tick noise.
  - **HVN:** Local maxima of smoothed volume exceeding prominence & percentile thresholds (e.g., $\ge 75\text{th}$ percentile).
  - **LVN:** Local minima between HVNs falling below threshold (e.g., $\le 25\text{th}$ percentile).

### 3.5 Large Trades & Sweep Detection
- **Large Trade Print:** Individual trade (or same-millisecond, same-aggressor, same-exchange-timestamp split fill if sequence IDs exist) where `quantity >= max(abs_threshold, rolling_percentile_threshold)`.
- **Sweep Detection (Multi-Level Aggressive Execution):**
  - Requires `L2_MBP` (high cadence) or `L3_MBO` or trade prints with exchange sequence IDs.
  - Triggered when consecutive same-side fills occur within $\Delta t \le \tau_{\text{sweep}}$ (e.g., $\le 50\text{ms}$) across $\ge 2$ distinct price levels.
  - **Disabled** on aggregated bar data or throttled snapshot feeds lacking individual print timestamps/sequence IDs.

### 3.6 Absorption Detection
- **Microstructure Concept:** Aggressive market orders hit a price zone heavily, yet price fails to advance/break through because passive limit orders absorb the flow and reload.
- **Deterministic Criteria (Tier `L2_MBP` / `L3_MBO` — `FULL_OBSERVED`):**
  1. High directional aggressive volume at boundary price zone $[p_0, p_0 \pm \delta]$ exceeding rolling $z$-score threshold ($z_{\text{vol}} \ge 2.0$).
  2. Compressed price displacement relative to volume: $|\Delta P| / V_{\text{aggr}}$ below threshold.
  3. L2 resting size at opposing side remains stable or increases (limit order replenishment/iceberg signature) during the aggressive burst.
- **Degraded Mode (`L1_TRADE` — `INFERRED_PRICE_VOLUME_PROXY`):**
  - Uses Criteria 1 and 2 plus subsequent bar rejection/reversal without claiming L2 limit replenishment was observed. Clearly labeled `absorption_mode = PROXY_NO_DEPTH`.

### 3.7 Exhaustion Detection
- **Microstructure Concept:** Aggressive participation dries up at a price extreme after a directional move, leaving late buyers/sellers trapped with weak follow-through.
- **Deterministic Criteria:**
  1. Price tests a local swing extreme or Value Area / session high-low.
  2. Aggressive volume & delta velocity decline sharply compared to prior impulse bars (e.g., $\Delta_t$ flips sign or $\text{volume\_at\_extreme} \ll \text{mean\_impulse\_volume}$).
  3. If `L2_MBP`+ is available: opposing spread widens or supporting depth thins out prior to reversal.
- **Minimum Tier:** `L1_TRADE` (degraded without L2 depth) or `L2_MBP`+.

### 3.8 Order-Book Analytics (`L2_MBP` / `L3_MBO` Only)
- **Order Book Imbalance (OBI):**
  $$\text{OBI}_k = \frac{\sum_{i=1}^{k} V_{\text{bid}, i} - \sum_{i=1}^{k} V_{\text{ask}, i}}{\sum_{i=1}^{k} V_{\text{bid}, i} + \sum_{i=1}^{k} V_{\text{ask}, i}} \in [-1, 1]$$
  Computed across top $k \in \{1, 5, 10, 20\}$ levels (bounded by actual observed depth levels).
- **Weighted Microprice:**
  $$P_{\text{micro}} = \frac{P_{\text{bid},1} V_{\text{ask},1} + P_{\text{ask},1} V_{\text{bid},1}}{V_{\text{bid},1} + V_{\text{ask},1}}$$
- **Book Slope / Depth Elasticity:** Linear regression slope of cumulative resting size vs. distance in ticks from mid-price.
- **Resting Wall Persistence & Cancellation Rate:** Tracks stability of large resting orders across snapshots; true cancel vs. fill attribution requires `L3_MBO` (flagged as `NET_DEPTH_CHANGE_ONLY` on `L2_MBP`).

### 3.9 Liquidity Heatmap (`L2_MBP` / `L3_MBO` Only)
- **Definition:** A 2D time $\times$ price raster storing observed resting bid/ask quantities $Q(t, p)$ from sequential L2 snapshots.
- **Strict Constraints:**
  - **NEVER** synthesized or extrapolated from OHLCV or trade-only data.
  - Displays only the observed price depth window (e.g., top 5 or top 20 levels from mid-price); out-of-band price levels must be marked `UNOBSERVED` rather than zero-filled.
  - Records snapshot cadence (`snapshot_interval_ms`) so researchers know whether transient spoofing/cancel events between snapshots may be missed.
