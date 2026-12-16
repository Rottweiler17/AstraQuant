# AstraQuant — Sprint 3B API & Pydantic Contracts (§4 IMPLEMENTED in Slice 3B.5)

**Document Status:** Domain contracts implemented in `backend/app/domain/quant.py`, `domain/analytics.py`, `domain/risk.py` (Slices 3B.1–3B.4, approved). **Slice 3B.5 implements the read-only endpoints in §4** (`backend/app/api/v1/quant.py`; with corrections R13–R15, APPROVED and CLOSED by the project owner (decision D1, 2026-12-16), including R13–R15). §2 is the original planning proposal, kept for traceability; where §2 and §4 differ, §4 is what is built and the deviations are listed in §4.3.  
**Design Rules:** Strict Pydantic v2, Thin Route Handlers, Zero Mixed Greek Conventions, Explicit `calculation_version` / `is_inferred` / `rate_provenance` / `UNAVAILABLE` Fail-Closed Gates  

---

## 1. Common Provenance & Error Envelopes

All quantitative responses embed explicit provenance metadata:

```python
# Implemented as backend.app.domain.quant.RateProvenance (field names below match the code).
class RateProvenanceView(BaseModel):
    benchmark_id: Literal["RBI_TBILL_91D", "FBIL_ON_MIBOR", "USER_EXPLICIT_CONSTANT", "UNAVAILABLE"]
    policy: RatePolicy
    rate_cc: float
    raw_yield_pct: Decimal | None
    day_count_basis: Literal["ACT/365F"]
    compounding: Literal["CONTINUOUS", "SIMPLE_MONEY_MARKET"]
    observation_date: date | None
    effective_date: date | None
    publication_ts_utc: datetime | None
    methodology_version: str | None
    is_fallback_repeat: bool
    is_term_matched: bool            # benchmark-specific: RBI ±7d of 91; FBIL O/N only for 1-day
    is_term_proxy: bool
    tenor_mismatch_days: int | None
    is_synthetic_or_manual: bool     # True for USER_EXPLICIT_CONSTANT
    is_research_override: bool       # True only when an UNVERIFIED observation was used via override
    verification_status: VerificationStatus   # source provenance (independent of maturity suitability)
    source_reference: str
    contract_days: int               # ceil(T*365) the rate was resolved for; must match the contract
```

Every pricing, Greeks and IV result also carries `warnings: list[RateQualityWarning]` (empty only when `VALID`).

**Rate-policy rules:**
- **Explicit policy per research experiment:** every pricing/IV request names one `RatePolicy` (`RBI_TBILL_91D_LATEST_PUBLISHED`, `FBIL_ON_MIBOR_LATEST_PUBLISHED`, or `USER_EXPLICIT_CONSTANT`). There is **no universal default benchmark** and no fallback chain; a missing, stale, unverified or unlicensed selection fails closed (`422`).
- **Benchmark-specific term matching:** `RBI_TBILL_91D` is maturity-matched only when `|contract_days − 91| ≤ 7` (one weekly auction cycle); `FBIL_ON_MIBOR` only when `contract_days = 1`. `contract_days = ceil(T·365)`. Anything else is an explicit term proxy (`is_term_proxy = True`, `tenor_mismatch_days` recorded). `USER_EXPLICIT_CONSTANT` has no tenor and is never term-matched. A proxy is never labelled maturity-matched (enforced by a `RateProvenance` validator).
- **Source provenance ≠ maturity suitability:** `verification_status = VERIFIED` says the observation is a verified published record; `is_term_matched` says its tenor suits the contract. They are independent; both are required for `VALID`.
- **DEGRADED propagation:** price, Greeks and IV are `VALID` only with a VERIFIED **and** term-matched rate. Otherwise the computed result is kept (never silently discarded) but marked `DEGRADED` with every applicable warning: `UNVERIFIED_RATE_PROVENANCE`, `RESEARCH_OVERRIDE_UNVERIFIED_RATE`, `RATE_TERM_MISMATCH` (and, for IV called with a raw rate and no provenance, `RATE_PROVENANCE_MISSING`). A provenance resolved for a different maturity is rejected (`RATE_CONTRACT_DAYS_MISMATCH`, `INVALID_INPUT`).
- **No silent interpolation or substitution:** no curve fitting/interpolation between O/N and 91-day points, and no automatic swap of one benchmark for another.

