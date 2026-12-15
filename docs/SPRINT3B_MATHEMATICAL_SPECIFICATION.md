# AstraQuant — Sprint 3B Mathematical Specification

**Document Status:** Sprint 3B Planning Deliverable — planning completed; Slices 3B.1/3B.2 implemented and awaiting independent architect approval (see `docs/SPRINT3B_ARCHITECT_REVIEW.md`). Implemented deviations: IV solver uses `xtol=1e-14`, `rtol=4·eps` and residual ≤ `max(1e-6, 1e-12·max(F,K))` INR (PR1); non-identifiable prices return `OUT_OF_BOUNDS` (PR2); dust clamp `64·eps·max(F,K)` (PR3); BSM requires explicit `dividend_yield` (IR3); results on UNVERIFIED or term-proxy rates are `DEGRADED` with explicit warnings (IR1, R6).  
**Authoritative References:** `docs/RESEARCH_METHODOLOGY.md`, `docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md`  
**Scope:** Exact Formulas, Conventions, Domains, Numerical Methods, Edge Cases & Tolerances for All 8 Sprint 3B Capabilities (`calculation_version = "S3B_PLAN_V1"`)  

---

## 1. Universal Time, Calendar & Compounding Conventions (`PROPOSED`)

1. **Timezones:** All internal timestamps (`pricing_ts_utc`, `expiry_ts_utc`, `bar_ts_utc`) are UTC. NSE index derivatives expire at `15:30:00 Asia/Kolkata` (`10:00:00 UTC`) on the exchange-verified expiry date from Sprint 3A (`expiry_calendar`).
2. **Calendar vs. Trading Time:**
   - **Option Pricing, Discounting & Black-76/BSM $T$ (`ACT/365F`):** Exact elapsed seconds divided by standard NSE/RBI fixed year basis:
     $$T_{\text{cal}} = \frac{\max(0, \text{expiry\_ts\_utc} - \text{pricing\_ts\_utc})}{365 \times 86400}$$
     We explicitly reject silent integer-day rounding (which loses intra-day theta decay accuracy across the `09:15–15:30 IST` trading window) and reject mixing trading-day volatility time with discount rate time unless explicitly selected as a separate documented volatility mode (`vol_time_mode`).
   - **Historical/Realized Volatility & Portfolio Risk Horizon Scaling (`TRADING_252` default, configurable):** Daily close-to-close log returns scale by $\sqrt{252}$ (configurable `trading_days_per_year`, explicitly returned in metadata); intraday bar scaling uses exact observed bars per trading session (`375` `1m` bars per `09:15–15:30 IST` regular NSE session). Never silently mix calendar-day and trading-day scaling in the same metric.
3. **Compounding:** Continuous compounding (`r_cc`) converted cleanly from `ACT/365` simple money-market yields per `docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md` §4.

---

## 2. ModelApplicability & Black-76 vs. BSM (`PROPOSED`)

| Instrument Type | Selected Model | Justification |
| :--- | :--- | :--- |
| **NSE `NIFTY` & `BANKNIFTY` Index Options (`OPTIDX`, European cash-settled)** with matched-expiry or parity synthetic futures $F$ | **Black-76 Futures Option Model** *(Primary)* | Index option markets price off expected futures/forward levels (incorporating constituent dividend yields and cost of carry inside $F$), avoiding unobservable continuous dividend-yield estimation distortion $q$. |
| **Spot-anchored Equity / Index Options** (when only spot $S$ and explicit continuous carry/dividend yield $q$ are supplied, or cross-checking BSM carry models) | **Generalized Black-Scholes-Merton (BSM)** *(Secondary / Comparative)* | Models continuous spot price $S e^{-qT}$ and discount $K e^{-rT}$ directly; mathematically identical to Black-76 when $F = S e^{(r-q)T}$! |

> **Hard Distinction:** Both models strictly assume **European** exercise (`exercise_style == 'EUROPEAN'`). Requesting American/Bermudan exercise raises `UNSUPPORTED_EXERCISE_STYLE` (`UNAVAILABLE`).

### 2.1 Black-76 Formulas ($T > 0, \sigma > 0$)
- **Inputs:** Forward/Futures $F > 0$, Strike $K > 0$, Continuous Risk-Free Rate $r \in \mathbb{R}$, Volatility $\sigma > 0$, Calendar Time $T > 0$, Discount Factor $DF = e^{-rT}$.
- **Log-moneyness & Terms:**
  $$d_1 = \frac{\ln(F/K) + \frac{1}{2}\sigma^2 T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}$$
