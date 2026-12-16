import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { QuantMonteCarloPanel } from "@/components/quant/QuantMonteCarloPanel";
import { QuantPricingPanel } from "@/components/quant/QuantPricingPanel";
import { QuantRiskPanel } from "@/components/quant/QuantRiskPanel";
import { QuantVolatilityPanel } from "@/components/quant/QuantVolatilityPanel";
import { QuantWorkbench } from "@/components/quant/QuantWorkbench";
import * as api from "@/lib/api";
import { buildQuantQuery, fetchQuant, QuantApiError } from "@/lib/api";
import type {
  AnalyticsProvenance,
  DataWindowView,
  HistoricalVolatilityResponse,
  MonteCarloResponse,
  PriceAndGreeksResponse,
  RateProvenance,
  RiskProvenance,
  SimulationSummary,
  VaRESResponse,
} from "@/lib/quantTypes";

// Controlled, clearly synthetic fixtures (test-only; the UI never contains values like these).
const RATE: RateProvenance = {
  benchmark_id: "USER_EXPLICIT_CONSTANT",
  policy: "USER_EXPLICIT_CONSTANT",
  rate_cc: 0.065,
  raw_yield_pct: null,
  day_count_basis: "ACT/365F",
  compounding: "CONTINUOUS",
  observation_date: null,
  effective_date: null,
  publication_ts_utc: null,
  methodology_version: null,
  is_fallback_repeat: false,
  is_term_matched: false,
  is_term_proxy: false,
  tenor_mismatch_days: null,
  is_synthetic_or_manual: true,
  is_research_override: false,
  verification_status: "UNVERIFIED",
  source_reference: "TEST FIXTURE analyst rate",
  contract_days: 30,
};

const WINDOW: DataWindowView = {
  canonical_symbol: "TEST_IDX",
  asset_class: "INDEX",
  underlying_kind: "SPOT",
  timeframe: "1d",
  source_id: "00000000-0000-0000-0000-000000000001",
  provider_name: "TEST_FIXTURE_SOURCE",
  is_synthetic: true,
  entitlement_id: "00000000-0000-0000-0000-000000000002",
  permitted_use: "NON_COMMERCIAL_RESEARCH",
  as_of_utc: "2025-05-16T10:00:00Z",
  n_bars: 253,
  first_bar_ts_utc: "2024-05-15T10:00:00Z",
  last_bar_ts_utc: "2025-05-16T10:00:00Z",
  quality_flagged_bars: 0,
  source_reference: "ohlcv_bars:TEST_FIXTURE_SOURCE:x:1d",
  facade_version: "S3B5_FACADE_V1",
};

const A_PROV: AnalyticsProvenance = {
  calculation_version: "S3B_ANALYTICS_V1",
  estimator: "CLOSE_TO_CLOSE",
  parameters: {},
  inputs_sha256: "abc",
  n_input: 253,
  n_used: 252,
};

const R_PROV: RiskProvenance = {
  calculation_version: "S3B4_RISK_V1",
  estimator: "GBM_EXACT",
  parameters: {},
  inputs_sha256: "def",
  rng_algorithm: "PCG64",
  seed: 7,
  software_versions: {},
  source_references: [],
  n_input: 1,
  n_used: 1,
};

function summary(measure: "P" | "Q"): SimulationSummary {
  return {
    status: "VALID",
    warnings: [],
    disclosures: ["SIMULATED_SCENARIO_NOT_FORECAST"],
    reason: null,
    provenance: R_PROV,
    measure,
    underlying_kind: "SPOT",
    is_simulation: true,
    is_forecast: false,
    s0: 100,
    drift_annual: 0.05,
    sigma_annual: 0.2,
    horizon_years: 0.25,
    time_basis: "ACT/365F",
    n_paths: 1000,
    n_steps: 1,
    antithetic: false,
    mean_terminal: 101.2,
    std_terminal: 10.1,
    standard_error: 0.3,
    ci95_low: 100.6,
    ci95_high: 101.8,
    analytic_mean_terminal: 101.25,
    mean_z_score: -0.1,
    discount_factor: measure === "Q" ? 0.98 : null,
    quantiles: { "0.05": 85.5, "0.95": 118.4 },
    max_drawdown_quantiles: {},
    convergence: [],
  };
}