**Result status taxonomy (implemented `QuantStatus`):** `VALID`, `DEGRADED`, `INVALID_INPUT`, `OUT_OF_BOUNDS`, `NO_CONVERGENCE`, `EXPIRED`, `UNAVAILABLE`. A pricing/Greeks/IV result is `VALID` only when its rate provenance is `VERIFIED` **and** term-matched; otherwise `DEGRADED` with `warnings` (`UNVERIFIED_RATE_PROVENANCE`, `RESEARCH_OVERRIDE_UNVERIFIED_RATE`, `RATE_TERM_MISMATCH`, `RATE_PROVENANCE_MISSING`). Greeks carry the same status and warnings as their valuation.

**BSM inputs:** `dividend_yield` is **required** for `model = BSM` (`0.0` allowed; omitted → `INVALID_INPUT`). It must be omitted or `0.0` for `BLACK76`.

Error responses use AstraQuant's existing `CapabilityError` (`HTTP 422`):
- Missing rate / unlicensed benchmark (`FBIL` without `APPROVED` entitlement and executed `agreement_reference`): `422` `RATE_BENCHMARK_UNAVAILABLE` / `ENTITLEMENT_REQUIRED`
- Only UNVERIFIED observations available without research override: `422` `RATE_BENCHMARK_UNVERIFIED`
- Latest eligible observation older than 14 days: `422` `RATE_BENCHMARK_STALE`
- Stale/gapped option chain dataset: `422` `CAPABILITY_GAP_DETECTED`
- Unsupported exercise style (`AMERICAN`): `422` `UNSUPPORTED_EXERCISE_STYLE`

---

## 2. Proposed Endpoints (planning proposal — superseded by §4)

*(No endpoints alter trading state or place orders.)*

| Method & Path | Purpose | Key Request Fields | Key Response Fields |
| :--- | :--- | :--- | :--- |
| `POST /api/v1/quant/options/price-and-greeks` | Single contract Black-76 or BSM valuation & standardized Greeks | `model` (`BLACK76` \| `BSM`), `contract_type` (`CE` \| `PE`), `exercise_style` (`EUROPEAN`), `forward_or_spot`, `strike`, `pricing_ts_utc`, `expiry_ts_utc`, `volatility`, `dividend_yield` (BSM only), `rate_policy` | `theoretical_price`, `model_used`, `time_to_expiry_years`, `rate_provenance`, `delta`, `gamma`, `theta_daily`, `theta_annual`, `vega_1pct`, `vega_unit`, `rho_1pct`, `rho_unit`, `greek_conventions`, `status`, `calculation_version` |
| `POST /api/v1/quant/options/implied-volatility` | Bracketed Brent IV solver from observed price / BBO mid | `model`, `contract_type`, `forward_or_spot`, `strike`, `market_price`, `price_source` (`BBO_MID` \| `LTP_EXPLICIT`), `pricing_ts_utc`, `expiry_ts_utc`, `rate_policy` | `status` (`VALID` \| `INVALID_INPUT` \| `OUT_OF_BOUNDS` \| `NO_CONVERGENCE` \| `EXPIRED` \| `UNAVAILABLE`), `implied_vol`, `iterations`, `price_residual`, `lower_bound`, `upper_bound`, `rate_provenance`, `calculation_version` |
| `GET /api/v1/quant/options/chain-analytics` | Sprint 3A option-chain scan enriched with matched futures / parity synthetic $F$, IV, & Greeks | `base_symbol`, `expiry_date`, `cadence_sec`, `strikes_around_atm`, `rate_policy`, `source_id`, `as_of_ts_utc` | Rows with `bid`/`ask`/`ltp`/`oi`, `forward_ref`, `forward_source`, `iv`, `iv_status`, `delta`, `gamma`, `theta_daily`, `vega_1pct`, `rho_1pct`, `greeks_inferred=True`, `data_quality_status`, `rate_provenance` |
| `GET /api/v1/quant/volatility/historical` | Historical CC, Parkinson & intraday Realized Volatility over committed bars | `canonical_symbol`, `timeframe`, `window_bars`, `estimators` (`CC`, `PARKINSON`, `REALIZED`), `annualization_days` (`252` default), `as_of_ts_utc` | `realized_vol`, `parkinson_vol`, `cc_vol`, `coverage_ratio`, `overnight_gap_excluded`, `status`, `notes`, `calculation_version` |
| `GET /api/v1/quant/volatility/iv-surface` | Observed IV surface slice & put-call IV skew across master strikes | `base_symbol`, `as_of_ts_utc`, `cadence_sec`, `rate_policy`, `interpolate_interior` (`false` default) | `points` (`expiry_date`, `T_cal`, `strike`, `log_moneyness`, `ce_iv`, `pe_iv`, `ce_status`, `pe_status`, `is_inferred`), `interpolation_policy`, `sparse_warnings` |
| `POST /api/v1/quant/statistics/series` | Distributional moments, Ljung-Box, ADF/KPSS, DFA & R/S Hurst + bootstrap CI | `canonical_symbol` \| `returns`, `as_of_ts_utc`, `hurst_bootstrap_samples`, `seed` | `sample_size`, `mean`, `std`, `skew`, `excess_kurtosis`, `jarque_bera_p`, `ljung_box`, `adf`, `kpss`, `hurst_dfa` (`h`, `ci_low`, `ci_high`, `status`), `hurst_rs`, `variance_ratio`, `caveat="DESCRIPTIVE_FEATURE_NOT_SIGNAL"` |
| `POST /api/v1/quant/monte-carlo/simulate` | Seeded GBM, Merton Jump-Diffusion, or Block Bootstrap path distribution | `process` (`GBM` \| `MERTON_JUMP` \| `BLOCK_BOOTSTRAP`), `initial_level`, `horizon_days`, `n_paths`, `n_steps`, `seed`, `antithetic`, process params | `seed`, `n_paths`, `n_steps`, `mean_terminal`, `std_error`, `ci_95_low`, `ci_95_high`, `quantiles`, `max_drawdown_quantiles`, `is_simulation=True`, `is_forecast=False` |
| `POST /api/v1/quant/risk/var-es` | Historical, Parametric (`NORMAL` \| `STUDENT_T`), or MC VaR/ES + Kupiec/Christoffersen | `method`, `confidence_level` (`0.95` \| `0.99`), `lookback_bars`, `horizon_days`, `seed`, `run_backtest` | `var_loss`, `es_loss`, `confidence_level`, `sample_size`, `horizon_scaling_assumption`, `kupiec_pof_p`, `christoffersen_ind_p`, `outlier_count`, `status` |

