# AstraQuant — Sprint 3B Verification & Test Strategy (`PROPOSED`)

**Document Status:** Sprint 3B Planning Deliverable. Rows for rates, pricing, Greeks and IV are implemented and approved (Slices 3B.1/3B.2, closed 2026-12-15). Rows for volatility and statistics are implemented in Slice 3B.3 (see §3) with corrections R8–R11 (§4), approved and closed 2026-12-15. Monte Carlo and VaR/ES rows are implemented in Slice 3B.4 (see §5) with correction R12 (§6), approved. Slice 3B.5 API and terminal integration tests are in §7 (corrections R13–R15 in §7.3–§7.4); Slice 3B.5 APPROVED and CLOSED by the project owner (decision D1, 2026-12-16), including R13–R15.  
**Rule:** Every mathematical and statistical function must be verified deterministically in `tests/` with explicit reference checks, edge cases, finite-difference checks, and fail-closed tests before any Sprint 3B implementation is signed off.

---

## 1. Master Test Matrix & Numerical Tolerances

| Component | Test Suite Category | Specific Verification Cases | Acceptance Tolerance & Criterion |
| :--- | :--- | :--- | :--- |
| **Reference Rates (`rates.py`)** | Licensing, Calendar & Point-in-Time | - FBIL `APPROVED=False`/unlicensed blocked (`CapabilityError` / `422`)<br>- FBIL intra-day lookahead before `10:45 IST` (pre-`2025-08-04`) vs before `12:45 IST` (post-`2025-08-04`) blocked<br>- FBIL `is_fallback_repeat` propagated; `>14d` stale RBI 91d T-Bill -> `UNAVAILABLE`<br>- `ACT/365` continuous conversion exact check ($y = 0.065, d = 91$) | Zero silent `0%` fallback; bit-exact `r_cc` match to `1e-12` |
| **Black-76 & BSM Pricing (`pricing.py`)** | Textbook / Closed-Form Reference | - Black-76 (`F=25000, K=25000, r=0.065, T=30/365, sigma=0.18`): $C=P=511.880263$<br>- BSM (`S=100, K=100, r=0.05, q=0.02, T=0.5, sigma=0.20`): $C=6.307635, P=4.833643$<br>- Put-Call Parity ($C_{76}-P_{76} = DF(F-K)$; $C_{\text{BSM}}-P_{\text{BSM}} = S e^{-qT} - K e^{-rT}$) | Absolute error $\le 10^{-6}\text{ INR}$; parity residual $\le 10^{-9}\text{ INR}$ |
| **Black-76 / BSM Boundary & Stress** | Limiting & Domain Cases | - $T=0$: exact intrinsic payload & `EXPIRED`<br>- $\sigma=10^{-13}$: discounted intrinsic<br>- Extreme tails ($K=100$ vs $F=25000$, $d_1 > 40$): no `NaN`/`Inf`<br>- `AMERICAN` exercise or negative inputs -> `UNAVAILABLE` / `INVALID_INPUT` | Exact intrinsic match to `1e-12`; zero `NaN`/`Inf` |
| **Analytical Greeks (`greeks.py`)** | Finite-Difference Cross-Validation | - Central differences ($\Delta, \Gamma, \mathcal{V}, \Theta_{\text{ann}}, \rho$) across ITM/ATM/OTM for both Black-76 and BSM<br>- Verify Black-76 $\rho < 0$ for both CE/PE while BSM $\rho_{\text{CE}} > 0$ and $\rho_{\text{PE}} < 0$<br>- Verify `theta_daily == theta_annual / 365` and `vega_1pct == 0.01 * vega_unit` | Analytical vs finite-diff relative error $\le 10^{-5}$ (and $\le 10^{-6}$ absolute for near-zero wings) |
| **Implied Volatility (`iv_solver.py`)** | Round-Trip & Arbitrage Bounds | - Invert prices generated from $\sigma \in \{0.02, 0.18, 0.85, 2.50\}$ across deep ITM/ATM/OTM & short $T=1/365$<br>- Price $< \text{intrinsic}$ or $\ge \text{upper bound}$ -> `OUT_OF_BOUNDS`<br>- Expired $T=0$ -> `EXPIRED`; crossed/stale BBO -> `UNAVAILABLE` | Recovered $\|\hat{\sigma} - \sigma_{\text{true}}\| \le 10^{-7}$ (deep wing $\le 10^{-5}$); residual $\le 10^{-6}\text{ INR}$ |
| **Volatility & IV Surface (`volatility.py`)** | Known Series & Sparse Support | - Constant log-return volatility check; known Parkinson ratio test vs Brownian range expectation<br>- Intraday RV excludes overnight jump vs close-to-close<br>- Surface returns `UNAVAILABLE_OUTSIDE_SUPPORT` beyond `[K_min, K_max]`, flags `<3` strikes `UNAVAILABLE` | Sample std check to `1e-12`; zero out-of-support extrapolation |
| **Statistics & Hurst (`statistics.py`)** | Synthetic Process Benchmarks | - White-noise i.i.d. ($N=2048$): DFA $H \in [0.42, 0.58]$, ADF rejects unit root<br>- Random walk integrated process: DFA $H \approx 0.5$ on returns / $>0.85$ on levels; ADF non-stationary<br>- Known fBm / AR(1) mean-reverting ($\phi=-0.6$) vs persistent series separates $H < 0.45$ vs $H > 0.65$<br>- $N < 256$ returns `INSUFFICIENT_SAMPLE_UNAVAILABLE` | Deterministic with fixed seed; strict CI inclusion & $N$-guard |
| **Monte Carlo (`monte_carlo.py`)** | Reproducibility & Weak Convergence | - Same `seed` -> bit-identical paths across runs; different seeds differ<br>- Risk-neutral discounted terminal payoff $e^{-rT} \mathbb{E}[\max(S_T - K, 0)]$ converges to analytical BSM within $2.5\times SE$<br>- Antithetic reduces $SE$ vs standard Monte Carlo on monotonic payoffs | Exact bitwise determinism on equal seeds; MC SE within analytical bound |
| **VaR & Expected Shortfall (`risk_metrics.py`)** | Known Distribution & Backtesting | - Synthetic $\mathcal{N}(0, 0.015^2)$ ($N=100,000$): Parametric Normal `95%`/`99%` VaR (`0.0246728`, `0.0348952`) & ES (`0.0309407`, `0.0399782`) match closed-form & Historical sim within `1e-3`<br>- Student-$t$ ($\nu=4$) ES exceeds Normal ES cleanly (`ES > VaR` monotonic invariant)<br>- Kupiec POF rejects systematic underestimation (`10%` exceptions on `95%` VaR); missing return gaps fail closed | Exact formula match `1e-8`; `ES >= VaR` strictly held |

