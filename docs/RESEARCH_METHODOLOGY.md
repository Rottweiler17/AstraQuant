# AstraQuant — Research Methodology & Validation Standards

**Status:** Draft (Consolidated Sprint 0 — Awaiting Architect Sign-Off)  
**Scope:** Statistical Rigor, Quantitative Finance, Derivatives & F&O Divergence Modeling, Event Studies, Backtesting, Virtual Trading Risk Controls, ML, and Agentic Research Validation

---

## 1. Quantitative & Econometric Modeling Standards

Every quantitative method must document: **(a) mathematical definition, (b) input requirements, (c) parameter configuration, (d) deterministic test cases, (e) known limitations, and (f) validation results.**

### 1.1 Probability, Distributional Diagnostics & Bayesian Updates
Financial returns and order-flow increments exhibit fat tails, volatility clustering, skewness, and non-stationarity. All quantitative modules built on **NumPy, SciPy, Statsmodels, and Polars** enforce:
- Log returns $r_t = \ln(P_t / P_{t-1})$ for additive compounding and continuous-time models; arithmetic returns for portfolio PnL aggregation.
- Mandatory reporting of sample size $N$, mean, standard deviation, skewness, excess kurtosis, Jarque-Bera / Shapiro-Wilk normality tests, confidence intervals, and autocorrelation (Ljung-Box Q-test) alongside point estimates.
- Stationarity verification via **ADF** (Augmented Dickey-Fuller) and **KPSS** prior to linear regression or cointegration/statistical-arbitrage experiments.
- **Bayesian Probability Updates:** Support conjugate and empirical posterior updating for regime probabilities and event win-rate estimates with explicit prior disclosure.

### 1.2 Regression, Factor Models & Market Regime Diagnostics
- **Inference:** Never assume homoscedastic, uncorrelated errors in financial time series; use **Newey-West (HAC)** standard errors for overlapping/autocorrelated residuals.
- **Regularization & Cross-Validation:** Ridge, Lasso, and ElasticNet models must tune regularization hyperparameters strictly within inner cross-validation folds.
- **Regime, Trend/Range, Mean-Reversion, Momentum & Stat-Arb:** Support volatility regime classification, trend vs. range classification, mean-reversion/momentum factor decompositions (market beta, realized vol regime, futures basis, OBI, CVD impulse, option skew slope), and statistical arbitrage experiments evaluated strictly out-of-sample ($R^2_{\text{OOS}}$).

### 1.3 Hurst Exponent
- Implement both **Rescaled Range (R/S)** and **Detrended Fluctuation Analysis (DFA)** across multiple scale windows.
- Because finite-sample R/S estimates suffer from upward bias on short series, always report **bootstrap confidence intervals** and **Variance Ratio tests** (Lo-MacKinlay) alongside $H$.
- **Strict Rule:** Hurst exponent is a **research/regime feature**, never a standalone buy/sell signal.

### 1.4 Monte Carlo Simulation
- **Parametric Paths:** Geometric Brownian Motion (GBM) and Merton Jump-Diffusion for baseline payoff stress testing.
- **Non-Parametric Paths:** Stationary **Block Bootstrap** (Politis-Romano) on historical trade/daily returns to preserve volatility clustering and autocorrelation when simulating drawdown distributions.
- **Determinism:** Every Monte Carlo run accepts and logs an explicit PRNG `seed`.

### 1.5 Black-Scholes-Merton, Implied Volatility, Greeks & F&O Combined Analysis
- **NSE Index Options Specifics:** `NIFTY` and `BANKNIFTY` options are **European-style** cash-settled index options.
- Use **Black-76 / Futures-based Black-Scholes** anchored to matched-expiry futures $F$ (or put-call parity implied synthetic forward $F = K + e^{rT}(C - P)$) to eliminate dividend-yield estimation distortion.
- **IV Solver:** Hybrid Newton-Raphson with Brent's method fallback bounded on $[10^{-4}, 5.0]$, returning explicit convergence failure flags on illiquid/no-arbitrage-violating strikes.
- **Greeks:** Analytical $\Delta, \Gamma, \Theta, \mathcal{V}, \rho$ verified against finite differences in Pytest.
- **Futures & Options Combined Analysis:** Analyze futures order flow/depth independently alongside individual `CE`/`PE` option premiums, Greeks, IV, and time-to-expiry; detect divergences between underlying futures flow and option premium movement without assuming option volume or OI identifies buyer/seller direction or collapsing multiple strikes/expiries together.

