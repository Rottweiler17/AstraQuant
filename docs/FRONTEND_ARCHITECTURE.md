# AstraQuant — Frontend Architecture (Sprint 2 Shell)

**Status:** Implemented (Sprint 2 — Aligned with Principal Architect Review)  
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
    │   └── api.ts         # Read-only fetchJson() client (GET, cache: "no-store")
    ├── components/
    │   ├── AppShell.tsx
    │   ├── DataHealthPanel.tsx
    │   ├── CapabilityCoveragePanel.tsx
    │   └── InstrumentExplorerPanel.tsx
    ├── app/
    │   ├── layout.tsx
    │   ├── page.tsx                 # Renders Data Health dashboard
    │   ├── data-health/page.tsx
    │   ├── capabilities/page.tsx
    │   └── instruments/page.tsx
    └── __tests__/
        └── components.test.tsx
```

### Implemented Views
1. **Data Health (`/`, `/data-health`):** Displays PostgreSQL/TimescaleDB status & version, DuckDB Parquet archive row/file summaries, ingestion batches with `file_manifest` partition counts & SHA-256 checksums, `data_quality_events` with stream symbols & `OPEN`/`RESYNCHRONIZED` recovery states, and explicit `SYNTHETIC` badges.
2. **Capability Coverage (`/capabilities`):** Displays per-source `CapabilityTier` (`OHLCV`/`L1`/`L2`/`L3`), aggressor mode (`OBSERVED`/`INFERRED`/`UNAVAILABLE`), distinct **Capability Verification** vs. **Contractual Approval** statuses, storage/display permissions, unresolved sequence-gap invalidation banners, and feature matrix (`AVAILABLE_OBSERVED`, `AVAILABLE_INFERRED`, `UNAVAILABLE` with backend reason).
3. **Instrument Master Explorer (`/instruments`):** Filterable table of canonical instruments (`NIFTY`, `BANKNIFTY`), expiry/strike/tick/lot metadata, and interactive Option-Chain Snapshot Inspector across `60s` (`1m` baseline), `300s` (`5m`), and `10s` (sub-minute Parquet/DuckDB) cadences with explicit `SYNTHETIC` labelling.
