# AstraQuant — Sprint 3B Implementation Plan

**Document Status:** Sprint 3B Planning Deliverable — planning completed. Slices 3B.1–3B.4 are **APPROVED and CLOSED** (3B.4 after correction R12). Slice 3B.5 (read-only API and terminal integration) is **APPROVED and CLOSED by the project owner (decision D1, 2026-12-16), including R13–R15**. Sprint 4 implementation is **not authorized** (slicing accepted, decision D-S6; see `docs/DECISION_REGISTER.md`).  
**Scope:** Backend Module Layout, Dependencies, Service Boundaries, Storage Justification, Caching, Provenance & Delivery Sequence  

> **Implementation status (2026-12-15):** `numpy`, `scipy`, `statsmodels` are installed and locked; migration `20261215_0012` exists; `domain/quant.py` and `services/quant/{rates,pricing,greeks,iv_solver,valuation}.py` are implemented and tested. Slice 3B.3 adds `domain/analytics.py`, `services/quant/volatility.py` and `services/quant/statistics.py` (no migration: analytics are pure in-memory computations; `quant_calculation_runs` from 0012 remains available for future replay caching). Slice 3B.4 adds `domain/risk.py`, `services/quant/monte_carlo.py` (GBM only; MJD and block bootstrap were not in the authorized scope) and `services/quant/risk_metrics.py` (no migration, pure computations). `facade.py` and `api/v1/quant.py` are **not** implemented (Slice 3B.5).

---

## 1. Python Dependency Additions (Installed & Locked in Slice 3B.1)

Per `ADR-005`, `numpy`, `scipy`, and `statsmodels` are approved in the target stack (`docs/RESEARCH_METHODOLOGY.md`), while `pyproject.toml` currently pins only Sprint 1–3A packages. Once Sprint 3B implementation is authorized:
- Add to `pyproject.toml` + lock via `uv lock`:
  - `numpy>=2.1.0,<3.0.0` (vectorized arrays, `Generator(PCG64(seed))`)
  - `scipy>=1.14.0,<2.0.0` (`scipy.special.ndtr`, `scipy.optimize.brentq`, `scipy.stats.t`, `scipy.interpolate.PchipInterpolator`)
  - `statsmodels>=0.14.0,<1.0.0` (`adfuller`, `kpss`, `acorr_ljungbox`)
- Keep all dependencies minimal (no `QuantLib`, `Rust`, `Redis`, `Kafka`, or `MLflow`).

---

## 2. Proposed Python Module Layout (`backend/app/`)

```text
backend/app/
├── domain/
│   ├── quant.py                    # Proposed frozen Pydantic v2 contracts (Rates, Pricing, IV, Greeks, Vol, Stats, MC, VaR/ES)
│   └── __init__.py                 # Re-export canonical Sprint 3B types
├── db/
│   ├── models.py                   # Add MacroRateObservationModel, QuantCalculationRunModel (audit/caching)
│   └── migrations/versions/
│       └── 20261215_0012_sprint3b_macro_rates_and_quant_runs.py   # Implemented (3B.1)
├── services/
│   └── quant/
│       ├── __init__.py
│       ├── rates.py                # Implemented: RateSelectionService (VERIFIED-only default, research override, benchmark-specific term matching, FBIL license gate)
│       ├── pricing.py              # Implemented: Black-76 & BSM (BSM requires explicit dividend_yield)
│       ├── greeks.py               # Implemented: analytical Greeks with standardized scaling
│       ├── iv_solver.py            # Implemented: bracketed Brent IV, bounds, identifiability, DEGRADED on unverified rate
│       ├── valuation.py            # Implemented: price + Greeks + RateProvenance (VALID only on VERIFIED rates)
│       ├── volatility.py           # Historical CC, Parkinson, intraday Realized Vol, & no-extrapolation IV surface
│       ├── statistics.py           # Moments, Jarque-Bera, Ljung-Box, ADF/KPSS, DFA & R/S Hurst + bootstrap CI
│       ├── monte_carlo.py          # Implemented (3B.4): seeded PCG64 GBM under explicit P/Q, Q valuation (MJD/bootstrap not authorized)
│       ├── risk_metrics.py         # Implemented (3B.4): Historical, Parametric Normal/Student-t, MC VaR/ES (full revaluation) + Kupiec/Christoffersen
│       └── facade.py               # Orchestration service combining Sprint 3A ContractDiscovery + Scanner + Capability/Entitlement gates
└── api/v1/
    └── quant.py                    # Thin read-only / pure-compute FastAPI endpoints delegating exclusively to services/quant/
```

---

## 3. Clean Architectural Boundaries

1. **Zero UI or API Coupling:** Pure math engines (`pricing.py`, `greeks.py`, `iv_solver.py`, `volatility.py`, `statistics.py`, `monte_carlo.py`, `risk_metrics.py`) accept plain typed domain objects / `NumPy` arrays and **never** import `fastapi`, `sqlalchemy`, or React components.
2. **Fail-Closed Provenance & Entitlements:** `facade.py` and `rates.py` enforce Sprint 2/3A `DataCapabilityProfile` (`require_option_chain`), `ProviderEntitlement` (blocking unlicensed FBIL commercial pricing use), `DataQualityEvent` checks (stale/gapped option quotes cannot produce silent `VALID` IV), and Sprint 3A `lot_size_history` / `expiry_calendar`.
3. **Database Entities Justification:**
   - `macro_rates` (PostgreSQL): Needed to persist point-in-time `RBI_TBILL_91D` and `FBIL_ON_MIBOR` observations with `observation_date`, `effective_date`, `publication_ts_utc`, `methodology_version`, `is_fallback_repeat`, `source_reference`, `verification_status`, and `CHECK` constraints matching Sprint 3A provenance standards (never silently falling back to hardcoded `6%`).
   - `quant_calculation_runs` (PostgreSQL, optional/lightweight audit cache): Stores input SHA-256 hash (`inputs_sha256`), `calculation_version`, `seed` (for MC/bootstrap), serialized summary JSON, and timestamps so expensive Monte Carlo / block-bootstrap / IV-surface scans remain deterministically replayable without adding Redis.
   - *(Existing `option_chain_snapshots` in TimescaleDB & Parquet already contains columns `synthetic_fut`, `iv`, `delta`, `gamma`, `theta`, `vega`, `rho`, `greeks_inferred`, `calculation_version` ready for optional persistence!)*

