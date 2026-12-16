# AstraQuant — Sprint 3B Implementer Planning Review & Independent Review Corrections

> **Status note (updated 2026-12-15):** §1–§4 are the **implementer's own** pre-implementation review of the planning documents. They are **not** an independent approval. Independent Review Round 1 findings and their corrections are recorded in §5 (labelled IR1–IR5). Slices 3B.1–3B.4 were subsequently **APPROVED and CLOSED** (3B.3 after R11, 3B.4 after R12, §7–§11); Slice 3B.5 (§12) with corrections R13–R14 (§13) and R15 (§14) is **APPROVED and CLOSED** by the project owner (decision D1, 2026-12-16; §15); Sprint 4 implementation is **not authorized**. To avoid confusion with the independent findings, the implementer's conditions below are referred to as PR1–PR7 elsewhere (PR*n* = R*n* in the table).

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

---

## 7. Independent Approval of 3B.1/3B.2 and Slice 3B.3 Implementation Notes (2026-12-15)

**Independent decision (recorded verbatim in substance):** Slices 3B.1 and 3B.2 are **APPROVED and CLOSED** on `AstraQuant_Sprint3B_Slice1-2_R6.zip`. Decision point (a) (`USER_EXPLICIT_CONSTANT` → `UNVERIFIED_RATE_PROVENANCE` + `RATE_TERM_MISMATCH`) and (b) (`RATE_PROVENANCE_MISSING`) **ACCEPTED**. The R6 implementation is the approved baseline. Slice 3B.3 authorized.

**Slice 3B.3 implementer notes for the reviewer:**
- Approved 3B.1/3B.2 files (`domain/quant.py`, `services/quant/{rates,pricing,greeks,iv_solver,valuation,__init__}.py`, their tests, migration 0012) are **unchanged**. No demonstrable defect was found in them.
- No database migration: all 3B.3 analytics are pure computations; no storage requirement was identified.
- New contracts live in `domain/analytics.py` (separate from the approved `domain/quant.py`).
- Implementer decisions to confirm:
  1. KPSS p-values truncated by statsmodels' lookup table are reported via `kpss_pvalue_bound` (`AT_LEAST`/`AT_MOST`) with status `VALID`, rather than downgrading clean data to `DEGRADED`.
  2. `H == L` bars are `DEGRADED` (`ZERO_RANGE_BARS`), not `INVALID_INPUT`; `H < L` / inconsistent OHLC / non-positive prices are `INVALID_INPUT`.
  3. RV coverage thresholds: ≥ 0.90 `VALID`, 0.50–0.90 `DEGRADED`, < 0.50 `INSUFFICIENT_SAMPLE`.
  4. IV-surface interpolation is linear in log-moneyness only (PCHIP from the original spec not implemented); there is no cross-maturity interpolation at all.
  5. Lo–MacKinlay variance ratio (listed in the spec next to Hurst) is included, descriptive only.
  6. Bootstrap mean block length defaults to `⌈N^{1/3}⌉`; a Hurst bootstrap CI is disclosed as preserving only block-scale dependence.
- Defect caught during 3B.3 testing (in new code, before delivery): the heteroskedasticity-robust variance-ratio `z*` was missing its `sqrt(n)` factor; fixed and covered by a test asserting `z* ≈ z` on homoskedastic white noise.

---

## 8. Independent Review of Slice 3B.3 — Findings R8–R10 & Corrections (2026-12-15)

**Input:** independent review of `AstraQuant_Sprint3B_Slice3.zip` found three targeted defects. The analytics engine was not rebuilt; only the identified problems were corrected. Approved 3B.1/3B.2 code, migration 0012, API routes and frontend are untouched; no new migration; no Monte Carlo / VaR / ES.