- **Option Prices:**
  $$C_{76} = DF \cdot \left[ F\,\Phi(d_1) - K\,\Phi(d_2) \right], \qquad P_{76} = DF \cdot \left[ K\,\Phi(-d_2) - F\,\Phi(-d_1) \right]$$
  where $\Phi(\cdot)$ is the standard normal CDF computed via high-precision `scipy.special.ndtr` / `math.erf`, and $\Phi(-x)$ uses `ndtr(-x)` directly (never `1 - ndtr(x)`) to prevent catastrophic cancellation in deep tails.
- **Put-Call Parity:**
  $$C_{76} - P_{76} = DF \cdot (F - K)$$

### 2.2 Black-Scholes-Merton (BSM) with Continuous Yield $q$ ($T > 0, \sigma > 0$)
- **Inputs:** Spot $S > 0$, Strike $K > 0$, Risk-Free Rate $r$, Continuous Dividend/Carry Yield $q \in \mathbb{R}$, Volatility $\sigma > 0$, Time $T > 0$.
- **Terms:**
  $$d_1 = \frac{\ln(S/K) + (r - q + \frac{1}{2}\sigma^2)T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}$$
- **Option Prices:**
  $$C_{\text{BSM}} = S e^{-qT}\Phi(d_1) - K e^{-rT}\Phi(d_2), \qquad P_{\text{BSM}} = K e^{-rT}\Phi(-d_2) - S e^{-qT}\Phi(-d_1)$$
- **Put-Call Parity:**
  $$C_{\text{BSM}} - P_{\text{BSM}} = S e^{-qT} - K e^{-rT}$$

### 2.3 Boundary, Extreme & Failure Behavior
- **$T = 0$ (Expiry):** Return exact payoff (`max(F - K, 0)` / `max(S - K, 0)` for `CE`; `max(K - F, 0)` / `max(K - S, 0)` for `PE`), status `EXPIRED` for solver/Greeks ($T=0$ Gamma/Vega/Theta mathematically singular -> `None` with explicit expiry status!).
- **$\sigma \to 0^+$ ($\sigma < 10^{-12}$ deterministic limit):** Return discounted intrinsic value (`max(DF*(F-K), 0)` for `CE`; `max(DF*(K-F), 0)` for `PE`).
- **Deep ITM/OTM Extreme Tails ($|d_1| > 38$):** Use `scipy.special.ndtr` + log-domain checks so $\Phi(d) \to 0$ / $1$ smoothly without NaN or overflow; clamp negative floating-point dust `< 0` only after validating `abs(price) < 1e-12`, otherwise raise `NUMERICAL_INSTABILITY`.
- **Invalid Domains ($F \le 0, S \le 0, K \le 0, T < 0, \sigma < 0$):** Reject with `INVALID_INPUT`.
- **Reference Verification Values:**
  - Black-76 (`F=25000, K=25000, r=0.065, T=30/365, sigma=0.18`): $C_{76} = P_{76} = 511.880263\text{ INR}$, parity error $0.0$.
  - BSM (`S=100, K=100, r=0.05, q=0.02, T=0.5, sigma=0.20`): $C_{\text{BSM}} = 6.307635$, $P_{\text{BSM}} = 4.833643$, parity error $0.0$.

---

## 3. Implied Volatility (IV) Solver (`PROPOSED`)

- **Price Input Provenance:** Accepts explicit observed price or BBO mid (`(bid + ask) / 2` when `bid > 0` and `bid <= ask`, never silently using stale LTP when flagged crossed/stale unless caller explicitly specifies `price_source = 'LTP_EXPLICIT'`).
- **Strict No-Arbitrage Bounds (Checked Before Iteration):**
  - Black-76 Call: $DF \max(F - K, 0) < V < DF \cdot F$
  - Black-76 Put: $DF \max(K - F, 0) < V < DF \cdot K$
  - BSM Call: $\max(S e^{-qT} - K e^{-rT}, 0) < V < S e^{-qT}$
  - BSM Put: $\max(K e^{-rT} - S e^{-qT}, 0) < V < K e^{-rT}$
  - Prices violating lower/upper bounds return **`OUT_OF_BOUNDS`** (never `sigma = 0` or clamped fake IV!).