---

## 2. Fail-Closed Integration Verification

- Test FastAPI `/api/v1/quant/*` endpoints enforce `ProviderEntitlement` (`FBIL` denied -> `422`), `DataCapabilityProfile` (`option_chain_available=False` -> `422`), `DataQualityEvent` (`OPEN SEQ_GAP` -> explicit `GAP_AFFECTED` / blocked), and zero live broker / execution endpoints remain intact (`tests/test_virtual_only_isolation.py`).

---

## 3. Slice 3B.3 Implemented Test Coverage (`tests/test_sprint3b3_volatility_statistics.py`, 34 tests)

All inputs are deterministic (NumPy `PCG64` seeds) or hand-built series with closed-form references computed independently inside the tests.

| Area | Verification | Tolerance / Criterion |
| :--- | :--- | :--- |
| Close-to-close | Alternating ±a returns → `a·sqrt(n/(n−1))`; random series vs `np.std(ddof=1)`; explicit `periods_per_year`/`time_basis` | `1e-12` |
| Close-to-close guards | `< 20` returns → `INSUFFICIENT_SAMPLE`; NaN, ≤ 0, unordered, naive timestamps, bad `periods_per_year` → `INVALID_INPUT`; gap → `DEGRADED DATA_GAP`; stale → `DEGRADED STALE_DATA` (value kept) | exact status |
| Rolling | Each window equals an independent close-to-close estimate on the same slice; window/step guards | `1e-15` |
| Parkinson | Constant range → `ln(H/L)/sqrt(4 ln 2)`; fine-grid GBM (σ = 0.20) recovers σ ∈ (0.17, 0.20) (downward bias disclosed); inconsistent/non-positive OHLC → `INVALID_INPUT`; `H == L` → `DEGRADED ZERO_RANGE_BARS` | `1e-14` / band |
| Realized vol | 75 × 5-min bars: `RV = 74e-6`, `sigma = sqrt(252·RV)`, overnight `ln(105/100)` separate and excluded; coverage 0.8 → `DEGRADED`, 0.4 → `INSUFFICIENT_SAMPLE`; out-of-session, off-grid, non-divisor interval → `INVALID_INPUT` | `1e-15` |
| IV surface | Observed grid, `ln(K/F)`, put-call spreads; interior interpolation linear in log-moneyness and tagged `INTERPOLATED/is_inferred/INTERIOR_LINEAR_LOG_M`; 4 out-of-support strikes → `UNAVAILABLE_OUTSIDE_SUPPORT`; unobserved expiry → no cross-maturity interpolation; stale/unusable quotes excluded and counted; `< 3` strikes → `SPARSE_CHAIN`; DEGRADED source IV propagates to slice and interpolated points; expired slice and duplicate strikes fail closed | `1e-15`; zero extrapolation |
| Moments & JB | Independent closed-form `G1`, `G2`, `JB`, `p = exp(−JB/2)`; guards (n < 30, zero variance, Inf) | `1e-12` |
| Ljung–Box | Closed-form `Q(h)` at lags 1/5/10 on AR(1) φ = 0.4; white noise not rejected | `rel 1e-10` |
| ADF / KPSS | White noise (N = 2048): ADF p < 0.01, KPSS p ≥ 0.05 with `kpss_pvalue_bound = AT_LEAST`; random walk: ADF p > 0.10, KPSS p ≤ 0.05 | deterministic |
| DFA Hurst | White noise H ∈ [0.42, 0.58], R² > 0.95; AR(1) φ = −0.6 → H < 0.45; exact Davies–Harte fGn H = 0.8 → 0.8 ± 0.06 (> 0.65), fGn H = 0.3 → 0.3 ± 0.06; levels give α ≈ H + 1 (> 0.85) documenting integration order | bands |
| R/S Hurst | White noise ∈ [0.45, 0.65]; fGn 0.8 → > 0.65; small-sample bias disclosed | bands |
| Hurst guards | N = 255 → `INSUFFICIENT_SAMPLE`; N = 300 → `DEGRADED LOW_CONFIDENCE_SAMPLE`; N = 600 → `VALID`; NaN, unknown method, zero variance → `INVALID_INPUT` | exact status |
| Bootstrap | Same seed → bit-identical CI; different seed differs; white-noise Hurst CI contains 0.5; mean CI width consistent with SE; failures counted → `UNAVAILABLE` when > 10 % | exact |
| Variance ratio | Closed-form VR(2); white noise |z|, |z*| < 3 and z ≈ z*; AR(1) φ = −0.6 → VR < 0.6, z* < −3 | `rel 1e-12` |
| Reproducibility | Same inputs → same `inputs_sha256`; any change in data, parameter or seed → different hash | exact |
| Purity | `volatility.py`, `statistics.py`, `domain/analytics.py` import no FastAPI / SQLAlchemy / Starlette | AST check |

