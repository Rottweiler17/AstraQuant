# AstraQuant — Sprint 3B Verification & Test Strategy (`PROPOSED`)

**Document Status:** Sprint 3B Planning Deliverable (`PROPOSED`)  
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
