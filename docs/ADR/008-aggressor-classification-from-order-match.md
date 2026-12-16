# ADR-008: Aggressor Classification from Exchange Order-Match Data

- **Status:** Proposed (draft for owner decision; implements D-S2). Not binding until the owner records it as Decided in `docs/governance/DECISION_REGISTER.md`.
- **Date:** 2026-12-16
- **Deciders:** Project owner, on the recommendation of the Principal Architect role

---

## Context
Historical exchange order logs (for example NSE Historical Order & Trade Data, FAO) contain every order entry, modification and cancellation, and every trade with its buy and sell order numbers, but no aggressor flag and no sequence numbers. In continuous trading the aggressor is the incoming order, which can be inferred from the orders' time priority. `ORDERFLOW_SPECIFICATION.md` §3.1 describes L3 match events as `OBSERVED`; the owner decided (D-S2) that order-match-derived sides are `INFERRED` with their own method.

## Decision (proposed)
1. Add `INFERRED_ORDER_MATCH` to `AggressorInferenceMethod`. Trades classified this way have `aggressor_is_inferred = true` and are never `OBSERVED`.
2. Rule and `UNKNOWN` cases as in `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` §3.2 (auction, missing order, stop order, spread order, tie, integrity failure).
3. Precedence: native exchange flag (`OBSERVED`) > `INFERRED_ORDER_MATCH` > quote rules > tick rule > `UNKNOWN`; a rule that applies but cannot decide yields `UNKNOWN` without falling through.
4. The modification priority rule (assumption A-OM-1) defaults to "every modification resets priority" and is flagged until verified against exchange rules.
5. `confidence` is null for this method; the reason code carries the explanation.

## Consequences
- Domain contract change in `backend/app/domain/` (protected): owner unlock in slice 4.1.
- User interfaces show "inferred (order match)" and the unknown share.
- The baseline sentence in `ORDERFLOW_SPECIFICATION.md` §3.1 remains as written; this ADR, once decided, takes precedence for order-match data.

## Alternatives considered
- Label as `OBSERVED`: rejected by D-S2 (the data has no native aggressor flag).
- Reuse `INFERRED_TICK_RULE` or a generic `INFERRED`: rejected; it would hide the method.
