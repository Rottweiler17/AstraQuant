# AstraQuant: Sprint 4 Order-Flow Mathematical Specification

**Date:** 2026-12-16
**Status:** **DRAFT for independent review (decision D-S3).** No order-flow engine may be implemented until this specification has been independently reviewed and the owner has approved it and authorized Sprint 4. Nothing here is implemented.
**Baseline:** `ORDERFLOW_SPECIFICATION.md` (conditionally accepted, D4). That document is **not changed**. Where this specification clarifies or departs from it, the departure is listed explicitly in §11 as a proposal for owner approval.
**Scope:** slices 4.1 and 4.2 of D-S6: aggressor classification, footprint, imbalances, delta and CVD, volume profile (`EXACT_TICK` and `INFERRED_COARSE`). Large trades, absorption, exhaustion, L2/L3 book analytics and heatmaps are Sprint 5 and out of scope.

---

## 1. Conventions

| Symbol | Meaning |
|---|---|
| $t_i$ | Exchange timestamp of trade $i$, UTC, microsecond resolution or better |
| $P_i$ | Trade price as an exact decimal (never binary floating point inside engines) |
| $q_i$ | Trade quantity in **units** (contracts × lot size as of the trade date, from `lot_size_history`) |
| $s_i$ | Aggressor side, one of `BUY`, `SELL`, `UNKNOWN` |
| $m_i$ | Classification method (§3) |
| $\delta$ | Tick size in force for the instrument at $t_i$ (from `tick_size_history`) |
| $k$ | Integer price level index, $P = k\,\delta_g$ on the grid $\delta_g$ (§4) |

Rules that apply everywhere:
1. **Exact arithmetic.** Prices are handled as integers in the smallest price unit (paise for NSE) or as `Decimal`. Volumes are integers. No float appears in a binning, sum or comparison. Ratios (imbalance) are evaluated by cross-multiplication, never by division (§5.2).
2. **Half-open intervals.** Every time window is $[t_{\text{start}}, t_{\text{end}})$.
3. **Determinism.** Identical inputs and parameters give bit-identical outputs, including ordering. Inputs are sorted by $(t_i, \text{trade key})$ where the trade key is the exchange trade number if present, otherwise (buy order number, sell order number, input row number).
4. **UNKNOWN is preserved.** Unclassified volume is never reassigned to buy or sell (baseline guardrail 2).
5. **Status.** Every result carries `status ∈ {OK, DEGRADED, UNAVAILABLE}` plus the reasons. `UNAVAILABLE` returns no numbers. `DEGRADED` returns numbers with flags.
6. **Provenance.** Every result carries `capability_tier`, `inference_methods` (with the volume share of each), `unknown_share`, `source_coverage`, `calculation_version`, the parameter set, and a SHA-256 hash of the canonical input.
7. **No contract mixing.** One series uses one instrument (one futures contract, or one option strike, expiry and type). Rolls and composites need a separate versioned rule, which is out of scope for Sprint 4.

---

## 2. Inputs and capability gates

| Feature | Minimum input | Fails closed when |
|---|---|---|
| Classification | Trade prints; plus one aggressor source (§3) | No trade prints |
| Footprint, imbalance, delta, CVD | Classified trade prints (`L1` or higher) | Only `OHLCV` or BBO (`CapabilityError`, HTTP 422, `UNAVAILABLE`) |
| `EXACT_TICK` volume profile | Trade prints (side not needed) | No trade prints |
| `INFERRED_COARSE` volume profile | `OHLCV` bars | No bars |

Gates are checked through the existing `DataCapabilityProfile.require()` and `ProviderEntitlement` checks before any computation. A source without a verified entitlement for the requested use returns `UNAVAILABLE` (D-S1). Synthetic sources are allowed and are labelled `is_synthetic = true` in every result.

---

## 3. Aggressor classification

### 3.1 Precedence
For each trade the first applicable rule wins, and the rule used is recorded per trade:

