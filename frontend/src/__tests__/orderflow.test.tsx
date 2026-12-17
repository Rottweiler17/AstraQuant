import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

// Real slice 4.3 API responses (backend golden files, synthetic data). Using them keeps the
// frontend types and views pinned to what the backend actually returns.
import cvdGolden from "../../../tests/golden/sprint4_3/cvd.json";
import cvdSpanGolden from "../../../tests/golden/sprint4_3/cvd_span_with_exclusions.json";
import footprintGolden from "../../../tests/golden/sprint4_3/footprint.json";
import footprintGapGolden from "../../../tests/golden/sprint4_3/footprint_gap_day_degraded.json";
import levelsGolden from "../../../tests/golden/sprint4_3/levels.json";
import profileGolden from "../../../tests/golden/sprint4_3/profile.json";
import unavailableGolden from "../../../tests/golden/sprint4_3/unavailable_envelope.json";
import { CvdView, DeltaCvdPanel, DeltaView } from "@/components/orderflow/DeltaCvdPanel";
import { FootprintPanel, FootprintView, footprintPrices } from "@/components/orderflow/FootprintPanel";
import {
  aggressorBasis,
  formatMinor,
  formatShare,
  freshness,
  type OrderFlowContext,
} from "@/components/orderflow/OrderFlowCommon";
import { OrderFlowWorkbench } from "@/components/orderflow/OrderFlowWorkbench";
import { LevelsView, ProfileView, VolumeProfilePanel } from "@/components/orderflow/VolumeProfilePanel";
import { QuantApiError } from "@/lib/api";
import * as ofApi from "@/lib/orderflowApi";
import { fetchOrderFlow } from "@/lib/orderflowApi";
import type {
  FootprintBarView as FootprintResultBar,
  CVDEnvelope,
  FootprintEnvelope,
  LevelsEnvelope,
  ProfileEnvelope,
} from "@/lib/orderflowTypes";

const FOOTPRINT = footprintGolden as unknown as FootprintEnvelope;
const FOOTPRINT_GAP = footprintGapGolden as unknown as FootprintEnvelope;
const UNAVAILABLE = unavailableGolden as unknown as FootprintEnvelope;
const CVD = cvdGolden as unknown as CVDEnvelope;
const CVD_SPAN = cvdSpanGolden as unknown as CVDEnvelope;
const PROFILE = profileGolden as unknown as ProfileEnvelope;
const LEVELS = levelsGolden as unknown as LevelsEnvelope;
const AT = "2025-05-06T12:00:01.000Z";