---

## 4. Calculation Caching & Versioning Policy

- **Pure Deterministic Functions:** Same `(inputs, calculation_version, seed)` always produces bit-identical results.
- **In-Process / PostgreSQL Input-Hash Replay:** Cache/audit keyed by SHA-256 of normalized request payload + DB snapshot timestamp + `calculation_version = "S3B_CORE_V1"` (never cross-contaminating stale calculations across code changes or unapproved rate updates). No external Redis cache (`ADR-005`).

---

## 5. Recommended Implementation Sequence (Post Architect Approval)

1. **Slice 3B.1 — Dependencies, Schemas & `macro_rates` Foundation (`ADR-006`):** Lock `numpy`/`scipy`/`statsmodels`, add Pydantic contracts, create migration `0012` for `macro_rates` & `quant_calculation_runs`, implement `RateSelectionService` with strict FBIL license gate (`BLOCKED` unless approved) & RBI DBIE point-in-time lookups.
2. **Slice 3B.2 — Pricing, Greeks & IV Core (`ADR-007`):** Implement `pricing.py`, `greeks.py`, and `iv_solver.py` + exhaustive analytical parity, textbook, finite-difference, and IV bound test suites.
3. **Slice 3B.3 — Volatility & Statistical/Hurst Engine:** Implement `volatility.py` (CC, Parkinson, intraday RV, no-extrapolation IV surface) and `statistics.py` (ADF/KPSS, DFA/R/S Hurst + bootstrap CI, Ljung-Box) + synthetic validation tests.
4. **Slice 3B.4 — Monte Carlo & VaR/ES Engine:** Implement `monte_carlo.py` (`PCG64`, GBM, MJD, Block Bootstrap) and `risk_metrics.py` (Hist/Normal/$t$/MC VaR/ES + Kupiec/Christoffersen) + deterministic seed & tail distribution tests.
5. **Slice 3B.5 — Service Facade, Read-Only APIs & Sprint 3B UI Panel (Optional/If Authorized):** Expose thin `/api/v1/quant/*` routes enforcing `CapabilityError` / `422` and add frontend IV/Greeks/Risk provenance inspection panel if included in authorized build slice.

---

## 6. Classification of Key Architectural Decisions & Risks

| Item | Status | Risk / Mitigation |
| :--- | :--- | :--- |
| Adding `numpy`, `scipy`, `statsmodels` in Sprint 3B | **`PROPOSED`** | Low risk; explicitly listed in `docs/RESEARCH_METHODOLOGY.md` & `ADR-005` |
| Separate `Black-76` primary & `BSM` secondary pricers | **`PROPOSED`** | Eliminates dividend distortion for index futures options (`ADR-007`) |
| `macro_rates` table & strict FBIL license block | **`PROPOSED` / `BLOCKED`** | Mitigates legal risk from unlicensed FBIL valuation usage (`ADR-006`) |
| Exact historical RBI 91d & pre-`2025-08-04` FBIL bulk ingestion | **`BLOCKED`** | Awaits DBIE verified batch ingestion spec / FBIL license agreement |
| UI charting enhancements (IV smile/surface view) | **`PROPOSED`** | Strictly downstream of verified backend contracts & badges |

---

## 7. Rate-Selection Rules as Implemented (Independent Review Round 1)

- **Verification:** only `VERIFIED` observations are selectable by default; UNVERIFIED-only data → `RATE_BENCHMARK_UNVERIFIED` (`422`). `allow_unverified_research_override=True` (default off) permits UNVERIFIED data, sets `is_research_override=True`, and every downstream valuation/IV is `DEGRADED`.
- **Term-proxy propagation (R6):** price, Greeks and IV are `VALID` only for a VERIFIED **and** term-matched rate; term proxies and unverified rates give `DEGRADED` with `warnings` (`UNVERIFIED_RATE_PROVENANCE`, `RESEARCH_OVERRIDE_UNVERIFIED_RATE`, `RATE_TERM_MISMATCH`, `RATE_PROVENANCE_MISSING`); results are kept, not discarded. `RateProvenance.contract_days` must equal the contract's `ceil(T·365)` (`RATE_CONTRACT_DAYS_MISMATCH` otherwise). There is no universal default benchmark: the policy is chosen explicitly per experiment.
- **Term matching (benchmark-specific):** `RBI_TBILL_91D` is term-matched only when `|contract_days − 91| ≤ 7` (one weekly auction cycle). `FBIL_ON_MIBOR` is term-matched only for a 1-day contract; any multi-day option priced off O/N MIBOR is `is_term_proxy=True` with `tenor_mismatch_days` reported. A proxy is never labelled matched.
- **BSM carry:** BSM requires an explicit `dividend_yield` (`0.0` allowed); `None` is rejected as `INVALID_INPUT`. Black-76 rejects non-zero `dividend_yield`.
- **Immutable ingestion:** `record_macro_rate()` treats `(benchmark_id, observation_date, methodology_version)` as identity and rejects any retry differing in any other persisted field (`IMMUTABLE_RATE_CONFLICT`, with `conflicting_fields`).