---

## 3. Convention Standardization Rules

- **Theta:** Always provide both `theta_daily` (`annual / 365`, INR change for `+1 calendar day` closer to expiry) and `theta_annual` cleanly separated — never unlabeled `theta`.
- **Vega:** Always label `vega_1pct` (`+1%` = `+0.01` vol change) distinctly from `vega_unit` (`+1.00` vol change).
- **Rho:** Always explicitly disclose model (`Black-76`: `-T * V_76` holding $F$ fixed vs `BSM`: carrying spot at $r - q$) and provide `rho_1pct` (`+100 bps`).
- **Implied Vol:** Stored/returned in decimal annualized volatility units (e.g., `0.1850` for `18.50%`), explicitly documented across schema docstrings.


---

## 4. Implemented Endpoints (Slice 3B.5) — `GET /api/v1/quant/*`

All eight routes are `GET` (the Sprint 1 invariant: every API route is `GET`/`HEAD`/`OPTIONS`, CORS allows only those). Handlers validate the query, load point-in-time data through `backend/app/services/quant/facade.py` and call the approved engines; they contain no mathematics. Response models are frozen Pydantic v2 models with `extra="forbid"` and embed the engines' own result models verbatim (field names in `frontend/src/lib/quantTypes.ts`, kept in sync by a test).

### 4.1 Routes