const CTX: OrderFlowContext = {
  symbol: "TESTIDX25JANFUT",
  source_id: "00000000-0000-0000-0000-0000000a4301",
  session_date: "2025-01-06",
  as_of: "2025-05-06T12:00:00Z",
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("formatting", () => {
  it("formats paise exactly, without floating point", () => {
    expect(formatMinor(2349955)).toBe("23499.55");
    expect(formatMinor(5)).toBe("0.05");
    expect(formatMinor(-10)).toBe("-0.10");
    expect(formatMinor(null)).toBe("—");
    expect(formatMinor(1.5)).toBe("—");
    expect(formatMinor(-5)).toBe("-0.05");
    expect(formatMinor(Number.MAX_SAFE_INTEGER + 2)).toBe("—");
  });

  it("turns a decimal share into a percent by shifting digits", () => {
    expect(formatShare("0.001333")).toBe("0.1333 %");
    expect(formatShare("1.000000")).toBe("100 %");
    expect(formatShare("0.5")).toBe("50 %");
    expect(formatShare("0")).toBe("0 %");
    expect(formatShare(null)).toBe("not computed");
    expect(formatShare("1/5")).toBe("1/5");
  });
});

describe("observed vs inferred", () => {
  it("labels only OBSERVED as observed", () => {
    expect(aggressorBasis({ OBSERVED: "1.000000" })).toMatchObject({
      label: "OBSERVED",
      observed: true,
    });
  });

  it("never labels order-match inference as observed (D-S2)", () => {
    expect(aggressorBasis({ INFERRED_ORDER_MATCH: "1.000000" })).toMatchObject({
      label: "INFERRED",
      observed: false,
    });
  });

  it("labels a mix and the no-source case explicitly", () => {
    expect(aggressorBasis({ OBSERVED: "0.5", INFERRED_TICK_RULE: "0.5" }).label).toBe(
      "MIXED: OBSERVED + INFERRED"
    );
    expect(aggressorBasis({ OBSERVED: "0.5", NONE: "0.5" }).observed).toBe(false);
    expect(aggressorBasis({ NONE: "1.000000" }).label).toBe("SIDE UNKNOWN");
    expect(aggressorBasis({}).label).toBe("NO CLASSIFIED VOLUME");
  });

  it("fails closed on an unrecognised method next to OBSERVED (S44-03)", () => {
    expect(aggressorBasis({ OBSERVED: "0.9", FUTURE_METHOD: "0.1" })).toMatchObject({
      observed: false,
    });
    expect(aggressorBasis({ FUTURE_METHOD: "1" }).label).toBe("UNRECOGNISED BASIS");
  });

  it("labels mixed bases by the parts actually present (PA44-02)", () => {
    expect(aggressorBasis({ OBSERVED: "0.5", NONE: "0.5" }).label).toBe(
      "MIXED: OBSERVED + SIDE UNKNOWN"
    );
    expect(aggressorBasis({ OBSERVED: "0.5", FUTURE_METHOD: "0.5" }).label).toBe(
      "MIXED: OBSERVED + UNRECOGNISED"
    );
    expect(aggressorBasis({ INFERRED_TICK_RULE: "0.5", FUTURE_METHOD: "0.5" }).label).toBe(
      "MIXED: INFERRED + UNRECOGNISED"
    );
    expect(aggressorBasis({ INFERRED_TICK_RULE: "0.5", NONE: "0.5" }).label).toBe(
      "MIXED: INFERRED + SIDE UNKNOWN"
    );
  });

  it("renders order-match inference as not observed in a view (D-S2)", () => {
    const base = FOOTPRINT.result;
    if (!base) throw new Error("fixture");
    const env: FootprintEnvelope = {
      ...FOOTPRINT,
      result: { ...base, inference_methods: { INFERRED_ORDER_MATCH: "1.000000" } },
    };
    render(<FootprintView envelope={env} receivedAtUtc={AT} />);
    expect(screen.getByTestId("aggressor-basis")).toHaveTextContent(
      "Side: INFERRED (INFERRED_ORDER_MATCH)"
    );
    expect(screen.queryByText(/Side: OBSERVED/)).toBeNull();
  });
});

describe("freshness", () => {
  it("separates a live cut-off from a historical one", () => {
    expect(freshness("2025-05-06T12:00:00Z", "2025-05-06T12:00:30Z")).toMatch(/^live/);
    expect(freshness("2025-05-06T11:00:00Z", "2025-05-06T12:00:00Z")).toBe(
      "historical cut-off, 60 minutes old"
    );
    expect(freshness("2025-05-01T12:00:00Z", "2025-05-06T12:00:00Z")).toBe(
      "historical cut-off, 5 days old"
    );
    expect(freshness(null, AT)).toBe("unknown");
    expect(freshness("2025-05-07T00:00:00Z", AT)).toMatch(/clock skew/);
  });
});

describe("fetchOrderFlow", () => {
  function mockFetch(status: number, body: unknown) {
    return vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      })
    );
  }

  it("sends a GET with no-store and omits empty parameters", async () => {
    const spy = mockFetch(200, FOOTPRINT);
    await fetchOrderFlow("/orderflow/footprint", { symbol: "X", window_start: "", as_of: undefined });
    const [url, init] = spy.mock.calls[0] ?? [];
    expect(String(url)).toMatch(/\/orderflow\/footprint\?symbol=X$/);
    expect(init).toMatchObject({ method: "GET", cache: "no-store" });
  });

  it("returns an HTTP 200 UNAVAILABLE answer as data, not as an error", async () => {
    mockFetch(200, UNAVAILABLE);
    const envelope = await fetchOrderFlow<FootprintEnvelope>("/orderflow/footprint", {});
    expect(envelope.status).toBe("UNAVAILABLE");
    expect(envelope.result).toBeNull();
    expect(envelope.reasons).toEqual(["CAPABILITY"]);
  });

  it("maps a 422 envelope to INVALID_INPUT with the sanitized issues", async () => {
    mockFetch(422, {
      error: "INVALID_INPUT",
      message: "request validation failed",
      status: "INVALID_INPUT",
      details: [{ loc: ["query", "v_min_lots"], type: "missing", msg: "Field required" }],
    });
    const err = await fetchOrderFlow("/orderflow/footprint", {}).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(QuantApiError);
    const e = err as QuantApiError;
    expect(e.kind).toBe("INVALID_INPUT");
    expect(e.code).toBe("INVALID_INPUT");
    expect(e.issues).toEqual([{ loc: ["query", "v_min_lots"], msg: "Field required", type: "missing" }]);
  });

  it("does not surface a server error body", async () => {
    mockFetch(500, { error: "INTERNAL_ERROR", message: "secret detail", status: "UNAVAILABLE" });
    const e = (await fetchOrderFlow("/orderflow/cvd", {}).catch((x: unknown) => x)) as QuantApiError;
    expect(e.kind).toBe("SERVER_ERROR");
    expect(e.message).not.toMatch(/secret/);
  });

  it("rejects a 200 body that is not an order-flow envelope", async () => {
    mockFetch(200, { hello: "world" });
    const e = (await fetchOrderFlow("/orderflow/cvd", {}).catch((x: unknown) => x)) as QuantApiError;
    expect(e.code).toBe("BAD_RESPONSE");
  });

  it("reports a network failure", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("offline"));
    const e = (await fetchOrderFlow("/orderflow/cvd", {}).catch((x: unknown) => x)) as QuantApiError;
    expect(e.kind).toBe("NETWORK");
  });
});