- **Root-Finding Method (Guaranteed Bracketed Brent / `brentq`):**
  - Solve $f(\sigma) = P_{\text{model}}(\sigma) - P_{\text{mkt}} = 0$ on volatility bracket $[\sigma_{\min}, \sigma_{\max}] = [10^{-6}, 10.0]$ (default `1e-6` to `1000%` annualized).
  - Verify sign change $f(\sigma_{\min}) \le 0 \le f(\sigma_{\max})$ (since option price is strictly increasing in $\sigma$). Optional adaptive upper bracket expansion up to `20.0` only if $f(10.0) < 0$.
  - **Root Finder:** `scipy.optimize.brentq` (superlinear, unconditionally guaranteed convergence on continuous monotonic bracket!).
  - **Tolerances:** `xtol = 1e-8` (volatility precision), `rtol = 1e-10`, price residual $|P(\hat{\sigma}) - P_{\text{mkt}}| \le 10^{-6}\text{ INR}$ (or `1e-8 * K`), `maxiter = 100`.
- **Status Taxonomy:** Returns explicit enum `VALID`, `INVALID_INPUT`, `OUT_OF_BOUNDS`, `NO_CONVERGENCE`, `EXPIRED`, `UNAVAILABLE` with residual error & iteration count.

---

## 4. Analytical Greeks & Scaling Conventions (`PROPOSED`)

> **Strict Rule:** Every API response carries explicit units and never mixes per-day Theta with annual Theta or `1%` Vega with `1.0` Vega in the same field.

| Greek | Black-76 Formula ($DF = e^{-rT}$) | BSM Spot Formula ($S, r, q$) | API Output Unit & Field |
| :--- | :--- | :--- | :--- |
| **Delta ($\Delta$)** | Call: $DF\,\Phi(d_1)$<br>Put: $-DF\,\Phi(-d_1)$ | Call: $e^{-qT}\Phi(d_1)$<br>Put: $-e^{-qT}\Phi(-d_1)$ | Dimensionless ($\partial V / \partial F$ for B76, $\partial V / \partial S$ for BSM) in `delta` |
| **Gamma ($\Gamma$)** | $\dfrac{DF\,\phi(d_1)}{F\sigma\sqrt{T}}$ | $\dfrac{e^{-qT}\phi(d_1)}{S\sigma\sqrt{T}}$ | Change in $\Delta$ per `1` price unit (`1 INR`) in `gamma` |
| **Vega ($\mathcal{V}$)** | $DF\,F\,\phi(d_1)\sqrt{T}$ (unit)<br>`vega_1pct` $= 0.01 \cdot \mathcal{V}_{\text{unit}}$ | $S e^{-qT}\phi(d_1)\sqrt{T}$ (unit)<br>`vega_1pct` $= 0.01 \cdot \mathcal{V}_{\text{unit}}$ | **`vega_1pct`** = INR per `1 percentage point` (`+0.01`) vol move *(default display)*; **`vega_unit`** = per `1.00` vol unit |
| **Theta ($\Theta$)** | Call/Put Annual ($\partial V/\partial T$ negate to forward time $\partial V/\partial t$):<br>$\Theta_{\text{ann}} = -\dfrac{DF\,F\,\phi(d_1)\sigma}{2\sqrt{T}} + r\,V_{76}$ | Call: $-\dfrac{S e^{-qT}\phi(d_1)\sigma}{2\sqrt{T}} - r K e^{-rT}\Phi(d_2) + q S e^{-qT}\Phi(d_1)$<br>Put: $-\dfrac{S e^{-qT}\phi(d_1)\sigma}{2\sqrt{T}} + r K e^{-rT}\Phi(-d_2) - q S e^{-qT}\Phi(-d_1)$ | **`theta_daily`** $= \Theta_{\text{ann}} / 365$ (INR per **1 calendar day** passage); **`theta_annual`** (INR per year) |
| **Rho ($\rho$)** | Call & Put: $-T \cdot V_{76}$ *(Note: Negative for both CE/PE when $F$ held fixed!)*<br>`rho_1pct` $= 0.01 \cdot \rho_{\text{unit}}$ | Call: $K T e^{-rT}\Phi(d_2)$<br>Put: $-K T e^{-rT}\Phi(-d_2)$<br>`rho_1pct` $= 0.01 \cdot \rho_{\text{unit}}$ | **`rho_1pct`** = INR per `+100 bps` (`+0.01`) rate move; **`rho_unit`** = per `1.00` rate move |

