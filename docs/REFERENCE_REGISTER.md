# AstraQuant — Reference Register

**Purpose:** Centralized, auditable register for all external technical references—videos, GitHub repositories, academic PDFs, exchange circulars, and vendor API specifications—used to inform AstraQuant's quantitative models, order-flow algorithms, and market rules.

> **Integrity Rule:** Only record verified references actually reviewed by the team. Never fabricate URLs, paper citations, or circular numbers. Mark unverified items as `PENDING_VERIFICATION`.

---

## 1. Entry Schema

Every entry added to this register must include:
- **ID:** Unique identifier (`REF-VID-001`, `REF-PDF-001`, `REF-REPO-001`, `REF-EXCH-001`, `REF-VEND-001`)
- **Title / Subject:** Exact title and author/organization
- **Location:** Verified URL or local archive path (do not commit copyrighted PDFs to Git)
- **Domain:** `Order-Flow` | `Derivatives/Options` | `Quant/Stats` | `Backtesting/ML` | `NSE Market Rules` | `Architecture`
- **Status:** `PENDING_REVIEW` | `VERIFIED` | `DEPRECATED`
- **Key Takeaways & Decisions:** Formulas, edge cases, or constraints adopted
- **Linked Docs/ADRs:** e.g., `ORDERFLOW_SPECIFICATION.md`, `ADR-002`

---

## 2. Exchange Circulars & Market Microstructure Specifications

| ID | Title / Circular | Source | Domain | Status | Notes / Linked Docs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-EXCH-001` | *Placeholder — NSE NIFTY & BANKNIFTY Contract Specifications & Lot-Size Revision Circulars* | NSE India (Official Circulars) | NSE Market Rules | `PENDING_ENTRY` | Required before Sprint 1 `lot_size_history` seed (`DATA_REQUIREMENTS.md`) |
| `REF-EXCH-002` | *Placeholder — NSE Tick-by-Tick (TBT) / Market Data Protocol Specification* | NSE Data & Analytics (DotEx) | Order-Flow / Data | `PENDING_ENTRY` | Verify exact message fields (`L3_MBO` vs `L2_MBP`) if TBT data is licensed |
| `REF-EXCH-003` | *Placeholder — NSE Clearing Margin & Statutory Charges Schedule (STT, Stamp Duty, Exchange Fees)* | NSE / SEBI | Virtual Cost Model | `PENDING_ENTRY` | Required before Sprint 6 virtual cost simulator |

---

## 3. Academic Papers, Books & PDFs

| ID | Title & Authors | Source / DOI / Path | Domain | Status | Key Concepts / Linked Docs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-PDF-001` | *Placeholder — Add verified aggressor-classification papers (e.g., Lee & Ready 1991, Easley et al. VPIN/Bulk Volume)* | User-supplied | Order-Flow | `PENDING_ENTRY` | `ORDERFLOW_SPECIFICATION.md` |
| `REF-PDF-002` | *Placeholder — Add verified purged CV / backtest overfitting papers (e.g., Bailey & López de Prado DSR)* | User-supplied | Backtesting / ML | `PENDING_ENTRY` | `RESEARCH_METHODOLOGY.md` |
| `REF-PDF-003` | *Placeholder — Add option pricing / IV surface / Hurst estimation references* | User-supplied | Derivatives / Quant | `PENDING_ENTRY` | `RESEARCH_METHODOLOGY.md` |

---

## 4. Videos, Courses & Technical Walkthroughs

| ID | Title & Creator | URL | Domain | Status | Key Takeaways / Linked Docs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-VID-001` | *Placeholder — Add order-flow footprint/absorption/exhaustion reference videos* | User-supplied | Order-Flow | `PENDING_ENTRY` | `ORDERFLOW_SPECIFICATION.md` |

---

## 5. Open-Source Repositories & Technical Docs

| ID | Repository / Library | URL | Domain | Status | Usage & License Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-REPO-001` | *Placeholder — TradingView Lightweight Charts (Custom Series / Primitives Docs)* | User-supplied | Frontend Charts | `PENDING_ENTRY` | Evaluate custom canvas primitives for footprint & heatmap |
| `REF-REPO-002` | *Placeholder — Market-Data Vendor SDKs / Reference Loaders* | User-supplied | Data Ingestion | `PENDING_ENTRY` | `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` |
