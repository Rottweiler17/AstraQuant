"use client";

import { useState } from "react";

import { fetchCvd, fetchDelta } from "@/lib/orderflowApi";
import type { CVDEnvelope, CVDPointView, FootprintEnvelope } from "@/lib/orderflowTypes";

import {
  Field,
  PanelFrame,
  RunButton,
  toUtcIso,
  useQuantRequest,
} from "../quant/QuantCommon";
import { hhmm } from "./FootprintPanel";
import {
  allFilled,
  BasisBadge,
  contextParams,
  contextReady,
  DegradedNotice,
  formatVolume,
  MissingOrderFlowContext,
  OFRequestStateView,
  ProvenanceStrip,
  ReasonList,
  UnavailableNotice,
  type OrderFlowContext,
} from "./OrderFlowCommon";

const W = 720;
const H = 220;
const PAD = 28;

/** SVG coordinates of a series on a shared vertical scale (display only; values stay exact). */
export function seriesPath(values: readonly number[], lo: number, hi: number): string {
  if (values.length === 0) return "";
  const span = hi - lo || 1;
  const step = values.length > 1 ? (W - 2 * PAD) / (values.length - 1) : 0;
  return values
    .map((v, i) => {
      const x = PAD + i * step;
      const y = H - PAD - ((v - lo) / span) * (H - 2 * PAD);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function CvdChart({ points }: { points: readonly CVDPointView[] }) {
  const cvd = points.map((p) => p.cvd);
  const unknown = points.map((p) => p.cumulative_unknown);
  const lo = Math.min(0, ...cvd, ...unknown);
  const hi = Math.max(0, ...cvd, ...unknown);
  const step = points.length > 1 ? (W - 2 * PAD) / (points.length - 1) : 0;
  const boundaries = points.flatMap((p, i) =>
    i > 0 && p.session_date !== points[i - 1]?.session_date ? [i] : []
  );
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Cumulative volume delta and cumulative unknown-side volume"
      className="w-full max-w-3xl rounded bg-slate-950"
      data-testid="cvd-chart"
    >
      <path d={seriesPath(cvd, lo, hi)} fill="none" stroke="#22d3ee" strokeWidth={1.5} />
      <path
        d={seriesPath(unknown, lo, hi)}
        fill="none"
        stroke="#94a3b8"
        strokeDasharray="4 3"
        strokeWidth={1}
      />
      {boundaries.map((i) => (
        <line
          key={`b${i}`}
          x1={PAD + i * step}
          x2={PAD + i * step}
          y1={PAD}
          y2={H - PAD}
          stroke="#475569"
          strokeDasharray="2 2"
          data-testid="session-boundary"
        />
      ))}
      {points.flatMap((p, i) =>
        p.bearish_divergence || p.bullish_divergence
          ? [
              <circle
                key={`d${p.start_utc}`}
                cx={PAD + i * step}
                cy={PAD / 2}
                r={3}
                fill={p.bearish_divergence ? "#f43f5e" : "#10b981"}
                data-testid="divergence-marker"
              >
                <title>
                  {p.bearish_divergence ? "Bearish" : "Bullish"} divergence at {p.start_utc}
                </title>
              </circle>,
            ]
          : []
      )}
      <text x={PAD} y={H - 8} fill="#94a3b8" fontSize={10}>
        {points[0] ? `${points[0].session_date} ${hhmm(points[0].start_utc)} UTC` : ""}
      </text>
      <text x={W - PAD} y={H - 8} fill="#94a3b8" fontSize={10} textAnchor="end">
        {points.length > 0
          ? `${points[points.length - 1]?.session_date} ${hhmm(points[points.length - 1]?.end_utc ?? "")} UTC`
          : ""}
      </text>
      <text x={4} y={12} fill="#22d3ee" fontSize={10}>
        scale max {formatVolume(hi)} / min {formatVolume(lo)}
      </text>
      <text x={W - 4} y={12} fill="#94a3b8" fontSize={10} textAnchor="end">
        dashed: cumulative unknown side
      </text>
    </svg>
  );
}

export function CvdView({
  envelope,
  receivedAtUtc,
}: {
  envelope: CVDEnvelope;
  receivedAtUtc: string;
}) {
  const r = envelope.result;
  const last = r?.points[r.points.length - 1];
  return (
    <div className="space-y-3">
      <ProvenanceStrip
        envelope={envelope}
        receivedAtUtc={receivedAtUtc}
        facts={
          r
            ? {
                basis: <BasisBadge methods={r.inference_methods} />,
                fidelity: "EXACT_TICK (engine definition: trade prices on the tick grid)",
                unknownShare: r.unknown_share,
                calculationVersion: r.calculation_version,
                inputHash: r.input_hash,
                capabilityTier: r.capability_tier,
              }
            : null
        }
      />
      {envelope.status === "UNAVAILABLE" || !r ? (
        <UnavailableNotice name="CVD" reasons={envelope.reasons} />
      ) : (
        <>
          {envelope.status === "DEGRADED" ? <DegradedNotice reasons={envelope.reasons} /> : null}
          <p className="text-xs text-slate-400">
            {r.span_sessions ? "Anchored across sessions" : "Single session"}; anchor{" "}
            {envelope.effective_anchor ?? r.anchor_utc ?? "session open"}; lookback {r.lookback}{" "}
            bars. Final CVD {formatVolume(last?.cvd)}, cumulative unknown{" "}
            {formatVolume(last?.cumulative_unknown)}.
          </p>
          {envelope.excluded_sessions && envelope.excluded_sessions.length > 0 ? (
            <ul className="text-xs text-slate-400" data-testid="excluded-sessions">
              {envelope.excluded_sessions.map((s) => (
                <li key={s.session_date}>
                  Excluded {s.session_date}: <span className="font-mono">{s.reason}</span>
                </li>
              ))}
            </ul>
          ) : null}
          <CvdChart points={r.points} />
          <ReasonList
            title="Point flags"
            items={[...new Set(r.points.flatMap((p) => [...p.flags]))]}
          />
        </>
      )}
    </div>
  );
}

export function DeltaView({
  envelope,
  receivedAtUtc,
}: {
  envelope: FootprintEnvelope;
  receivedAtUtc: string;
}) {
  const r = envelope.result;
  return (
    <div className="space-y-3">
      <ProvenanceStrip
        envelope={envelope}
        receivedAtUtc={receivedAtUtc}
        facts={
          r
            ? {
                basis: <BasisBadge methods={r.inference_methods} />,
                fidelity: "EXACT_TICK (engine definition: trade prices on the tick grid)",
                unknownShare: r.unknown_share,
                calculationVersion: r.calculation_version,
                inputHash: r.input_hash,
                capabilityTier: r.capability_tier,
              }
            : null
        }
      />
      {envelope.status === "UNAVAILABLE" || !r ? (
        <UnavailableNotice name="Bar delta" reasons={envelope.reasons} />
      ) : (
        <>
          {envelope.status === "DEGRADED" ? <DegradedNotice reasons={envelope.reasons} /> : null}
          <p className="text-xs text-slate-400">
            Session {r.session?.session_date ?? "—"},{" "}
            {String(r.parameters.bar_minutes ?? "—")}-minute bars.
          </p>
          <div className="max-h-72 overflow-y-auto">
            <table className="w-full text-left font-mono text-xs" data-testid="delta-table">
              <thead className="text-slate-400">
                <tr>
                  <th>Bar (UTC)</th>
                  <th className="text-right">Buy</th>
                  <th className="text-right">Sell</th>
                  <th className="text-right">Unknown</th>
                  <th className="text-right">Delta</th>
                  <th className="text-right">Delta ratio</th>
                  <th>Flags</th>
                </tr>
              </thead>
              <tbody className="text-slate-200">
                {r.bars.map((b) => (
                  <tr key={b.start_utc}>
                    <td>{hhmm(b.start_utc)}</td>
                    <td className="text-right">{formatVolume(b.buy_volume)}</td>
                    <td className="text-right">{formatVolume(b.sell_volume)}</td>
                    <td className="text-right">{formatVolume(b.unknown_volume)}</td>
                    <td className="text-right">{formatVolume(b.delta)}</td>
                    <td className="text-right">{b.delta_ratio ?? "not computed"}</td>
                    <td>{[...b.flags].sort().join(" ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

export function DeltaCvdPanel({ ctx }: { ctx: OrderFlowContext }) {
  const [barMinutes, setBarMinutes] = useState("5");
  const [anchor, setAnchor] = useState("");
  const [spanSessions, setSpanSessions] = useState(false);
  const [lookback, setLookback] = useState("20");
  const cvd = useQuantRequest<CVDEnvelope>();
  const delta = useQuantRequest<FootprintEnvelope>();
  const ready = contextReady(ctx) && allFilled(barMinutes);
  const cvdReady = ready && allFilled(lookback);

  return (
    <PanelFrame
      title="Delta and CVD"
      subtitle="Bar delta and cumulative volume delta. The cumulative unknown-side volume is plotted beside CVD so unclassified flow stays visible."
    >
      <MissingOrderFlowContext ctx={ctx} />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="Bar minutes" value={barMinutes} onChange={setBarMinutes} />
        <Field label="CVD anchor (UTC, optional)" value={anchor} onChange={setAnchor} />
        <Field label="Divergence lookback (bars)" value={lookback} onChange={setLookback} />
        <label className="flex items-end gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            aria-label="Span sessions from the anchor"
            checked={spanSessions}
            onChange={(e) => setSpanSessions(e.target.checked)}
          />
          Span sessions from the anchor
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        <RunButton
          label="Compute bar delta"
          disabled={!ready || delta.state.phase === "loading"}
          onClick={() =>
            delta.run(() => fetchDelta({ ...contextParams(ctx), bar_minutes: barMinutes.trim() }))
          }
        />
        <RunButton
          label="Compute CVD"
          disabled={!cvdReady || cvd.state.phase === "loading"}
          onClick={() =>
            cvd.run(() =>
              fetchCvd({
                ...contextParams(ctx),
                bar_minutes: barMinutes.trim(),
                anchor: anchor.trim() ? toUtcIso(anchor) : undefined,
                span_sessions: spanSessions ? "true" : undefined,
                lookback: lookback.trim(),
              })
            )
          }
        />
      </div>
      <OFRequestStateView state={delta.state} name="Bar delta">
        {(envelope, receivedAtUtc) => (
          <DeltaView envelope={envelope} receivedAtUtc={receivedAtUtc} />
        )}
      </OFRequestStateView>
      <OFRequestStateView state={cvd.state} name="CVD">
        {(envelope, receivedAtUtc) => <CvdView envelope={envelope} receivedAtUtc={receivedAtUtc} />}
      </OFRequestStateView>
    </PanelFrame>
  );
}