| Finding | Defect (reproduced before fixing) | Correction |
| :--- | :--- | :--- |
| **R8** public parameter validation (`volatility.py`) | `min_bars=0` with no bars → `IndexError`; `min_strikes=0` with an empty/unusable slice → `IndexError`; `min_returns=1` → `VALID` with `sigma_annualized = NaN`; naive `as_of_utc` with aware data → `TypeError`; negative durations silently accepted; only close-to-close checked `periods_per_year` (after timestamps) | All public parameters validated first → `INVALID_INPUT` with reason (table in math spec §5.2) |
| **R9** future-dated IV quotes (`build_iv_surface`) | Quotes with `quote_ts_utc > as_of_utc` were treated as fresh (negative age is never stale) and fed points, support, interpolation and put-call spreads — point-in-time look-ahead. A future quote at an existing strike invalidated the whole slice as a duplicate. Naive quote/expiry timestamps raised `TypeError` | Future quotes excluded first, counted in `n_excluded`, `FUTURE_DATED_QUOTES_EXCLUDED` (slice `DEGRADED`, not invalid); aware timestamps required for `as_of_utc`, `expiry_ts_utc`, `quote_ts_utc` → else `INVALID_INPUT` naming `quote[i]` |
| **R10** Hurst bootstrap status (`statistics.py`) | `hurst_exponent()` copied `ci.lower/ci.upper` and ignored `ci.status`: an `INVALID_INPUT` / `UNAVAILABLE` bootstrap (e.g. `n_boot=10`, `ci_level=1.5`, > 10 % failed replicates) produced Hurst `VALID` with `ci_level` set and `None` bounds; negative `n_boot` silently meant "no CI"; `seed<0`, `min_box=0`, `n_scales<0` raised NumPy `ValueError` | Up-front validation → `INVALID_INPUT`; bootstrap status propagated (`ci_status`, `ci_reason`, `ci_n_failed`); failed CI → point estimate kept, no bounds, `ci_level=None`, `DEGRADED` + `BOOTSTRAP_CI_UNAVAILABLE`; never `VALID` |

**Implementer decisions for review:**
1. A naive timestamp on **any** IV quote invalidates the whole surface (no partial surface), with the offending quote index in the reason — chosen over silently skipping the quote, which would hide a data-contract violation.
2. A future-dated quote makes its slice `DEGRADED` (when enough historical strikes remain), not `VALID`, so the exclusion is always visible; a quote stamped exactly at `as_of_utc` is not future-dated.
3. Invalid bootstrap **configuration** in `hurst_exponent()` (`n_boot` < 0 or 1–49, bad `ci_level`, bad `mean_block_length`, negative `seed`) returns `INVALID_INPUT` for the whole estimate (caller error), whereas a bootstrap that **fails at run time** (insufficient sample, > 10 % failed replicates, statistic failure) keeps the point estimate as `DEGRADED` with `BOOTSTRAP_CI_UNAVAILABLE`. The propagation of all three BootstrapCI failure statuses is still tested directly.
4. `ci_level` is validated as finite and in (0, 1) even when `n_boot = 0`.
5. `calculation_version` stays `S3B_ANALYTICS_V1`: for valid inputs parameters, outputs and `inputs_sha256` are byte-identical to the reviewed implementation (pinned by regression tests); only previously-crashing or previously-mislabelled cases change.

**Observation (not changed, outside R8–R10):** close-to-close and Parkinson accept observations stamped after an optional `as_of_utc` (the staleness check simply finds no staleness). Rejecting them would be the analogue of R9 for price series; left unchanged pending the reviewer's decision.

---

## 9. Final Correction R11 — Price-Series Point-in-Time Integrity (2026-12-15)

**Input:** independent review confirmed R8–R10 as correctly implemented and raised R11 from the observation disclosed at the end of §8.

**Defect (reproduced on the R8–R10 code):** `close_to_close_volatility()` and `parkinson_volatility()` with `as_of_utc` before the last observation returned `VALID` using the observations after the cutoff; the staleness check only measured `as_of_utc − last ts` and never rejected future data (look-ahead bias).

**Correction:** after the timestamp-form checks, every observation/bar timestamp is compared with `as_of_utc`; any `ts_utc > as_of_utc` → `INVALID_INPUT` with reason `FUTURE_DATED_OBSERVATION: …` listing each offending index and timestamp (first five, exact count). Nothing is filtered. `ts_utc == as_of_utc` is permitted. `as_of_utc = None` is unchanged. Parameters, numerical outputs and `inputs_sha256` for all previously valid inputs are unchanged (regression-pinned). Math spec §5.3 now states that **all historical price-series calculations enforce point-in-time cutoffs when `as_of_utc` is provided**.

