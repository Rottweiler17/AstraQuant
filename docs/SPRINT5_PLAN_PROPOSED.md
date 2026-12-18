# AstraQuant: Sprint 5 Plan (Proposed)

**Date:** 2026-12-18
**Status:** **PROPOSED, NOT AUTHORIZED.** Written at the owner's request ("NSE enquiry + plan Sprint 5", 2026-12-18) and reviewed once by the Principal Architect (findings S5P-01..13, all incorporated below). No Sprint 5 code, migration, dependency, data purchase or provider contact starts until the owner approves this plan; the approval is then recorded in `docs/governance/DECISION_REGISTER.md`. The standing delegation (DEC-2026-12-17-DEL) covers the Sprint 4 roadmap only.
**Scope source:** `IMPLEMENTATION_ROADMAP.md` (Sprint 5: Advanced Order Flow, L2/L3 Analytics & Replay), `ORDERFLOW_SPECIFICATION.md` §1, §3.5–§3.7 and §4, `MASTER_ARCHITECTURE.md` §1 invariants.

## 1. Starting point
- Sprint 4 slices 4.1–4.4 are technically accepted on synthetic data: classification, footprint, delta/CVD, volume profile, the read-only GET API and the `/orderflow` view. PC-verified 2026-12-17 (all 23 steps).
- Slice 4.5 (NSE adapter) is blocked on licensing (D-S1). The owner is sending the licence enquiry (`SPRINT4_PROVIDER_EVALUATION.md` §6). The roadmap makes Sprint 5 depend on Sprint 4, so starting Sprint 5 on synthetic data needs an explicit waiver (S5-A).
- No real trade, depth or order-event source is registered. Everything below runs on synthetic fixtures until a source is licensed and verified; real-data paths answer `UNAVAILABLE`.
- Compute on read stays until 4.5 (DEC-2026-12-17-DS4L). Measured cost is about 37 s per million trades (pure Python, exact arithmetic).
- Existing pieces reused, not rebuilt: `backend/app/ingestion/qa.py` (`run_l2_qa` for crossed and stale books, `run_l3_qa`, `_check_sequence_continuity`), the `data_quality_events` table (migrations 0001 and 0003), the Sprint 4 facade gates and route class.

## 2. Scope (from the roadmap and spec)
1. Large trades and clusters (`L1`+), with adaptive thresholds and no "institutional" claims; **sweeps** (multi-level, only on `L2`/`L3` or sequenced `L1`, spec §3.5; `UNAVAILABLE` otherwise).
2. Absorption and exhaustion as statistical events: an `L1` proxy (labelled `INFERRED` + `PROXY`) and a depth-backed form (observed `L2` with cadence ≤ 500 ms, or `L3`), plus the `order_flow_events` ledger, `order_flow_features` and the outcome record.
3. `L2` depth analytics: spread, k-level OBI, microprice, book slope, stale and crossed books, and a **snapshot-based** heatmap; every metric reports its input coverage and freshness (spec §3.7).
4. `L3` book reconstruction: queue persistence, add/cancel tracking, an **event-derived** heatmap, sequence-gap invalidation and sequence-recovery replay (only where the source supports it).
5. Feed-quality handling (spec §4 item 10, invariant 7): stale, missing or disconnected inputs emit `data_quality_events` and suspend affected event detection.