---

## 4. Slice 3B.3 Independent Review Corrections R8–R11 (`tests/test_sprint3b3_review_corrections.py`, 60 tests incl. parametrized cases: 51 for R8–R10, 9 for R11)

The original 34 tests in `tests/test_sprint3b3_volatility_statistics.py` are unchanged and still pass. Full suite: 425 tests (365 + 51 + 9).

| Req. | Verification | Criterion |
| :--- | :--- | :--- |
| R8.1 | `periods_per_year ∈ {0, 0 (int), −252, NaN, +Inf, −Inf}` on close-to-close, Parkinson, intraday RV (and rolling) | `INVALID_INPUT`, reason names `periods_per_year`, no sigma, no NaN/Inf |
| R8.2 | `min_returns ∈ {0, 1, −3}` with 1 return | `INVALID_INPUT` (previously NaN from `ddof=1`) |
| R8.3 | `min_bars = 0` with empty and non-empty bars | `INVALID_INPUT` (previously `IndexError` on empty) |
| R8.4 | `min_strikes ∈ {0, −1}` with an empty chain and an all-unusable chain | surface `INVALID_INPUT`, no slices (previously `IndexError`) |
| R8.5 | `max_quote_age = −1 s`; `0 s` accepted (all quotes stale → `UNAVAILABLE`) | `INVALID_INPUT` / never invalid at 0 |
| R8.6 | Negative / non-`timedelta` `max_gap`, `max_staleness` on close-to-close, Parkinson, rolling; `max_gap = 0` accepted | `INVALID_INPUT`; zero → `DEGRADED DATA_GAP` |
| R8.7 | Naive `as_of_utc` on close-to-close, Parkinson (with and without `max_staleness`) and IV surface | `INVALID_INPUT` (previously `TypeError` on comparison) |
| R8 other | rolling `window=19`, `step=0`; `bar_interval_minutes ∈ {0, −5, 7, 2.5}`; `previous_session_close ∈ {0, −1, NaN, Inf}`; empty `time_basis` | `INVALID_INPUT` |
| R8 hash | Valid default calls reproduce the pre-correction `inputs_sha256` for close-to-close, Parkinson, IV surface | exact SHA-256 |
| R9.1/R9.2 | Future CE / future PE quote (`as_of + 1 s`) | excluded, `n_excluded = 1`, `FUTURE_DATED_QUOTES_EXCLUDED` on slice and surface, slice `DEGRADED` (not invalid), support not widened, other side `VALID` |
| R9.3 | Future quote at an existing historical strike with a different IV | historical IV kept (`0.15`), no duplicate-strike invalidation, interpolation identical to the clean surface, spread uses historical IV |
| R9.4 | Future PE at a strike with only a historical CE; all-future PE side | no spread at that strike; no spreads at all; PE slice `UNAVAILABLE`, `n_excluded = 3` |
| R9.5 | Naive `quote_ts_utc` | surface `INVALID_INPUT`, reason names `quote[6] quote_ts_utc`, no slices |
| R9.6 | Naive `expiry_ts_utc` | surface `INVALID_INPUT`, reason names `quote[0] expiry_ts_utc` |
| R9.7 | Historical chain + 4 future quotes vs the clean chain | identical points, support, interpolation and spreads; quote at exactly `as_of` is used; deterministic hash covering all 10 inputs; `n_used = 6` |
| R10.1 | `ci_level ∈ {0, 1, 1.5, −0.1, NaN, Inf}` | `INVALID_INPUT`, no H, no CI |
| R10.2 | `n_boot ∈ {−1, −100, 10, 49}` | `INVALID_INPUT` |
| R10.3 | `mean_block_length ∈ {0, 0.5, −3, NaN, Inf}` (Hurst and direct bootstrap) | `INVALID_INPUT` |
| R10 other | `min_box = 0`, `n_scales = −1`, `seed = −1` | `INVALID_INPUT` (previously NumPy `ValueError`) |
| R10 propagation | Forced BootstrapCI `INVALID_INPUT` / `INSUFFICIENT_SAMPLE` / `UNAVAILABLE` | Hurst `DEGRADED`, H preserved, `ci_lower/ci_upper/ci_level = None`, `ci_status` propagated, `BOOTSTRAP_CI_UNAVAILABLE`, reason names the status |
| R10.4 | Bootstrap with N = 20 (< 30); Hurst with N = 200 and `n_boot = 100` | `INSUFFICIENT_SAMPLE`, no bounds |
| R10.5 | 11 of 100 replicates fail (deterministic injection) | Hurst `DEGRADED`, H preserved, no bounds, `ci_status = UNAVAILABLE`, `ci_n_failed = 11`; boundary: exactly 10 failures keeps a disclosed CI (`ci_status = DEGRADED`) |
| R10.6 | Successful seeded bootstrap (`n_boot = 100`, seed 11, N = 2048) | `VALID`; H, bounds equal pre-correction values to `rel 1e-12`; `inputs_sha256` identical |
| R11.1 | One future-dated close (`as_of = obs[29]`, `obs[30]` after it) | `INVALID_INPUT`, reason `FUTURE_DATED_OBSERVATION: 1 observation(s)`, names `observation[30]` and its timestamp and the cutoff; no sigma |
| R11.2 | Three future-dated closes; ten future-dated closes | `INVALID_INPUT` naming `observation[28..30]`; not filtered (`n_used = 0`); exact count `10` with `(+5 more)` |
| R11.3 | One future-dated OHLC bar | `INVALID_INPUT`, `1 bar(s)`, names `bar[29]` |
| R11.4 | Four future-dated OHLC bars | `INVALID_INPUT`, names `bar[26..29]` |
| R11.5 | Last observation exactly at `as_of_utc` (with `max_staleness = 0`) | `VALID`; sigma identical to the `as_of_utc = None` result |
| R11.6 | Historical series with `as_of` after the last observation | `VALID`; sigma and `inputs_sha256` equal the pre-R11 values (`rel 1e-12` / exact) |
| R11.7 | Stale-but-historical → `DEGRADED STALE_DATA`; future-dated with a staleness limit → `INVALID_INPUT` (no warnings); fresh → `VALID` | exact status |
| R11.8 | Naive `as_of_utc` inside the series range | `INVALID_INPUT` naming `as_of_utc` (not a future-date reason) |
| R11.9 | `as_of_utc = None`, including a series shifted 10 years into the future; rolling windows | `VALID`, unchanged sigma and hash |

