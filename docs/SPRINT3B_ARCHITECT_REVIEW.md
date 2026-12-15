# AstraQuant — Sprint 3B Planning Review & Conditional Sign-Off

**Reviewer:** Acting Principal Architect (Claude), 2026-12-15
**Scope reviewed:** `SPRINT3B_MATHEMATICAL_SPECIFICATION.md`, `SPRINT3B_IMPLEMENTATION_PLAN.md`, `SPRINT3B_API_CONTRACTS.md`, `SPRINT3B_TEST_STRATEGY.md`, `SPRINT3B_REFERENCE_RATE_RESEARCH.md`, `ADR-006`, `ADR-007`, existing Sprint 1–3A code (`domain/`, `db/models.py`, migrations `0001`–`0011`).
**Baseline re-verified before review:** `pytest` 65 passed, `ruff` clean, `mypy backend` clean (54 files), matching the Sprint 3A handoff report.

**Decision:** **APPROVED WITH CONDITIONS.** Slices 3B.1 and 3B.2 are authorized for implementation, with conditions R1–R5 below folded into the code. Slices 3B.3–3B.5 remain gated on review of 3B.1/3B.2.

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
