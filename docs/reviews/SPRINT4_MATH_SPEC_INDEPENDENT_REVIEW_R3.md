# Sprint 4 Order-Flow Mathematical Specification: Review Round 3 (diff check of revision 3)

> **Provenance.** Run 2026-12-17 (IST) by the same read-only reviewer role in the implementer's session (not fully independent, KNOWN_RISKS G-1), checking revision 3 against the round-2 findings as round 2 recommended. Scripts recomputed the trigger-event scenario, the printed GAUSS_V1 table (50-digit decimal, all rows match) and the prominence rule on two examples. NSE rules and layouts not verified. Condensed record.

## Status
MS-15 (`NONE`), MS-17, MS-18 (rule), MS-19, MS-20, MS-21, MS-22, MS-23, MS-24, MS-25, MS-26, MS-27, MS-28: **VERIFIED**. The stop-triggered-buy scenario now gives `UNKNOWN` / `NO_TRIGGER_EVENT` (was wrongly `SELL` in revision 2).

## New findings (all MINOR; corrected by the implementer afterwards, not re-checked by the reviewer)
| ID | Finding | Correction applied |
|---|---|---|
| MS-29 | §7.4 LVN example prominence stated as 47.5023; under the spec's own rule it is 41.3721 (round 2 printed the same wrong value). Classification unchanged. | Text corrected to 41.3721 with the walk explained. |
| MS-30 | Stop-order flag tied to verifying τ, which does not remove the case. | Flag kept for every layout without a stop indicator; lifting it needs a sample and an owner decision. |
| MS-31 | Coarse high snapped with ceiling, conflicting with the floor-bin convention on the lcm grid. | Floor used for both ends. |
| — | Change log order. | Reordered. |

## Recommendation
**CONDITIONAL APPROVAL** as the implementation basis for slices 4.1–4.2. No blocking items remain for 4.1; MS-29 had to be fixed before the 4.2 fixture (done). Remaining conditions: owner decides P1–P9 and DC-1..DC-5 (`backend/app/domain/` is protected); OM-T/τ, DR-1, $M_{\max}$, NSE layouts and stop flag stay UNVERIFIED until a licensed sample; order-match on trim-layout data carries `STOP_ORDERS_UNDETECTABLE`.

## Owner decision
- Decision: PENDING
