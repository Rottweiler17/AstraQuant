# Sprint 4 Order-Flow Mathematical Specification: Independent Review, Round 2 (D-S3)

> **Provenance.** Run 2026-12-17 (IST) on revision 2 by a read-only reviewer subagent (quant-reviewer and market-data-reviewer roles) in the implementer's session (not fully independent, KNOWN_RISKS G-1). It re-checked MS-01..MS-16, re-verified the worked examples, ran scripts on the new definitions (trigger-event scenarios, price exactness over every 0.05 grid price to ₹200,000, lcm binning, the integer Gaussian table against 50-digit arithmetic, HVN/LVN examples, coarse allocation over 20,000 random bars) and compared the text with the code. NSE rules and layouts were not verified. Condensed record; statuses and corrections as reported.

## 1. Status of round-1 findings
VERIFIED: MS-01, MS-03, MS-04 (minor residuals), MS-05, MS-06, MS-08, MS-09, MS-10, MS-11 (minor residual), MS-12, MS-13. PARTIAL: MS-02 (→ MS-17), MS-07 (→ MS-18), MS-14 (→ MS-21), MS-15 (`NONE` attribution), MS-16 (→ MS-20). Worked examples §5.4 and §7.3 confirmed again.

## 2. New findings
| ID | Severity | Finding | Required correction |
|---|---|---|---|
| MS-17 | MODERATE | Any modification counted as a trigger; a stop-triggered buy against a resting sell that reduced quantity at the trade time is classified SELL (wrong); `STOP_ORDERS_UNDETECTABLE` dropped; τ unit undefined; reason precedence undefined. | Only entries and strictly more aggressive (or to-market) modifications trigger; restore the DEGRADED flag for trim layouts; τ in raw units; reason precedence; optional price consistency check. |
| MS-18 | MODERATE | Prominence of an edge peak undefined (empty walk). | Ignore empty walks; exclude the stopping level; write nearest-rank as ⌈pN⌉-th smallest. |
| MS-19 | MINOR | Off-tick rounding formula contradicts "half-even"; lcm bins floor prices. | One rule; document bin convention. |
| MS-20 | MINOR | δ_g undefined for single-tick profiles; coarse allocation grid. | δ_g = δ; coarse uses the lcm rule. |
| MS-21 | MINOR | Lot-size text vs `resolve_contract_lot_size` precedence and arguments; quantity unit unknown. | Reference the resolver; both arguments; `LOT_SIZE_UNVERIFIED`; source quantity unit. |
| MS-22 | MINOR | Option ticks seeded as `OPT`; unverified rows; snapshot tick. | CE/PE → OPT fallback; flag unverified rows; snapshot tick rule. |
| MS-23 | MINOR | DQ events with null range; recovery status. | Define both. |
| MS-24 | MINOR | numpy 2.x `repr` breaks `Decimal(repr(x))`. | `Decimal(repr(float(x)))`. |
| MS-25 | MINOR | Hash uses microseconds, ordering uses raw time. | Raw keys in the hash. |
| MS-26 | MINOR | GAUSS_V1 not printed. | Print σ = 1..10. |
| MS-27 | MINOR | Reason-code table incomplete. | Add snapping flag, 422 cases, `NONE`. |
| MS-28 | MINOR | CVD momentum/acceleration neither defined nor deferred. | Define or defer. |

## 3. Verified HVN/LVN example (σ = 1)
V = 0, 10, 40, 80, 40, 10, 0, 10, 60, 90, 30, 0 → HVN at levels 3 (prominence 41.3721) and 9 (51.4421), LVN at level 6 (47.5023). Level 6 smoothed value 551053/50119 checked by hand.

## 4. Recommendation
**CONDITIONAL APPROVAL** as the basis for slices 4.1–4.2: (a) before 4.1 code fix MS-17, MS-19, MS-21, MS-24, MS-27 and the MS-15 `NONE` attribution (a revision 3 checked against the diff is sufficient); (b) before 4.2 code fix MS-18, MS-20, MS-22, MS-23, MS-26; (c) MS-25, MS-28 recommended; (d) owner decides P1–P9 and DC-1..DC-5; OM-T, τ and A-OM-1 stay UNVERIFIED until a licensed sample, and order-match results on trim-layout data carry the stop-order flag.

## 5. Owner decision
- Decision: PENDING