## 5. Slice 3B.4 Monte Carlo, VaR/ES & Backtesting (`tests/test_sprint3b4_monte_carlo_risk.py`, 110 tests incl. parametrized cases)

All earlier tests are unchanged. Full suite: 535 tests (425 + 110). Synthetic data only (labelled `TEST_ONLY_*`); seeds fixed.

| Area | Verification | Criterion |
| :--- | :--- | :--- |
| Reproducibility | Same seed twice; different seed | bit-identical terminal levels and `inputs_sha256`; different seed → different paths and hash |
| Seed policy | `seed ∈ {None, −1, 1.5, True, "42"}` | `INVALID_INPUT`, no paths |
| Provenance | simulation provenance | `S3B_RISK_V1`, `numpy.random.Generator(PCG64)`, seed, {python, numpy, scipy} versions, measure/drift/timestamps in parameters, drift and vol sources, 64-hex hash, `n_used` |
| Not a forecast | P and Q summaries; attempt `is_forecast=True` | `is_simulation=True`, `is_forecast=False`, `SIMULATED_SCENARIO_NOT_FORECAST`; `ValidationError` |
| GBM math | 100 000 paths, 10 steps, μ = 0.08, σ = 0.15, T = 0.5 | analytic `E[S_T]`, |z| < 4, CI contains mean, log-return mean within 4 SE and std within 1 % |
| GBM limits | σ = 0 → deterministic `S_0 e^{μT}`, zero drawdown; stored paths shape, `paths[:,0] = S_0`, last column = terminal, drawdown quantile = recomputed | exact / `allclose` |
| Q valuation | Futures CE/PE vs `black76_price`; spot CE/PE (q = 1.2 %, antithetic) vs `bsm_price` | within 3.5 SE; `discount_factor = e^{−rT}` |
| Antithetic | 40 000 paths plain vs antithetic; odd `n_paths` | smaller SE; `INVALID_INPUT` |
| P/Q separation | P with rate or carry; P without drift / NaN drift / no or sentinel drift source; Q with drift or drift source; Q without rate; Q TRADING_252; FUTURES carry; horizon ≠ rate days; SPOT without carry; P valuation | `UNSUPPORTED_ASSUMPTION` / `INVALID_INPUT` with named reason |
| Point-in-time | s0 / sigma observed after `as_of`; rate published after `as_of`; sentinel source; naive `as_of`; input at exactly `as_of` | `INVALID_INPUT` `FUTURE_DATED_INPUT`; equality `VALID` |
| Closed forms | Normal μ = 0, σ = 0.015 | VaR/ES 95 % 0.02467280 / 0.03094069, 99 % 0.03489522 / 0.03997821 (abs 5e-8) |
| Student-t ES | ν ∈ {2.5, 4, 10}, α ∈ {0.95, 0.99} vs numerical integral of the quantile function; ν = 2 | rel 1e-6; `ValueError` |
| Empirical | losses 1..1000, α = 0.99 | VaR 990.01, ES = mean(991..1000), CI brackets VaR |
| Historical | linear book vs manual quantile; option book (short CE, long PE, futures) vs manual per-scenario `model_price` revaluation; overlapping 5-day compounded returns; differs from delta-only | rel 1e-12 / 1e-10 |
| Historical fail-closed | √h; future-dated return (listed); return at `as_of` allowed; gap > max_gap; stale; NaN; ≤ −1; unordered; too few | `UNSUPPORTED_ASSUMPTION` / `INVALID_INPUT` / `UNAVAILABLE` / `INSUFFICIENT_SAMPLE`, no VaR/ES |
| Sample quality | 99 % on 500 days (5 tail points); 150 days with min 100; outlier −25 % | `DEGRADED LOW_TAIL_SAMPLE`; `DEGRADED BELOW_RECOMMENDED_SAMPLE`; outlier counted and kept in PnL |
| Portfolio checks | option expiring within horizon; BSM on FUTURES; missing rate; rate days mismatch; future-dated IV; duplicate ids; rate for a non-option; empty; unverified rate | named `UNSUPPORTED_ASSUMPTION` / `INVALID_INPUT`; unverified → `DEGRADED` |
| Confidence | {0.9, 0.975, 1.0, NaN, True} | `INVALID_INPUT` |
| Parametric | Normal long/short vs closed form; option book; √h with i.i.d. data (exact formula); √h with AR(1) data; √h with Student-t; Student-t on t(4) data (ν in (2, 10), ES > Normal ES, VaR = closed form); Cauchy data | rel 1e-12; `UNSUPPORTED_ASSUMPTION` (`INVALID_DISTRIBUTION` for ν ≤ 2) |
| Monte Carlo VaR | linear book vs lognormal analytic quantile; option book vs manual full revaluation; Q, antithetic, `as_of` mismatch, failed simulation; 200 paths at 99 % | analytic within order-statistic CI; rel 1e-12; refusals; `DEGRADED MC_CONVERGENCE_NOT_REACHED` |
| Hashes | same inputs twice; one return changed | identical / different `inputs_sha256` |
| Backtesting | 250 days, 5 exceptions (one cluster) vs hand-computed Kupiec, Christoffersen and CC; zero exceptions; 50 / 150 obs; look-ahead forecast; realized after `as_of`; unordered | exact LR and p-values, transition counts (240, 4, 4, 1); finite LR; `INSUFFICIENT_SAMPLE` / `DEGRADED`; `INVALID_INPUT` |
| Purity / preservation | AST imports of the 3 new modules; SHA-256 (LF-normalized) of 10 approved 3B.1–3B.3 modules | no FastAPI/SQLAlchemy/HTTP/broker imports; hashes unchanged |

