# ADR-008: Aggressor Classification from Exchange Order-Match Data

- **Status:** Accepted (owner, 2026-12-17, DEC-2026-12-17-S41). Implements D-S2; matches the independently reviewed specification revision 3. 
- **Date:** 2026-12-16
- **Deciders:** Project owner, on the recommendation of the Principal Architect role

---

## Context
Historical exchange order logs (for example NSE Historical Order & Trade Data, FAO) contain every order entry, modification and cancellation, and every trade with its buy and sell order numbers, but no aggressor flag and no sequence numbers. In continuous trading the aggressor is the incoming order, which can be inferred from the orders' time priority. `ORDERFLOW_SPECIFICATION.md` §3.1 describes L3 match events as `OBSERVED`; the owner decided (D-S2) that order-match-derived sides are `INFERRED` with their own method.

## Decision (proposed)
1. Add `INFERRED_ORDER_MATCH` to `AggressorInferenceMethod`. Trades classified this way have `aggressor_is_inferred = true` and are never `OBSERVED`.
2. Rule and `UNKNOWN` cases as in `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` §3.2 (revision 3): the aggressor is the order with a trigger event at the trade time (an entry, or a modification to a strictly more aggressive price or to market); neither or both → `UNKNOWN`; auction, missing order, stop order, spread order and integrity failures → `UNKNOWN` with reason codes.
3. Precedence: native exchange flag (`OBSERVED`) > `INFERRED_ORDER_MATCH` > quote rules > tick rule > `UNKNOWN`; a rule that applies but cannot decide yields `UNKNOWN` without falling through.
4. The rule does not depend on the exchange's time-priority rule for modifications (A-OM-1). Layouts without a stop-order indicator yield `DEGRADED` results (`STOP_ORDERS_UNDETECTABLE`); the timing tolerance is verified on a licensed sample before real-data use.
5. `confidence` is null for this method; the reason code carries the explanation.

## Consequences
- Domain contract change in `backend/app/domain/` (protected): owner unlock in slice 4.1.
- User interfaces show "inferred (order match)" and the unknown share.
- The baseline sentence in `ORDERFLOW_SPECIFICATION.md` §3.1 remains as written; this ADR, once decided, takes precedence for order-match data.

## Alternatives considered
- Label as `OBSERVED`: rejected by D-S2 (the data has no native aggressor flag).
- Reuse `INFERRED_TICK_RULE` or a generic `INFERRED`: rejected; it would hide the method.