describe("footprint view", () => {
  it("shows source, tier, synthetic, inferred side, fidelity, unknown share and version", () => {
    render(<FootprintView envelope={FOOTPRINT} receivedAtUtc={AT} />);
    expect(screen.getByTestId("source-badge")).toHaveTextContent("SYNTHETIC_4_3_L1");
    expect(screen.getByTestId("tier-badge")).toHaveTextContent("Tier: L1");
    expect(screen.getByTestId("synthetic-badge")).toBeInTheDocument();
    expect(screen.getByTestId("aggressor-basis")).toHaveTextContent(
      "Side: INFERRED (INFERRED_TICK_RULE)"
    );
    expect(screen.getByTestId("fidelity-badge")).toHaveTextContent("EXACT_TICK");
    expect(screen.getByText("0.1333 %")).toBeInTheDocument();
    expect(screen.getByText("orderflow-4.1.0")).toBeInTheDocument();
    expect(screen.getByTestId("of-status-badge")).toHaveTextContent("OK");
    expect(screen.queryByTestId("degraded-notice")).toBeNull();
    expect(
      screen.getByText("TESTIDX25JANFUT, session 2025-01-06, 5-minute bars")
    ).toBeInTheDocument();
    expect(screen.getByText("live (cut-off within 2 minutes)")).toBeInTheDocument();
    expect(screen.getByText(/minimum level volume 2 lots, ratio 3/)).toBeInTheDocument();
  });

  it("renders every traded price level and every bar", () => {
    render(<FootprintView envelope={FOOTPRINT} receivedAtUtc={AT} />);
    const grid = screen.getByTestId("footprint-grid");
    const bars = FOOTPRINT.result?.bars ?? [];
    const prices = footprintPrices(bars, FOOTPRINT.result?.tick_minor ?? null);
    expect(prices[0]).toBeGreaterThan(prices[prices.length - 1] ?? 0);
    for (let i = 1; i < prices.length; i += 1) {
      expect((prices[i - 1] ?? 0) - (prices[i] ?? 0)).toBe(5);
    }
    for (const p of prices) expect(within(grid).getByText(formatMinor(p))).toBeInTheDocument();
    expect(within(grid).getByText("09:10")).toBeInTheDocument();
    expect(bars).toHaveLength(75);
  });

  it("shows a degraded result with its reasons", () => {
    render(<FootprintView envelope={FOOTPRINT_GAP} receivedAtUtc={AT} />);
    expect(screen.getByTestId("of-status-badge")).toHaveTextContent("DEGRADED");
    expect(screen.getByTestId("degraded-notice")).toHaveTextContent("GAP");
    expect(screen.getByTestId("footprint-grid")).toBeInTheDocument();
  });

  it("shows UNAVAILABLE with the reason and no values", () => {
    render(<FootprintView envelope={UNAVAILABLE} receivedAtUtc={AT} />);
    expect(screen.getByTestId("unavailable-notice")).toHaveTextContent(
      "Footprint unavailable (CAPABILITY)"
    );
    expect(screen.getByText(/No value is substituted/)).toBeInTheDocument();
    expect(screen.queryByTestId("footprint-grid")).toBeNull();
    expect(screen.getByTestId("of-status-badge")).toHaveTextContent("UNAVAILABLE");
  });

  it("handles an UNAVAILABLE answer with no resolved source", () => {
    const env: FootprintEnvelope = { ...UNAVAILABLE, provenance: null, reasons: ["NOT_ENTITLED"] };
    render(<FootprintView envelope={env} receivedAtUtc={AT} />);
    expect(screen.getByTestId("source-badge")).toHaveTextContent("not resolved");
    expect(screen.getByTestId("unavailable-notice")).toHaveTextContent("NOT_ENTITLED");
  });

  it("marks buy and sell imbalance cells", () => {
    const base = FOOTPRINT.result;
    if (!base) throw new Error("fixture");
    const bar = base.bars[0];
    if (!bar?.levels) throw new Error("fixture");
    const levels = bar.levels.map((l, i) => ({
      ...l,
      buy_imbalance: i === 0,
      sell_imbalance: i === 1,
    }));
    const env: FootprintEnvelope = {
      ...FOOTPRINT,
      result: { ...base, bars: [{ ...bar, levels }] },
    };
    const { container } = render(<FootprintView envelope={env} receivedAtUtc={AT} />);
    expect(container.querySelectorAll('[data-imbalance="buy"]')).toHaveLength(1);
    expect(container.querySelectorAll('[data-imbalance="sell"]')).toHaveLength(1);
  });
});

