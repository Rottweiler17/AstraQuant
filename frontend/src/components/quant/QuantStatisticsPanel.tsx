"use client";

import { useState } from "react";

import { fetchQuantStatistics } from "@/lib/api";
import type { HurstEstimate, StatisticsResponse } from "@/lib/quantTypes";

import {
  DataWindowCard,
  dataContextParams,
  dataContextReady,
  Field,
  fmt,
  KeyValues,
  MissingContextNote,
  PanelFrame,
  RequestStateView,
  ResultStatus,
  RunButton,
  useQuantRequest,
  type DataContext,
} from "./QuantCommon";

function HurstBlock({ title, h }: { title: string; h: HurstEstimate }) {
  return (
    <div className="space-y-2 rounded border border-slate-800 p-3">
      <h3 className="text-sm font-semibold text-slate-200">{title}</h3>
      <ResultStatus
        label={h.method}
        status={h.status}
        reason={h.reason}
        warnings={h.warnings}
        disclosures={h.disclosures}
      />
      <KeyValues
        rows={[
          ["Hurst exponent", fmt(h.hurst)],
          ["Fit R²", fmt(h.fit_r_squared)],
          [
            "Bootstrap CI",
            h.ci_status === null
              ? "not requested"
              : `${fmt(h.ci_lower)} – ${fmt(h.ci_upper)} (${h.ci_status})`,
          ],
          ["Scales", String(h.scales.length)],
          ["Observations", String(h.n)],
        ]}
      />
    </div>
  );
}

export function QuantStatisticsPanel({ ctx }: { ctx: DataContext }) {
  const [lookback, setLookback] = useState("1000");
  const [boot, setBoot] = useState("0");
  const [seed, setSeed] = useState("0");
  const [vrq, setVrq] = useState("5");
  const req = useQuantRequest<StatisticsResponse>();

  return (
    <PanelFrame
      title="Return Statistics & Hurst"
      subtitle="Distribution moments, Ljung-Box, ADF/KPSS, DFA and R/S Hurst, variance ratio on bar log returns (Slice 3B.3). Descriptive features, not trading signals."
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <Field label="Lookback bars" type="number" value={lookback} onChange={setLookback} />
        <Field
          label="Hurst bootstrap samples (0 = none)"
          type="number"
          value={boot}
          onChange={setBoot}
        />
        <Field label="Bootstrap seed" type="number" value={seed} onChange={setSeed} />
        <Field label="Variance-ratio q" type="number" value={vrq} onChange={setVrq} />
      </div>
      <MissingContextNote ctx={ctx} />
      <RunButton
        label="Compute statistics"
        disabled={!dataContextReady(ctx) || req.state.phase === "loading"}
        onClick={() =>
          req.run(() =>
            fetchQuantStatistics({
              ...dataContextParams(ctx),
              lookback_bars: lookback.trim(),
              hurst_bootstrap_samples: boot.trim(),
              seed: seed.trim(),
              variance_ratio_q: vrq.trim(),
            })
          )
        }
      />
      <RequestStateView state={req.state} name="Statistics">
        {(d) => (
          <>
            <p className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-300">
              {d.caveat}: these are descriptive statistics of past {d.return_type} returns (
              {d.n_returns} returns).
            </p>
            <DataWindowCard data={d.data} />
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              <div className="space-y-2 rounded border border-slate-800 p-3">
                <h3 className="text-sm font-semibold text-slate-200">Distribution</h3>
                <ResultStatus
                  label="Moments"
                  status={d.distribution.status}
                  reason={d.distribution.reason}
                  warnings={d.distribution.warnings}
                />
                <KeyValues
                  rows={[
                    ["Mean", fmt(d.distribution.mean, 6)],
                    ["Std dev", fmt(d.distribution.std, 6)],
                    ["Skewness", fmt(d.distribution.skewness)],
                    ["Excess kurtosis", fmt(d.distribution.excess_kurtosis)],
                    ["Jarque-Bera p", fmt(d.distribution.jarque_bera_pvalue)],
                  ]}
                />
              </div>
              <div className="space-y-2 rounded border border-slate-800 p-3">
                <h3 className="text-sm font-semibold text-slate-200">
                  Dependence & stationarity ({d.stationarity_series})
                </h3>
                <ResultStatus
                  label="ADF/KPSS"
                  status={d.stationarity.status}
                  reason={d.stationarity.reason}
                  warnings={d.stationarity.warnings}
                />
                <KeyValues
                  rows={[
                    ["ADF p-value", fmt(d.stationarity.adf_pvalue)],
                    [
                      "KPSS p-value",
                      `${fmt(d.stationarity.kpss_pvalue)}${
                        d.stationarity.kpss_pvalue_bound
                          ? ` (${d.stationarity.kpss_pvalue_bound})`
                          : ""
                      }`,
                    ],
                    ["Ljung-Box p (first lag)", fmt(d.autocorrelation.ljung_box_pvalue[0] ?? null)],
                    [
                      `Variance ratio (q=${d.variance_ratio.q})`,
                      fmt(d.variance_ratio.variance_ratio),
                    ],
                    ["VR robust z", fmt(d.variance_ratio.z_robust)],
                  ]}
                />
              </div>
              <HurstBlock title="Hurst (DFA)" h={d.hurst_dfa} />
              <HurstBlock title="Hurst (rescaled range)" h={d.hurst_rs} />
            </div>
          </>
        )}
      </RequestStateView>
    </PanelFrame>
  );
}