- **Black-76 vs. BSM Cross-Check:** Verified in tests via central finite differences (`eps_spot = 1e-4 * spot`, `eps_vol = 1e-5`, `eps_rate = 1e-5`, `eps_time = 1/36500`) to tolerance $\le 10^{-5}$ relative / $10^{-6}$ absolute.

---

## 5. Volatility Analytics (`PROPOSED`)

1. **Historical Close-to-Close Volatility:** Sample standard deviation (`ddof=1`) of log returns $r_t = \ln(C_t / C_{t-1})$ over window $W \ge 20$, annualized via $\hat{\sigma}_{\text{cc}} = \sqrt{A} \cdot s_r$ where $A = 252$ for daily sessions (or exact bars/year for intraday).
2. **Parkinson Range Estimator:**
   $$\hat{\sigma}_{\text{P}} = \sqrt{\frac{A}{4 N \ln 2} \sum_{t=1}^{N} \left(\ln \frac{H_t}{L_t}\right)^2}$$
   Disclosed as **downward-biased under overnight gaps / discrete sampling**; flagged if `H_t == L_t` or zero/negative prices (`INVALID_INPUT`). Requires verified `OHLCV` (`H >= max(O, C) >= min(O, C) >= L > 0`).
3. **Realized Volatility (Intraday Sum of Squared Returns):**
   - Computed from uniform intraday grid (e.g. `1m`/`5m` bars) strictly separated within regular `09:15–15:30 IST` continuous sessions (overnight jumps reported separately so open gaps do not distort intraday microstructure vol!).
   - Daily Variance $RV_d = \sum_{j=1}^{M} r_{d,j}^2$, annualized via $\sqrt{252 \cdot RV_d}$. Requires minimum bar coverage ratio (`>= 90%` of session bars, else `DEGRADED`/`UNAVAILABLE`).
4. **Implied Volatility Surface Representation:**
   - Strictly represented on observed grid points `(expiry_date, T_cal, strike_price, log_moneyness = ln(K / F), contract_type, iv, status)` anchored to Sprint 3A master strikes — preserving `CE` and `PE` separately (reporting put-call IV spread $|\text{IV}_{\text{CE}} - \text{IV}_{\text{PE}}|$ as an arbitrage/liquidity diagnostic).
   - **Interpolation/Extrapolation Policy:** Optional monotonic PCHIP / piecewise-linear interpolation along **strictly interior** observed strikes (`K_min <= K <= K_max`) tagged `is_inferred = True, method = 'INTERIOR_LINEAR_LOG_M'`; **ZERO silent wing extrapolation outside `[K_min, K_max]`** (returns `UNAVAILABLE_OUTSIDE_SUPPORT`). Sparse chains ($< 3$ `VALID` strikes per expiry) or stale quotes return `UNAVAILABLE`.

---

## 6. Statistical Analytics & Hurst Exponent (`PROPOSED`)

1. **Returns & Distributional Stats:** Arithmetic vs. Log returns clearly distinguished. Mandatory reporting of `n`, `mean`, `std`, `skewness`, `excess_kurtosis`, **Jarque-Bera** ($p$-value), and **Ljung-Box Q** autocorrelation ($\text{lags } \in \{1, 5, 10\}$).
2. **Stationarity:** **Augmented Dickey-Fuller (ADF)** ($H_0$: unit root) and **KPSS** ($H_0$: trend/level stationarity) reported side-by-side (`statsmodels.tsa.stattools`). Minimum sample $N \ge 30$ (or `UNAVAILABLE` / low-confidence flag).
3. **Hurst Exponent ($H$):**
   - **Detrended Fluctuation Analysis (DFA)** (primary, order-1 linear detrending across log-spaced box sizes $n \in [10, \lfloor N/4 \rfloor]$) and **Rescaled Range (R/S)** (secondary historical comparison).
   - Accompanied by **Stationary Bootstrap Confidence Intervals** (seeded, e.g., $B = 500$ resamples) and **Lo-MacKinlay Variance Ratio** statistics ($VR(q)$).
   - **Minimum Sample Guard:** $N < 256$ -> `INSUFFICIENT_SAMPLE_UNAVAILABLE`; $256 \le N < 512$ -> `LOW_CONFIDENCE` warning. Explicitly tagged as a **descriptive scaling/regime metric — NEVER a standalone trading forecast or entry trigger**.

