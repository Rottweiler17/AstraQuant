# AstraQuant: Sprint 4 Order-Flow Mathematical Specification

**Date:** 2026-12-16, **revision 3** 2026-12-17 (corrections for independent review rounds 1 and 2, `docs/reviews/SPRINT4_MATH_SPEC_INDEPENDENT_REVIEW_R1.md` and `_R2.md`, findings MS-01 to MS-28; the change log is in §13).
**Status:** **DRAFT for independent re-review (decision D-S3).** No order-flow engine may be implemented until this specification has been independently reviewed and the owner has approved it and authorized Sprint 4. Nothing here is implemented.
**Baseline:** `ORDERFLOW_SPECIFICATION.md` (conditionally accepted, D4). That document is **not changed**. Where this specification clarifies or departs from it, the departure is listed explicitly in §11 as a proposal for owner approval.
**Scope:** slices 4.1 and 4.2 of D-S6: aggressor classification, footprint, imbalances, delta and CVD, volume profile (`EXACT_TICK` and `INFERRED_COARSE`). Large trades, absorption, exhaustion, L2/L3 book analytics and heatmaps are Sprint 5 and out of scope.

---

## 1. Conventions

| Symbol | Meaning |
|---|---|
| $t_i$ | Exchange timestamp of trade $i$, UTC |
| $p_i$ | Trade price as an integer number of minor units (paise for NSE) |
| $q_i$ | Trade quantity in **units** (contracts × the contract's lot size, §4.4) |
| $s_i$ | Aggressor side, one of `BUY`, `SELL`, `UNKNOWN` |
| $m_i$ | Classification method (§3) |
| $\delta$ | Tick size in force, in paise (§4.2) |
| $k$ | Integer price level index on the analysis grid, $p = k\,\delta$ |
| $D(i)$ | Session date of trade $i$: the `exchange_sessions.session_date` whose session contains $t_i$ (not the UTC date) |

Rules that apply everywhere:
1. **Exact arithmetic.** Prices are integers in minor units. Volumes are integers. Parameters $R$, $\alpha$, $U_{\max}$ are parsed from decimal strings into exact rationals (`fractions.Fraction(Decimal(s))`); a float parameter is rejected. Comparisons use cross-multiplication. Ratio outputs (§6, §1 rule 6) are `Decimal` quantized to 6 decimal places with `ROUND_HALF_EVEN` from the exact rational. No float appears in any computation that affects an output (MS-06, MS-10).
2. **Price exactness at the boundary (MS-03).** The domain model and Parquet store hold prices as `float`. The engine converts each price with `Decimal(repr(float(price))) * 100` (the `float()` call matters: under numpy 2.x `repr` of a numpy scalar is not a plain number, MS-24). If the result is not an integer, the trade is flagged `PRICE_NOT_EXACT`, binned per §4.3 step 5 and the result is `DEGRADED`. `int()`, `round()` or float multiplication on prices is forbidden in engines. Domain change DC-5 (§11) proposes exact price fields.
3. **Half-open intervals.** Every time window is $[t_{\text{start}}, t_{\text{end}})$.
4. **Determinism and stable order (MS-11).** Identical inputs and parameters give identical outputs, including ordering. Trades are sorted by the **stable key** $(t_i^{\text{raw}}, \text{source stream id}, \text{record offset})$, where $t_i^{\text{raw}}$ is the exchange's raw time value (for NSE, integer jiffies) and the stream id and record offset identify the record in the source file. Exchange trade numbers, when present, are compared as integers. For synthetic data the generator assigns the stream id and offset. Fields to carry these are part of DC-2.
5. **UNKNOWN is preserved.** Unclassified volume is never reassigned to buy or sell (baseline guardrail 2).
6. **Status.** Every result carries `status ∈ {OK, DEGRADED, UNAVAILABLE}`, a list of reason codes, and for developing scopes a separate flag `developing = true` (not a status; MS-15). `UNAVAILABLE` returns no numbers. `DEGRADED` returns numbers with flags.
7. **Provenance.** Every result carries `capability_tier`, `inference_methods` with each method's volume share, `unknown_share`, `source_coverage`, `calculation_version`, the parameter set, and an input hash: SHA-256 of the canonical serialization of the sorted input records (UTF-8 JSON, keys sorted, no whitespace, integers for prices in minor units and quantities in units, timestamps as integer microseconds since the Unix epoch in UTC, `null` for absent fields) with the raw exchange time, source stream id and record offset included in each record (MS-25), followed by the canonical parameter set.
8. **No contract mixing.** One series uses one instrument (one futures contract, or one option strike, expiry and type). Rolls and composites need a separate versioned rule, out of scope for Sprint 4.

---

## 2. Inputs, capability tier and gates

| Feature | Minimum input | Fails closed when |
|---|---|---|
| Classification | Trade prints; plus one aggressor source (§3) | No trade prints |
| Footprint, imbalance, delta, CVD | Classified trade prints (`L1` or higher) | Only `OHLCV` or BBO (`CapabilityError`, HTTP 422, `UNAVAILABLE`) |
| `EXACT_TICK` volume profile | Trade prints (side not needed) | No trade prints |
| `INFERRED_COARSE` volume profile | `OHLCV` bars | No bars |

**Capability tier of an exchange order log without sequence numbers (MS-12).** A source with complete order and trade logs but no sequence numbers (such as NSE Historical Order & Trade Data) is declared **`L1` trade prints with order-match classification**, not `L3`. It does not enable L3 book reconstruction or any Sprint 5 L3 feature. Baseline guardrail 3 (sequence-gap invalidation) is replaced for this tier by the file-integrity and referential checks in §8.

Gates are checked through `DataCapabilityProfile.require()` and `ProviderEntitlement` before any computation. A source without a verified entitlement for the requested use returns `UNAVAILABLE` (D-S1). Synthetic sources are allowed and are labelled `is_synthetic = true` in every result.

---

## 3. Aggressor classification

### 3.1 Precedence and labelling
For each trade the first applicable rule wins, and the rule used is recorded per trade:

1. `OBSERVED`: the provider supplies a native, exchange-originated aggressor flag **and** the verified capability profile says so. No current or candidate source is known to supply this for NSE F&O.
2. `INFERRED_ORDER_MATCH` (new method, D-S2; owner-approved enum change DC-1): order-level data links the trade to its buy and sell orders (§3.2).
3. Quote rules: a point-in-time BBO is available (§3.3).
4. `INFERRED_TICK_RULE`: trade prints only (§3.4).
5. Otherwise `UNKNOWN`.

A rule that applies but cannot decide yields `UNKNOWN` with a reason; it does **not** fall through to a weaker rule (proposal P2).

**Labelling (MS-15).** Every trade the engine outputs carries a method, including `UNKNOWN` trades: `classification_method` is the rule that was applied, or `NONE` when no rule applied (no aggressor source at all; proposal DC-1); `aggressor_is_inferred = true` for every applied inference method, `false` for `OBSERVED`, and `false` for `NONE` (the side is then always `UNKNOWN`, so nothing is claimed); and `unknown_reason` is set exactly when $s_i = $ `UNKNOWN`. The engine never emits `BUY`/`SELL` without a method, even though the current validator would accept it.

### 3.2 `INFERRED_ORDER_MATCH`
**Data assumed:** an order log (entries, modifications, cancellations with order number and time) and trades carrying the buy and sell order numbers (NSE layout, `SPRINT4_PROVIDER_EVALUATION.md`). No aggressor flag, no sequence number.

**Principle (MS-01, MS-02).** Between events the continuous order book is uncrossed. A trade in continuous trading is therefore caused by an event of one of its two orders at the trade time: an entry, or a modification that makes it marketable. That order is the aggressor. The other order was resting.

**Trigger events (MS-17).** For order $o$ and trade $i$, $o$ has a trigger event if the order log contains, with raw time $e$ such that $t_i^{\text{raw}} - \tau \le e \le t_i^{\text{raw}}$:
- an entry (activity 1) of $o$; or
- a modification (activity 4) of $o$ whose new price is **strictly more aggressive** than its previous price (higher for a buy, lower for a sell) or that turns it into a market order.

Quantity-only modifications and modifications to a less aggressive price are **not** trigger events; they cannot make an order marketable. The tolerance $\tau$ is an integer in **raw exchange-time units** (jiffies for NSE), default 0 (the same raw time), to be verified on a licensed sample before slice 4.5 (open item OM-T). Optional consistency check: the trade price equals the resting order's current limit price; a mismatch sets flag `PRICE_MISMATCH` on the trade.

**Rule.** For trade $i$ with buy order $b$ and sell order $s$, in continuous trading:

| $b$ has a trigger event | $s$ has a trigger event | $s_i$ | Reason |
|---|---|---|---|
| yes | no | `BUY` | |
| no | yes | `SELL` | |
| yes | yes | `UNKNOWN` | `TIE` |
| no | no | `UNKNOWN` | `NO_TRIGGER_EVENT` |

This rule does not depend on assumption A-OM-1 (whether a modification resets time priority): a modification that makes an order marketable is the trigger regardless of priority. Quantity decreases cannot trigger a trade. A triggered stop-loss order has no event at its activation time in the order log, so a stop-triggered trade normally yields `NO_TRIGGER_EVENT` instead of a silently wrong side (MS-02). If the activation does appear as an event in the data, it is used like any other trigger.

**Mandatory `UNKNOWN` cases** (each with a reason code):

| Reason | Condition |
|---|---|
| `AUCTION` | Trade from a call auction or pre-open session (NSE record indicator `PO`), or outside continuous trading per `exchange_sessions`. A call-auction trade has no aggressor. |
| `MISSING_ORDER` | Either order number is not in the order log for that session date, or its entry time is **after** $t_i$ (MS-01: an entry at $t_i$ is valid and is the normal case for an aggressor). |
| `STOP_ORDER` | Full layout only: either order is a stop-loss order whose activation is not identifiable as a trigger event. |
| `SPREAD_ORDER` | Either order is a spread or combination order. |
| `TIE`, `NO_TRIGGER_EVENT` | See the rule table. |
| `SEQUENCE_UNCERTAIN` | The session's order or trade files fail integrity checks (§8). |

**Precedence of reasons:** `AUCTION` > `SEQUENCE_UNCERTAIN` > `MISSING_ORDER` > `SPREAD_ORDER` > `STOP_ORDER` > the rule table.

**Undetectable stop orders.** In layouts without a stop flag (NSE trim files), a stop-triggered trade whose resting counterparty happens to have a trigger event in the window would be given the wrong side. Every order-match result from such a layout is `DEGRADED` with `STOP_ORDERS_UNDETECTABLE` (verifying τ does not remove this case, MS-30). The flag can be lifted only if a licensed sample shows the case cannot occur, recorded as an owner decision.

`confidence` is null for this method (proposal P3); the reason code carries the explanation.

**Known limitations** (shown in the user interface and documentation): coarse timestamp resolution can create `TIE`; the tolerance $\tau$ is unverified (OM-T); disclosed-quantity refills do not cross the book and do not affect the side, but matter for Sprint 5 queue analytics; behaviour after intraday halts is not modelled (§6.4).

### 3.3 Quote rules (MS-09)
The reference quote is the last BBO with timestamp strictly before $t_i$, younger than `max_quote_age` (default 1 s). With bid $b$, ask $a$ and midpoint $m = (b + a)/2$ (exact rational):

| Condition | Side | Method | Reason |
|---|---|---|---|
| No quote, or quote age $\ge$ `max_quote_age` | `UNKNOWN` | `INFERRED_QUOTE_RULE` | `STALE_QUOTE` |
| Bid or ask size 0, or bid or ask missing | `UNKNOWN` | `INFERRED_QUOTE_RULE` | `ONE_SIDED_QUOTE` |
| $b > a$ (crossed) or $b = a$ (locked) | `UNKNOWN` | `INFERRED_QUOTE_RULE` | `CROSSED_BOOK` |
| $p \ge a$ | `BUY` | `INFERRED_QUOTE_RULE` | |
| $p \le b$ | `SELL` | `INFERRED_QUOTE_RULE` | |
| $m < p < a$ | `BUY` | `INFERRED_LEE_READY` | |
| $b < p < m$ | `SELL` | `INFERRED_LEE_READY` | |
| $p = m$ | tick-rule side (§3.4) | `INFERRED_LEE_READY` | `UNKNOWN` with `ZERO_TICK_START` if the tick rule cannot decide |

### 3.4 Tick rule
Compare $p_i$ with the price of the previous trade in the same instrument and session (stable order): up → `BUY`, down → `SELL`, equal → the side of the last non-zero tick in the session. The first trade of a session, or zero ticks with no earlier non-zero tick, → `UNKNOWN` (`ZERO_TICK_START`).

---

## 4. Reference data and price grid

### 4.1 Minor units
All prices in paise (§1 rule 2). Sub-paise tick sizes (for example currency derivatives) need a per-instrument minor unit; out of scope for Sprint 4 (MS-16).

### 4.2 Tick size in force (MS-05)
- **Options and other flat rules:** `tick_size_history` row for venue, symbol and contract type effective on $D(i)$; for options, look up `CE`/`PE` first and fall back to `OPT` (the seeded rows use `OPT`) (MS-22). The per-contract tick in the contract-master snapshot, where present, must equal this value; a mismatch → flag `TICK_MISMATCH` and the `tick_size_history` value is used.
- **Index futures (FUTIDX) with tiered ticks:** the tick is the **monthly determination** already implemented in the repository (`monthly_index_tick_determinations`, `resolve_futures_tick_determination`): fixed for the month from the prior month-end close per the NSE circular. The intraday underlying level is never used.
- Missing rule or determination → `UNAVAILABLE` (`NO_TICK_RULE`). A determination or `tick_size_history` row not marked verified → flag `TICK_UNVERIFIED`.
- The tick in force is assumed constant within a session; the engine checks this and returns `DEGRADED` (`TICK_CHANGED_INTRADAY`) if not.

### 4.3 Analysis grid (MS-04)
1. **Footprint, imbalance, stacks, CVD:** computed per bar on the tick in force for that bar's session, $\delta_b$. Diagonal offset and stack adjacency count **ticks in force**.
2. **Profile grid $\delta_g$ (MS-20):** $\delta_g = \delta$ when one tick is in force in the scope. When several are, $\delta_g = \operatorname{lcm}$ of them; every price is binned with $k = \lfloor p / \delta_g \rfloor$, so a level $k$ is the bin $[k\delta_g, (k+1)\delta_g)$ and reported prices (POC, VAH, VAL) are **lower bin edges**; the result is flagged `TICK_SIZE_CHANGED` and `DEGRADED`, and HVN/LVN are `UNAVAILABLE` (`MIXED_TICK`). Coarse profiles (§7.6) use the same $\delta_g$.
3. **Level:** $k_i = p_i / \delta$ when $p_i \bmod \delta = 0$.
4. **Comparisons across grids** (value-area migration, POC shift) are made in paise, not in levels.
5. **Off-tick:** if $p_i \bmod \delta \ne 0$, the trade is flagged `OFF_TICK` (existing `DataQualityFlag.OFF_TICK`), binned at the nearest level, $k_i = \operatorname{round\_half\_even}(p_i/\delta)$ computed exactly (MS-19), and the result is `DEGRADED`.

### 4.4 Lot size (MS-14)
- **Units of the source (MS-21).** `TickTradeRecord.qty` carries no unit, so the unit is a property of the source: the verified capability profile records `quantity_unit ∈ {LOTS, UNITS}`. A source without it is `UNAVAILABLE` (`QTY_UNIT_UNKNOWN`).
- Quantities in lots are converted with the existing resolver `resolve_contract_lot_size`, called with **both** the expiry cycle and the contract expiry date and as of $D(i)$. Its precedence is used unchanged: a verified contract-master snapshot, then `lot_size_history`, then an unverified snapshot. An unverified result → flag `LOT_SIZE_UNVERIFIED`. No result → `UNAVAILABLE` (`NO_LOT_SIZE`).
- $V_{\min}$ is specified in lots and converted per trade date. If the lot size changes within the scope, $V_{\min}$ in units uses the lot size of each bar's session date, and the result is flagged `LOT_SIZE_CHANGED`.

---

## 5. Footprint

### 5.1 Bars (MS-10)
Time bars of length $\Delta$ (1, 3, 5, 15, 30, 60 minutes) aligned to the session's `regular_start_utc` from `exchange_sessions`, not to clock minutes and not to a 09:15 constant. The last bar ends at `regular_end_utc` and may be shorter (`PARTIAL_BAR`). Bars never span two sessions.

**Every bar in the requested window is emitted, including bars with no trades.** An empty bar has zero volumes, delta 0, no levels, and `high = low = null`.

For bar $b$ and level $k$: $A_b(k)$ (buy-aggressor volume, "ask volume"), $B_b(k)$ (sell-aggressor, "bid volume"), $U_b(k)$ (unknown), $\text{delta}_b(k) = A_b(k) - B_b(k)$. Only levels with at least one trade are listed.

**Reconciliation identity (exact):** $\sum_k \big(A_b(k) + B_b(k) + U_b(k)\big) = \sum_{i \in b} q_i$.

### 5.2 Diagonal imbalance
Parameters: $R$ (default 3, rational), $V_{\min}$ (required, in lots, §4.4), diagonal offset $d = 1$ tick in force.

- **Buy imbalance at $k$** if $A_b(k) \ge V_{\min}$ and $A_b(k) \ge R \cdot B_b(k-d)$.
- **Sell imbalance at $k$** if $B_b(k) \ge V_{\min}$ and $B_b(k) \ge R \cdot A_b(k+d)$.
- Cross-multiplication with $R = r_n/r_d$. A missing opposite level counts as 0.
- `UNKNOWN` volume is not used in the test. Per level, the output carries the opposite level's unknown volume so a reader can see when the test relied on a level with large unknown volume (MS-16). If the bar's unknown share exceeds $U_{\max}$ (default 0.20), its imbalance flags carry `HIGH_UNKNOWN_SHARE`.

### 5.3 Stacked imbalance
A maximal run of at least $N_{\text{stack}}$ (default 3) consecutive tick-in-force levels that all have a same-direction imbalance. A level with no trades breaks a run. Output: direction, $k_{\text{low}}$, $k_{\text{high}}$, run length.

### 5.4 Worked example
Tick in force 5 paise (₹0.05), levels 100–104, $R = 3$, $V_{\min} = 20$ units, $N_{\text{stack}} = 3$, one bar.

| $k$ | $B(k)$ (sell) | $A(k)$ (buy) | Buy test $A(k)$ vs $3 B(k-1)$ | Sell test $B(k)$ vs $3 A(k+1)$ |
|---|---|---|---|---|
| 104 | 30 | 10 | 10 < 20 (fails $V_{\min}$) | 30 ≥ 3·0 → **sell imbalance** |
| 103 | 15 | 60 | 60 ≥ 3·10 = 30 → **buy** | 15 < 20 |
| 102 | 10 | 45 | 45 ≥ 3·8 = 24 → **buy** | 10 < 20 |
| 101 | 8 | 40 | 40 ≥ 3·12 = 36 → **buy** | 8 < 20 |
| 100 | 12 | 5 | 5 < 20 | 12 < 20 |

Result: one stacked buy imbalance $[101, 103]$ (length 3); a single sell imbalance at 104. Bar delta $= 160 - 75 = 85$. (Confirmed by the independent reviewer.)

---

## 6. Delta and CVD

### 6.1 Bar delta and ratios
$D_b = \sum_k \text{delta}_b(k)$. Also emitted: $\sum A_b$, $\sum B_b$, $\sum U_b$, and the delta ratio $D_b / (\sum A_b + \sum B_b)$ as a 6-decimal `Decimal` (§1 rule 1); null when the denominator is 0.

### 6.2 Session CVD
$\text{CVD}_b = \sum_{b' \le b,\ b' \in \text{session}} D_{b'}$, starting at 0 at `regular_start_utc`. A cumulative unknown series $\text{CU}_b$ is emitted alongside.
- **No session (MS-13):** a date with no `exchange_sessions` row, a row whose `session_type` is not one of the trading session types already recognised by contract discovery (for example `HOLIDAY`), or a row with null `regular_start_utc` or `regular_end_utc` → `UNAVAILABLE` (`NO_SESSION`) for that date.
- Pre-open and auction trades are excluded from bars and CVD (they are `UNKNOWN` in any case).

### 6.3 Anchored CVD
For anchor $a$: $\text{CVD}^{(a)}_b = \sum_{b' : \text{start}(b') \ge a,\ b' \le b} D_{b'}$. The anchor is rounded up to the next bar start. With `span_sessions = false` (default) the anchor must lie in the requested session; an anchor in an earlier session is rejected with 422 (MS-13). With `span_sessions = true`, the series continues across sessions and each boundary is flagged `SESSION_BOUNDARY`.

### 6.4 Gaps and integrity (MS-12)
- **Gap source (MS-23):** a `data_quality_events` row for the instrument (or its source stream) with severity `WARN`, `ERROR` or `CRITICAL` whose interval overlaps the bar (a row with no `affected_range` is treated as the instant of its event time and overlaps the bar containing it); rows are counted whatever their `recovery_status`, because recovery does not restore the missing data for the past window, or a session-level integrity failure (§8). Such a bar is flagged `GAP`, and every later CVD value in the series carries `CVD_AFTER_GAP`; the result is `DEGRADED`.
- **Integrity failure of a session's files** (checksum, size, missing stream, or referential miss rate above threshold, §8) makes **all** volume outputs for that session (footprint, delta, CVD, exact profile) `DEGRADED` with `SEQUENCE_UNCERTAIN`, not only classification. A missing stream (trades file absent) makes them `UNAVAILABLE` (`INCOMPLETE_SOURCE`).
- **Intraday halts** are not modelled in `exchange_sessions`. Until they are, a halt must be recorded as a `data_quality_events` row so it is treated as a gap.

### 6.5 Divergence flag (statistical, deterministic)
Look-back $L$ bars (default 20). At bar $b$, with $H_b$ the highest trade price in the bar:
- bearish if $H_b > \max_{b-L \le j < b} H_j$ and $\text{CVD}_b < \max_{b-L \le j < b} \text{CVD}_j$;
- bullish symmetrically with lows and minima.
It is null unless the $L$ prior bars are in the same session (or anchored span) and none of them, nor $b$, is empty or flagged `GAP` or `HIGH_UNKNOWN_SHARE`. It is labelled a statistical flag, not a trading signal.

---

## 7. Volume profile

### 7.1 Construction
$V(k) = \sum q_i$ over trades in the scope at level $k$, side ignored. Scopes: session, developing session (as of $t$: trades with $t_i < t$; `developing = true`), fixed range, previous session, weekly, monthly. Continuous-trading trades only; pre-open and auction trades are excluded (MS-13). The profile covers every level from $k_{\min}$ to $k_{\max}$ of the traded range, including zero-volume levels. `profile_fidelity = EXACT_TICK`.

### 7.2 Point of control (POC)
$k^* = \arg\max_k V(k)$. Ties: the level closest to the range midpoint $(k_{\min} + k_{\max})/2$; if two tied levels are equally close, the **lower** level (P4).

### 7.3 Value area (two-level expansion)
Target $T = \lceil \alpha \cdot \sum_k V(k) \rceil$, $\alpha$ default 0.70 (exact rational).
1. Start with $[k_{lo}, k_{hi}] = [k^*, k^*]$, $S = V(k^*)$.
2. While $S < T$ and the range is not exhausted: $U$ = sum of $V$ at the next up to two levels above $k_{hi}$ inside the range; $D$ likewise below $k_{lo}$. If only one side has levels left, take it. If $U > D$ extend up; if $D > U$ extend down; if $U = D$ extend both (P4). Add the taken volume to $S$.
3. VAH $= k_{hi}\,\delta_g$, VAL $= k_{lo}\,\delta_g$ (in paise). Both levels of a pair are added together, so $S$ may exceed $T$.
4. Total volume 0 → VA `UNAVAILABLE` (`NO_TRADES`). The algorithm handles one- and two-level profiles without a special rule (MS-16).

**Worked example.** Levels 1–10 with $V$ = 5, 10, 20, 40, 60, 55, 30, 15, 10, 5. Total 250, $T = 175$. POC = level 5 (60). Step 1: up {6, 7} = 85 vs down {4, 3} = 60 → up, $S = 145$. Step 2: up {8, 9} = 25 vs down {4, 3} = 60 → down, $S = 205 \ge 175$. Value area = levels 3 to 7. (Confirmed by the independent reviewer.)

### 7.4 HVN and LVN (MS-06, MS-07)
**Smoothing with integer weights.** $\sigma$ is a whole number of ticks in force (default 2). The kernel is the versioned integer table `GAUSS_V1`: $w_j = \operatorname{round\_half\_even}\big(10^6 \exp(-j^2 / (2\sigma^2))\big)$ for $|j| \le 3\sigma$, **precomputed once, stored as integers in the code, and covered by a test that pins the table** to the values below (computed with 50-digit decimal arithmetic; they do not depend on the platform's `exp()`, MS-26). Runtime never calls `exp()`.

| $\sigma$ | $w_0, w_1, \dots, w_{3\sigma}$ (symmetric: $w_{-j} = w_j$) |
|---|---|
| 1 | 1000000, 606531, 135335, 11109 |
| 2 | 1000000, 882497, 606531, 324652, 135335, 43937, 11109 |
| 3 | 1000000, 945959, 800737, 606531, 411112, 249352, 135335, 65729, 28566, 11109 |
| 4 | 1000000, 969233, 882497, 754840, 606531, 457833, 324652, 216265, 135335, 79560, 43937, 22794, 11109 |
| 5 | 1000000, 980199, 923116, 835270, 726149, 606531, 486752, 375311, 278037, 197899, 135335, 88922, 56135, 34047, 19841, 11109 |
| 6 | 1000000, 986207, 945959, 882497, 800737, 706648, 606531, 506336, 411112, 324652, 249352, 186270, 135335, 95634, 65729, 43937, 28566, 18063, 11109 |
| 7 | 1000000, 989848, 960005, 912254, 849366, 774837, 692569, 606531, 520450, 437565, 360448, 290924, 230066, 178264, 135335, 100669, 73370, 52393, 36658, 25130, 16880, 11109 |
| 8 | 1000000, 992218, 969233, 932102, 882497, 822578, 754840, 681941, 606531, 531096, 457833, 388558, 324652, 267052, 216265, 172422, 135335, 104579, 79560, 59587, 43937, 31895, 22794, 16038, 11109 |
| 9 | 1000000, 993846, 975611, 945959, 905955, 856997, 800737, 738991, 673638, 606531, 539408, 473827, 411112, 352322, 298234, 249352, 205924, 167973, 135335, 107701, 84658, 65729, 50406, 38180, 28566, 21110, 15408, 11109 |
| 10 | 1000000, 995012, 980199, 955997, 923116, 882497, 835270, 782705, 726149, 666977, 606531, 546074, 486752, 429557, 375311, 324652, 278037, 235746, 197899, 164474, 135335, 110251, 88922, 71005, 56135, 43937, 34047, 26121, 19841, 14921, 11109 |
 The smoothed value is the exact rational
$$\tilde V(k) = \frac{\sum_{j} w_j V(k+j)}{\sum_{j} w_j},$$
with both sums over the $j$ for which $k+j$ is inside the range (edge renormalization).

**Peaks and troughs.**
- A *plateau* is a maximal run of consecutive levels with equal $\tilde V$. A plateau is a local maximum if both neighbouring levels (where they exist) have strictly lower $\tilde V$; its representative level is the lowest level of the plateau. Local minima are defined the same way with strictly higher neighbours.
- Range endpoints can be HVNs (a plateau at the edge with a lower inner neighbour). Endpoints are never LVNs.
- **Prominence of a peak (MS-18)** at height $h$ (plateau taken as one level): walk left from the plateau until a level with $\tilde V > h$ or the range edge; $m_L$ is the minimum of $\tilde V$ over the levels passed, **excluding** the stopping level. Same to the right for $m_R$. A walk that passes no level (the plateau touches the edge) is **ignored**. If no walk meets a higher level (the peak is a global maximum), prominence $= h - \min \tilde V$ over the range; otherwise prominence $= h - \max$ of the $m$ values of the walks that are not ignored. **Prominence of a trough** is the same computation on $-\tilde V$.
- **Percentiles** are taken over all levels in $[k_{\min}, k_{\max}]$, zero-volume levels included, by the nearest-rank method on the exact rationals: $P_p$ is the $\lceil p \cdot N \rceil$-th smallest of the $N$ values.
- **HVN:** local maximum with prominence $\ge \rho \cdot \max \tilde V$ ($\rho$ default 0.10) and $\tilde V \ge P_{70}$. **LVN:** local minimum with prominence $\ge \rho \cdot \max \tilde V$ and $\tilde V \le P_{30}$.
- Fewer than 10 levels → HVN/LVN `UNAVAILABLE` (`THIN_PROFILE`). Mixed tick sizes → `UNAVAILABLE` (`MIXED_TICK`, §4.3).
- **Worked example (HVN values verified in round 2; LVN value corrected and verified in round 3).** $\sigma = 1$, levels 0–11, $V$ = 0, 10, 40, 80, 40, 10, 0, 10, 60, 90, 30, 0. Smoothed $\tilde V$ ≈ 7.0551, 19.2974, 40.1277, 52.3670, 39.9942, 18.9758, 10.9949, 24.2235, 49.8111, 58.4972, 39.3383, 17.7085 (level 6 exactly 551053/50119). $P_{70}$ = 40.1277 (9th of 12), $P_{30}$ = 18.9758 (4th), $\rho \max \tilde V$ = 5.8497. HVN at level 3 (prominence 52.3670 − 10.9949 = 41.3721) and level 9 (global maximum: 58.4972 − 7.0551 = 51.4421); LVN at level 6 (on $-\tilde V$ the left walk stops at level 0, whose $\tilde V$ = 7.0551 < 10.9949; prominence 52.3670 − 10.9949 = 41.3721; corrected in round 3, MS-29). This example is a slice 4.2 test fixture.

### 7.5 Initial balance and value-area migration (MS-13)
- Initial balance: highest and lowest continuous-trading trade price in $[\text{regular\_start}, \text{regular\_start} + IB)$, default $IB$ = 60 minutes. If the session is shorter than $IB$ (for example a special one-hour session), IB is the whole session and is flagged `SHORT_SESSION`. Before the IB period is complete, a developing IB is returned with `developing = true`.
- Value-area migration between consecutive sessions: `HIGHER` if VAL$_n$ > VAH$_{n-1}$; `LOWER` if VAH$_n$ < VAL$_{n-1}$; otherwise `OVERLAPPING`. The POC shift is reported in paise (§4.3 rule 4).

### 7.6 Coarse profile from OHLCV (`INFERRED_COARSE`; MS-08)
- **Bar label:** an OHLCV bar's `ts_exchange_utc` is the bar's **start**, and the bar covers $[\text{start}, \text{start} + \text{interval})$. The provider adapter must normalize to this convention; a source whose convention is unknown is `UNAVAILABLE` for coarse profiles (`BAR_LABEL_UNKNOWN`).
- **Inclusion:** a bar is included only if its whole interval lies inside the scope; for developing scopes, only bars whose end ≤ $t$. Bars straddling a scope boundary are excluded and counted in `source_coverage` with flag `STRADDLING_BAR_EXCLUDED`.
- **Volume units:** bar volume converted to units with the contract-specific lot size (§4.4) when the source reports lots.
- **Allocation:** with $L$, $H$ snapped outward to the grid $\delta_g$ ($k_L = \lfloor L/\delta_g \rfloor$ and $k_H = \lfloor H/\delta_g \rfloor$, consistent with the floor-bin convention of §4.3, so an off-grid price falls in the bin that contains it; flag `BAR_SNAPPED` if either was off-grid, MS-31) and $n = k_H - k_L + 1$, each level gets $\lfloor v/n \rfloor$; the remainder $r$ goes one unit each to the $r$ levels nearest $(O + C)/2$ (exact rational, O and C used as given even if off-grid), ties to the lower level. Bars with $v = 0$ add nothing and do not extend $[k_{\min}, k_{\max}]$.
- Every metric carries `profile_fidelity = INFERRED_COARSE`; HVN/LVN flagged `COARSE`; single prints and low-volume zones are not available (baseline §3.4).

---

## 8. Source integrity (exchange order logs)
Per session date and source:
1. Every expected stream for orders and trades is present; each file's MD5 and size match its trigger file.
2. Referential check: the share of trades whose buy or sell order is not found (`MISSING_ORDER`) is at most $M_{\max}$ (default 0.001, proposal; to be calibrated on a sample).
3. Raw times are non-decreasing within each stream.
Failure of 1 or 2 → `SEQUENCE_UNCERTAIN` for all volume outputs of that session (§6.4); a missing trades stream → `INCOMPLETE_SOURCE` and `UNAVAILABLE`. Failure of 3 → flag `TIME_NOT_MONOTONIC` and `DEGRADED`.

---

## 9. Statuses and reason codes (summary)

| Code | Effect |
|---|---|
| `NO_TRADES`, `NO_SESSION`, `NO_TICK_RULE`, `NO_LOT_SIZE`, `QTY_UNIT_UNKNOWN`, `NOT_ENTITLED`, `CAPABILITY`, `INCOMPLETE_SOURCE`, `BAR_LABEL_UNKNOWN`, `MIXED_TICK` (HVN/LVN), `THIN_PROFILE` (HVN/LVN) | `UNAVAILABLE` |
| `OFF_TICK`, `PRICE_NOT_EXACT`, `GAP`, `SEQUENCE_UNCERTAIN`, `CVD_AFTER_GAP`, `HIGH_UNKNOWN_SHARE` (whole result above $U_{\max}$), `TICK_SIZE_CHANGED`, `TICK_CHANGED_INTRADAY`, `TIME_NOT_MONOTONIC`, `STOP_ORDERS_UNDETECTABLE` | `DEGRADED` |
| `PARTIAL_BAR`, `SHORT_SESSION`, `SESSION_BOUNDARY`, `LOT_SIZE_CHANGED`, `TICK_UNVERIFIED`, `TICK_MISMATCH`, `LOT_SIZE_UNVERIFIED`, `STRADDLING_BAR_EXCLUDED`, `BAR_SNAPPED`, `PRICE_MISMATCH` (per trade), `COARSE` | Informational flag |
| Anchor in an earlier session with `span_sessions = false`; mixed contracts; naive or future times; parameters out of range | HTTP 422 (request rejected) |
| Method `NONE` | No aggressor source applied; side `UNKNOWN` |
| Per-trade `unknown_reason`: `AUCTION`, `MISSING_ORDER`, `STOP_ORDER`, `SPREAD_ORDER`, `TIE`, `NO_TRIGGER_EVENT`, `SEQUENCE_UNCERTAIN`, `STALE_QUOTE`, `ONE_SIDED_QUOTE`, `CROSSED_BOOK`, `ZERO_TICK_START` | Trade side `UNKNOWN` |

---

## 10. Parameters (defaults, all recorded in the output)

| Parameter | Default | Range |
|---|---|---|
| Bar length $\Delta$ | 5 min | 1, 3, 5, 15, 30, 60 min |
| $R$ | 3 | rational ≥ 1 |
| $V_{\min}$ | none (required) | integer ≥ 1 lot |
| $N_{\text{stack}}$ | 3 | integer ≥ 2 |
| $U_{\max}$ | 0.20 | 0–1 |
| VA $\alpha$ | 0.70 | 0.5–0.95 |
| HVN/LVN $\sigma$ (ticks), $\rho$ | 2, 0.10 | $\sigma \in \{1,…,10\}$ |
| IB minutes | 60 | 15–120 |
| Divergence $L$ | 20 bars | 5–200 |
| `max_quote_age` | 1 s | |
| Order-match tolerance $\tau$ | 0 (same raw time) | to be verified (OM-T) |
| $M_{\max}$ (missing-order share) | 0.001 | proposal |

## 10a. Point-in-time and leakage rules
- Tick size, lot size and sessions are read as of each trade's session date $D(i)$.
- Developing results at $t$ use only trades with $t_i < t$ and OHLCV bars ending at or before $t$.
- Order-match uses only order events at or before $t_i$.
- Quote rules use only quotes strictly before $t_i$.

---

## 11. Proposed clarifications and departures from `ORDERFLOW_SPECIFICATION.md` (owner decisions)

| ID | Baseline text | Proposal | Why |
|---|---|---|---|
| P1 | §3.1 lists `OBSERVED` for "L3 match events establish passive vs. aggressive order timestamps" | Order-match inference uses `INFERRED_ORDER_MATCH`, never `OBSERVED` (DC-1). | D-S2. |
| P2 | Quote rule falls back to Lee-Ready tick rule | Order-match does not fall back when it cannot decide. | No silent method mixing. |
| P3 | `confidence` field on trades | Null for `INFERRED_ORDER_MATCH`. | No calibrated probability. |
| P4 | POC "closest to midpoint"; VA "standard two-level expansion" | Second POC tie → lower level; VA pair tie → both sides. | Undefined in the baseline. |
| P5 | §2.2 quantities in units | Lots converted with the contract-specific lot size as of the session date. | NSE reports lots. |
| P6 | §3.3 CVD reset at 09:15 IST | Sessions from `exchange_sessions`. | Reconciliation C5. |
| P7 | §2.2 pre-open excluded from bars | Pre-open and auction trades always `UNKNOWN`; excluded from bars, CVD and profiles. | No aggressor in a call auction. |
| P8 | Tick size "resolved dynamically" | Flat rules by date; FUTIDX by the existing monthly determination; imbalances in the tick in force; profiles across tick changes on the lcm grid. | MS-04, MS-05. |
| P9 | §1 "four tiers"; L3 assumes sequence IDs | An order log without sequence numbers is tier `L1` with order-match classification. | MS-12. |

**Domain contract changes (owner approval; `backend/app/domain/` is protected):**

| ID | Change |
|---|---|
| DC-1 | Add `INFERRED_ORDER_MATCH` and `NONE` to `AggressorInferenceMethod`. |
| DC-2 | Trade lineage fields: `buy_order_id`, `sell_order_id`, `unknown_reason`, raw exchange time, source stream id, record offset. |
| DC-3 | Ordering key for sources without sequence numbers (`L3OrderEventRecord.sequence_number` is required ≥ 1). |
| DC-4 | Spread orders with price 0: allow in L3 records or exclude at ingestion. |
| DC-5 | Exact prices: `Decimal` or integer minor-unit price fields for trades, BBO and L3 records and in Parquet (MS-03). Until approved, the boundary conversion in §1 rule 2 applies. |

## 12. Open items
| ID | Item | When |
|---|---|---|
| OM-T | Order-match tolerance $\tau$ and whether entry times equal trade times in NSE files | Licensed sample, before slice 4.5 |
| A-OM-1 | NSE priority on modification: no longer needed for classification (§3.2); still relevant to Sprint 5 queue analytics | Sprint 5 |
| DR-1 | Jiffies epoch timezone | Licensed sample |
| $M_{\max}$ | Missing-order threshold calibration | Licensed sample |

**Out of scope for 4.1–4.2 (MS-28):** CVD momentum and acceleration (baseline §3.3) are deferred to Sprint 5, where they will be defined with the event detectors.

Resolved from revision 1 (per the reviewer's recommendations): $V_{\min}$ absolute and required, in lots; divergence kept in 4.1 with the null rules in §6.5; $\sigma$ fixed in ticks in force.

## 13. Change log
| Revision | Changes |
|---|---|
| 1 (2026-12-16) | Initial draft. |
| 2 (2026-12-17) | MS-01 entry at trade time valid; MS-02 trigger-event rule replaces priority-time comparison; MS-03 exact price boundary and DC-5; MS-04 tick-in-force imbalances and lcm profile grid; MS-05 FUTIDX monthly determination; MS-06/07 integer kernel and full HVN/LVN algorithm; MS-08 OHLCV bar label and inclusion; MS-09 quote decision table; MS-10 empty bars and ratio precision; MS-11 stable key and canonical hash; MS-12 tier declaration, gap source, integrity scope; MS-13 sessions, auctions, IB, anchors, halts; MS-14 contract-specific lot size and session date; MS-15 labelling and `developing` flag; MS-16 minor items. |
| 3 (2026-12-17) | Round-2 findings: MS-17 trigger events limited to entries and more-aggressive modifications, τ in raw units, reason precedence, `STOP_ORDERS_UNDETECTABLE` restored as DEGRADED; MS-18 prominence with empty walks; MS-19 one rounding rule and bin convention; MS-20 δ_g defined; MS-21 lot resolver and quantity unit; MS-22 option tick fallback; MS-23 gap intervals; MS-24 `float()` before `repr`; MS-25 raw keys in the hash; MS-26 GAUSS_V1 printed; MS-27 reason-code table; MS-28 CVD momentum deferred; MS-15 `NONE` in DC-1. Round-3 diff check: MS-29 LVN example value, MS-30 stop flag kept for all layouts without a stop indicator, MS-31 coarse high snapped with floor. |