**Scope:** `volatility.py` (two functions + one helper), `tests/test_sprint3b3_review_corrections.py` (+9 tests), docs. Approved 3B.1/3B.2, migration 0012, pricing/Greeks/IV, API routes and frontend untouched. The §8 observation is resolved.

---

## 10. Slice 3B.4 — Authorization and Implementer Notes (2026-12-15)

**Input:** formal architect authorization: Slices 3B.1, 3B.2 and 3B.3 APPROVED and CLOSED (R11 = approved baseline); Slice 3B.4 AUTHORIZED for GBM, P/Q simulation, reproducible simulation infrastructure, convergence diagnostics and confidence intervals, historical / parametric / Monte Carlo VaR and ES, backtesting and exception analysis.

**Delivered:** `backend/app/domain/risk.py`, `backend/app/services/quant/monte_carlo.py`, `backend/app/services/quant/risk_metrics.py`, `tests/test_sprint3b4_monte_carlo_risk.py` (110 tests). Math spec §7.1/§8.1, test strategy §5. No migration, no API route, no frontend, no broker/execution code, no ML.

**Mandatory requirements → implementation:**

| Requirement | Where |
| :--- | :--- |
| Separate P and Q; risk-neutral drift only for valuation; explicit real-world drift for P | `simulate_gbm` refuses rate/carry under P and drift/drift source under Q; Q valuation refuses P; MC VaR refuses Q (`UNSUPPORTED_ASSUMPTION`) |
| Record RNG algorithm, seed, software versions, parameters, input hashes | `RiskProvenance` on every result; MC VaR carries the simulation seed and its input hash |
| Define PnL, horizon, confidence, tail conventions | `domain/risk.py` docstring, `VaRESResult` fields, math spec §8.1 |
| Fully reprice nonlinear options under MC | `reprice_portfolio` uses the approved `pricing.model_price` per scenario (historical and MC); parametric refuses option books |
| No blind √h | historical refuses `SQRT_TIME_IID`; parametric allows it only for Normal with Ljung-Box p ≥ 0.05 on returns and squared returns, disclosed |
| Point-in-time cutoffs and source provenance | all `MarketInput`s, returns, rate publications and backtest realizations must be at or before `as_of_utc` (equality allowed, nothing filtered); sources recorded and sentinel sources refused |
| Fail closed | `INVALID_INPUT` / `INSUFFICIENT_SAMPLE` / `UNAVAILABLE` / `UNSUPPORTED_ASSUMPTION`; no function raises on invalid public inputs |
| No path represented as a forecast | `is_forecast: Literal[False]`, `SIMULATED_SCENARIO_NOT_FORECAST` everywhere |

**Implementer decisions for review:**

1. **(a) GBM only.** MJD and stationary block bootstrap appear in planning §7 but not in the authorized list; not implemented.
2. **(b) Per-option rates.** Each option needs its own `RateProvenance` (`option_rates[position_id]`) whose `contract_days` equals its days to expiry, mirroring the approved `valuation.value_option` rule; the rate and IV are held constant over the horizon (disclosed).
3. **(c) Options expiring within the horizon** are refused (`OPTION_EXPIRES_WITHIN_HORIZON`) rather than settled at intrinsic, because settlement pricing is not modelled.
4. **(d) Two horizons.** Monte Carlo dynamics use `horizon_years` with an explicit `time_basis` (e.g. `TRADING_252`); option time decay uses the explicit calendar `horizon_calendar`. The caller states both; nothing is inferred.
5. **(e) `LOW_TAIL_SAMPLE`.** Fewer than 10 tail observations makes historical/MC results `DEGRADED`; 99 % historical VaR on 250–999 days is therefore `DEGRADED`, by design.
6. **(f) Futures position value.** `portfolio_value_t0` for an underlying position is the notional `q·S_0` (for futures, the mark-to-market notional, not a cash value).
7. **(g) Antithetic paths are refused for VaR** (paired, not independent scenarios) but allowed for Q valuation with pair-averaged SE.
8. **(h) Parametric Student-t** uses MLE (`scipy.stats.t.fit`); method-of-moments was not added.

