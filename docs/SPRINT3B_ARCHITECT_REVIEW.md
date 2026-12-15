# AstraQuant — Sprint 3B Implementer Planning Review & Independent Review Corrections

> **Status note (updated 2026-12-15):** §1–§4 are the **implementer's own** pre-implementation review of the planning documents. They are **not** an independent approval. Independent Review Round 1 findings and their corrections are recorded in §5 (labelled IR1–IR5). Slices 3B.1/3B.2 remain **awaiting independent architect approval**; Slices 3B.3–3B.5 are **not authorized**. To avoid confusion with the independent findings, the implementer's conditions below are referred to as PR1–PR7 elsewhere (PR*n* = R*n* in the table).

**Reviewer (§1–§4):** Implementer (Claude), 2026-12-15
**Scope reviewed:** `SPRINT3B_MATHEMATICAL_SPECIFICATION.md`, `SPRINT3B_IMPLEMENTATION_PLAN.md`, `SPRINT3B_API_CONTRACTS.md`, `SPRINT3B_TEST_STRATEGY.md`, `SPRINT3B_REFERENCE_RATE_RESEARCH.md`, `ADR-006`, `ADR-007`, existing Sprint 1–3A code (`domain/`, `db/models.py`, migrations `0001`–`0011`).
**Baseline re-verified before review:** `pytest` 65 passed, `ruff` clean, `mypy backend` clean (54 files), matching the Sprint 3A handoff report.

**Implementer decision (not an independent approval):** proceeded to implement Slices 3B.1 and 3B.2 with conditions R1–R5 (PR1–PR5) below folded into the code.

---

## 1. Independent Verification of Reference Values

All reference values in the specification were recomputed independently (`scipy.special.ndtr`, `scipy.stats.norm`) and match to the stated precision:

| Check | Spec value | Recomputed |
| :--- | :--- | :--- |
| Black-76 `F=K=25000, r=0.065, T=30/365, σ=0.18` | `511.880263` | `511.880263255` |
| BSM call `S=K=100, r=0.05, q=0.02, T=0.5, σ=0.20` | `6.307635` | `6.307635155` |
| BSM put (same inputs) | `4.833643` | `4.833642983` |
| Normal VaR/ES `σ=0.015`, 95% | `0.02467280` / `0.03094069` | `0.0246728044` / `0.0309406921` |
| Normal VaR/ES `σ=0.015`, 99% | `0.03489522` / `0.03997821` | `0.0348952181` / `0.0399782133` |

Formula review: Black-76 and BSM prices, put-call parity, Delta/Gamma/Vega, Black-76 Theta (`−DF·F·φ(d1)·σ/(2√T) + r·V`), BSM Theta (call and put), Black-76 Rho (`−T·V`, negative for CE and PE with F held fixed), and BSM Rho are all correct.

## 2. Findings & Conditions

| ID | Severity | Finding | Required resolution (implemented in 3B.2 / 3B.1) |
| :--- | :--- | :--- | :--- |
| **R1** | Major | IV solver tolerances are mutually inconsistent. `xtol = 1e-8` on σ with NIFTY ATM `vega_unit ≈ 2,900 INR` permits a price residual up to `≈ 2.9e-5 INR`, violating the spec's own `≤ 1e-6 INR` residual criterion. The residual rule "`1e-6 INR` (or `1e-8·K`)" is also ambiguous. | `brentq(xtol=1e-14, rtol=4·machine_eps, maxiter=100)`. Residual tolerance pinned to `max(1e-6, 1e-12·max(F,K))` INR. Residual checked after convergence; failure → `NO_CONVERGENCE`. |
| **R2** | Major | Round-trip test requirement is infeasible as written. For deep-wing / tiny-σ / `T = 1/365` cases (e.g. `F=25000, K=27500, σ=0.02, T=1/365`, `d2 ≈ −91`) the model price equals intrinsic to machine precision, so σ is not identifiable. Any solver "recovering" it would be fabricating IV. | Solver returns `OUT_OF_BOUNDS` with reason `INDETERMINATE_AT_INTRINSIC` when `f(σ_min) ≥ 0` (price not above the σ→0 model value). Round-trip tests run only on identifiable cases (time value ≥ `1e-6` INR); separate tests assert non-identifiable cases return `OUT_OF_BOUNDS`, never a fake σ. |
| **R3** | Minor | Negative-dust clamp threshold `abs(price) < 1e-12` is unrealistic at INR 25,000 scale (float rounding alone is `≈ 5e-12`). | Clamp threshold `64·eps·max(F,K)`; anything more negative raises `NUMERICAL_INSTABILITY`. |
| **R4** | Minor | Proposed migration file name `20261208_0012` uses a stale date. | Use `20261215_0012_sprint3b_macro_rates_and_quant_runs.py`, revision `20261215_0012`, revises `20261208_0011`. |
| **R5** | Minor | ADR-006 requires an "executed" FBIL Benchmarks License, but `ProviderEntitlement` has no "executed" flag; `APPROVED` alone could be set without an agreement on file. | FBIL selection requires `approval_status = APPROVED`, active window, **and** a non-blank, non-sentinel `agreement_reference`. Otherwise `CapabilityError(code="ENTITLEMENT_REQUIRED")`. |
| R6 | Note (3B.3) | Test strategy says DFA `H > 0.85` on random-walk **levels**. DFA integrates its input, so levels give α ≈ 1.5. The statement is true but easy to misimplement. | 3B.3 DFA must take increments (returns) as input and document that levels are double-integrated. |
| R7 | Note | Rate conversion formula should be pinned for bit-exact tests. | `r_cc = (365/d)·ln(1 + y·d/365)` with `y` decimal simple yield, `d` = benchmark tenor days (91 for T-Bill, 1 for O/N MIBOR). |