1. `OBSERVED`: the provider supplies a native, exchange-originated aggressor flag **and** the provider's verified capability profile says so. No current or candidate source is known to supply this for NSE F&O.
2. `INFERRED_ORDER_MATCH` (new method, D-S2; **requires an owner-approved enum change**, §11 item P1): order-level data links the trade to its buy and sell orders (§3.2).
3. `INFERRED_QUOTE_RULE` / `INFERRED_LEE_READY`: a point-in-time BBO is available (baseline §3.1).
4. `INFERRED_TICK_RULE`: trade prints only (baseline §3.1).
5. Otherwise `UNKNOWN`.

A rule that applies but cannot decide yields `UNKNOWN` with a reason. It does **not** fall through to a weaker rule. Rationale: falling through would mix methods silently within one trade's lineage. The owner may choose otherwise (§11, P2).

### 3.2 `INFERRED_ORDER_MATCH`
**Data assumed:** an order log (entries, modifications, cancellations with order number and time) and trades carrying the buy and sell order numbers, as in the NSE Historical Order & Trade Data FAO layout (see `SPRINT4_PROVIDER_EVALUATION.md`). That layout has no aggressor flag and no sequence number.

**Principle:** in continuous trading, a trade occurs when an incoming order meets a resting order. The incoming (aggressive) order is the one whose current **priority time** is later.

**Priority time.** For order $o$ and trade time $t$, $\pi(o, t)$ is the time of the latest event of $o$ before or at $t$ that establishes time priority:
- the entry (activity 1) always establishes priority;
- a modification (activity 4) establishes new priority when it changes the price or increases the quantity; a quantity decrease keeps the earlier priority. **This exchange priority rule is an assumption (A-OM-1) that must be verified against NSE rules before slice 4.5.** Until verified, the parameter `modification_resets_priority` defaults to `ALWAYS` (every modification resets priority), and the result is flagged `ASSUMED_PRIORITY_RULE`.

**Rule.** For a trade $i$ with buy order $b$ and sell order $s$:
$$
s_i =
\begin{cases}
\text{BUY} & \text{if } \pi(b, t_i) > \pi(s, t_i)\\
\text{SELL} & \text{if } \pi(s, t_i) > \pi(b, t_i)\\
\text{UNKNOWN (reason TIE)} & \text{if equal}
\end{cases}
$$

**Mandatory `UNKNOWN` cases** (each with a reason code):

| Reason | Condition |
|---|---|
| `AUCTION` | Trade from a call auction or pre-open session (NSE record indicator `PO`), or any trade outside continuous trading per `exchange_sessions`. A call-auction trade has no aggressor. |
| `MISSING_ORDER` | Either order number is not found in the order log for that day, or its entry is not before the trade. |
| `STOP_ORDER` | Either order is a stop-loss order (full layout: On Stop flag / trigger price). Its activation time is not in the data. In the trim layout this cannot be detected; the result is flagged `STOP_ORDERS_UNDETECTABLE`. |
| `SPREAD_ORDER` | Either order is a spread or combination order. Leg priority is not reconstructable. |
| `TIE` | Equal priority times (same timestamp unit). |
| `SEQUENCE_UNCERTAIN` | The day's order or trade files fail integrity checks (MD5/size from the trigger file), or are incomplete. The whole day becomes `UNKNOWN` and the result `DEGRADED`. |

**Labelling.** `aggressor_is_inferred = true`, `classification_method = INFERRED_ORDER_MATCH`, never `OBSERVED` (D-S2). `confidence` is **not** a calibrated probability for this method. Proposal: leave it null and use the reason code (§11, P3).

**Known limitations** (to be shown in the user interface and documentation):
- Timestamp resolution ties make some trades `UNKNOWN`.
- An order that rests and later becomes aggressive after a modification is classified by its latest priority event, which depends on assumption A-OM-1.
- Iceberg (disclosed quantity) orders: whether refills reset priority is not visible. They are treated by the general rule and flagged in full-layout data (`DISCLOSED_QTY`).
- Market orders and IOC orders are aggressive by nature; this is consistent with the rule and needs no special case.