## 6. Slice 3B.4 Correction R12 (`tests/test_sprint3b4_r12_rate_provenance.py`, 28 tests incl. parametrized cases)

The 110 tests in `tests/test_sprint3b4_monte_carlo_risk.py` and all earlier tests are unchanged. Full suite: 563 tests (535 + 28). Each of 9 rate cases is run through three paths: Q-measure `simulate_gbm()`, `historical_var_es()` with an option position and `monte_carlo_var_es()` with an option position (27 tests), plus one regression pin.

| Case | Rate provenance | Expected (all three paths) |
| :--- | :--- | :--- |
| Naive publication | `publication_ts_utc` without tzinfo | `INVALID_INPUT` "publication_ts_utc must be timezone-aware" — no `TypeError` (pre-R12: `TypeError`) |
| Aware future publication | `as_of_utc + 1 s` | `INVALID_INPUT` `FUTURE_DATED_INPUT: rate published` |
| Publication = `as_of_utc` | aware, equal | `VALID` |
| Historical publication | aware, 2026-12-09 12:30 UTC | `VALID` |
| Empty source | `""` | `INVALID_INPUT` "rate.source_reference must be a real source reference" (pre-R12: `VALID`) |
| Whitespace source | `"   "` | `INVALID_INPUT` (pre-R12: `VALID`) |
| Sentinel source | `"UNKNOWN"`, `" n/a "` | `INVALID_INPUT` (pre-R12: `VALID`) |
| Valid source | non-sentinel reference | `VALID` |
| Regression | valid Q simulation, historical and MC VaR/ES with an option | `inputs_sha256`, mean terminal, VaR and ES equal the values computed on the pre-R12 code (exact) |

