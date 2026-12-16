"use client";

import { useState } from "react";

import { fetchQuantMonteCarlo } from "@/lib/api";
import type { MonteCarloResponse, ProbabilityMeasure, UnderlyingKind } from "@/lib/quantTypes";

import {
  Field,
  fmt,
  KeyValues,
  MeasureBadge,
  PanelFrame,
  pct,
  RateProvenanceCard,
  RequestStateView,
  ResultStatus,
  RunButton,
  SelectField,
  toUtcIso,
  useQuantRequest,
} from "./QuantCommon";
import { EMPTY_RATE_INPUT, RateInputs, rateInputReady, rateParams } from "./QuantRateInputs";

const MEASURES: readonly ProbabilityMeasure[] = ["P", "Q"];
const KINDS: readonly UnderlyingKind[] = ["SPOT", "FUTURES"];
const OPTION_CHOICES = ["NONE", "CE", "PE"] as const;
type OptionChoice = (typeof OPTION_CHOICES)[number];

export function QuantMonteCarloPanel() {
  const [measure, setMeasure] = useState<ProbabilityMeasure>("P");
  const [kind, setKind] = useState<UnderlyingKind>("SPOT");
  const [s0, setS0] = useState("");
  const [s0Ts, setS0Ts] = useState("");
  const [s0Ref, setS0Ref] = useState("");
  const [sigma, setSigma] = useState("");
  const [sigmaTs, setSigmaTs] = useState("");
  const [sigmaRef, setSigmaRef] = useState("");
  const [horizonYears, setHorizonYears] = useState("");
  const [asOf, setAsOf] = useState("");
  const [seed, setSeed] = useState("");
  const [nPaths, setNPaths] = useState("10000");
  const [nSteps, setNSteps] = useState("1");
  const [antithetic, setAntithetic] = useState(false);
  const [drift, setDrift] = useState("");
  const [driftRef, setDriftRef] = useState("");
  const [carry, setCarry] = useState("");
  const [rate, setRate] = useState(EMPTY_RATE_INPUT);
  const [option, setOption] = useState<OptionChoice>("NONE");
  const [strike, setStrike] = useState("");
  const req = useQuantRequest<MonteCarloResponse>();

  const baseReady = [s0, s0Ts, s0Ref, sigma, sigmaTs, sigmaRef, horizonYears, asOf, seed].every(
    (v) => v.trim() !== ""
  );
  const measureReady =
    measure === "P"
      ? drift.trim() !== "" && driftRef.trim() !== ""
      : rateInputReady(rate) && (option === "NONE" || strike.trim() !== "");

  return (
    <PanelFrame
      title="Monte Carlo (GBM) Scenarios"
      subtitle="Seeded geometric Brownian motion (Slice 3B.4). Outputs are simulated scenarios under stated assumptions, never forecasts. P = real-world (risk); Q = risk-neutral (valuation only)."
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <SelectField label="Measure" value={measure} options={MEASURES} onChange={setMeasure} />
        <SelectField label="Underlying kind" value={kind} options={KINDS} onChange={setKind} />
        <Field label="S0" type="number" value={s0} onChange={setS0} />
        <Field label="S0 observed (UTC)" value={s0Ts} onChange={setS0Ts} />
        <Field label="S0 source reference" value={s0Ref} onChange={setS0Ref} />
        <Field label="Sigma (annual, decimal)" type="number" value={sigma} onChange={setSigma} />
        <Field label="Sigma observed (UTC)" value={sigmaTs} onChange={setSigmaTs} />
        <Field label="Sigma source reference" value={sigmaRef} onChange={setSigmaRef} />
        <Field
          label="Horizon (years)"
          type="number"
          value={horizonYears}
          onChange={setHorizonYears}
        />
        <Field label="As of (UTC)" value={asOf} onChange={setAsOf} />
        <Field label="Seed" type="number" value={seed} onChange={setSeed} />
        <Field label="Paths" type="number" value={nPaths} onChange={setNPaths} />
        <Field label="Steps" type="number" value={nSteps} onChange={setNSteps} />
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            aria-label="Antithetic variates"
            checked={antithetic}
            onChange={(e) => setAntithetic(e.target.checked)}
          />
          Antithetic variates
        </label>
      </div>
      {measure === "P" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field
            label="Real-world drift (annual, decimal)"
            type="number"
            value={drift}
            onChange={setDrift}
          />
          <Field label="Drift source (your assumption)" value={driftRef} onChange={setDriftRef} />
        </div>
      ) : (
        <div className="space-y-3">
          <RateInputs value={rate} onChange={setRate} />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {kind === "SPOT" ? (
              <Field
                label="Carry yield (spot, continuous)"
                type="number"
                value={carry}
                onChange={setCarry}
              />
            ) : null}
            <SelectField
              label="Value a European option"
              value={option}
              options={OPTION_CHOICES}
              onChange={setOption}
            />
            {option !== "NONE" ? (
              <Field label="Option strike" type="number" value={strike} onChange={setStrike} />
            ) : null}
          </div>
        </div>
      )}
      <RunButton
        label="Simulate scenarios"
        disabled={!baseReady || !measureReady || req.state.phase === "loading"}
        onClick={() =>
          req.run(() =>
            fetchQuantMonteCarlo({
              measure,
              underlying_kind: kind,
              s0: s0.trim(),
              s0_observed_ts_utc: toUtcIso(s0Ts),
              s0_source_reference: s0Ref.trim(),
              sigma: sigma.trim(),
              sigma_observed_ts_utc: toUtcIso(sigmaTs),
              sigma_source_reference: sigmaRef.trim(),
              horizon_years: horizonYears.trim(),
              as_of_utc: toUtcIso(asOf),
              seed: seed.trim(),
              n_paths: nPaths.trim(),
              n_steps: nSteps.trim(),
              antithetic,
              ...(measure === "P"
                ? { real_world_drift: drift.trim(), drift_source: driftRef.trim() }
                : {
                    ...rateParams(rate),
                    carry_yield: kind === "SPOT" ? carry.trim() : "",
                    option_contract_type: option === "NONE" ? "" : option,
                    option_strike: option === "NONE" ? "" : strike.trim(),
                  }),
            })
          )
        }
      />
      <RequestStateView state={req.state} name="Monte Carlo">
        {(d) => (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <MeasureBadge measure={d.measure} />
              <span
                data-testid="scenario-banner"
                className="rounded border border-slate-600 px-2 py-0.5 text-xs text-slate-200"
              >
                SIMULATED SCENARIOS · NOT A FORECAST
              </span>
            </div>
            <p className="text-xs text-slate-400">{d.measure_note}</p>
            <ResultStatus
              label="Simulation"
              status={d.summary.status}
              reason={d.summary.reason}
              warnings={d.summary.warnings}
              disclosures={d.summary.disclosures}
            />
            <KeyValues
              rows={[
                [
                  d.measure === "Q" ? "Drift (r − q, risk-neutral)" : "Drift (assumed, real-world)",
                  pct(d.summary.drift_annual),
                ],
                ["Sigma (annual)", pct(d.summary.sigma_annual)],
                ["Horizon", `${fmt(d.summary.horizon_years, 6)} y (${d.summary.time_basis})`],
                ["Paths × steps", `${d.summary.n_paths} × ${d.summary.n_steps}`],
                ["Mean terminal", fmt(d.summary.mean_terminal, 2)],
                ["Std terminal", fmt(d.summary.std_terminal, 2)],
                [
                  "95 % CI of mean",
                  `${fmt(d.summary.ci95_low, 2)} – ${fmt(d.summary.ci95_high, 2)}`,
                ],
                ["Analytic mean", fmt(d.summary.analytic_mean_terminal, 2)],
                [
                  "RNG",
                  `${d.summary.provenance.rng_algorithm ?? "—"} · seed ${d.summary.provenance.seed ?? "—"}`,
                ],
              ]}
            />
            {Object.keys(d.summary.quantiles).length > 0 ? (
              <div>
                <h3 className="text-xs font-semibold uppercase text-slate-400">
                  Terminal scenario quantiles
                </h3>
                <KeyValues
                  rows={Object.entries(d.summary.quantiles).map(
                    ([q, v]) => [q, fmt(v, 2)] as const
                  )}
                />
              </div>
            ) : null}
            {d.valuation ? (
              <div className="space-y-2 rounded border border-violet-900 p-3">
                <h3 className="text-sm font-semibold text-violet-200">
                  Risk-neutral option value (Q) — valuation only
                </h3>
                <ResultStatus
                  label="MC value"
                  status={d.valuation.status}
                  reason={d.valuation.reason}
                  warnings={d.valuation.warnings}
                />
                <KeyValues
                  rows={[
                    [
                      `${d.valuation.contract_type} ${fmt(d.valuation.strike, 2)}`,
                      fmt(d.valuation.value),
                    ],
                    ["Standard error", fmt(d.valuation.standard_error)],
                    ["95 % CI", `${fmt(d.valuation.ci95_low)} – ${fmt(d.valuation.ci95_high)}`],
                    ["Discount factor", fmt(d.valuation.discount_factor, 6)],
                  ]}
                />
              </div>
            ) : null}
            {d.rate_provenance ? <RateProvenanceCard rate={d.rate_provenance} /> : null}
          </>
        )}
      </RequestStateView>
    </PanelFrame>
  );
}