### 3.3 Quote and tick rules
Unchanged from the baseline (§3.1): quote rule at or beyond the BBO; Lee-Ready tick fallback at the midpoint; tick rule with zero ticks inheriting the previous non-zero tick within the same session; first trade of a session `UNKNOWN`. The quote used is the last BBO with timestamp strictly before the trade (no lookahead). Quotes older than `max_quote_age` (default 1 s) are stale and give `UNKNOWN` (reason `STALE_QUOTE`).

---

## 4. Price grid and tick binning

1. Convert each price to integer minor units (paise): $p_i = P_i \times 100$, exact.
2. Tick size $\delta(t_i)$ in paise from `tick_size_history`, chosen by venue, symbol, contract type, effective date, and (for tiered futures) the underlying level band. Missing row → result `UNAVAILABLE` (`NO_TICK_RULE`).
3. **Grid.** For a window, $\delta_g = \gcd$ of the tick sizes in force within the window. Usually a single tick size applies and $\delta_g = \delta$. If it changes inside the window, the result is flagged `TICK_SIZE_CHANGED` (not degraded).
4. **Level.** $k_i = p_i / \delta_g$ when $p_i \bmod \delta_g = 0$.
5. **Off-tick.** If $p_i \bmod \delta(t_i) \ne 0$, the trade is flagged `OFF_TICK` (existing `DataQualityFlag.OFF_TICK`), binned at $k_i = \operatorname{round\_half\_even}(p_i / \delta_g)$, and the result is `DEGRADED`. Off-tick trades are counted in `source_coverage`.

The baseline's `round(price / tick_size)` is realized exactly by step 5; on-grid prices need no rounding.

---

## 5. Footprint

### 5.1 Bars
Time bars of length $\Delta$ (1, 3, 5, 15, 30, 60 minutes) aligned to the session's `regular_start_utc` from `exchange_sessions`, not to clock minutes and not to a 09:15 constant. The last bar of a session ends at `regular_end_utc` and may be shorter; it is flagged `PARTIAL_BAR`. Bars never span two sessions.

For bar $b$ and level $k$:
- $A_b(k) = \sum q_i$ over trades in $b$ at level $k$ with $s_i = \text{BUY}$ (traded at the ask: "ask volume");
- $B_b(k) = \sum q_i$ with $s_i = \text{SELL}$ ("bid volume");
- $U_b(k) = \sum q_i$ with $s_i = \text{UNKNOWN}$;
- $\text{delta}_b(k) = A_b(k) - B_b(k)$.

**Reconciliation identity (must hold exactly):** $\sum_k \big(A_b(k) + B_b(k) + U_b(k)\big) = \sum_{i \in b} q_i$.

Only levels with at least one trade are emitted. Zero-volume levels between traded levels are implied.

### 5.2 Diagonal imbalance
Parameters: ratio $R$ (default 3, a rational number), minimum volume $V_{\min}$ (default 0 is rejected; must be set per instrument, proposal: 1 lot × lot size), diagonal offset $d = 1$ level.

- **Buy imbalance at $k$** if $A_b(k) \ge V_{\min}$ and $A_b(k) \ge R \cdot B_b(k-d)$.
- **Sell imbalance at $k$** if $B_b(k) \ge V_{\min}$ and $B_b(k) \ge R \cdot A_b(k+d)$.
- Comparison by cross-multiplication: with $R = r_n / r_d$, test $r_d \cdot A_b(k) \ge r_n \cdot B_b(k-d)$.
- A missing opposite level counts as 0, so a level with no opposite volume is imbalanced once it meets $V_{\min}$.
- `UNKNOWN` volume is not used in the test. If the bar's unknown share $\sum U_b / \sum q > U_{\max}$ (default 0.20), imbalance flags for that bar carry `HIGH_UNKNOWN_SHARE`.

### 5.3 Stacked imbalance
A stacked buy (sell) imbalance is a maximal run of at least $N_{\text{stack}}$ (default 3) **consecutive grid levels** that all have a buy (sell) imbalance. A level with no trades breaks a run. Output: direction, $k_{\text{low}}$, $k_{\text{high}}$, run length.