Invalid VaR/ES results carry no VaR/ES and a reason prefixed `option opt1: `. On the pre-R12 code the new file gives 15 failed, 13 passed (5 invalid cases × 3 paths).


## 7. Slice 3B.5 API & Terminal Integration

### 7.1 Backend (`tests/test_sprint3b5_quant_api.py`, 66 tests incl. parametrized cases)

Fixture: SQLite migrated to head (`20261215_0012`), synthetic sources with an APPROVED display entitlement, 620 seeded daily GBM bars for an INDEX, a FUTURE and an OPTION-class instrument, an un-entitled source, a source with one zero close, and simulated VERIFIED RBI T-bill rows (labelled TEST_ONLY) published weekly.

| Area | Cases | Expected |
| :--- | :--- | :--- |
| Route inventory / read-only | the 8 `/quant` paths via OpenAPI; whole API surface; POST/PUT/PATCH/DELETE | GET only; no forbidden execution fragments; 405 |
| Regression (no API math) | price-and-greeks, historical vol, statistics (Hurst DFA/RS, VR), P simulation, historical VaR/ES | response JSON equals the direct engine call on the same inputs (exact) |
| Rates | published RBI rate; pricing before any publication; 60 days after last publication; unlicensed FBIL; explicit params with a published policy; blank / sentinel explicit reference; naive timestamp | VALID provenance with source reference; `RATE_BENCHMARK_UNAVAILABLE`; `RATE_BENCHMARK_STALE`; `UNAVAILABLE`; `INVALID_INPUT` |
| Validation | negative/zero/NaN/inf numbers, bad enums, missing `rate_policy`, BSM without dividend yield | 422 `INVALID_INPUT`, errors sanitized to `loc`/`msg`/`type` |
| Point-in-time | as-of on a bar and between bars; as-of after server time; IV quote after pricing time; stale quote | last bar ≤ as-of; `FUTURE_DATED_INPUT`; stale flagged, IV not VALID |
| Data availability / entitlement | no bars before as-of; source without entitlement; zero close in window; unknown instrument / source; option-class underlying | `DATA_UNAVAILABLE`; `ENTITLEMENT_NOT_REGISTERED`; `DATA_QUALITY_REJECTED`; `INSTRUMENT_NOT_FOUND` / `DATA_SOURCE_NOT_FOUND`; `UNSUPPORTED_UNDERLYING` |
| Status preservation | 10-bar volatility, 40-bar VaR, expired option, sentinel / future-dated MC inputs | HTTP 200 with `INSUFFICIENT_SAMPLE` / non-VALID / `INVALID_INPUT` status and null values |
| P / Q | P with `rate_policy`; Q without; Q with explicit rate and option | `UNSUPPORTED_ASSUMPTION`; `INVALID_INPUT`; Q result with rate provenance and valuation |
| Limits | lookback 5001; paths×steps; paths above engine max; 11 legs; backtest forecasts 501, window 1001; bootstrap 5 / 5000; confidence 0.90 | 422 (`RESOURCE_LIMIT_EXCEEDED` / `INVALID_INPUT`) |
| Backtest | 250 forecasts | last forecast before as-of; counts consistent; exceptions within range |
| Disclosure | injected internal exception with a DSN in its text | 500 with fixed body; no secret text |
| Frontend contract sync | every field of every `/quant` response schema | declared in `frontend/src/lib/quantTypes.ts` |