describe("footprint price rows", () => {
  const bar = (prices: number[]) =>
    ({
      start_utc: "2025-01-06T03:45:00+00:00",
      levels: prices.map((price_minor) => ({ price_minor })),
    }) as unknown as FootprintResultBar;

  it("fills untraded ticks between traded levels (S44-08)", () => {
    expect(footprintPrices([bar([100, 115])], 5)).toEqual([115, 110, 105, 100]);
  });

  it("falls back to traded levels when the tick is unknown, off-grid or too wide", () => {
    expect(footprintPrices([bar([100, 115])], null)).toEqual([115, 100]);
    expect(footprintPrices([bar([100, 103, 115])], 5)).toEqual([115, 103, 100]);
    expect(footprintPrices([bar([0, 5 * 500])], 5)).toEqual([2500, 0]);
  });
});

describe("delta and CVD views", () => {
  it("renders the delta table from bars without levels", () => {
    const base = FOOTPRINT.result;
    if (!base) throw new Error("fixture");
    const bars = base.bars.map((b) => {
      const copy = { ...b };
      delete copy.levels;
      delete copy.stacks;
      return copy;
    });
    render(<DeltaView envelope={{ ...FOOTPRINT, result: { ...base, bars } }} receivedAtUtc={AT} />);
    const table = screen.getByTestId("delta-table");
    expect(within(table).getAllByRole("row")).toHaveLength(76);
  });

  it("plots CVD beside the cumulative unknown volume", () => {
    render(<CvdView envelope={CVD} receivedAtUtc={AT} />);
    const chart = screen.getByTestId("cvd-chart");
    expect(chart.querySelectorAll("path")).toHaveLength(2);
    expect(screen.queryAllByTestId("session-boundary")).toHaveLength(0);
    expect(screen.getByTestId("aggressor-basis")).toHaveTextContent("INFERRED");
  });

  it("shows excluded sessions, session boundaries and the degraded state of a span", () => {
    render(<CvdView envelope={CVD_SPAN} receivedAtUtc={AT} />);
    const excluded = screen.getByTestId("excluded-sessions");
    expect(within(excluded).getByText(/2025-01-04/)).toBeInTheDocument();
    expect(within(excluded).getByText("NO_TRADES")).toBeInTheDocument();
    expect(screen.getAllByTestId("session-boundary")).toHaveLength(1);
    expect(screen.getByTestId("degraded-notice")).toHaveTextContent("CVD_AFTER_GAP");
    expect(screen.getByText(/2025-01-06T03:45:00\+00:00/)).toBeInTheDocument();
  });

  it("shows CVD UNAVAILABLE with the failed session", () => {
    const env: CVDEnvelope = {
      ...CVD,
      status: "UNAVAILABLE",
      reasons: ["NO_LOT_SIZE"],
      result: null,
      failed_session_date: "2025-01-07",
    };
    render(<CvdView envelope={env} receivedAtUtc={AT} />);
    expect(screen.getByTestId("unavailable-notice")).toHaveTextContent("CVD unavailable");
    expect(screen.getByText("2025-01-07")).toBeInTheDocument();
    expect(screen.queryByTestId("cvd-chart")).toBeNull();
  });
});

