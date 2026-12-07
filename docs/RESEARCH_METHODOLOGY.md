# AstraQuant — Research Methodology & Validation Standards

**Status:** Draft (Sprint 0 — Awaiting Review & Approval)  
**Scope:** Statistical Rigor, Quantitative Finance, Derivatives Modeling, Backtesting, ML, and Agentic Research Validation

---

## 1. Quantitative & Econometric Modeling Standards

### 1.1 Probability & Distributional Diagnostics
Financial returns and order-flow increments exhibit fat tails, volatility clustering, skewness, and non-stationarity. All quantitative modules built on **NumPy, SciPy, Statsmodels, and Polars** enforce:
- Log returns $r_t = \ln(P_t / P_{t-1})$ for additive compounding and continuous-time models; arithmetic returns for portfolio PnL aggregation.
- Mandatory reporting of sample size $N$, mean, standard deviation, skewness, excess kurtosis, Jarque-Bera / Shapiro-Wilk normality tests, and autocorrelation (Ljung-Box Q-test) alongside point estimates.
- Stationarity verification via **ADF** (Augmented Dickey-Fuller) and **KPSS** prior to linear regression or cointegration tests.

### 1.2 Regression & Factor Models
- **Inference:** Never assume homoscedastic, uncorrelated errors in financial time series; use **Newey-West (HAC)** standard errors for overlapping/autocorrelated residuals.
- **Regularization & Cross-Validation:** Ridge, Lasso, and ElasticNet models must tune regularization hyperparameters strictly within inner cross-validation folds.
- **Microstructure & Derivatives Factors:** Support multi-factor decompositions (market beta, realized volatility regime, futures basis, order-book imbalance, CVD impulse, option skew slope) evaluated out-of-sample ($R^2_{\text{OOS}}$).

### 1.3 Hurst Exponent & Regime Diagnostics
- Implement both **Rescaled Range (R/S)** and **Detrended Fluctuation Analysis (DFA)** across multiple scale windows.
- Because finite-sample R/S estimates suffer from upward bias on short series, always report **bootstrap confidence intervals** and **Variance Ratio tests** (Lo-MacKinlay) alongside $H$ before classifying a series as persistent ($H > 0.5$) or mean-reverting ($H < 0.5$).

### 1.4 Monte Carlo Simulation
- **Parametric Paths:** Geometric Brownian Motion (GBM) and Merton Jump-Diffusion for baseline option/payoff stress testing.
- **Non-Parametric Paths:** Stationary **Block Bootstrap** (Politis-Romano) on historical trade/daily returns so volatility clustering and short-range autocorrelation are preserved when simulating strategy drawdown distributions.
- **Determinism:** Every Monte Carlo run accepts and logs an explicit PRNG `seed`.

### 1.5 Black-Scholes-Merton, Implied Volatility & Greeks
- **NSE Index Options Specifics:** `NIFTY` and `BANKNIFTY` options are **European-style** cash-settled index options.
- Use the **Black-76 / Futures-based Black-Scholes** formulation anchored to the matched-expiry futures price $F$ (or put-call parity implied synthetic forward $F = K + e^{rT}(C - P)$) to prevent dividend-yield estimation errors from corrupting ATM implied volatility and $\Delta$.
- **IV Solver:** Hybrid Newton-Raphson with Brent's method fallback bounded on $[10^{-4}, 5.0]$ annualized volatility, returning explicit convergence failure flags for deep ITM/OTM illiquid strikes violating no-arbitrage bounds.
- **Greeks:** Analytical $\Delta, \Gamma, \Theta, \mathcal{V}, \rho$ plus finite-difference verification tests in Pytest.

### 1.6 Value at Risk (VaR) & Expected Shortfall (ES / CVaR)
- Implement **Historical Simulation**, **Parametric (Normal & Student-$t$)**, and **Monte Carlo** VaR and Expected Shortfall at configurable confidence levels ($\alpha \in \{95\%, 99\%\}$).
- Verify VaR models with **Kupiec Proportion of Failures (POF)** and **Christoffersen Independence** backtests.

---

## 2. Event Studies, Backtesting & Machine Learning

### 2.1 Event Studies
- Separate event timestamps ($t_0$) cleanly from estimation windows ($[t_0 - W_{\text{est}}, t_0 - g]$) and post-event evaluation windows ($[t_0, t_0 + W_{\text{post}}]$) with a configurable guard gap $g$ to eliminate microstructure leakage.
- Support Cumulative Abnormal Returns (CAR) and Cumulative Abnormal Volume/Delta (CAV/CAD) with cross-sectional and volatility-adjusted significance tests.

### 2.2 Anti-Leakage & Survivorship-Bias Rules
1. **Point-in-Time (`as_of`) Data Joins:** Features at decision timestamp $t$ may only read market prices, option chains, lot sizes, and macro rates with `ts_utc <= t` (and `ts_available <= t` for delayed publications).
2. **Survivorship-Bias-Free Contracts:** Backtests on NSE derivatives must load expired contracts historically active at $t$, never filtering by currently active symbols.
3. **Cross-Validation Hygiene:** Use **Purged and Embargoed K-Fold CV** (and expanding/rolling **Walk-Forward Optimization**) for overlapping multi-bar return labels in **scikit-learn, XGBoost, and LightGBM** pipelines.

### 2.3 Realistic Virtual Cost & Execution Modeling (India F&O)
All virtual backtests must parameterize and apply:
- Bid-ask spread crossing (using L1 BBO when available, or calibrated tick-slippage model when running on `OHLCV`).
- Configurable market impact penalty proportional to participation rate $\text{qty} / \text{bar\_volume}$.
- Statutory India NFO transaction cost components (Securities Transaction Tax on sell side of futures/options, NSE transaction charges, SEBI turnover fee, stamp duty on buy side, GST on brokerage/exchange charges—loaded from versioned `fee_schedules` tables so historical tax rate changes are respected).

### 2.4 Multiple-Hypothesis Testing Controls
- Track total trials $M$ tested within a research campaign.
- Report **Deflated Sharpe Ratio (DSR)** and **Benjamini-Hochberg False Discovery Rate (FDR)** adjusted $p$-values so cherry-picked strategies are automatically flagged.

---

## 3. Agentic Research Orchestration with Deterministic Validation

AstraQuant separates **creative hypothesis generation** from **deterministic scientific verification**:

```text
[Agentic Proposer] ---> ExperimentSpec (JSON / Pydantic)
                               |
                               v
                  [Deterministic Pre-Flight Gate]
                  - CapabilityProfile check (data supports features?)
                  - Temporal leakage check (no future fields?)
                  - Minimum sample & holdout rules
                               | (PASS)
                               v
                  [Deterministic Execution Runner]
                  - Polars / NumPy / DuckDB / ML pipeline (seeded)
                  - Produces immutable Metrics + Artifacts
                               |
                               v
                  [Deterministic Post-Flight Gate]
                  - OOS degradation check, DSR/FDR check, cost stress test
                               |
                               v
                  Logged as PASSED or REJECTED in research_experiments
```

- **Hard Rule:** An AI agent may propose hypotheses, feature transformations, or parameter grids, and may summarize validated outputs, **but may never directly write experiment metrics, bypass the validator, or suppress failed validation reports.**