function setField(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function setDataContext() {
  setField("Instrument (canonical symbol)", "TEST_IDX");
  setField("Data source id", WINDOW.source_id);
  setField("Data as of (UTC)", "2025-05-16T10:00:00Z");
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("quant API client", () => {
  it("omits empty parameters and repeats list parameters", () => {
    const qs = buildQuantQuery({
      a: "1",
      b: "",
      c: undefined,
      d: null,
      leg: ["CE,1,2025-06-01T00:00:00Z,1,0.2", "PE,2,2025-06-01T00:00:00Z,1,0.2"],
      flag: false,
    });
    expect(qs).toBe(
      "a=1&leg=CE%2C1%2C2025-06-01T00%3A00%3A00Z%2C1%2C0.2&leg=PE%2C2%2C2025-06-01T00%3A00%3A00Z%2C1%2C0.2&flag=false"
    );
  });

  it("uses GET and maps the 422 envelope to typed errors", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: "ENTITLEMENT_NOT_REGISTERED",
          message: "No ProviderEntitlement registered",
          status: "UNAVAILABLE",
          details: {},
        }),
        { status: 422 }
      )
    );
    vi.stubGlobal("fetch", fetchMock);
    await expect(fetchQuant("/volatility/historical", { x: "1" })).rejects.toMatchObject({
      kind: "UNAVAILABLE",
      code: "ENTITLEMENT_NOT_REGISTERED",
    });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/quant\/volatility\/historical\?x=1$/);
    expect(init.method).toBe("GET");
  });

  it("maps validation issues and hides server error bodies", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({
              error: "INVALID_INPUT",
              message: "request validation failed",
              status: "INVALID_INPUT",
              details: { errors: [{ loc: ["query", "strike"], msg: "must be > 0", type: "gt" }] },
            }),
            { status: 422 }
          )
        )
        .mockResolvedValueOnce(new Response("Traceback: secret", { status: 500 }))
    );
    const err = await fetchQuant("/options/price-and-greeks", {}).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(QuantApiError);
    expect((err as QuantApiError).kind).toBe("INVALID_INPUT");
    expect((err as QuantApiError).issues[0]?.msg).toBe("must be > 0");
    const err2 = await fetchQuant("/risk/var-es", {}).catch((e: unknown) => e);
    expect((err2 as QuantApiError).kind).toBe("SERVER_ERROR");
    expect((err2 as QuantApiError).message).not.toContain("secret");
  });
});

