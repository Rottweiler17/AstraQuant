"use client";

import { useState } from "react";

import { fetchQuantBacktest, fetchQuantVarEs } from "@/lib/api";
import type { BacktestResponse, RiskMethod, VaRESResponse } from "@/lib/quantTypes";

import {
  DataWindowCard,
  dataContextParams,
  dataContextReady,
  Field,
  fmt,
  KeyValues,
  MeasureBadge,
  MissingContextNote,
  PanelFrame,
  pct,
  RateProvenanceCard,
  RequestStateView,
  ResultStatus,
  RunButton,
  SelectField,
  toUtcIso,
  ts,
  useQuantRequest,
  type DataContext,
} from "./QuantCommon";
import { EMPTY_RATE_INPUT, RateInputs, rateInputReady, rateParams } from "./QuantRateInputs";

const METHODS: readonly RiskMethod[] = [
  "HISTORICAL",
  "PARAMETRIC_NORMAL",
  "PARAMETRIC_STUDENT_T",
  "MONTE_CARLO_GBM",
];
const CONFIDENCES = ["0.95", "0.99"] as const;
type Confidence = (typeof CONFIDENCES)[number];

function hours(seconds: number): string {
  const h = seconds / 3600;
  return h % 24 === 0 ? `${h / 24} calendar day(s)` : `${fmt(h, 2)} h`;
}