### 5.4 Worked example
Grid $\delta_g$ = 5 paise (₹0.05), levels 100–104, $R = 3$, $V_{\min} = 20$, $N_{\text{stack}} = 3$, one bar.

| $k$ | $B(k)$ (sell) | $A(k)$ (buy) | Buy test $A(k)$ vs $3 B(k-1)$ | Sell test $B(k)$ vs $3 A(k+1)$ |
|---|---|---|---|---|
| 104 | 30 | 10 | 10 < 20 (fails $V_{\min}$) | 30 ≥ 3·0 → **sell imbalance** |
| 103 | 15 | 60 | 60 ≥ 3·10 = 30 → **buy** | 15 < 20 |
| 102 | 10 | 45 | 45 ≥ 3·8 = 24 → **buy** | 10 < 20 |
| 101 | 8 | 40 | 40 ≥ 3·12 = 36 → **buy** | 8 < 20 |
| 100 | 12 | 5 | 5 < 20 | 12 < 20 |

Result: buy imbalances at 101, 102, 103 form one stacked buy imbalance $[101, 103]$, length 3. Sell imbalance at 104 (single). Bar delta $= 160 - 75 = 85$.

---

## 6. Delta and CVD

- **Bar delta:** $D_b = \sum_k \text{delta}_b(k)$. Also emitted: $\sum A_b$, $\sum B_b$, $\sum U_b$, delta ratio $D_b / (\sum A_b + \sum B_b)$ (null when the denominator is 0).
- **Session CVD:** $\text{CVD}_b = \sum_{b' \le b,\ b' \in \text{session}} D_{b'}$, starting at 0 at the session's `regular_start_utc`. A cumulative unknown series $\text{CU}_b$ is emitted alongside. Missing `exchange_sessions` row for the date → `UNAVAILABLE` (`NO_SESSION`). Pre-open and auction trades are excluded from continuous bars and from CVD (they are `UNKNOWN` in any case, §3.2).
- **Anchored CVD:** for an anchor time $a$ chosen by the user, $\text{CVD}^{(a)}_b = \sum_{b' : \text{start}(b') \ge a,\ b' \le b} D_{b'}$. The anchor is rounded **up** to the next bar start. Anchors may span sessions only when explicitly requested (`span_sessions = true`); then each session boundary is flagged.
- **Data gaps.** A bar inside a window with a data-quality gap is flagged `GAP`, and every later CVD value in the same series carries `CVD_AFTER_GAP`. The series is not silently continued as if complete.
- **Divergence flag (statistical, deterministic).** Look-back $L$ bars (default 20). At bar $b$, with $H_b$ the bar's high trade price:
  - bearish if $H_b > \max_{b-L \le j < b} H_j$ and $\text{CVD}_b < \max_{b-L \le j < b} \text{CVD}_j$;
  - bullish symmetrically with lows and minima.
  It needs $L$ complete prior bars in the same session (or anchored span); otherwise null. It is labelled a statistical flag, not a trading signal.

---

## 7. Volume profile

### 7.1 Construction
$V(k) = \sum q_i$ over trades in the scope at level $k$, side ignored. Scopes: session, developing session (as of time $t$, trades with $t_i < t$ only), fixed range, previous session, weekly, monthly. Composite scopes across contracts are out of scope (§1 rule 7). The profile covers every level from $k_{\min}$ to $k_{\max}$ of the traded range, including zero-volume levels. `profile_fidelity = EXACT_TICK`.

### 7.2 Point of control (POC)
$k^* = \arg\max_k V(k)$. Ties: the level closest to the range midpoint $(k_{\min} + k_{\max})/2$; if two tied levels are equally close, the **lower** level (proposed tie-break; the baseline does not define the second tie, §11 P4).