**Preservation:** a test pins the LF-normalized SHA-256 of `pricing.py`, `greeks.py`, `iv_solver.py`, `valuation.py`, `rates.py`, `volatility.py`, `statistics.py`, `services/quant/__init__.py`, `domain/quant.py`, `domain/analytics.py`. Migration head stays `20261215_0012`.

---

## 11. Independent Review Correction R12 — Rate Provenance Validation (2026-12-16)

**Defect (reproduced on the delivered 3B.4 code):** `monte_carlo.rate_problem()` compared `RateProvenance.publication_ts_utc` with `as_of_utc` without checking timezone awareness (a naive timestamp raised `TypeError: can't compare offset-naive and offset-aware datetimes` out of Q `simulate_gbm()`), and did not check `source_reference` (a Q simulation with `source_reference="UNKNOWN"` returned `VALID`).

**Correction:** `rate_problem()` now checks, before any comparison, that a non-`None` `publication_ts_utc` is timezone-aware; rejects publication after `as_of_utc` (equality allowed); and rejects a non-string, blank, whitespace-only or sentinel `source_reference` via the existing `domain.quant.is_blank_or_sentinel`. All failures are `INVALID_INPUT` with a named reason; the fix covers Q simulation and both VaR/ES paths with options because they share this helper. Math spec §7.2.

**Scope:** `backend/app/services/quant/monte_carlo.py` (`rate_problem()` only), new `tests/test_sprint3b4_r12_rate_provenance.py` (28 tests), docs. No other code changed; `risk_metrics.py`, `domain/risk.py` and the 110 existing 3B.4 tests are unchanged; approved 3B.1–3B.3 modules remain byte-identical (SHA-256 pins pass); no migration, API route or frontend change.



---

## 12. Slice 3B.5 — API & Terminal Integration (2026-12-16; corrections in §13)

**Delivered:** eight read-only `GET /api/v1/quant/*` routes (`backend/app/api/v1/quant.py`), a thin data/rate facade (`backend/app/services/quant/facade.py`), `QuantRequestError` and `/quant` error handlers, and the `/quant` terminal view with five panels. Contracts in `SPRINT3B_API_CONTRACTS.md` §4; deviations in §4.3.

**Implementer decisions for review:**
1. **GET instead of the proposed POST** (Sprint 1 read-only invariant and CORS policy). A decision card was put to the user; GET was implemented as the recommended option.
2. **`chain-analytics` and `iv-surface` deferred:** they need a forward-reference service (futures matching or put-call parity) that no approved slice provides.
3. **Explicit-constant rate references are required at the API** (`USER_EXPLICIT_CONSTANT` with a blank or sentinel `explicit_reference` → 422).
4. **No published rate at pricing time → `RATE_BENCHMARK_UNAVAILABLE`** from the facade (the approved service, given no observations and no entitlement, reports `ENTITLEMENT_REQUIRED` first).
5. **Display entitlement gates computation** on stored bars (existing `require_source_display_entitlement`).
6. **Bars with non-finite or non-positive OHLC in the window are rejected (`DATA_QUALITY_REJECTED`)**, not dropped.

**Observations on approved code (documented, not changed):**
- **O1 — Sprint 1 route invariant is vacuous under the locked FastAPI 0.165.2.** `tests/test_virtual_only_isolation.py::test_fastapi_exposes_zero_execution_routes` iterates `app.routes` for `APIRoute` objects; FastAPI 0.165 nests included routers, so the list is empty and the test passes without checking any route. 3B.5 adds a non-vacuous OpenAPI-based check of the whole API surface (`test_whole_api_surface_is_read_only`, ≥ 20 paths, all GET). The Sprint 1 test was not edited; correcting it needs architect authorization.
- **O2 — `RateSelectionService` accepts a blank or sentinel `explicit_reference`** for `USER_EXPLICIT_CONSTANT` (blank becomes the label `USER_EXPLICIT_CONSTANT`; `"UNKNOWN"` is kept). Not a calculation defect; the API blocks it (decision 3). Engine unchanged.

**Preservation:** no change to any 3B.1–3B.4 engine module or test; SHA-256 pins pass; no migration (head `20261215_0012`).


---

## 13. Independent Review Corrections R13–R14 (2026-12-16; approved with Slice 3B.5, §15)

