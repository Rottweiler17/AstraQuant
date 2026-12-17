"use client";

import { useState } from "react";

import { fetchFootprint } from "@/lib/orderflowApi";
import type { FootprintBarView, FootprintEnvelope, FootprintResultView } from "@/lib/orderflowTypes";

import {
  Field,
  PanelFrame,
  RunButton,
  toUtcIso,
  useQuantRequest,
} from "../quant/QuantCommon";
import {
  allFilled,
  BasisBadge,
  contextParams,
  contextReady,
  DegradedNotice,
  formatMinor,
  formatVolume,
  MissingOrderFlowContext,
  OFRequestStateView,
  ProvenanceStrip,
  ReasonList,
  UnavailableNotice,
  type OrderFlowContext,
} from "./OrderFlowCommon";

export function hhmm(iso: string): string {
  return iso.slice(11, 16);
}

export const MAX_GRID_ROWS = 400;

/**
 * Price rows of the footprint grid, highest first: every tick from the highest to the lowest
 * traded level, so adjacent rows are adjacent ticks (the diagonal imbalance test compares
 * neighbouring ticks). Falls back to traded levels only when the tick is unknown, the levels
 * are off the tick grid, or the span exceeds MAX_GRID_ROWS.
 */
export function footprintPrices(
  bars: readonly FootprintBarView[],
  tickMinor: number | null = null
): number[] {
  const prices = new Set<number>();
  for (const bar of bars) for (const level of bar.levels ?? []) prices.add(level.price_minor);
  const traded = [...prices].sort((a, b) => b - a);
  const hi = traded[0];
  const lo = traded[traded.length - 1];
  if (hi === undefined || lo === undefined || !tickMinor || tickMinor <= 0) return traded;
  if ((hi - lo) % tickMinor !== 0 || (hi - lo) / tickMinor + 1 > MAX_GRID_ROWS) return traded;
  if (traded.some((p) => (hi - p) % tickMinor !== 0)) return traded;
  const rows: number[] = [];
  for (let p = hi; p >= lo; p -= tickMinor) rows.push(p);
  return rows;
}