---

## 7. Monte Carlo Simulation (`PROPOSED`)

1. **Supported Stochastic Processes:**
   - **Geometric Brownian Motion (GBM):** Exact log-Euler discretization $S_{t+\Delta t} = S_t \exp\left((\mu - \frac{1}{2}\sigma^2)\Delta t + \sigma\sqrt{\Delta t}\,Z\right)$ ($Z \sim \mathcal{N}(0,1)$).
   - **Merton Jump-Diffusion (MJD):** GBM plus compound Poisson jumps ($N_t \sim \text{Poisson}(\lambda \Delta t)$, $\ln Y \sim \mathcal{N}(\mu_J, \sigma_J^2)$) capturing fat tails / gap risk.
   - **Non-Parametric Stationary Block Bootstrap:** Politis-Romano geometric block lengths preserving volatility clustering & serial correlation from empirical return series.
2. **Reproducibility & PRNG:** Explicit deterministic `numpy.random.Generator(PCG64(seed))`; `seed: int` mandatory (no unseeded `np.random` globals!).
3. **Paths, Steps & Variance Reduction:** Default `n_paths = 10_000` (hard safety cap `max_paths = 200_000`, `max_steps = 2_520`, memory bound $\le 512\text{ MB}$ using `float64` chunking if needed). Supports optional **Antithetic Variates** ($Z, -Z$) on GBM for symmetric payoff CI reduction.
4. **Diagnostics & Guardrails:** Reports mean, standard error (`SE = std / sqrt(n_paths)`), `95%` normal CI, terminal quantiles (`1%, 5%, 50%, 95%, 99%`), and max drawdown distribution. Explicitly flagged `is_simulation = True, is_forecast = False` (`SIMULATED_SCENARIO_NOT_FORECAST`).

---

## 8. Value at Risk (VaR) & Expected Shortfall (ES / CVaR) (`PROPOSED`)

- **Loss Convention:** Positive loss numbers $L = -\text{PnL}$ (so `95% VaR = 0.02467` represents a `2.467%` 1-day loss threshold). Configurable confidence $\alpha \in \{0.95, 0.99\}$ (tail probability $p = 1 - \alpha$).
- **Three Methods:**
  1. **Historical Simulation (Empirical):** Empirical $(1 - \alpha)$ left return quantile (linear interpolation `'linear'`) + mean of tail losses exceeding VaR (`N >= 250` recommended).
  2. **Parametric (Normal & Student-$t$ MLE/MM):**
     - Normal ($\hat{\mu}, \hat{\sigma}$): $\text{VaR}_\alpha = -\mu + \sigma \Phi^{-1}(\alpha)$, $\text{ES}_\alpha = -\mu + \sigma \frac{\phi(\Phi^{-1}(\alpha))}{1 - \alpha}$.
       *Reference check ($\mu=0, \sigma=0.015$):* `95%` VaR `0.02467280`, ES `0.03094069`; `99%` VaR `0.03489522`, ES `0.03997821`.
     - Student-$t$ ($\nu > 2$ degrees of freedom): captures leptokurtic index/option return tails cleanly via `scipy.stats.t`.
  3. **Monte Carlo VaR/ES:** Empirical tail quantiles/means across simulated `seed`-reproducible path terminal PnLs.
- **Horizon Scaling Disclosure:** $\sqrt{h}$ scaling explicitly flagged as assuming **i.i.d. returns** (`horizon_scaling_assumption = 'SQRT_TIME_IID_APPROXIMATION'`) and disabled/warned when autocorrelation/Ljung-Box $p < 0.05$ or non-linear option gamma dominates (preferring full option re-pricing under Monte Carlo for options!).
- **Backtesting & Outliers:** **Kupiec Proportion of Failures (POF)** likelihood-ratio test + **Christoffersen Independence & Conditional Coverage** tests. Missing return gaps fail closed (`UNAVAILABLE`); outliers are NEVER silently winsorized without an explicit raw vs. trimmed diagnostic flag.