### 7.3 Value area (two-level expansion)
Target $T = \lceil \alpha \cdot \sum_k V(k) \rceil$ with $\alpha$ = 0.70 by default (rational, exact arithmetic).
1. Start with $[k_{lo}, k_{hi}] = [k^*, k^*]$ and $S = V(k^*)$.
2. While $S < T$ and the range is not exhausted:
   - $U$ = sum of $V$ at the next **up to two** levels above $k_{hi}$ that are inside $[k_{\min}, k_{\max}]$; $D$ likewise below $k_{lo}$.
   - If only one side has levels left, take that side.
   - If $U > D$, extend up by those levels; if $D > U$, extend down.
   - If $U = D$, extend **both** sides (proposed tie-break, §11 P4).
   - Add the taken volume to $S$.
3. VAH $= k_{hi}\,\delta_g$, VAL $= k_{lo}\,\delta_g$. Both levels of a pair are always added together, so $S$ may exceed $T$.
4. Incomplete profile (fewer than 3 levels, or total volume 0): `UNAVAILABLE` for VA when volume is 0; with 1–2 levels VA is the whole range and flagged `THIN_PROFILE`.

**Worked example.** Levels 1–10 with $V$ = 5, 10, 20, 40, 60, 55, 30, 15, 10, 5. Total 250, $T = 175$. POC = level 5 (60).
- Step 1: up {6, 7} = 85 vs down {4, 3} = 60 → up; $S = 145$.
- Step 2: up {8, 9} = 25 vs down {4, 3} = 60 → down; $S = 205 \ge 175$, stop.
- Value area = levels 3 to 7: VAL = level 3, VAH = level 7.

### 7.4 HVN and LVN
- Smooth with a Gaussian kernel over levels: $\tilde V(k) = \sum_j w_j V(k+j) / \sum_j w_j$ over $j \in [-3\sigma, 3\sigma]$ restricted to the range (edge renormalization), $\sigma$ default 2 levels.
- HVN: strict local maximum of $\tilde V$ (plateaus: the lowest level of the plateau) with topographic prominence $\ge \rho \cdot \max \tilde V$ ($\rho$ default 0.10) and $\tilde V(k) \ge$ the 70th percentile of $\tilde V$.
- LVN: strict local minimum with prominence $\ge \rho \cdot \max \tilde V$ and $\tilde V(k) \le$ the 30th percentile. Range endpoints are never LVNs.
- Percentiles use the nearest-rank method. Smoothing weights are computed in floating point; this is the only float step and the results are rounded to 1e-9 before comparison, which keeps the output deterministic across platforms. Fewer than 10 levels → HVN/LVN `UNAVAILABLE` (`THIN_PROFILE`).

### 7.5 Initial balance and value-area migration
- Initial balance: high and low trade price during the first $IB$ minutes (default 60) after `regular_start_utc`. Not available until that period is complete (developing scope shows it as `DEVELOPING`).
- Value-area migration between consecutive sessions $n-1$ and $n$: `HIGHER` if VAL$_n$ > VAH$_{n-1}$; `LOWER` if VAH$_n$ < VAL$_{n-1}$; otherwise `OVERLAPPING`, with the POC shift in ticks reported.

### 7.6 Coarse profile from OHLCV (`INFERRED_COARSE`)
For a bar with integer volume $v$, low $L$ and high $H$ on the grid ($k_L, k_H$), $n = k_H - k_L + 1$:
- Each level gets $\lfloor v / n \rfloor$.
- The remainder $r = v - n \lfloor v/n \rfloor$ is given one unit each to the $r$ levels nearest the bar's $(O + C)/2$, ties to the lower level.
- Sum is exact ($= v$). Bars with $v = 0$ add nothing. Bars with off-grid $L$ or $H$ are snapped outward (floor for $L$, ceiling for $H$) and flagged.
- Every metric from a coarse profile carries `profile_fidelity = INFERRED_COARSE`. HVN/LVN on coarse profiles are flagged `COARSE`. Single prints and low-volume zones are not available on coarse profiles (baseline §3.4).

---

## 8. Statuses and reason codes (summary)