### 7.2 Frontend (`frontend/src/__tests__/quant.test.tsx`, 12 tests)

API client (GET only, query building that omits empty values, 422 envelope → typed `QuantApiError` kinds, server bodies not shown); workbench fetches nothing on load and shows empty states; buttons disabled until required inputs; explicit inputs sent; DEGRADED, INSUFFICIENT_SAMPLE, unavailable and rejected states; provenance and freshness shown; `null` shown as "not computed"; P vs Q badges and "not a forecast" banner; VaR/ES confidence, horizon and sample size. Fixtures are controlled test objects; components contain no data.

### 7.3 Corrections R13–R14 (`tests/test_sprint3b5_r13_r14.py`, 28 tests incl. parametrized cases)

Server clock injected (`quant._utc_now` fixed at 2025-05-21 12:00 UTC). For each of `rates/resolve`, `options/price-and-greeks`, `options/implied-volatility` (`pricing_ts_utc`) and `monte-carlo/simulate` (`as_of_utc`): future (+1 day) → `FUTURE_DATED_INPUT`; exact boundary (= now → 200, now + 1 µs → `FUTURE_DATED_INPUT`); historical → 200; naive → `INVALID_INPUT`; `+05:30` offsets normalized (same instant → 200, +1 s → rejected). A rate published 30 min after now is not used (latest usable publication ≤ now) and cannot be reached by a future pricing time; a Monte Carlo input observed after `as_of` keeps the engine's `INVALID_INPUT`; engines are not called on rejection. R14: query at exactly 8192 bytes passes the guard (200); 8193 → `QUERY_TOO_LARGE` with sizes; 200 repeated `option_leg` values rejected whole with no loader, repricing or simulation call (spied); CORS headers present on the 422; non-quant route with a 16 KiB query unchanged (200). Full suite: 657 (629 + 28); earlier tests unchanged.

### 7.4 Correction R15 (`tests/test_sprint3b5_r15_cache_headers.py`, 14 tests)

Each test asserts exactly one `Cache-Control: no-store, private` and one `Pragma: no-cache` header on: a successful price-and-greeks 200; a Monte Carlo 200 carrying the engine's `INVALID_INPUT` status; a request-validation 422; a `QuantRequestError` 422 (naive timestamp); a `CapabilityError` 422 (`FBIL_ON_MIBOR_LATEST_PUBLISHED` without entitlement); an R13 `FUTURE_DATED_INPUT` 422; an R14 `QUERY_TOO_LARGE` 422 (also with CORS headers present); an unknown `/quant` path 404; a CORS preflight (`OPTIONS`) on a `/quant` path; an unexpected-error 500 (engine patched to raise; no internal text leaked). The non-quant health route and a non-quant 404 are asserted to carry neither header. Sanity check: with the middleware and the 500 header removed, 11 of the 14 tests fail. Full suite: 671 (657 + 14); earlier tests unchanged.