## 3. Scope Confirmed for This Build

- **3B.1:** `numpy`/`scipy`/`statsmodels` locked in `uv.lock`; `domain/quant.py`; migration `20261215_0012` (`macro_rates`, `quant_calculation_runs`); `services/quant/rates.py` (`RateSelectionService`).
- **3B.2:** `services/quant/pricing.py`, `greeks.py`, `iv_solver.py` with full deterministic tests.
- **Not in scope:** `/api/v1/quant/*` routes, frontend, volatility/statistics/Monte Carlo/VaR (3B.3–3B.5), and any real rate data ingestion (still `BLOCKED` pending verified DBIE batch spec / FBIL license).

## 4. Invariants Preserved

No broker/live execution code, no fabricated market or rate data (all test rates are explicit fixtures), fail-closed `CapabilityError` on every entitlement/rate gap, no silent rate fallback, no Redis/Kafka/QuantLib.

---

## 5. Independent Review Round 1 — Findings & Corrections (2026-12-15)

Source: independent architect review of `AstraQuant_Sprint3B_Slice1-2.zip`. Verdict: implementation sound, four data-integrity/model-input issues plus documentation consistency to correct before approval. Slice 3B.3 not started.

| ID | Finding | Correction implemented | Tests |
| :--- | :--- | :--- | :--- |
| **IR1** | `RateSelectionService.select()` selected UNVERIFIED observations (e.g. the UNVERIFIED `_rbi()` fixture). | Default selection uses VERIFIED observations only; UNVERIFIED-only → `RATE_BENCHMARK_UNVERIFIED`. A newer UNVERIFIED observation never displaces an older VERIFIED one. Separately named, default-off `allow_unverified_research_override` sets `is_research_override=True`. New `QuantStatus.DEGRADED`: `value_option()` (price and Greeks) and `implied_volatility()` return `DEGRADED`, never `VALID`, for any UNVERIFIED provenance (override or `USER_EXPLICIT_CONSTANT`). IV also rejects a `rate_cc` that differs from `rate_provenance.rate_cc`. The `_rbi()`/`_fbil()` fixtures keep UNVERIFIED provenance by default; a separately labelled `verified=True` builder simulates VERIFIED records for selection-logic tests only. | default rejection (RBI & FBIL), newer-unverified vs older-verified, override propagation, `value_option` VALID vs DEGRADED (explicit constant and override), IV DEGRADED, rate mismatch |
| **IR2** | Generic ±7-day tolerance labelled 1-day FBIL O/N as term-matched for a 7-day option. | `TERM_MATCH_TOLERANCE_DAYS = {RBI_TBILL_91D: 7, FBIL_ON_MIBOR: 0}`. Rationale: the 91-day T-Bill is auctioned weekly, so ±7 days of 91 is one auction cycle of the same tenor; O/N MIBOR is a 1-day rate, so it matches only a 1-day contract and is an explicit term proxy for every multi-day maturity. Generic constructor tolerance removed. | 10 cases: 1/2/7/30/91 days × both policies (matched flag, proxy flag, mismatch days) |
| **IR3** | Model dispatch turned a missing BSM `dividend_yield` into `0.0`. | `bsm_price`/`bsm_greeks` take a required `dividend_yield`; `require_bsm_carry()` rejects `None` in `model_price`, `model_greeks`, `implied_volatility` (→ `INVALID_INPUT`) and therefore `value_option` (→ `INVALID_INPUT`). Explicit `0.0` valid. Black-76 still rejects non-zero carry. | dispatch, Greeks, IV, `value_option`, explicit-zero acceptance, Black-76 rejection |
| **IR4** | `record_macro_rate()` compared only `raw_yield_pct` and `source_reference` on retry. | Compares all 12 persisted immutable fields (`source_id`, `benchmark_id`, `raw_yield_pct`, `rate_cc`, `tenor_days`, `observation_date`, `effective_date`, `publication_ts_utc`, `methodology_version`, `is_fallback_repeat`, `source_reference`, `verification_status`); conflict raises `IMMUTABLE_RATE_CONFLICT` with `details.conflicting_fields`. Identical retries stay idempotent. | 7 parameterized non-key field changes; tampered stored `rate_cc` and `tenor_days`; natural-key changes (`observation_date`, `methodology_version`) insert a distinct row and never overwrite. `benchmark_id`, `tenor_days` and `rate_cc` cannot change independently through a valid observation (validator-coupled / derived), so they are covered by the key-change and tampered-row tests. |
| **IR5** | Documentation inconsistent (claims of zero code/migrations/installs; approval wording). | Updated `TASKS.md`, `README.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/SPRINT3B_IMPLEMENTATION_PLAN.md`, `docs/SPRINT3B_API_CONTRACTS.md`, this document, and `docs/ARCHITECT_HANDOFF_REPORT.md`. No document claims independent approval. | — |

