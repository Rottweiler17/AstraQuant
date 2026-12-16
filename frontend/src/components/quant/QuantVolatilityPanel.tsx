"use client";

import { useState } from "react";

import { fetchQuantHistoricalVolatility } from "@/lib/api";
import type { HistoricalVolatilityResponse, VolatilityEstimate } from "@/lib/quantTypes";

import {
  DataWindowCard,
  dataContextParams,
  dataContextReady,
  Field,
  KeyValues,
  MissingContextNote,
  PanelFrame,
  pct,
  RequestStateView,
  ResultStatus,
  RunButton,
  ts,
  useQuantRequest,
  type DataContext,
} from "./QuantCommon";

function EstimateBlock({ title, est }: { title: string; est: VolatilityEstimate | null }) {
  if (est === null) {
    return <p className="text-sm text-slate-500">{title}: not computed.</p>;
  }
  return (
    <div className="space-y-2 rounded border border-slate-800 p-3">
      <h3 className="text-sm font-semibold text-slate-200">{title}</h3>
      <ResultStatus
        label={est.estimator}
        status={est.status}
        reason={est.reason}
        warnings={est.warnings}
        disclosures={est.disclosures}
      />
      <KeyValues
        rows={[
          ["Annualized volatility", pct(est.sigma_annualized)],
          ["Per-period volatility", pct(est.sigma_per_period, 4)],
          ["Annualization", `${est.periods_per_year} / ${est.time_basis}`],
          ["Returns used", String(est.n_returns)],
          ["Window", `${ts(est.window_start_utc)} → ${ts(est.window_end_utc)}`],
          ["Calculation version", est.provenance.calculation_version],
        ]}
      />
    </div>
  );
}

export function QuantVolatilityPanel({ ctx }: { ctx: DataContext }) {
  const [lookback, setLookback] = useState("252");
  const [ppy, setPpy] = useState("");
  const [basis, setBasis] = useState("");
  const [maxGapHours, setMaxGapHours] = useState("");
  const req = useQuantRequest<HistoricalVolatilityResponse>();

  return (
    <PanelFrame
      title="Historical Volatility"
      subtitle="Close-to-close and Parkinson estimators over committed bars at or before as-of (Slice 3B.3). Realized (P) volatility; not implied, not a forecast."
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <Field label="Lookback bars" type="number" value={lookback} onChange={setLookback} />
        <Field
          label="Periods per year (non-daily only)"
          type="number"
          value={ppy}
          onChange={setPpy}
        />
        <Field label="Time basis (non-daily only)" value={basis} onChange={setBasis} />
        <Field
          label="Max gap hours (optional)"
          type="number"
          value={maxGapHours}
          onChange={setMaxGapHours}
        />
      </div>
      <MissingContextNote ctx={ctx} />
      <RunButton
        label="Compute volatility"
        disabled={!dataContextReady(ctx) || req.state.phase === "loading"}
        onClick={() =>
          req.run(() =>
            fetchQuantHistoricalVolatility({
              ...dataContextParams(ctx),
              lookback_bars: lookback.trim(),
              periods_per_year: ppy.trim(),
              time_basis: basis.trim(),
              max_gap_hours: maxGapHours.trim(),
            })
          )
        }
      />
      <RequestStateView state={req.state} name="Historical volatility">
        {(d) => (
          <>
            <DataWindowCard data={d.data} />
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              <EstimateBlock title="Close-to-close" est={d.close_to_close} />
              <EstimateBlock title="Parkinson (high-low)" est={d.parkinson} />
            </div>
          </>
        )}
      </RequestStateView>
    </PanelFrame>
  );
}