### 1.6 Value at Risk (VaR) & Expected Shortfall (ES / CVaR)
- Implement **Historical Simulation**, **Parametric (Normal & Student-$t$)**, and **Monte Carlo** VaR and Expected Shortfall at configurable confidence levels ($\alpha \in \{95\%, 99\%\}$).
- Verify VaR models with **Kupiec Proportion of Failures (POF)** and **Christoffersen Independence** backtests.

---

## 2. Event Studies, Strategy Research, Backtesting & Machine Learning

### 2.1 Event Studies
- Separate event timestamps ($t_0$) cleanly from estimation windows ($[t_0 - W_{\text{est}}, t_0 - g]$) and evaluation windows ($[t_0, t_0 + W_{\text{post}}]$) with guard gap $g$ to eliminate leakage.
- Core microstructure event-study examples: forward outcomes after absorption, exhaustion, stacked imbalance, VAH/VAL rejection, POC acceptance, liquidity removal, CVD divergence, and F&O divergence.
- **Required Tracked Metrics:** Forward return, **Maximum Favourable Excursion (MFE)**, **Maximum Adverse Excursion (MAE)**, **time to target**, **time to invalidation**, **event frequency**, **win rate**, **expected return**, **confidence intervals**, and stratified performance by **regime**, **time of day**, and **post-estimated-cost** net return.

### 2.2 Strategy Archetypes & Signal Lifecycle
- Research strategies (VAH/VAL rejection, POC acceptance/rejection, ORB + order flow, absorption reversal, CVD divergence, stacked imbalance continuation, liquidity sweep/failed auction, F&O confirmation, VP mean reversion, volatility expansion after compression) must be configurable, independently backtestable, and follow:
  `DETECTED → DATA_VALIDATED → CONTEXT_EVALUATED → RULES_VALIDATED → MODEL_EVALUATED → RISK_APPROVED → VIRTUAL_ENTRY → ACTIVE → EXITED`
  (every rejection logs a structured `rejection_reason`).

### 2.3 Anti-Leakage & Survivorship-Bias Rules
1. **Point-in-Time (`as_of`) Data Joins:** Features at decision timestamp $t$ may only read data with `ts_utc <= t`.
2. **Survivorship-Bias-Free Contracts:** Backtests must include historically expired contracts and point-in-time `lot_size_history`.
3. **Cross-Validation Hygiene:** Chronological splits, **Purged and Embargoed K-Fold CV**, and **Walk-Forward Optimization** for **scikit-learn, XGBoost, and LightGBM** pipelines.

### 2.4 Realistic Virtual Execution, Costs & Risk Guardrails (`VIRTUAL_ONLY`)
- **Bid/Ask-Aware Fills:** Never assume fills at LTP; for long options, simulate entry at **ask** and exit at **bid** (when BBO available) plus configurable slippage and market impact.
- **India F&O Statutory Costs:** STT, NSE transaction charges, SEBI turnover fee, stamp duty, and GST parameterized via versioned `fee_schedules`.
- **Virtual Risk Controls:** Enforce stop-loss, target, trailing stop, time-based exit, session-end exit, position sizing, lot-size validation, max exposure, daily loss limit, max drawdown, **stale/missing quote entry blocks**, **research kill switch**, and **virtual trading kill switch** (`risk_events`).

### 2.5 Multiple-Hypothesis Testing Controls
- Track total trials $M$; report **Deflated Sharpe Ratio (DSR)** and **Benjamini-Hochberg False Discovery Rate (FDR)** adjusted $p$-values.

---

## 3. Agentic Research Orchestration & Acceptance Criteria

```text
[Agentic Proposer] ---> ExperimentSpec (JSON / Pydantic)
                               |
                               v
                  [Deterministic Pre-Flight Gate]
                  - CapabilityProfile check (OHLCV/L1/L2/L3)
                  - Temporal leakage check (no future fields)
                  - Minimum sample & holdout rules
                               | (PASS)
                               v
                  [Deterministic Execution Runner] (seeded Polars/NumPy/DuckDB/ML)
                               |
                               v
                  [Deterministic Post-Flight Gate] (OOS, DSR/FDR, cost stress test)
                               |
                               v
                  Logged as PASSED or REJECTED in research_experiments
```

- **Hard Rule:** AI-generated strategies are treated strictly as hypotheses until tested; agents cannot write metrics, bypass risk limits, or suppress validation failures.
- **Research & Virtual Acceptance Criteria (Pytest):** Chronological splits verified, zero lookahead leakage, transaction costs & slippage applied, OOS metrics + sample counts + confidence intervals + multiple-testing risks reported, results reproducible from `ExperimentSpec`, zero broker execution calls/endpoints, and stale data blocks virtual entries.