describe("volume profile views", () => {
  it("shows observed trade volume, POC and value area", () => {
    render(<ProfileView envelope={PROFILE} receivedAtUtc={AT} />);
    expect(screen.getByText("n/a (side-agnostic)")).toBeInTheDocument();
    expect(screen.getByText(/range 2025-01-06 03:45:00 UTC to 2025-01-06 10:00:00 UTC/)).toBeInTheDocument();
    expect(screen.getByTestId("volume-basis")).toHaveTextContent("Volume: OBSERVED trades");
    expect(screen.getByTestId("fidelity-badge")).toHaveTextContent("EXACT_TICK");
    expect(screen.getByText("orderflow-profile-4.2.0")).toBeInTheDocument();
    const bars = screen.getByTestId("profile-bars");
    expect(bars.querySelectorAll("tr")).toHaveLength(PROFILE.result?.levels.length ?? -1);
    expect(bars.querySelector('[data-poc="true"]')).toHaveTextContent("23499.55");
  });

  it("labels a coarse profile as inferred from OHLCV bars", () => {
    const base = PROFILE.result;
    if (!base) throw new Error("fixture");
    const env: ProfileEnvelope = {
      ...PROFILE,
      result: { ...base, profile_fidelity: "INFERRED_COARSE", capability_tier: "OHLCV" },
    };
    render(<ProfileView envelope={env} receivedAtUtc={AT} />);
    expect(screen.getByTestId("volume-basis")).toHaveTextContent("INFERRED from OHLCV bars");
    expect(screen.getByTestId("tier-badge")).toHaveTextContent("Tier: OHLCV");
  });

  it("shows session levels with initial balance and migration", () => {
    render(<LevelsView envelope={LEVELS} receivedAtUtc={AT} />);
    expect(screen.getByTestId("migration")).toHaveTextContent("OVERLAPPING");
    expect(screen.getByText(/Previous session 2025-01-03/)).toHaveTextContent("POC shift -0.10");
    expect(screen.getByText("23500.65")).toBeInTheDocument();
  });

  it("shows degraded nodes and an unavailable initial balance", () => {
    const base = LEVELS.result;
    const ib = LEVELS.initial_balance;
    if (!base || !ib) throw new Error("fixture");
    const env: LevelsEnvelope = {
      ...LEVELS,
      result: { ...base, nodes_status: "UNAVAILABLE", nodes_reasons: ["THIN_PROFILE"] },
      initial_balance: { ...ib, status: "UNAVAILABLE", high_minor: null, low_minor: null },
      initial_balance_reasons: ["NO_TRADES"],
    };
    render(<LevelsView envelope={env} receivedAtUtc={AT} />);
    expect(screen.getByText("nodes: UNAVAILABLE")).toBeInTheDocument();
    expect(screen.getByTestId("reasons-initial-balance-reasons")).toHaveTextContent("NO_TRADES");
    expect(screen.queryByText("IB high")).toBeNull();
  });

  it("shows UNAVAILABLE session levels without values", () => {
    const env: LevelsEnvelope = { ...LEVELS, status: "UNAVAILABLE", reasons: ["NO_SESSION"], result: null };
    render(<LevelsView envelope={env} receivedAtUtc={AT} />);
    expect(screen.getByTestId("unavailable-notice")).toHaveTextContent("NO_SESSION");
    expect(screen.queryByTestId("migration")).toBeNull();
  });
});

