import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CapabilityCoveragePanel } from "@/components/CapabilityCoveragePanel";
import { DataHealthPanel } from "@/components/DataHealthPanel";
import { InstrumentExplorerPanel } from "@/components/InstrumentExplorerPanel";
import * as api from "@/lib/api";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Sprint 2 Research Terminal Panels", () => {
  it("renders DataHealthPanel from backend API and displays SYNTHETIC badge", async () => {
    vi.spyOn(api, "fetchDataHealth").mockResolvedValue({
      status: "ok",
      database: {
        status: "ok",
        dialect: "postgresql",
        timescaledb_installed: true,
        timescaledb_version: "2.20.3",
      },
      total_batches: 1,
      total_quality_events: 0,
      contains_synthetic_data: true,
      batches: [
        {
          batch_id: "b1",
          source_id: "s1",
          provider_name: "SYNTHETIC_OHLCV_FIXTURE",
          capability_tier: "OHLCV",
          is_synthetic: true,
          storage_backend: "TIMESCALEDB",
          storage_uri: "table://ohlcv_bars",
          data_start_utc: "2026-12-07T03:45:00Z",
          data_end_utc: "2026-12-07T03:49:00Z",
          row_count: 5,
          checksum_sha256: "abcdef1234567890abcdef1234567890",
          quality_summary: { is_clean: true },
          ingested_at_utc: "2026-12-07T04:00:00Z",
        },
      ],
      quality_events: [],
      parquet_datasets: [
        {
          dataset_type: "tick_trades",
          file_count: 1,
          row_count: 3,
          min_ts_exchange_ns: 1000,
          max_ts_exchange_ns: 2000,
        },
      ],
      ts_utc: "2026-12-07T04:00:00Z",
    });

    render(<DataHealthPanel />);
    await waitFor(() => {
      expect(screen.getByText("Data Health Dashboard")).toBeInTheDocument();
    });
    expect(screen.getByText("SYNTHETIC DATASETS PRESENT")).toBeInTheDocument();
    expect(screen.getByText("SYNTHETIC_OHLCV_FIXTURE")).toBeInTheDocument();
    expect(screen.getByText("SYNTHETIC")).toBeInTheDocument();
    expect(screen.getByText(/TimescaleDB: v2\.20\.3/)).toBeInTheDocument();
  });

  it("renders DataHealthPanel orphaned Parquet alert when uncommitted files exist", async () => {
    vi.spyOn(api, "fetchDataHealth").mockResolvedValue({
      status: "degraded",
      database: {
        status: "ok",
        dialect: "postgresql",
        timescaledb_installed: true,
        timescaledb_version: "2.20.3",
      },
      total_batches: 0,
      total_quality_events: 0,
      contains_synthetic_data: false,
      orphaned_batch_count: 1,
      incomplete_batch_count: 0,
      missing_committed_file_count: 0,
      orphaned_files: [
        {
          relative_path: "l3_orderbook_events/venue=NSE/part-orphan.parquet",
          dataset_type: "l3_orderbook_events",
          batch_id_hint: "00000000-0000-0000-0000-000000000099",
          status: "UNCOMMITTED_ORPHAN",
          sha256: "deadbeef",
          size_bytes: 512,
        },
      ],
      batches: [],
      quality_events: [],
      parquet_datasets: [],
      ts_utc: "2026-12-08T04:00:00Z",
    });

    render(<DataHealthPanel />);
    await waitFor(() => {
      expect(
        screen.getByText(/UNCOMMITTED \/ ORPHANED PARQUET ARTIFACTS DETECTED/)
      ).toBeInTheDocument();
    });
    expect(screen.getByText(/UNCOMMITTED_ORPHAN/)).toBeInTheDocument();
    expect(screen.getByText(/part-orphan\.parquet/)).toBeInTheDocument();
  });

  it("fails visibly without fake fallback data when Data Health API errors", async () => {
    vi.spyOn(api, "fetchDataHealth").mockRejectedValue(new Error("Connection refused"));

    render(<DataHealthPanel />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Connection refused");
    });
  });

  it("renders CapabilityCoveragePanel with explicit UNAVAILABLE and INFERRED statuses", async () => {
    vi.spyOn(api, "fetchDataCapabilities").mockResolvedValue({
      sources: [
        {
          source_id: "s-bbo",
          provider_name: "SYNTHETIC_L1_BBO_FIXTURE",
          capability_tier: "L1",
          default_granularity: "1m",
          is_synthetic: true,
          venue: "NSE",
          segment: "NFO",
          trade_data_available: false,
          bbo_quotes_available: true,
          aggressor_side_available: false,
          aggressor_classification_mode: "UNAVAILABLE",
          depth_levels: 1,
          snapshot_cadence_ms: null,
          order_event_stream_available: false,
          option_chain_available: false,
          supported_option_chain_cadences_sec: [],
          capability_verification_status: "VERIFIED",
          contractual_approval_status: "APPROVED",
          entitlement_active: true,
          permitted_storage: true,
          permitted_display: true,
          permitted_simulation: false,
          redistribution_allowed: false,
          has_unresolved_sequence_gaps: false,
          unresolved_sequence_gap_symbols: [],
          effective_from: "2026-01-01",
          features: [
            {
              feature: "SPREAD_QUOTE_MONITORING",
              status: "AVAILABLE_OBSERVED",
              reason: null,
            },
            {
              feature: "FOOTPRINT",
              status: "UNAVAILABLE",
              reason: "BBO quotes alone do not provide trade volume or genuine footprint",
            },
          ],
        },
      ],
      ts_utc: "2026-12-07T04:00:00Z",
    });

    render(<CapabilityCoveragePanel />);
    await waitFor(() => {
      expect(screen.getByText("SYNTHETIC_L1_BBO_FIXTURE")).toBeInTheDocument();
    });
    expect(screen.getByText("Capability Verification: VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("Contractual Approval: APPROVED")).toBeInTheDocument();
    expect(screen.getByText("UNAVAILABLE")).toBeInTheDocument();
    expect(screen.getByText(/BBO quotes alone do not provide trade volume/)).toBeInTheDocument();
  });

  it("renders unresolved sequence gap invalidation and inactive contractual approval", async () => {
    vi.spyOn(api, "fetchDataCapabilities").mockResolvedValue({
      sources: [
        {
          source_id: "s-l3-gap",
          provider_name: "SYNTHETIC_L3_MBO_FIXTURE",
          capability_tier: "L3",
          default_granularity: "MBO",
          is_synthetic: true,
          venue: "NSE",
          segment: "NFO",
          trade_data_available: true,
          bbo_quotes_available: true,
          aggressor_side_available: true,
          aggressor_classification_mode: "OBSERVED",
          depth_levels: 20,
          snapshot_cadence_ms: 0,
          order_event_stream_available: true,
          option_chain_available: true,
          supported_option_chain_cadences_sec: [60, 300],
          capability_verification_status: "VERIFIED",
          contractual_approval_status: "DENIED",
          entitlement_active: false,
          permitted_storage: true,
          permitted_display: false,
          permitted_simulation: false,
          redistribution_allowed: false,
          has_unresolved_sequence_gaps: true,
          unresolved_sequence_gap_symbols: ["NSE:FUTURE:NIFTY:2026-12-31"],
          unresolved_sequence_gap_streams: [
            {
              dataset_type: "l3_orderbook_events",
              canonical_symbol: "NSE:FUTURE:NIFTY:2026-12-31",
            },
          ],
          effective_from: "2026-01-01",
          features: [
            {
              feature: "L3_BOOK_RECONSTRUCTION",
              status: "UNAVAILABLE",
              reason:
                "L3 order-book state invalidated by unresolved sequence gap until explicit resynchronization",
            },
          ],
        },
      ],
      ts_utc: "2026-12-07T04:00:00Z",
    });

    render(<CapabilityCoveragePanel />);
    await waitFor(() => {
      expect(screen.getByText("SYNTHETIC_L3_MBO_FIXTURE")).toBeInTheDocument();
    });
    expect(screen.getByText("Capability Verification: VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("Contractual Approval: DENIED (INACTIVE)")).toBeInTheDocument();
    expect(screen.getByText(/Option Chain: Yes \(60s, 300s\)/)).toBeInTheDocument();
    expect(screen.getByText(/UNRESOLVED SEQUENCE GAP/)).toBeInTheDocument();
    expect(screen.getByText(/l3_orderbook_events/)).toBeInTheDocument();
    expect(screen.getByText(/NSE:FUTURE:NIFTY:2026-12-31/)).toBeInTheDocument();
  });

  it("renders InstrumentExplorerPanel with instruments and option-chain rows", async () => {
    vi.spyOn(api, "fetchInstruments").mockResolvedValue({
      instruments: [
        {
          instrument_id: "i1",
          canonical_symbol: "NSE:FUTURE:NIFTY:2026-12-31",
          venue: "NSE",
          segment: "NFO",
          asset_class: "FUTURE",
          base_symbol: "NIFTY",
          quote_currency: "INR",
          tick_size: "0.05000000",
          is_active: true,
          contract_type: "FUT",
          expiry_date: "2026-12-31",
          expiry_cycle: "MONTHLY",
          strike_price: null,
          lot_size: 75,
          is_synthetic: true,
        },
      ],
      lot_size_history: [],
      exchange_sessions: [],
      ts_utc: "2026-12-07T04:00:00Z",
    });
    vi.spyOn(api, "fetchOptionChain").mockResolvedValue([
      {
        ts_exchange_utc: "2026-12-07T03:45:00Z",
        ts_receipt_utc: "2026-12-07T03:45:00.035Z",
        canonical_symbol: "NSE:OPTION:NIFTY:2026-12-31:24000:CE",
        cadence_sec: 60,
        expiry_date: "2026-12-31",
        strike_price: "24000.0000",
        contract_type: "CE",
        underlying_spot: "24095.500000",
        bid_px: "245.500000",
        ask_px: "246.000000",
        last_px: "245.750000",
        volume: 45000,
        open_interest: 2500000,
        source_id: "s1",
        provider_name: "SYNTHETIC_OHLCV_FIXTURE",
        is_synthetic: true,
        storage_backend: "TIMESCALEDB",
      },
    ]);

    render(<InstrumentExplorerPanel />);
    await waitFor(() => {
      expect(screen.getByText("NSE:FUTURE:NIFTY:2026-12-31")).toBeInTheDocument();
    });
    expect(screen.getByText("NSE:OPTION:NIFTY:2026-12-31:24000:CE")).toBeInTheDocument();
    expect(screen.getAllByText("SYNTHETIC").length).toBeGreaterThanOrEqual(2);
  });
});