function FootprintGrid({ result }: { result: FootprintResultView }) {
  const bars = result.bars;
  const prices = footprintPrices(bars, result.tick_minor);
  if (bars.length === 0) {
    return <p className="text-sm text-slate-400">No bars in the requested window.</p>;
  }
  const cells = bars.map((bar) => new Map((bar.levels ?? []).map((l) => [l.price_minor, l])));
  return (
    <div className="overflow-x-auto" data-testid="footprint-grid">
      <table className="border-collapse font-mono text-[11px]">
        <caption className="pb-1 text-left text-xs text-slate-400">
          Cells: sell × buy volume (unknown-side volume as u). Green = buy imbalance, red = sell
          imbalance. Blank = no trades at that tick. Times are bar starts in UTC.
        </caption>
        <thead>
          <tr>
            <th className="sticky left-0 bg-slate-900 px-2 text-right text-slate-400">Price</th>
            {bars.map((bar) => (
              <th key={bar.start_utc} className="px-2 text-slate-400">
                {hhmm(bar.start_utc)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {prices.map((price) => (
            <tr key={price}>
              <th className="sticky left-0 bg-slate-900 px-2 text-right text-slate-300">
                {formatMinor(price)}
              </th>
              {cells.map((byPrice, i) => {
                const level = byPrice.get(price);
                const key = `${bars[i]?.start_utc ?? i}-${price}`;
                if (!level) return <td key={key} className="px-2" />;
                const tone = level.buy_imbalance
                  ? "bg-emerald-900/60 text-emerald-200"
                  : level.sell_imbalance
                    ? "bg-rose-900/60 text-rose-200"
                    : "text-slate-200";
                return (
                  <td
                    key={key}
                    className={`whitespace-nowrap px-2 ${tone}`}
                    data-imbalance={
                      level.buy_imbalance ? "buy" : level.sell_imbalance ? "sell" : undefined
                    }
                  >
                    {level.sell_volume}×{level.buy_volume}
                    {level.unknown_volume > 0 ? (
                      <span className="text-slate-500"> u{level.unknown_volume}</span>
                    ) : null}
                  </td>
                );
              })}
            </tr>
          ))}
          <SummaryRow label="Delta" bars={bars} value={(b) => formatVolume(b.delta)} />
          <SummaryRow label="Unknown" bars={bars} value={(b) => formatVolume(b.unknown_volume)} />
          <SummaryRow label="Total" bars={bars} value={(b) => formatVolume(b.total_volume)} />
          <SummaryRow
            label="Stacks"
            bars={bars}
            value={(b) =>
              (b.stacks ?? []).map((s) => `${s.direction}×${s.length}`).join(" ") || ""
            }
          />
          <SummaryRow label="Flags" bars={bars} value={(b) => [...b.flags].sort().join(" ")} />
        </tbody>
      </table>
    </div>
  );
}

function SummaryRow({
  label,
  bars,
  value,
}: {
  label: string;
  bars: readonly FootprintBarView[];
  value: (bar: FootprintBarView) => string;
}) {
  return (
    <tr className="border-t border-slate-800">
      <th className="sticky left-0 bg-slate-900 px-2 text-right text-slate-400">{label}</th>
      {bars.map((bar) => (
        <td key={bar.start_utc} className="whitespace-nowrap px-2 text-slate-300">
          {value(bar)}
        </td>
      ))}
    </tr>
  );
}

export function FootprintView({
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
        <UnavailableNotice name="Footprint" reasons={envelope.reasons} />
      ) : (
        <>
          {envelope.status === "DEGRADED" ? <DegradedNotice reasons={envelope.reasons} /> : null}
          <p className="text-xs text-slate-400">
            Session {r.session?.session_date ?? "—"} ({r.session?.session_type ?? "—"}), tick{" "}
            {formatMinor(r.tick_minor)}, lot size {r.session?.lot_size ?? "—"}
            {r.session && !r.session.lot_size_verified ? " (unverified)" : ""}. Trades used{" "}
            {formatVolume(r.source_coverage.trades_used)} of{" "}
            {formatVolume(r.source_coverage.trades_input)}. Parameters: minimum level volume{" "}
            {String(r.parameters.v_min_lots ?? "—")} lots, ratio {String(r.parameters.ratio ?? "—")},
            stack {String(r.parameters.n_stack ?? "—")}, max unknown share{" "}
            {String(r.parameters.u_max ?? "—")}, {String(r.parameters.bar_minutes ?? "—")}-minute
            bars.
          </p>
          <ReasonList
            title="Bar flags"
            items={[...new Set(r.bars.flatMap((b) => [...b.flags]))]}
          />
          <FootprintGrid result={r} />
        </>
      )}
    </div>
  );
}

export function FootprintPanel({ ctx }: { ctx: OrderFlowContext }) {
  const [vMinLots, setVMinLots] = useState("");
  const [barMinutes, setBarMinutes] = useState("5");
  const [ratio, setRatio] = useState("3");
  const [nStack, setNStack] = useState("3");
  const [uMax, setUMax] = useState("0.20");
  const [windowStart, setWindowStart] = useState("");
  const [windowEnd, setWindowEnd] = useState("");
  const { state, run } = useQuantRequest<FootprintEnvelope>();
  const ready = contextReady(ctx) && allFilled(vMinLots, barMinutes, ratio, nStack, uMax);

  return (
    <PanelFrame
      title="Footprint"
      subtitle="Per-bar, per-price buy, sell and unknown-side volume with imbalances and stacks. Unknown-side volume is never assigned to buyers or sellers."
    >
      <MissingOrderFlowContext ctx={ctx} />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="Minimum level volume (lots)" value={vMinLots} onChange={setVMinLots} />
        <Field label="Bar minutes" value={barMinutes} onChange={setBarMinutes} />
        <Field label="Imbalance ratio" value={ratio} onChange={setRatio} />
        <Field label="Stack length" value={nStack} onChange={setNStack} />
        <Field label="Max unknown share" value={uMax} onChange={setUMax} />
        <Field
          label="Window start (UTC, optional)"
          value={windowStart}
          onChange={setWindowStart}
        />
        <Field label="Window end (UTC, optional)" value={windowEnd} onChange={setWindowEnd} />
      </div>
      <RunButton
        label="Compute footprint"
        disabled={!ready || state.phase === "loading"}
        onClick={() =>
          run(() =>
            fetchFootprint({
              ...contextParams(ctx),
              v_min_lots: vMinLots.trim(),
              bar_minutes: barMinutes.trim(),
              ratio: ratio.trim(),
              n_stack: nStack.trim(),
              u_max: uMax.trim(),
              window_start: windowStart.trim() ? toUtcIso(windowStart) : undefined,
              window_end: windowEnd.trim() ? toUtcIso(windowEnd) : undefined,
            })
          )
        }
      />
      <OFRequestStateView state={state} name="Footprint">
        {(envelope, receivedAtUtc) => (
          <FootprintView envelope={envelope} receivedAtUtc={receivedAtUtc} />
        )}
      </OFRequestStateView>
    </PanelFrame>
  );
}