## 3. Data reality (this decides what can be real)
| Need | Possible source | Status |
|---|---|---|
| `L1` trade prints | NSE Historical Order & Trade Data (FAO) | Licence enquiry pending (D-S1, §7.4 question) |
| Order events | Same NSE product: entries, modifications, cancels and trades with order numbers; **no sequence numbers, no depth**. This is **not `L3`** as the spec defines it (sequenced MBO with gap detection) | Needs its own tier decision (S5-F, ADR-009) |
| `L2` depth snapshots | Not in the NSE order/trade product. NSE publishes separate FAO snapshot layouts, for example [Snapshot_MDR_RT_FAO v1.6](https://nsearchives.nseindia.com//web/mediaattachment/2026-07/Snapshot_MDR_RT_FAO_V1.6.pdf) and [Snapshot_15_FAO v1.6](https://nsearchives.nseindia.com//web/mediaattachment/2026-07/Snapshot_15_FAO_v1.6.pdf) (titles seen in search results; contents and licence **UNVERIFIED**) | Document review delegable; contacting NSE is the owner's (S5-D) |
| Book rebuilt from order events | **Derived, not observed.** Never satisfies an observed-`L2` gate; heatmaps from it are event-derived, never snapshot; `DEGRADED` where same-time ordering is ambiguous | Labelling fixed in S5-F |
| Retail broker feeds | Sampled ticks and 5-level depth, live only. Not acceptable for footprint; read-only feeds fall under invariant 2, guardrail 1 and the provider's licence | Not planned |

Consequence: in Sprint 5, depth-backed results are only as real as a licensed source allows. Without one, every `L2`/`L3` feature is built, tested and shown as `UNAVAILABLE` on real data.

## 4. Proposed slices
Each slice follows the Sprint 4 cycle: implement, specialist review, Principal Architect decision, PC verify, owner commit. Each slice ships its own panel in the `/orderflow` view (custom SVG/HTML primitives, DEC-2026-12-17-S44).

| Slice | Content | Entry gate | Owner items |
|---|---|---|---|
| **5.0** | Sprint 5 mathematical specification, independently reviewed in rounds like D-S3: large-trade thresholds, clusters, sweeps and whether the NSE full-layout trade number counts as "sequenced `L1`"; absorption/exhaustion evidence, scores and invalidation; OBI, microprice, slope; book reconstruction state machine (opening state, pre-open `PO` orders, gap definition, resync); heatmap binning; replay ordering; feed-quality suspension rules and their acceptance tests; complexity targets. Proposes DC-3, DC-4, DC-6, DC-7 and ADR-009, and the full change set for migration 0013. | Plan approved (S5-A) | Approve spec, DCs and ADR-009 |
| **5.1** | Large trades, clusters and sweeps engine (sweeps tier-gated) on synthetic trades; exact integers; facade, GET route and panel. | 5.0 approved | none beyond plan |
| **5.2** | Absorption/exhaustion **`L1` proxy** engine: deterministic from `evidence_json`, `INFERRED` + `PROXY`, invalidation conditions; feed-quality suspension. Compute on read; no ledger yet. Panel. | 5.1 accepted | none beyond plan |
| **5.3** | `L2` depth analytics on synthetic observed snapshots: spread, OBI, microprice, slope, coverage and freshness per metric; stale/crossed handling reuses `run_l2_qa`; snapshot heatmap (unsampled bands `UNOBSERVED`; disabled on `OHLCV`/`L1`); depth-backed absorption when cadence ≤ 500 ms. Panel. | 5.2 accepted; DC-6 approved | DC-6 |
| **5.4** | Order-event book reconstruction on synthetic logs in the NSE shape, labelled per ADR-009: ordering key (DC-3), spread orders (DC-4), gap → book `INVALIDATED` (for the rest of the session where no snapshot resync exists); queue persistence, add/cancel, event-derived heatmap; replay only where ADR-009 allows. Also closes the deferrals moved here from 4.5: exact prices in `L3OrderEventRecord` (DC-5, already approved) and Parquet persistence of exact prices. Panel. | 5.3 accepted; DC-3, DC-4, DC-7, ADR-009 approved | DC-3, DC-4, DC-7, ADR-009; §7.1 and §7.4 answers before any real-data replay |
| **5.5** | Ledger: migration 0013 for `order_flow_events`, `order_flow_event_outcomes` and `order_flow_features`, with the 5.0 change set (threshold config, invalidation condition, inferred/method/proxy fields, derived-tier labels, exact numeric types instead of floating point). GET-only reads. Sprint 5 defines the outcome record and a minimal versioned evaluator only; forward-return and MFE/MAE studies belong to Sprint 6. | 5.4 accepted; migration approved | Migration 0013 (S5-B) |
| 5.6 | Real-data wiring | Sprint 4.5 adapter accepted after licensing | Licence decisions |

## 5. Owner decisions this plan needs
| ID | Decision | Recommendation |
|---|---|---|
| **S5-A** | Authorize slices 5.0–5.4 on synthetic data under the existing delegation model, waiving the roadmap's "Sprint 4 complete" dependency for synthetic-only work (5.5 and 5.6 gated separately) | Approve |
| **S5-B** | Migration 0013 for the ledger at 5.5 (and whether derived results are also persisted, linked to D-S4 / DS4L) | Decide at 5.5, together with the 4.5 persistence decision |
| **S5-C** | Domain changes: DC-3 ordering key for sources without sequence numbers; DC-4 spread orders with price 0; DC-6 exact prices in `L2DepthSnapshotRecord` (today `float`); DC-7 a capability label for unsequenced order logs and derived books (today `CapabilityTier` has only OHLCV/L1/L2/L3) | Approve at the end of 5.0 with the reviewed spec |
| **S5-D** | Contact NSE about the FAO snapshot (depth) products, as D-S1: licence questions only, no purchase. Reading the public documents is done by the agents | Approve; can be folded into the current enquiry |
| **S5-F** | ADR-009: how unsequenced order logs fit the tier model (label, gap definition, resync rule, whether replay exists for such sources) | Approve the ADR at the end of 5.0 |

Charting is decided now under DEC-2026-12-17-S44: custom SVG/HTML stays until the first view that needs interactive zoom (likely the 5.3/5.4 heatmaps); that view brings the Lightweight Charts or canvas proposal and the `package.json` unlock request.

## 6. Risks
- **Licence:** §7.4 ("virtual trading or simulation") may cover replay and backtesting; §7.1 ("deriving the data's composition") may cover book reconstruction; cloud or AI processing is not addressed. Real-data replay and reconstruction stay blocked until NSE answers in writing. Suggested addition to the enquiry: ask about §7.1 for order-book reconstruction and about the snapshot products.
- **Fidelity of rebuilt books:** the trim layout lacks disclosed quantity and IOC, market and stop flags, and the full layout arrives only after 90 days, so a book rebuilt from trim files misstates visible depth; there is no opening book state and pre-open handling needs a rule; same-timestamp events can be mis-ordered. Each becomes a reason code in 5.0.
- **Fixtures:** synthetic files follow documented layouts that have not been checked against the PDFs; layouts are re-checked before 5.4 and again with a licensed sample.
- **Performance:** a full day of FAO order events is far larger than the trade count; engines at about 37 s per million trades will not replay full days interactively. 5.0 sets complexity targets; persistence (S5-B) may be needed beyond single-instrument windows.
- **Schema drift:** the design schema has floating-point `feature_value`, `forward_return`, `mfe`, `mae`; no threshold config, invalidation condition or inferred/proxy fields; and a tier CHECK that cannot express derived tiers. 5.0 lists the full change set.
- **Scope:** Sprint 5 is the largest order-flow sprint. Slices are cut so each is useful and reviewable alone; 5.5 and 5.6 can wait without blocking research use of 5.1–5.4.

## 7. Not in Sprint 5
Event studies, forward-return analysis, strategy research and backtesting (Sprint 6); virtual trading (Sprint 7); ML and agentic research (Sprint 8); any broker connectivity or execution (ADR-003; separate future ADR).