**R13 — future-dated valuation timestamps.** The bar loader rejected an `as_of_utc` after server time, but `rates/resolve`, `options/price-and-greeks`, `options/implied-volatility` (`pricing_ts_utc`) and `monte-carlo/simulate` (`as_of_utc`) did not. A shared `_point_in_time(name, ts)` now requires a timezone-aware value (naive → 422 `INVALID_INPUT`), normalizes it to UTC and rejects anything later than server UTC time (422 `FUTURE_DATED_INPUT`; equality allowed). The clock is a module-level `_utc_now()` so tests inject a fixed instant. The bar loader uses the same helper (same rule as before). Effects: published rates are read only with `publication_ts_utc ≤ pricing_ts_utc ≤ now`; IV quotes stay `≤ pricing_ts_utc`; Monte Carlo market inputs observed after `as_of_utc` are still refused by the approved engine (`INVALID_INPUT` status). Rejections happen before any engine call.

**R14 — query-string size limit.** `QuantQueryLimitMiddleware` (pure ASGI, in `main.py`) checks the raw, percent-encoded query string of every `/api/v1/quant` request against `MAX_QUANT_QUERY_BYTES = 8192` before routing or parsing. Larger requests get 422 `{"error":"QUERY_TOO_LARGE","status":"INVALID_INPUT","details":{"query_bytes","max_query_bytes"}}`; nothing is truncated or partially parsed, so oversized repeated `option_leg` lists are rejected whole and no data load or calculation runs. It is registered inside the CORS middleware, so the 422 carries CORS headers; GET-only routing and other routes are unchanged. No dependency added. (The ASGI server's own request-line limit still applies above this.)

**Scope:** `backend/app/api/v1/quant.py`, `backend/app/main.py`, new `tests/test_sprint3b5_r13_r14.py` (28 tests), docs. No engine, migration, route-method or frontend change; SHA-256 pins pass.

## 14. Independent Review Correction R15 — Cache Prevention (2026-12-16; approved with Slice 3B.5, §15)

**Finding.** Quant routes are GET and their responses can hold portfolio positions, risk estimates, valuation assumptions and research results. The frontend fetches with `cache: "no-store"`, but the backend did not send cache-prevention headers, so a shared cache could keep these responses.

**Correction.** `QuantNoStoreMiddleware` (pure ASGI, in `main.py`, no dependency) wraps `send` for every HTTP request whose path starts with `/api/v1/quant` and sets `Cache-Control: no-store, private` and `Pragma: no-cache` on the response start message, replacing any cache header set further in. It is registered last, so it is the outermost user middleware: it covers route responses, every exception-handler response (request validation, `QuantRequestError` including R13 `FUTURE_DATED_INPUT`, `CapabilityError`), the early R14 `QUERY_TOO_LARGE` response from `QuantQueryLimitMiddleware`, CORS preflights and 404s. Starlette sends the generic `Exception` handler's 500 from `ServerErrorMiddleware`, which sits outside all user middleware, so that `/quant` handler passes the same header constant (`QUANT_NO_STORE_HEADERS`) itself. Non-quant routes are untouched (health route asserted without `Cache-Control`/`Pragma`).

**Unchanged.** Route methods (GET only), R13/R14 behaviour and their tests, CORS configuration, approved engines and their SHA-256 pins, migrations, frontend.

**Scope:** `backend/app/main.py`, new `tests/test_sprint3b5_r15_cache_headers.py` (14 tests), docs.

## 15. Owner Approval of Slice 3B.5 (2026-12-16, decision D1)

The project owner approved Slice 3B.5, including corrections R13, R14 and R15, on 2026-12-16 (decision D1 in `docs/DECISION_REGISTER.md`). Slices 3B.1–3B.5 are therefore approved and closed; Sprint 3B is complete.

**Evidence of record (unchanged):** the last full developer-machine run, `scripts\verify_and_package.cmd` 2026-12-16 13:52:47–13:58:05 IST, all 23 steps exit 0 — pytest 671 passed, ruff clean, mypy clean (70 files), frontend typecheck/lint pass, Vitest 19 passed, build 9/9 pages, Alembic head `20261215_0012` with fresh-DB round trip. R13–R14 had been accepted as implemented by the independent architect pending final review; R15 approval is the owner's decision and no separate independent re-review of R15 is recorded. No test count or verification claim was changed by this approval.
