# AstraQuant: Sprint 4 Architecture (Basic Order Flow)

**Date:** 2026-12-16
**Status:** **PROPOSED, for owner approval.** Sprint 4 implementation is **not authorized**. This document details `SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md` §4 under the owner decisions D-S1 to D-S6; it does not change `MASTER_ARCHITECTURE.md`, the ADRs or `ORDERFLOW_SPECIFICATION.md`.
**Companions:** `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md`, `SPRINT4_DATA_REQUIREMENTS.md`, `SPRINT4_TEST_STRATEGY.md`, `SPRINT4_ACCEPTANCE_CRITERIA.md`, `SPRINT4_PROVIDER_EVALUATION.md`.

## 1. Constraints
- Virtual and research only (ADR-003 binding, D2). No broker connectivity, order placement or execution code, imports or routes; the virtual-only isolation tests stay green.
- Read-only API: `GET` only (decision DEC-2026-12-16-GET).
- Compute on read; **no migration 0013** (D-S4).
- Synthetic data only until a provider is licensed (D-S1).
- Approved Sprint 3B modules and migrations are not touched (SHA-256 pins).
- Navigation: only views needed by the authorized scope; `MASTER_ARCHITECTURE.md` §5.3 rules (D3).

## 2. Components

```text
backend/app/services/orderflow/         (new, slices 4.1–4.2)
├── grid.py             # paise conversion, tick lookup, gcd grid, OFF_TICK handling (spec §4)
├── classification.py   # precedence; order-match, quote, Lee-Ready, tick rules; reason codes (spec §3)
├── footprint.py        # bars aligned to exchange_sessions; A/B/U per level; imbalances; stacks (spec §5)
├── cvd.py              # bar delta, session CVD, anchored CVD, gap flags, divergence (spec §6)
├── volume_profile.py   # EXACT_TICK and INFERRED_COARSE; POC, VA, HVN/LVN, IB, migration (spec §7)
├── results.py          # frozen result models with status, reasons, provenance, input hash
└── facade.py           # capability + entitlement + data-quality gates, point-in-time reference data
backend/app/api/v1/orderflow.py          (slice 4.3; GET only)
frontend/src/app/orderflow/...           (slice 4.4; Lightweight Charts after dependency review)
backend/app/adapters/nse_hist/...        (slice 4.5; only after licence approval)
```

- Engines are pure functions over canonical records (`TickTradeRecord`, `L3OrderEventRecord`, OHLCV bars). No FastAPI, SQLAlchemy or I/O in engines, as in `services/quant/`.
- The facade loads point-in-time reference data (tick size, lot size, sessions) from the Sprint 3A tables and the market data from the Parquet/DuckDB layer through the existing ports.
- Results are frozen Pydantic models. Every result carries the provenance fields from spec §1 rule 6.

## 3. Data flow (compute on read)
1. API request (instrument, window, parameters) → validation (window size limit, parameter ranges, timezone-aware times, no future times).
2. Facade: capability check → entitlement check → reference data → data-quality window scan.
3. Load trades (and orders or quotes when needed) for the window from DuckDB/Parquet, sorted deterministically.
4. Classify → bin → aggregate → derive metrics.
5. Return the result with `Cache-Control: no-store, private` (same policy as `/api/v1/quant`).

Performance budget for compute on read (proposal, to be measured in 4.3): one session of one instrument with up to 2 million trades in under 2 s on the owner's PC. If not met, the owner decides on persistence (D-S4).

## 4. API (slice 4.3, proposed; contracts in a later `SPRINT4_API_CONTRACTS.md`)
| Route (GET) | Returns |
|---|---|
| `/api/v1/orderflow/footprint` | Footprint bars with imbalances and stacks |
| `/api/v1/orderflow/delta` | Bar delta series |
| `/api/v1/orderflow/cvd` | Session or anchored CVD with unknown series and flags |
| `/api/v1/volume-profile` | Profile levels and fidelity |
| `/api/v1/volume-profile/levels` | POC, VAH, VAL, HVN, LVN, IB, migration |

- The middleware for query-string size, no-store headers and the sanitized 422/500 envelopes currently matches the `/api/v1/quant` prefix. Extending it to `/api/v1/orderflow` and `/api/v1/volume-profile` means editing `main.py`, which is approved 3B.5 code. **Owner decision O-ARCH-1:** approve that edit in slice 4.3, or add a separate middleware module registered without changing the existing quant middleware.
- Limits (proposal): window ≤ 1 session for footprint at 1-minute bars; ≤ 31 sessions for profiles; response ≤ 5 MB; otherwise 422.

## 5. Frontend (slice 4.4)
- Footprint, CVD/delta and volume-profile panels with capability, observed/inferred and fidelity badges, the unknown share, calculation version and `UNAVAILABLE` / `DEGRADED` states.
- Lightweight Charts: npm shows version 5.0.8 under Apache-2.0, with a required TradingView attribution notice and link (D-S5). Version, licence and attribution are re-checked at slice 4.4 before the dependency is added. Adding it edits the protected `frontend/package.json` and lock file: needs an owner unlock (governance §8.4).

## 6. Domain contract changes needed (owner approval, slice 4.1)
| ID | Change | Why |
|---|---|---|
| DC-1 | Add `INFERRED_ORDER_MATCH` and `NONE` to `AggressorInferenceMethod` | D-S2 |
| DC-2 | Add optional `buy_order_id`, `sell_order_id`, `unknown_reason`, raw exchange time, source stream id and record offset to `TickTradeRecord` (or a separate order-match result model) | Order-match lineage and reason codes |
| DC-3 | Ordering key for sources without sequence numbers (`L3OrderEventRecord.sequence_number` is required ≥ 1) | NSE files have no sequence numbers |
| DC-4 | Allow price 0 for spread orders in L3 records, or exclude spread orders at ingestion | NSE spread orders may carry 0 |
| DC-5 | Exact prices (`Decimal` or integer minor units) in trade, BBO and L3 records and in Parquet | Float prices lose a paise on naive conversion (math spec review MS-03) |

`backend/app/domain/` is protected; each change needs an owner unlock and is listed in the slice's decision request.

## 7. Slices and gates (D-S6)
| Slice | Content | Entry gate | Exit gate |
|---|---|---|---|
| 4.1 | grid, classification, footprint, delta, CVD on synthetic fixtures | Owner authorizes Sprint 4; math spec independently reviewed (D-S3); DC-1/DC-2/DC-5 approved | Acceptance criteria §2 |
| 4.2 | Volume profile (exact and coarse) | 4.1 approved | §3 |
| 4.3 | Facade + GET API, compute on read | 4.2 approved; O-ARCH-1 decided | §4 |
| 4.4 | Frontend with Lightweight Charts | 4.3 approved; dependency review | §5 |
| 4.5 | NSE adapter | Licence verified and recorded (D-S1); ADR-009 approved | §6 |

Each slice follows the governance cycle in `docs/governance/AGENT_GOVERNANCE.md` (implementation lead, reviewers, Principal Architect, owner) and stops for owner approval.

## 8. Risks
- R-DATA-1/2/3 in `KNOWN_RISKS.md` apply.
- New: NSE policy §7.4 may restrict "virtual trading or simulation" use of NSE data (see provider evaluation §4). This affects later sprints (backtesting, virtual trading) more than Sprint 4 analytics.
- Compute-on-read latency on large sessions (measure in 4.3).
