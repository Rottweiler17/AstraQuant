# ADR-007: Sprint 3B Derivatives Pricing Models & Standardized Greek Conventions

- **Status:** Proposed (Sprint 3B Planning Gate — Awaiting Architect Sign-Off)
- **Date:** 2026-12-08
- **Deciders:** Principal Architect & AstraQuant Engineering

---

## Context

NSE `NIFTY` and `BANKNIFTY` index options (`OPTIDX`) are cash-settled European options priced against index futures levels across weekly, monthly, and quarterly cycles. Applying equity spot BSM uniformly distorts option valuations and implied volatilities whenever continuous equity dividend yield $q$ is unknown or time-varying, and mixing incompatible Greek scaling (daily vs. annual Theta; `1%` vs. `1.0` Vega; futures-fixed vs. spot-fixed Rho) causes silent downstream backtest and risk errors.

## Decision (`PROPOSED`)

1. **Model Separation:**
   - **`Black-76` Futures Option Model (Primary for NSE `OPTIDX`):** Used whenever matched-expiry futures $F$ or put-call-parity synthetic forward $F_{\text{syn}}$ is available, removing $q$ estimation error.
   - **`BSM` Continuous-Carry Spot Option Model (Secondary / Comparative):** Used only when pricing spot-anchored contracts with explicit dividend/carry yield $q$.
   - **European Exercise Only:** Rejects American/Bermudan styles explicitly (`UNSUPPORTED_EXERCISE_STYLE`).
2. **Time & Volatility Separation:** Discounting and option time-to-expiry use calendar **`ACT/365F`** seconds (`(expiry_ts_utc - pricing_ts_utc) / (365 * 86400)`), never rounded integer days or mixed trading-day/calendar-day scaling.
3. **Standardized Unambiguous Greek Fields:** All Greek responses return explicitly scaled fields (`delta`, `gamma` per `1 INR`, `theta_daily` = annual/365 alongside `theta_annual`, `vega_1pct` per `+0.01` vol alongside `vega_unit`, `rho_1pct` per `+0.01` rate alongside `rho_unit`) and preserve the exact model semantics (noting Black-76 $\rho = -T V_{76} < 0$ for both CE & PE when $F$ stays fixed).
4. **Guaranteed Bracketed IV Solver:** Check strict no-arbitrage bounds first, solve via `brentq` (`[1e-6, 10.0]`), and emit explicit statuses (`VALID`, `INVALID_INPUT`, `OUT_OF_BOUNDS`, `NO_CONVERGENCE`, `EXPIRED`, `UNAVAILABLE`) — never returning synthetic zero/clamped IV on illiquid or crossed quotes.
5. **Descriptive Research Statistics Only:** Hurst (DFA primary + R/S + bootstrap CI), Monte Carlo (seeded `PCG64`, `is_forecast = False`), and VaR/ES (Hist/Normal/$t$/MC + Kupiec/Christoffersen) are explicitly tagged as research/risk diagnostics, never standalone entry triggers or price forecasts.

## Consequences

- **Positive:** Eliminates dividend-yield bias on NSE index options, prevents silent Greek unit mismatches, guarantees IV solver convergence within bounds, and keeps VaR/Hurst outputs honest.
- **Negative:** Requires slightly richer Pydantic output structures (`RateProvenanceView`, explicit `theta_daily`/`theta_annual`, explicit `iv_status`), which cleanly prevents downstream ambiguity.