| Route | Engine call | Required query | Response (top level) |
| :--- | :--- | :--- | :--- |
| `/rates/resolve` | `RateSelectionService.select` (via facade) | `rate_policy`, `pricing_ts_utc`, `contract_days`; `explicit_rate_cc` + `explicit_reference` only for `USER_EXPLICIT_CONSTANT` | `status` (`VALID`/`DEGRADED`), `warnings`, `rate_provenance` |
| `/options/price-and-greeks` | `valuation.value_option` | `model`, `contract_type` (`CE`/`PE`), `underlying`, `strike`, `pricing_ts_utc`, `expiry_ts_utc`, `volatility`, `rate_policy`; `dividend_yield` required for `BSM`, rejected (≠0) for `BLACK76` | `contract_days`, inputs echoed, `greek_conventions`, `valuation` (`OptionValuation`) |
| `/options/implied-volatility` | `iv_solver.implied_volatility` | as above minus `volatility`, plus `quote_ts_utc` (≤ `pricing_ts_utc`), `price_source` (`BBO_MID`/`LTP_EXPLICIT`/`EXPLICIT_PRICE`) and `bid`+`ask` / `ltp` / `market_price`; `max_quote_age_seconds` (default 300) | `quote_ts_utc`, `quote_age_seconds`, `quote_is_stale`, `result` (`ImpliedVolResult`) |
| `/volatility/historical` | `volatility.close_to_close_volatility`, `parkinson_volatility` | `canonical_symbol`, `source_id`, `as_of_utc`; `timeframe` (default `1d`), `lookback_bars` (≤ 5000); non-daily bars require `periods_per_year`, `time_basis`, `max_gap_hours` | `data` (`DataWindowView`), `periods_per_year`, `time_basis`, `close_to_close`, `parkinson` |
| `/statistics/series` | `statistics.describe_returns`, `autocorrelation`, `stationarity_tests`, `hurst_exponent` (DFA, RS), `variance_ratio` | data window as above; `hurst_bootstrap_samples` (0 or ≥ engine minimum, ≤ 1000), `seed`, `variance_ratio_q` | `data`, `return_type=LOG`, `n_returns`, `caveat=DESCRIPTIVE_FEATURE_NOT_SIGNAL`, the five results |
| `/monte-carlo/simulate` | `monte_carlo.simulate_gbm` (+ `risk_neutral_european_value` for Q) | `measure`, `underlying_kind`, `s0` + `s0_observed_ts_utc` + `s0_source_reference`, `sigma` + timestamp + source, `horizon_years`, `as_of_utc`, `seed`; P: `real_world_drift` + `drift_source` (a `rate_policy` is refused, `UNSUPPORTED_ASSUMPTION`); Q: `rate_policy` required; optional `option_contract_type` + `option_strike` | `measure`, `measure_note`, `summary` (`SimulationSummary`, paths never returned), `rate_provenance`, `valuation` |
| `/risk/var-es` | `risk_metrics.historical_var_es` / `parametric_var_es` / `simulate_gbm`(P) + `monte_carlo_var_es` | data window; `method`, `confidence` (0.95 / 0.99), `horizon_calendar_hours`; `underlying_quantity` and/or repeated `option_leg=CE|PE,strike,expiry_iso,quantity,implied_vol` (≤ 10) with `iv_observed_ts_utc`, `iv_source_reference`, `rate_policy`; MC needs `seed`, `horizon_years`, `time_basis`, `sigma` + `sigma_observed_ts_utc` + `sigma_source_reference` | `data`, `conventions`, `result` (`VaRESResult`), `simulation`, `option_rates` |
| `/risk/backtest` | `risk_metrics.historical_var_es` per forecast + `backtest_var` (via facade `rolling_historical_backtest`) | data window; `confidence`, `horizon_calendar_hours`, `underlying_quantity`, `estimation_window` (≤ 1000), `max_forecasts` (≤ 500) | `data`, forecast counts and statuses, `conventions`, `result` (`BacktestResult`) |

Underlying kind for VaR/backtest is derived from the Instrument Master: `FUTURE` → `FUTURES` (Black-76 legs); `INDEX`/`EQUITY` → `SPOT` (BSM legs). Other asset classes → `422 UNSUPPORTED_UNDERLYING`.