describe("Quant workbench", () => {
  it("fetches nothing on load and shows empty states, never fabricated values", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<QuantWorkbench />);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getAllByTestId("empty-state").length).toBeGreaterThanOrEqual(6);
    expect(screen.getByRole("button", { name: "Compute volatility" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Price option" })).toBeDisabled();
    expect(screen.queryByText(/not computed/)).toBeNull();
  });

  it("enables data panels only once the data context is set", () => {
    render(<QuantWorkbench />);
    setDataContext();
    expect(screen.getByRole("button", { name: "Compute volatility" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Compute statistics" })).toBeEnabled();
  });
});

describe("Pricing panel", () => {
  it("sends explicit inputs and renders price, Greeks, status and rate provenance", async () => {
    const response: PriceAndGreeksResponse = {
      contract_days: 30,
      underlying: 100,
      strike: 100,
      pricing_ts_utc: "2025-05-16T09:00:00Z",
      expiry_ts_utc: "2025-06-15T09:00:00Z",
      greek_conventions: { theta_daily: "INR change for +1 calendar day" },
      valuation: {
        status: "DEGRADED",
        model: "BLACK76",
        contract_type: "CE",
        theoretical_price: 4.321,
        intrinsic_value: 0,
        time_to_expiry_years: 0.0822,
        volatility: 0.2,
        greeks: {
          status: "DEGRADED",
          delta: 0.51,
          gamma: 0.0012,
          theta_annual: -25,
          theta_daily: -0.0685,
          vega_unit: 11.4,
          vega_1pct: 0.114,
          rho_unit: null,
          rho_1pct: null,
          delta_reference: "FUTURES",
          rho_convention: "BLACK76_DISCOUNT_ONLY",
          reason: null,
          warnings: ["UNVERIFIED_RATE_PROVENANCE"],
        },
        rate_provenance: RATE,
        calculation_version: "S3B_QUANT_V1",
        reason: null,
        warnings: ["UNVERIFIED_RATE_PROVENANCE"],
      },
    };
    const spy = vi.spyOn(api, "fetchQuantPriceAndGreeks").mockResolvedValue(response);
    render(<QuantPricingPanel />);
    setField("Underlying (F or S)", "100");
    setField("Strike", "100");
    setField("Pricing time (UTC)", "2025-05-16T09:00:00");
    setField("Expiry time (UTC)", "2025-06-15T09:00:00Z");
    setField("Volatility (decimal, e.g. 0.15)", "0.2");
    fireEvent.change(screen.getByLabelText("Rate policy"), {
      target: { value: "USER_EXPLICIT_CONSTANT" },
    });
    expect(screen.getByRole("button", { name: "Price option" })).toBeDisabled();
    setField("Explicit rate (continuous, decimal)", "0.065");
    setField("Explicit rate reference", "TEST FIXTURE analyst rate");
    fireEvent.click(screen.getByRole("button", { name: "Price option" }));
    await screen.findByText("4.321");
    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({
        model: "BLACK76",
        pricing_ts_utc: "2025-05-16T09:00:00Z",
        rate_policy: "USER_EXPLICIT_CONSTANT",
        explicit_rate_cc: "0.065",
        volatility: "0.2",
      })
    );
    expect(screen.getByText("Valuation: DEGRADED")).toBeInTheDocument();
    expect(screen.getAllByText("UNVERIFIED_RATE_PROVENANCE").length).toBeGreaterThan(0);
    expect(screen.getByText("TEST FIXTURE analyst rate")).toBeInTheDocument();
    // rho was not computed: shown as such, never as 0
    expect(screen.getAllByText("not computed").length).toBeGreaterThan(0);
  });

  it("shows a rejected request with its validation issues", async () => {
    vi.spyOn(api, "fetchQuantPriceAndGreeks").mockRejectedValue(
      new QuantApiError("request validation failed", {
        httpStatus: 422,
        code: "INVALID_INPUT",
        kind: "INVALID_INPUT",
        issues: [{ loc: ["query", "strike"], msg: "Input should be greater than 0", type: "gt" }],
      })
    );
    render(<QuantPricingPanel />);
    setField("Underlying (F or S)", "100");
    setField("Strike", "100");
    setField("Pricing time (UTC)", "2025-05-16T09:00:00Z");
    setField("Expiry time (UTC)", "2025-06-15T09:00:00Z");
    setField("Volatility (decimal, e.g. 0.15)", "0.2");
    fireEvent.click(screen.getByRole("button", { name: "Price option" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/request rejected/)).toBeInTheDocument();
    expect(within(alert).getByText(/greater than 0/)).toBeInTheDocument();
  });
});

describe("Data-backed panels", () => {
  const ctx = {
    canonical_symbol: "TEST_IDX",
    source_id: WINDOW.source_id,
    as_of_utc: "2025-05-16T10:00:00Z",
    timeframe: "1d",
  };

  it("shows an unavailable state and substitutes nothing", async () => {
    vi.spyOn(api, "fetchQuantHistoricalVolatility").mockRejectedValue(
      new QuantApiError("No ProviderEntitlement registered", {
        httpStatus: 422,
        code: "ENTITLEMENT_NOT_REGISTERED",
        kind: "UNAVAILABLE",
      })
    );
    render(<QuantVolatilityPanel ctx={ctx} />);
    fireEvent.click(screen.getByRole("button", { name: "Compute volatility" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/Historical volatility unavailable/)).toBeInTheDocument();
    expect(within(alert).getByText(/No value is substituted/)).toBeInTheDocument();
  });

  it("renders provenance, freshness and insufficient-sample status", async () => {
    const response: HistoricalVolatilityResponse = {
      data: WINDOW,
      periods_per_year: 252,
      time_basis: "TRADING_252",
      close_to_close: {
        status: "INSUFFICIENT_SAMPLE",
        warnings: [],
        disclosures: [],
        reason: "need >= 20 returns",
        provenance: A_PROV,
        estimator: "CLOSE_TO_CLOSE",
        sigma_annualized: null,
        sigma_per_period: null,
        periods_per_year: 252,
        time_basis: "TRADING_252",
        n_returns: 9,
        window_start_utc: null,
        window_end_utc: null,
      },
      parkinson: null,
    };
    vi.spyOn(api, "fetchQuantHistoricalVolatility").mockResolvedValue(response);
    render(<QuantVolatilityPanel ctx={ctx} />);
    fireEvent.click(screen.getByRole("button", { name: "Compute volatility" }));
    await screen.findByText("CLOSE_TO_CLOSE: INSUFFICIENT_SAMPLE");
    expect(screen.getByText("SYNTHETIC")).toBeInTheDocument();
    expect(screen.getByText("TEST_FIXTURE_SOURCE")).toBeInTheDocument();
    expect(screen.getByText("NON_COMMERCIAL_RESEARCH")).toBeInTheDocument();
    expect(screen.getAllByText("2025-05-16 10:00:00 UTC").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Parkinson \(high-low\): not computed/)).toBeInTheDocument();
  });

  it("shows VaR/ES with P-measure label, confidence, horizon and sample size", async () => {
    const response: VaRESResponse = {
      data: WINDOW,
      conventions: { loss: "L = -PnL (positive = loss)" },
      result: {
        status: "VALID",
        warnings: [],
        disclosures: ["HISTORICAL_SCENARIOS_ASSUME_PAST_RETURNS_REPRESENTATIVE"],
        reason: null,
        provenance: R_PROV,
        method: "HISTORICAL",
        measure: "P",
        confidence_level: 0.99,
        tail_probability: 0.01,
        horizon_method: "SINGLE_PERIOD",
        horizon_periods: 1,
        horizon_calendar_seconds: 86400,
        var_loss: 1234.5,
        es_loss: 1500.25,
        var_ci_low: 1100,
        var_ci_high: 1400,
        es_standard_error: 50,
        n_scenarios: 500,
        n_tail: 5,
        mean_pnl: 1,
        portfolio_value_t0: 100000,
        distribution_params: {},
        ljung_box_pvalue: null,
        outlier_count: null,
        position_pnl: [],
        convergence: [],
      },
      simulation: null,
      option_rates: {},
    };
    const spy = vi.spyOn(api, "fetchQuantVarEs").mockResolvedValue(response);
    render(<QuantRiskPanel ctx={ctx} />);
    setField("Underlying quantity (units)", "50");
    fireEvent.change(screen.getByLabelText("Confidence"), { target: { value: "0.99" } });
    fireEvent.click(screen.getByRole("button", { name: "Compute VaR / ES" }));
    await screen.findByText("1,234.5");
    expect(spy).toHaveBeenCalledWith(expect.objectContaining({ confidence: "0.99" }));
    expect(screen.getByTestId("measure-badge")).toHaveTextContent("P-MEASURE · REAL-WORLD");
    expect(screen.getByText("99 %")).toBeInTheDocument();
    expect(screen.getByText(/1 calendar day\(s\)/)).toBeInTheDocument();
    expect(screen.getByText("500")).toBeInTheDocument();
    expect(screen.getByText("1,500.25")).toBeInTheDocument();
  });
});

describe("Monte Carlo panel", () => {
  async function runWith(measure: "P" | "Q", response: MonteCarloResponse) {
    vi.spyOn(api, "fetchQuantMonteCarlo").mockResolvedValue(response);
    render(<QuantMonteCarloPanel />);
    fireEvent.change(screen.getByLabelText("Measure"), { target: { value: measure } });
    for (const [label, value] of [
      ["S0", "100"],
      ["S0 observed (UTC)", "2025-05-16T10:00:00Z"],
      ["S0 source reference", "TEST FIXTURE close"],
      ["Sigma (annual, decimal)", "0.2"],
      ["Sigma observed (UTC)", "2025-05-16T10:00:00Z"],
      ["Sigma source reference", "TEST FIXTURE vol"],
      ["Horizon (years)", "0.25"],
      ["As of (UTC)", "2025-05-16T10:00:00Z"],
      ["Seed", "7"],
    ] as const) {
      setField(label, value);
    }
    if (measure === "P") {
      setField("Real-world drift (annual, decimal)", "0.05");
      setField("Drift source (your assumption)", "TEST FIXTURE drift");
    } else {
      fireEvent.change(screen.getByLabelText("Rate policy"), {
        target: { value: "USER_EXPLICIT_CONSTANT" },
      });
      setField("Explicit rate (continuous, decimal)", "0.065");
      setField("Explicit rate reference", "TEST FIXTURE analyst rate");
    }
    fireEvent.click(screen.getByRole("button", { name: "Simulate scenarios" }));
    await screen.findByTestId("measure-badge");
  }

  it("labels P-measure output as real-world scenarios, not a forecast", async () => {
    await runWith("P", {
      measure: "P",
      measure_note: "P (real-world): drift is the caller's stated assumption.",
      summary: summary("P"),
      rate_provenance: null,
      valuation: null,
    });
    expect(screen.getByTestId("measure-badge")).toHaveTextContent("P-MEASURE · REAL-WORLD");
    expect(screen.getByTestId("scenario-banner")).toHaveTextContent("NOT A FORECAST");
    expect(screen.getByText("SIMULATED_SCENARIO_NOT_FORECAST")).toBeInTheDocument();
    expect(screen.queryByText(/RISK-NEUTRAL/)).toBeNull();
  });

  it("labels Q-measure output as risk-neutral valuation only", async () => {
    await runWith("Q", {
      measure: "Q",
      measure_note: "Q (risk-neutral): for valuation only, not a forecast.",
      summary: summary("Q"),
      rate_provenance: RATE,
      valuation: null,
    });
    expect(screen.getByTestId("measure-badge")).toHaveTextContent(
      "Q-MEASURE · RISK-NEUTRAL · VALUATION ONLY"
    );
    expect(screen.getByText("Drift (r − q, risk-neutral)")).toBeInTheDocument();
    expect(screen.getByText("TEST FIXTURE analyst rate")).toBeInTheDocument();
    expect(screen.queryByText(/P-MEASURE/)).toBeNull();
  });
});
