# AstraQuant — Sprint 3B API & Pydantic Contracts (`PROPOSED`)

**Document Status:** Sprint 3B Planning Deliverable. Domain contracts are **implemented** in `backend/app/domain/quant.py` (Slices 3B.1/3B.2, awaiting independent approval). The `/api/v1/quant/*` **endpoints below are not implemented** (Slice 3B.5, not authorized).  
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

## 2. Proposed Endpoints (`/api/v1/quant/`) — Pure Compute & Read-Only Research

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