describe("panels", () => {
  function setField(label: string, value: string) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }

  it("needs the context and the minimum level volume before computing a footprint", async () => {
    const spy = vi.spyOn(ofApi, "fetchFootprint").mockResolvedValue(FOOTPRINT);
    const { rerender } = render(<FootprintPanel ctx={{ ...CTX, symbol: "" }} />);
    expect(screen.getByRole("button", { name: "Compute footprint" })).toBeDisabled();
    rerender(<FootprintPanel ctx={CTX} />);
    expect(screen.getByRole("button", { name: "Compute footprint" })).toBeDisabled();
    setField("Minimum level volume (lots)", "2");
    fireEvent.click(screen.getByRole("button", { name: "Compute footprint" }));
    await screen.findByTestId("footprint-grid");
    expect(screen.queryByText(/Computed at/)).toBeNull();
    expect(screen.getByText("Received at (client)")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({
        symbol: CTX.symbol,
        source_id: CTX.source_id,
        session_date: "2025-01-06",
        as_of: "2025-05-06T12:00:00Z",
        v_min_lots: "2",
        window_start: undefined,
      })
    );
  });

  it("shows a rejected request with its issues", async () => {
    vi.spyOn(ofApi, "fetchFootprint").mockRejectedValue(
      new QuantApiError("request validation failed", {
        httpStatus: 422,
        code: "INVALID_INPUT",
        kind: "INVALID_INPUT",
        issues: [{ loc: ["query", "ratio"], msg: "bad ratio", type: "value_error" }],
      })
    );
    render(<FootprintPanel ctx={CTX} />);
    setField("Minimum level volume (lots)", "2");
    fireEvent.click(screen.getByRole("button", { name: "Compute footprint" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/Footprint request rejected/)).toBeInTheDocument();
    expect(within(alert).getByText(/bad ratio/)).toBeInTheDocument();
  });

  it("sends the CVD anchor and span only when set", async () => {
    const spy = vi.spyOn(ofApi, "fetchCvd").mockResolvedValue(CVD_SPAN);
    render(<DeltaCvdPanel ctx={CTX} />);
    setField("CVD anchor (UTC, optional)", "2025-01-04T05:00:00");
    fireEvent.click(screen.getByLabelText("Span sessions from the anchor"));
    fireEvent.click(screen.getByRole("button", { name: "Compute CVD" }));
    await screen.findByTestId("cvd-chart");
    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({ anchor: "2025-01-04T05:00:00Z", span_sessions: "true", lookback: "20" })
    );
  });

  it("sends the coarse timeframe only for INFERRED_COARSE profiles", async () => {
    const spy = vi.spyOn(ofApi, "fetchVolumeProfileLevels").mockResolvedValue(LEVELS);
    render(<VolumeProfilePanel ctx={CTX} />);
    fireEvent.click(screen.getByRole("button", { name: "Compute session levels" }));
    await screen.findByTestId("migration");
    expect(spy).toHaveBeenLastCalledWith(
      expect.objectContaining({ fidelity: "EXACT_TICK", timeframe: undefined, ib_minutes: "60" })
    );
    fireEvent.change(screen.getByLabelText("Fidelity"), { target: { value: "INFERRED_COARSE" } });
    fireEvent.click(screen.getByRole("button", { name: "Compute session levels" }));
    await screen.findByTestId("migration");
    expect(spy).toHaveBeenLastCalledWith(
      expect.objectContaining({ fidelity: "INFERRED_COARSE", timeframe: "5m" })
    );
  });

  it("sends the delta request with the bar size", async () => {
    const spy = vi.spyOn(ofApi, "fetchDelta").mockResolvedValue(FOOTPRINT);
    render(<DeltaCvdPanel ctx={CTX} />);
    setField("Bar minutes", "15");
    fireEvent.click(screen.getByRole("button", { name: "Compute bar delta" }));
    await screen.findByTestId("delta-table");
    expect(spy).toHaveBeenCalledWith(expect.objectContaining({ bar_minutes: "15", session_date: "2025-01-06" }));
  });

  it("does not let a cleared field fall back to a backend default (S44-07)", () => {
    render(<DeltaCvdPanel ctx={CTX} />);
    setField("Divergence lookback (bars)", "");
    expect(screen.getByRole("button", { name: "Compute CVD" })).toBeDisabled();
    setField("Bar minutes", "");
    expect(screen.getByRole("button", { name: "Compute bar delta" })).toBeDisabled();
  });

  it("shows a server failure without its body", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: "INTERNAL_ERROR", message: "secret trace" }), { status: 500 })
    );
    render(<DeltaCvdPanel ctx={CTX} />);
    fireEvent.click(screen.getByRole("button", { name: "Compute CVD" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/CVD failed/)).toBeInTheDocument();
    expect(alert).not.toHaveTextContent("secret");
  });

  it("sends a range profile with UTC times and hides the timeframe for EXACT_TICK", async () => {
    const spy = vi.spyOn(ofApi, "fetchVolumeProfile").mockResolvedValue(PROFILE);
    render(<VolumeProfilePanel ctx={CTX} />);
    expect(screen.queryByLabelText("Bar timeframe (coarse only)")).toBeNull();
    setField("Range start (UTC)", "2025-01-06T03:45:00");
    setField("Range end (UTC)", "2025-01-06T10:00:00+00:00");
    fireEvent.click(screen.getByRole("button", { name: "Compute profile over range" }));
    await screen.findByTestId("profile-bars");
    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({
        symbol: CTX.symbol,
        session_date: undefined,
        range_start: "2025-01-06T03:45:00Z",
        range_end: "2025-01-06T10:00:00+00:00",
        fidelity: "EXACT_TICK",
        timeframe: undefined,
      })
    );
  });

  it("needs a range before computing a range profile", () => {
    render(<VolumeProfilePanel ctx={CTX} />);
    expect(screen.getByRole("button", { name: "Compute profile over range" })).toBeDisabled();
    setField("Range start (UTC)", "2025-01-06T03:45:00Z");
    setField("Range end (UTC)", "2025-01-06T10:00:00Z");
    expect(screen.getByRole("button", { name: "Compute profile over range" })).toBeEnabled();
  });

  it("renders the workbench with three panels and no pre-filled data", () => {
    render(<OrderFlowWorkbench />);
    expect(screen.getByRole("heading", { name: "Order Flow" })).toBeInTheDocument();
    for (const name of ["Footprint", "Delta and CVD", "Volume profile"]) {
      expect(screen.getByRole("region", { name })).toBeInTheDocument();
    }
    expect(screen.getAllByTestId("empty-state").length).toBeGreaterThanOrEqual(5);
  });
});
