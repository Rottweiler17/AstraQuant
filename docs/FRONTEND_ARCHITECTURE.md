# AstraQuant — Frontend Architecture (Sprint 2 Shell)

**Status:** Implemented (Sprint 2 shell; Sprint 3B.5 Quant Analytics view added — approved by the owner, decision D1, 2026-12-16). Navigation: this document and `MASTER_ARCHITECTURE.md` §5.3 remain the implementation authority; final canonical navigation reconciliation with `PRODUCT_VISION.md` §19 is deferred and only views required by authorized sprint scope are added (decision D3)  
**Stack:** Next.js 15 App Router, React 19, TypeScript (`strict: true`), Tailwind CSS, Vitest + React Testing Library

---

## 1. Scope & Architectural Rules

Sprint 2 establishes the initial read-only quantitative research terminal shell (`frontend/`). In compliance with [ADR-005](ADR/005-technology-stack-and-deferrals.md) and [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md):
- TradingView Lightweight Charts and custom chart primitives are deferred to Sprint 4 when order-flow and OHLCV visualization panels are introduced.
- Zero trading/execution controls exist; the shell displays `VIRTUAL_ONLY` status from `/api/v1/health`.
- Zero hardcoded fallback or demonstration data exists in UI components; all panels query FastAPI endpoints via `src/lib/api.ts` and render explicit error banners if the backend is unavailable.

---

## 2. Structure & Views

```text
frontend/
├── package.json
├── tsconfig.json          # strict: true, noImplicitAny: true, noUncheckedIndexedAccess: true
├── eslint.config.mjs      # Ignores .next/**, out/**, build/**, next-env.d.ts, node_modules/**
├── vitest.config.ts
└── src/
    ├── lib/
    │   ├── types.ts       # Strict TS interfaces matching Pydantic API contracts
    │   ├── quantTypes.ts  # Sprint 3B.5: /quant response contracts (synced with OpenAPI by a test)
    │   └── api.ts         # Read-only fetchJson() / fetchQuant() clients (GET, cache: "no-store")
    ├── components/
    │   ├── AppShell.tsx
    │   ├── DataHealthPanel.tsx
    │   ├── CapabilityCoveragePanel.tsx
    │   ├── InstrumentExplorerPanel.tsx
    │   └── quant/                   # Sprint 3B.5 analytics panels (see §3)
    ├── app/
    │   ├── layout.tsx
    │   ├── page.tsx                 # Renders Data Health dashboard
    │   ├── data-health/page.tsx
    │   ├── capabilities/page.tsx
    │   ├── instruments/page.tsx
    │   └── quant/page.tsx           # Sprint 3B.5 Quant Analytics
    └── __tests__/
        ├── components.test.tsx
        └── quant.test.tsx           # Sprint 3B.5
```

### Implemented Views
1. **Data Health (`/`, `/data-health`):** Displays PostgreSQL/TimescaleDB status & version, DuckDB Parquet archive row/file summaries, ingestion batches with `file_manifest` partition counts & SHA-256 checksums, `data_quality_events` with stream symbols & `OPEN`/`RESYNCHRONIZED` recovery states, and explicit `SYNTHETIC` badges.
2. **Capability Coverage (`/capabilities`):** Displays per-source `CapabilityTier` (`OHLCV`/`L1`/`L2`/`L3`), aggressor mode (`OBSERVED`/`INFERRED`/`UNAVAILABLE`), distinct **Capability Verification** vs. **Contractual Approval** statuses, storage/display permissions, unresolved sequence-gap invalidation banners, and feature matrix (`AVAILABLE_OBSERVED`, `AVAILABLE_INFERRED`, `UNAVAILABLE` with backend reason).
3. **Instrument Master Explorer (`/instruments`):** Filterable table of canonical instruments (`NIFTY`, `BANKNIFTY`), expiry/strike/tick/lot metadata, and interactive Option-Chain Snapshot Inspector across `60s` (`1m` baseline), `300s` (`5m`), and `10s` (sub-minute Parquet/DuckDB) cadences with explicit `SYNTHETIC` labelling.

---

## 3. Quant Analytics view (`/quant`, Sprint 3B.5)

Read-only workbench over `GET /api/v1/quant/*` (contracts: [SPRINT3B_API_CONTRACTS.md §4](SPRINT3B_API_CONTRACTS.md)).

- **Components (`src/components/quant/`):** `QuantWorkbench` (page body and shared data context: instrument, source id, as-of, timeframe), `QuantPricingPanel` (price, Greeks, IV), `QuantVolatilityPanel`, `QuantStatisticsPanel` (moments, ADF/KPSS, Ljung-Box, DFA/RS Hurst, variance ratio), `QuantMonteCarloPanel`, `QuantRiskPanel` (VaR/ES + rolling backtest), shared `QuantCommon` (request state hook, badges, provenance cards, error/empty states) and `QuantRateInputs` (explicit rate policy).
- **No data without a request:** nothing is fetched on load and no input holds market data; parameter defaults only mirror backend defaults (lookback, paths, confidence). Each panel shows an explicit empty state until run.
- **States:** idle (empty), loading, success, rejected request (`INVALID_INPUT`, with sanitized validation issues), unavailable (`UNAVAILABLE`: missing data, rate or entitlement; "no value is substituted"), server error (generic text, no body). Engine statuses (`VALID`, `DEGRADED`, `INSUFFICIENT_SAMPLE`, …) are shown as badges with warnings and disclosures; `null` renders as "not computed", never 0. A newer request supersedes an older one so stale results are not shown.
- **Provenance on every data-backed result:** provider, `SYNTHETIC` badge, observed point-in-time bars, entitlement permitted use, as-of, first/last bar (freshness), quality-flagged bars, source reference, calculation and facade versions; rate provenance (policy, benchmark, publication time, verification, term match, source reference).
- **P vs Q:** Monte Carlo and VaR show a measure badge: "P-MEASURE · REAL-WORLD · RISK SCENARIOS" or "Q-MEASURE · RISK-NEUTRAL · VALUATION ONLY"; Monte Carlo output carries "SIMULATED SCENARIOS · NOT A FORECAST".
- **VaR/ES:** confidence, calendar horizon and horizon method, sample size (scenarios, tail count), CI, sign conventions (loss positive), method.
- **No charting dependency added.** Tables and key/value lists only.
- **Tests (`quant.test.tsx`, Vitest + RTL):** API client (GET only, query building, 422 envelope mapping, no server-body leak), no fetch on load, empty/disabled states, explicit inputs sent, DEGRADED / INSUFFICIENT_SAMPLE / unavailable / rejected rendering, P vs Q labelling, VaR conventions. All fixtures are controlled test objects.