| Code | Effect |
|---|---|
| `NO_TRADES`, `NO_SESSION`, `NO_TICK_RULE`, `NO_LOT_SIZE`, `NOT_ENTITLED`, `CAPABILITY` | `UNAVAILABLE` |
| `OFF_TICK`, `GAP`, `SEQUENCE_UNCERTAIN`, `CVD_AFTER_GAP`, `HIGH_UNKNOWN_SHARE` (above $U_{\max}$ for the whole result) | `DEGRADED` |
| `TICK_SIZE_CHANGED`, `PARTIAL_BAR`, `THIN_PROFILE`, `ASSUMED_PRIORITY_RULE`, `STOP_ORDERS_UNDETECTABLE`, `COARSE` | Informational flag |

---

## 9. Parameters (defaults, all recorded in the output)

| Parameter | Default | Range |
|---|---|---|
| Bar length $\Delta$ | 5 min | 1, 3, 5, 15, 30, 60 min |
| $R$ | 3 | rational, ≥ 1 |
| $V_{\min}$ | none (required) | integer ≥ 1 unit |
| $N_{\text{stack}}$ | 3 | integer ≥ 2 |
| $U_{\max}$ | 0.20 | 0–1 |
| VA $\alpha$ | 0.70 | 0.5–0.95 |
| HVN/LVN $\sigma$, $\rho$ | 2 levels, 0.10 | |
| IB minutes | 60 | 15–120 |
| Divergence $L$ | 20 bars | 5–200 |
| `max_quote_age` | 1 s | |
| `modification_resets_priority` | `ALWAYS` | `ALWAYS`, `PRICE_OR_QTY_INCREASE` (after A-OM-1 is verified) |

---

## 10. Point-in-time and leakage rules
- Tick size, lot size and sessions are read as of each trade's date (effective-dated tables).
- Developing results at time $t$ use only data with timestamp $< t$.
- Order-match classification uses only order events at or before the trade time.
- Quote-rule classification uses only quotes strictly before the trade.

---

## 11. Proposed clarifications and departures from `ORDERFLOW_SPECIFICATION.md` (owner decisions)

| ID | Baseline text | Proposal | Why |
|---|---|---|---|
| P1 | §3.1 lists `OBSERVED` for "L3 match events establish passive vs. aggressive order timestamps" | Order-match inference uses a new method `INFERRED_ORDER_MATCH`, never `OBSERVED`. Requires adding a value to `AggressorInferenceMethod` (domain contract change, slice 4.1). | D-S2 already decided the label; the baseline sentence conflicts with it and is not edited. |
| P2 | Quote rule falls back to Lee-Ready tick rule | Order-match does not fall back to weaker rules when it cannot decide (`UNKNOWN` with reason). | Avoids silent method mixing. |
| P3 | `confidence` field on trades | Null for `INFERRED_ORDER_MATCH`; reason codes instead. | No calibrated probability exists. |
| P4 | POC "closest to midpoint"; VA "standard two-level expansion" | Second POC tie → lower level; VA pair tie → extend both sides. | The baseline leaves these undefined. |
| P5 | §2.2 "Quantities are stored in units/shares" | NSE files report lots; conversion uses `lot_size_history` as of the trade date; missing → `UNAVAILABLE`. | Consistent with the baseline; makes the source explicit. |
| P6 | §3.3 CVD "reset at session open 09:15 IST"; §2.2 session times | Session boundaries come from `exchange_sessions` (reconciliation C5). | Sessions change (special sessions, holidays). |
| P7 | §2.2 pre-open "excluded from continuous order-flow bars" | Pre-open and auction trades are always `UNKNOWN` side; excluded from bars and CVD. | Call auctions have no aggressor. |
| P8 | Tick size "resolved dynamically" | Tiered tick sizes by underlying level; window grid = gcd of ticks in force. | `tick_size_history` already models tiers. |

## 12. Open questions for the independent reviewer
1. Is A-OM-1 (priority on modification) correct for NSE F&O, including disclosed-quantity refills?
2. Should `V_{\min}` be a share of bar volume instead of an absolute threshold?
3. Is the CVD divergence definition useful enough to keep in 4.1, or should it move to Sprint 5 with swing-pivot logic?
4. Should HVN/LVN use a fixed $\sigma$ in ticks or one scaled to the profile's range?