export function QuantRiskPanel({ ctx }: { ctx: DataContext }) {
  const [method, setMethod] = useState<RiskMethod>("HISTORICAL");
  const [confidence, setConfidence] = useState<Confidence>("0.95");
  const [horizonHours, setHorizonHours] = useState("24");
  const [lookback, setLookback] = useState("501");
  const [qty, setQty] = useState("");
  const [legs, setLegs] = useState("");
  const [ivTs, setIvTs] = useState("");
  const [ivRef, setIvRef] = useState("");
  const [dividend, setDividend] = useState("");
  const [rate, setRate] = useState(EMPTY_RATE_INPUT);
  const [seed, setSeed] = useState("");
  const [nPaths, setNPaths] = useState("10000");
  const [mcHorizonYears, setMcHorizonYears] = useState("");
  const [mcBasis, setMcBasis] = useState("ACT/365F");
  const [sigma, setSigma] = useState("");
  const [sigmaTs, setSigmaTs] = useState("");
  const [sigmaRef, setSigmaRef] = useState("");
  const [drift, setDrift] = useState("");
  const [driftRef, setDriftRef] = useState("");
  const [estWindow, setEstWindow] = useState("250");
  const [forecasts, setForecasts] = useState("250");
  const varReq = useQuantRequest<VaRESResponse>();
  const btReq = useQuantRequest<BacktestResponse>();

  const legList = legs
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l !== "");
  const legsReady =
    legList.length === 0 || (ivTs.trim() !== "" && ivRef.trim() !== "" && rateInputReady(rate));
  const mcReady =
    method !== "MONTE_CARLO_GBM" ||
    [seed, mcHorizonYears, mcBasis, sigma, sigmaTs, sigmaRef].every((v) => v.trim() !== "");
  const varReady =
    dataContextReady(ctx) && (qty.trim() !== "" || legList.length > 0) && legsReady && mcReady;

  return (
    <PanelFrame
      title="VaR / Expected Shortfall & Backtesting"
      subtitle="Real-world (P) loss distribution of a position via the approved Slice 3B.4 engine: historical, parametric or GBM Monte Carlo, with options fully repriced. Loss is positive. VaR/ES are model estimates, not loss limits."
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <SelectField label="Method" value={method} options={METHODS} onChange={setMethod} />
        <SelectField
          label="Confidence"
          value={confidence}
          options={CONFIDENCES}
          onChange={setConfidence}
        />
        <Field
          label="Horizon (calendar hours)"
          type="number"
          value={horizonHours}
          onChange={setHorizonHours}
        />
        <Field label="Lookback bars" type="number" value={lookback} onChange={setLookback} />
        <Field label="Underlying quantity (units)" type="number" value={qty} onChange={setQty} />
      </div>
      <label className="block text-xs text-slate-300">
        Option legs (one per line: CE|PE,strike,expiry_utc,quantity,implied_vol)
        <textarea
          aria-label="Option legs"
          value={legs}
          onChange={(e) => setLegs(e.target.value)}
          rows={2}
          className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-sm text-white"
        />
      </label>
      {legList.length > 0 ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Field label="IV observed (UTC)" value={ivTs} onChange={setIvTs} />
            <Field label="IV source reference" value={ivRef} onChange={setIvRef} />
            <Field
              label="Dividend yield (spot underlyings)"
              type="number"
              value={dividend}
              onChange={setDividend}
            />
          </div>
          <RateInputs value={rate} onChange={setRate} />
        </div>
      ) : null}
      {method === "MONTE_CARLO_GBM" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <Field label="Seed" type="number" value={seed} onChange={setSeed} />
          <Field label="Paths" type="number" value={nPaths} onChange={setNPaths} />
          <Field
            label="Simulation horizon (years)"
            type="number"
            value={mcHorizonYears}
            onChange={setMcHorizonYears}
          />
          <Field label="Simulation time basis" value={mcBasis} onChange={setMcBasis} />
          <Field label="Sigma (annual)" type="number" value={sigma} onChange={setSigma} />
          <Field label="Sigma observed (UTC)" value={sigmaTs} onChange={setSigmaTs} />
          <Field label="Sigma source reference" value={sigmaRef} onChange={setSigmaRef} />
          <Field
            label="Real-world drift (optional)"
            type="number"
            value={drift}
            onChange={setDrift}
          />
          <Field label="Drift source" value={driftRef} onChange={setDriftRef} />
        </div>
      ) : null}
      <MissingContextNote ctx={ctx} />
      <RunButton
        label="Compute VaR / ES"
        disabled={!varReady || varReq.state.phase === "loading"}
        onClick={() =>
          varReq.run(() =>
            fetchQuantVarEs({
              ...dataContextParams(ctx),
              method,
              confidence,
              horizon_calendar_hours: horizonHours.trim(),
              lookback_bars: lookback.trim(),
              underlying_quantity: qty.trim(),
              ...(legList.length > 0
                ? {
                    option_leg: legList,
                    iv_observed_ts_utc: toUtcIso(ivTs),
                    iv_source_reference: ivRef.trim(),
                    dividend_yield: dividend.trim(),
                    ...rateParams(rate),
                  }
                : {}),
              ...(method === "MONTE_CARLO_GBM"
                ? {
                    seed: seed.trim(),
                    n_paths: nPaths.trim(),
                    horizon_years: mcHorizonYears.trim(),
                    time_basis: mcBasis.trim(),
                    sigma: sigma.trim(),
                    sigma_observed_ts_utc: toUtcIso(sigmaTs),
                    sigma_source_reference: sigmaRef.trim(),
                    real_world_drift: drift.trim(),
                    drift_source: driftRef.trim(),
                  }
                : {}),
            })
          )
        }
      />
      <RequestStateView state={varReq.state} name="VaR / ES">
        {(d) => (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <MeasureBadge measure={d.result.measure} />
              <span className="rounded border border-slate-600 px-2 py-0.5 text-xs text-slate-200">
                {d.result.method}
              </span>
            </div>
            <ResultStatus
              label="VaR/ES"
              status={d.result.status}
              reason={d.result.reason}
              warnings={d.result.warnings}
              disclosures={d.result.disclosures}
            />
            <KeyValues
              rows={[
                ["Confidence", pct(d.result.confidence_level, 0)],
                [
                  "Horizon",
                  `${hours(d.result.horizon_calendar_seconds)} · ${d.result.horizon_method} × ${d.result.horizon_periods}`,
                ],
                ["VaR (loss, INR)", fmt(d.result.var_loss, 2)],
                ["ES (loss, INR)", fmt(d.result.es_loss, 2)],
                ["VaR CI", `${fmt(d.result.var_ci_low, 2)} – ${fmt(d.result.var_ci_high, 2)}`],
                ["ES standard error", fmt(d.result.es_standard_error, 2)],
                ["Sample size (scenarios)", String(d.result.n_scenarios)],
                ["Tail scenarios", String(d.result.n_tail)],
                ["Portfolio value t0", fmt(d.result.portfolio_value_t0, 2)],
                ["Calculation version", d.result.provenance.calculation_version],
              ]}
            />
            <details className="text-xs text-slate-400">
              <summary>Sign and estimator conventions</summary>
              <KeyValues rows={Object.entries(d.conventions)} />
            </details>
            <DataWindowCard data={d.data} />
            {Object.entries(d.option_rates).map(([pid, r]) => (
              <RateProvenanceCard key={pid} rate={r} title={`Discount rate · ${pid}`} />
            ))}
          </>
        )}
      </RequestStateView>

      <div className="space-y-3 rounded border border-slate-800 p-3">
        <h3 className="text-sm font-semibold text-slate-200">
          Rolling historical VaR backtest (Kupiec / Christoffersen)
        </h3>
        <p className="text-xs text-slate-400">
          Each forecast uses only returns at or before its forecast bar; the realized PnL is the
          next bar. Uses the underlying quantity, confidence and horizon above.
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Field
            label="Estimation window"
            type="number"
            value={estWindow}
            onChange={setEstWindow}
          />
          <Field label="Max forecasts" type="number" value={forecasts} onChange={setForecasts} />
        </div>
        <RunButton
          label="Run backtest"
          disabled={!dataContextReady(ctx) || qty.trim() === "" || btReq.state.phase === "loading"}
          onClick={() =>
            btReq.run(() =>
              fetchQuantBacktest({
                ...dataContextParams(ctx),
                confidence,
                horizon_calendar_hours: horizonHours.trim(),
                underlying_quantity: qty.trim(),
                estimation_window: estWindow.trim(),
                max_forecasts: forecasts.trim(),
              })
            )
          }
        />
        <RequestStateView state={btReq.state} name="Backtest">
          {(d) => (
            <>
              <ResultStatus
                label="Backtest"
                status={d.result.status}
                reason={d.result.reason}
                warnings={d.result.warnings}
              />
              <KeyValues
                rows={[
                  [
                    "Forecasts attempted / used",
                    `${d.n_forecasts_attempted} / ${d.n_forecasts_used}`,
                  ],
                  [
                    "Forecast window",
                    `${ts(d.first_forecast_ts_utc)} → ${ts(d.last_forecast_ts_utc)}`,
                  ],
                  ["Confidence", pct(d.result.confidence_level, 0)],
                  [
                    "Exceptions (observed / expected)",
                    `${d.result.n_exceptions} / ${fmt(d.result.expected_exceptions, 2)}`,
                  ],
                  ["Exception rate", pct(d.result.exception_rate)],
                  ["Kupiec POF p-value", fmt(d.result.kupiec_pvalue)],
                  ["Christoffersen independence p", fmt(d.result.christoffersen_ind_pvalue)],
                  ["Conditional coverage p", fmt(d.result.conditional_coverage_pvalue)],
                ]}
              />
              <KeyValues
                rows={Object.entries(d.forecast_statuses).map(
                  ([k, v]) => [`Forecasts ${k}`, String(v)] as const
                )}
              />
              <DataWindowCard data={d.data} />
            </>
          )}
        </RequestStateView>
      </div>
    </PanelFrame>
  );
}