### 4.2 Errors, statuses and limits
- **HTTP 200 + engine status:** every engine result keeps its own status (`VALID`, `DEGRADED`, `INSUFFICIENT_SAMPLE`, `INVALID_INPUT`, `UNSUPPORTED_ASSUMPTION`, `EXPIRED`, `NO_CONVERGENCE`, …) and `null` values; nothing is substituted.
- **HTTP 422 `{"error","message","status":"INVALID_INPUT","details"}`:** request validation (sanitized to `loc`/`msg`/`type`, no input echo), naive timestamps, `FUTURE_DATED_INPUT` (`as_of_utc` after server time, quote after pricing time), sentinel/blank provenance, unsupported combinations, `RESOURCE_LIMIT_EXCEEDED`, `UNSUPPORTED_UNDERLYING`, `UNSUPPORTED_ASSUMPTION`.
- **HTTP 422 `CapabilityError` envelope (`"status":"UNAVAILABLE"`):** `INSTRUMENT_NOT_FOUND`, `DATA_SOURCE_NOT_FOUND`, `ENTITLEMENT_NOT_REGISTERED` / display not permitted, `DATA_UNAVAILABLE` (no bars at or before `as_of_utc`), `DATA_QUALITY_REJECTED` (non-finite or non-positive OHLC in the window), `RATE_BENCHMARK_UNAVAILABLE` / `_UNVERIFIED` / `_STALE`, `ENTITLEMENT_REQUIRED`, `RATE_SOURCE_AMBIGUOUS`.
- **HTTP 500:** a fixed `{"error":"INTERNAL_ERROR"}` body for `/quant` paths; no exception text, DSN or configuration is returned. Non-`/quant` routes keep FastAPI's default behaviour.
- **Query-string size (R14):** the raw (percent-encoded) query string of any `/api/v1/quant` request is limited to `MAX_QUANT_QUERY_BYTES = 8192` bytes, checked before routing or parsing; larger → 422 `QUERY_TOO_LARGE` (`details.query_bytes`, `details.max_query_bytes`). Repeated `option_leg` values are never truncated: the whole request is rejected.
- **Cache prevention (R15):** every `/api/v1/quant` HTTP response carries `Cache-Control: no-store, private` and `Pragma: no-cache`, whatever its status: 200 (including engine statuses such as `INVALID_INPUT`), every 422 above (including `FUTURE_DATED_INPUT` and `QUERY_TOO_LARGE`), 404 and the generic 500. Any cache header set further in is replaced, not merged. Non-quant routes are unchanged.
- **Limits:** lookback 5000 bars; 10 option legs; `n_paths × n_steps` ≤ 10,000,000 and engine `MAX_PATHS`/`MAX_STEPS`; full repricings (scenarios × legs) ≤ 500,000; backtest forecasts ≤ 500 and window ≤ 1000; Hurst bootstrap ≤ 1000.

### 4.3 Deviations from the §2 proposal (for architect review)
1. **GET instead of POST** for price-and-greeks, implied-volatility, statistics, monte-carlo and var-es: the approved Sprint 1 invariant and CORS policy allow only `GET`/`HEAD`/`OPTIONS`. All are pure computations; inputs travel as query parameters.
2. **`chain-analytics` and `iv-surface` are deferred.** Both need a forward reference per expiry (matched futures or put-call-parity synthetic forward). No approved service provides it; building one would be a new engine, which 3B.5 forbids.
3. **Monte Carlo is GBM only** (Merton / block bootstrap were never approved engines).
4. **`/statistics/series` reads committed bars** (`canonical_symbol` + `source_id` + `as_of_utc`); caller-supplied return arrays are not accepted (no unprovenanced data).
5. **Backtest is a separate route** (`/risk/backtest`) instead of a `run_backtest` flag, so VaR requests stay bounded.
6. **`USER_EXPLICIT_CONSTANT` requires a real `explicit_reference`** at the API (the approved service would otherwise label the rate with the policy name). The engine is unchanged.
7. **Realized intraday volatility is not exposed** (needs session calendars per request; deferred).

### 4.4 Point-in-time, provenance and entitlement rules
- Every timestamp must be timezone-aware and is normalized to UTC. Valuation / as-of timestamps (`pricing_ts_utc` on `rates/resolve` and both option routes; `as_of_utc` on `monte-carlo/simulate` and every bar-backed route) may not be later than server UTC time (equality allowed) → otherwise 422 `FUTURE_DATED_INPUT` (R13). `expiry_ts_utc` is a contract term and may be in the future.
- Bars are selected with `ts_exchange_utc <= as_of_utc` in SQL and re-checked in Python; a future bar is a hard error.
- Every data-backed response carries `DataWindowView` (provider, `is_synthetic`, entitlement id and permitted use, first/last bar, quality-flagged bars, `source_reference`).
- Display requires an `APPROVED` provider entitlement with `permitted_display` (existing `require_source_display_entitlement`); without it the data is not computed on.
- Published rates are read with `publication_ts_utc <= pricing time`; none published → `RATE_BENCHMARK_UNAVAILABLE`; more than one source for a benchmark → `RATE_SOURCE_AMBIGUOUS`.
