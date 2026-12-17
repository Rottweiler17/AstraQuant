# Sprint 4 Order-Flow Mathematical Specification: Independent Review, Round 1 (D-S3)

> **Provenance.** Run 2026-12-17 (IST) by a read-only reviewer subagent in the quant-reviewer and market-data-reviewer roles, in the build container, on a copy of the repository. It read the specification, the baseline `ORDERFLOW_SPECIFICATION.md`, the Sprint 4 companion documents, ADR-008 (draft), the decision register, the review checklist and the relevant domain, model, contract-master and storage code. It ran a verification script for the worked examples. It did not verify any NSE rule or file layout and ran no product tests (no implementation exists). This record condenses its report; findings, severities and corrections are kept as reported. The reviewer runs in the implementer's session, so it is not fully independent (KNOWN_RISKS G-1).

## 1. Worked examples
- §5.4 footprint: every number confirmed (buy imbalances 101–103 → stack [101, 103]; sell imbalance 104; ΣA 160, ΣB 75, delta 85).
- §7.3 value area: every number confirmed (T = 175; up 85 vs 60; down 60 vs 25; S = 205; VAL 3, VAH 7).
- Extra checks: POC second tie → lower level; VA zero-pair tie deterministic; coarse allocation sums exact over 10,000 random bars.

## 2. Findings

| ID | Severity | Section | Finding | Required correction |
|---|---|---|---|---|
| MS-01 | MAJOR | §3.2 | `MISSING_ORDER` fires when the entry is "not before" the trade, but an aggressive order's entry is normally at the trade time, so most aggressors would become `UNKNOWN`. | `MISSING_ORDER` only when entry > trade time or absent; fixture with entry = trade time; verify timing on a sample. |
| MS-02 | MAJOR | §3.2 | A triggered stop order keeps its old entry time and is silently classified passive (wrong side) in the trim layout. | Trigger-event consistency check (the aggressor has an event at the trade time within a verified tolerance; else `UNKNOWN` `NO_TRIGGER_EVENT`/`TIE`); until then `STOP_ORDERS_UNDETECTABLE` is DEGRADED. |
| MS-03 | MAJOR | §1, §4 vs domain | Domain and Parquet prices are `float`; naive paise conversion loses a paise (`int(4.35*100)` = 434). Not listed in DC-1..DC-4. | DC-5: exact conversion `Decimal(repr(price))`×100 with an exactness check; never `int()`/`round()` on floats; tests with 4.35 and 1.15. |
| MS-04 | MAJOR | §4.3, §5, §7 | A gcd grid across a tick change makes every level "imbalanced", prevents stacks and distorts VA/HVN/LVN, flagged only as informational. | Imbalance and stacks in the tick in force; profile across a tick change binned on the coarsest tick (lcm) with a flag, or VA/HVN/LVN DEGRADED; σ in ticks. |
| MS-05 | MAJOR | §4.2, P8 | The spec selects FUTIDX tick tiers by "underlying level band"; the repository fixes the tick monthly from the prior month-end close (`monthly_index_tick_determinations`, `resolve_futures_tick_determination`). Intraday level would be wrong and risks lookahead. | Name the monthly determination; missing → `NO_TICK_RULE`; unverified → flagged. |
| MS-06 | MODERATE | §7.4 | Rounding floats to 1e-9 is impossible at large volumes; `exp()` differs across libm. | Versioned integer weight table; exact rational comparisons. |
| MS-07 | MODERATE | §7.4 | HVN/LVN definition incomplete (plateaus, prominence algorithm, endpoints, percentile population, non-integer σ). | Exact algorithm and a worked example. |
| MS-08 | MODERATE | §7.6, §10 | OHLCV bar timestamp convention undefined (lookahead risk); off-grid O/C, units, straddling bars undefined. | Bar label defined; include a bar only if its end ≤ t; exclude and flag straddling bars. |
| MS-09 | MODERATE | §3.3 | Quote/Lee-Ready decision table incomplete (inside-spread trades, labelling, crossed/locked/zero-size BBO). | Complete decision table with reason codes. |
| MS-10 | MODERATE | §5, §6 | Empty bars and ratio outputs (type, precision) undefined. | Emit empty bars; ratios as exact rationals or Decimal at a stated precision. |
| MS-11 | MODERATE | §1 | Sort key "input row number" unstable; trade-number type; canonical serialization for the input hash undefined. | Stable key (jiffies, stream id, record offset); canonical serialization rules. |
| MS-12 | MODERATE | §2, §3.2, §6, §8 | Integrity failure degrades only classification; capability tier for NSE data undefined; `GAP` source undefined. | Integrity failure degrades or blocks all volume outputs; declare the tier; define the gap rule. |
| MS-13 | MODERATE | §6, §7 | Auction trades in profiles, holiday rows, IB on short sessions, anchored CVD across sessions, halts undefined. | Define each. |
| MS-14 | MODERATE | §1, §10, P5 | Lot size is contract-specific; "trade date" should be the session date, not the UTC date; V_min in lots ambiguous across lot changes. | Contract-specific resolution; session date; V_min rule. |
| MS-15 | MINOR | Domain | Method/flags for `UNKNOWN` undefined; validator accepts BUY/SELL with no method; `DEVELOPING` not a status. | Define. |
| MS-16 | MINOR | §5.2, §7 | Smaller gaps (opposite-level unknown, parsing rationals, redundant thin-profile rule, migration compare in paise, sub-paise ticks). | Define or note. |

## 3. §12 open questions (reviewer's recommendations)
1. A-OM-1: reformulate classification around the trigger event at the trade time (largely insensitive to A-OM-1); keep `ALWAYS` plus the flag; validate on a sample.
2. V_min: absolute and required, in lots, converted contract-specifically.
3. Divergence: keep in 4.1; null when the look-back contains a gap, high unknown share or empty bar.
4. σ: fixed, in ticks in force.

## 4. Recommendation
**CONDITIONAL APPROVAL** as the basis for slices 4.1–4.2, on conditions: (a) MS-01..MS-05 corrected in a revision and re-verified by the reviewer before any engine code; (b) MS-09..MS-12, MS-14 resolved before 4.1 and MS-06..MS-08, MS-13 before 4.2; (c) owner decides P1–P8 and new DC-5; (d) A-OM-1 and entry/trade timing stay flagged UNVERIFIED until a sample is checked (slice 4.5).

## 5. Owner decision
- Decision: PENDING