Not changed in this round: no Slice 3B.3–3B.5 code, no API routes, no real RBI/FBIL ingestion.

---

## 6. Independent Review Round 2 — Findings & Corrections (2026-12-15)

Source: independent review of `AstraQuant_Sprint3B_Slice1-2_IR1.zip`. Verdict: IR1–IR5 substantially correct; one calculation-status defect (R6) and documentation inconsistency (R7) to correct before approval. Slice 3B.3 not started.

| ID | Finding | Correction implemented | Tests |
| :--- | :--- | :--- | :--- |
| **R6** | `value_option()` / `implied_volatility()` derived DEGRADED from `verification_status` only, so a VERIFIED but term-mismatched RBI 91-day proxy produced `VALID` for a 7-day option. | `RateProvenance.quality_warnings()` returns ordered `RateQualityWarning`s: `UNVERIFIED_RATE_PROVENANCE` (+ `RESEARCH_OVERRIDE_UNVERIFIED_RATE` when the override was used) and `RATE_TERM_MISMATCH` whenever `is_term_matched` is false (term proxies and `USER_EXPLICIT_CONSTANT`). `OptionValuation`, `Greeks` and `ImpliedVolResult` gain `warnings`; status is `VALID` only with no warnings, else `DEGRADED`; `reason` joins the codes with `|`. Prices, Greeks and IVs are kept, never discarded. Greeks inherit the valuation's status and warnings. IV called with a raw `rate_cc` and no provenance is `DEGRADED` (`RATE_PROVENANCE_MISSING`) — an implementer addition, flagged for review. `RateProvenance` now records `contract_days`; a validator makes it impossible to label a proxy as matched (flags must equal the benchmark-specific rule) or to mark `USER_EXPLICIT_CONSTANT` as term-matched. `value_option`/IV reject a provenance resolved for a different maturity (`RATE_CONTRACT_DAYS_MISMATCH`, `INVALID_INPUT`), closing the reuse loophole. Term-match rule moved to `domain/quant.py` (`TERM_MATCH_TOLERANCE_DAYS`, `is_benchmark_term_matched`). | Matrix (10 scenarios: RBI 91/7/30 d, FBIL 1/7/30 d verified; RBI 91 d, FBIL 1 d, RBI 7 d, FBIL 30 d unverified) × `value_option` (Black-76 & BSM, incl. Greeks status/warnings and price retention) and × `implied_volatility` (status, warnings, IV retained, mismatch days); explicit constant never matched; proxy-labelled-matched rejected; cross-maturity provenance reuse rejected; IV without provenance; expiry keeps warnings. |
| **R7** | Docs still described RBI 91-day T-Bill as the universal default and lacked the term-matching / DEGRADED rules. | `ADR-006` (decision 4 rewritten, consequences), `SPRINT3B_REFERENCE_RATE_RESEARCH.md` (§4 superseded-wording note, benchmark-specific matching), `SPRINT3B_API_CONTRACTS.md` (`contract_days`, `warnings`, policy rules), `SPRINT3B_IMPLEMENTATION_PLAN.md`, this document, `ARCHITECT_HANDOFF_REPORT.md`, `TASKS.md`, `README.md`. All state: explicit policy per experiment, benchmark-specific term matching, `RATE_TERM_MISMATCH`/DEGRADED propagation, VERIFIED provenance ≠ maturity suitability, no silent interpolation or substitution. | — |

Decision points for the independent reviewer: (a) `USER_EXPLICIT_CONSTANT` carries `RATE_TERM_MISMATCH` in addition to `UNVERIFIED_RATE_PROVENANCE`, because it has no tenor and its maturity suitability is never established; (b) the added `RATE_PROVENANCE_MISSING` code for provenance-less IV calls.
