"use client";

import { useState } from "react";

import { fetchVolumeProfile, fetchVolumeProfileLevels } from "@/lib/orderflowApi";
import type {
  LevelsEnvelope,
  ProfileEnvelope,
  ProfileFidelity,
  ProfileResultView,
  ProfileSummaryView,
} from "@/lib/orderflowTypes";

import {
  Field,
  KeyValues,
  PanelFrame,
  RunButton,
  SelectField,
  toUtcIso,
  useQuantRequest,
} from "../quant/QuantCommon";
import {
  allFilled,
  Badge,
  contextParams,
  contextReady,
  DegradedNotice,
  formatMinor,
  formatVolume,
  MissingOrderFlowContext,
  OFRequestStateView,
  OFStatusBadge,
  ProvenanceStrip,
  ReasonList,
  UnavailableNotice,
  type OrderFlowContext,
  type ResultFacts,
} from "./OrderFlowCommon";

const FIDELITIES: readonly ProfileFidelity[] = ["EXACT_TICK", "INFERRED_COARSE"];
const TIMEFRAMES = ["1m", "5m", "15m", "1h"] as const;
type Timeframe = (typeof TIMEFRAMES)[number];

/** Profile volume is observed only when it is built from exchange trades (EXACT_TICK). */
export function VolumeBasisBadge({ fidelity }: { fidelity: ProfileFidelity }) {
  return fidelity === "EXACT_TICK" ? (
    <Badge tone="emerald" testId="volume-basis">
      Volume: OBSERVED trades
    </Badge>
  ) : (
    <Badge tone="violet" testId="volume-basis">
      Volume: INFERRED from OHLCV bars
    </Badge>
  );
}

function profileFacts(r: ProfileSummaryView): ResultFacts {
  return {
    basis: <VolumeBasisBadge fidelity={r.profile_fidelity} />,
    fidelity: r.profile_fidelity,
    unknownShare: undefined, // the profile ignores trade side by design
    calculationVersion: r.calculation_version,
    inputHash: r.input_hash,
    capabilityTier: r.capability_tier,
  };
}

function ValueAreaFacts({ r }: { r: ProfileSummaryView }) {
  const va = r.value_area;
  return (
    <KeyValues
      rows={[
        ["POC", formatMinor(va?.poc_minor)],
        ["Value area high", formatMinor(va?.vah_minor)],
        ["Value area low", formatMinor(va?.val_minor)],
        ["Value area volume", va ? `${formatVolume(va.volume)} (target ${formatVolume(va.target)})` : "—"],
        ["Total volume", formatVolume(r.total_volume)],
        ["Grid", formatMinor(r.grid_minor)],
        ["Developing", r.developing ? "yes (as-of inside the range)" : "no"],
        [
          "HVN / LVN",
          <span key="nodes">
            <OFStatusBadge status={r.nodes_status} label="nodes" />{" "}
            {r.hvn.map((n) => formatMinor(n.price_minor)).join(", ") || "none"} /{" "}
            {r.lvn.map((n) => formatMinor(n.price_minor)).join(", ") || "none"}
          </span>,
        ],
      ]}
    />
  );
}

function ProfileBars({ r }: { r: ProfileResultView }) {
  const levels = [...r.levels].sort((a, b) => b.price_minor - a.price_minor);
  const max = Math.max(1, ...levels.map((l) => l.volume));
  const va = r.value_area;
  const hvn = new Set(r.hvn.map((n) => n.price_minor));
  const lvn = new Set(r.lvn.map((n) => n.price_minor));
  return (
    <div className="max-h-96 overflow-y-auto" data-testid="profile-bars">
      <table className="w-full font-mono text-[11px]">
        <tbody>
          {levels.map((l) => {
            const inVa = va !== null && l.price_minor >= va.val_minor && l.price_minor <= va.vah_minor;
            const isPoc = va !== null && l.price_minor === va.poc_minor;
            const marks = [
              isPoc ? "POC" : "",
              hvn.has(l.price_minor) ? "HVN" : "",
              lvn.has(l.price_minor) ? "LVN" : "",
            ].filter(Boolean);
            return (
              <tr key={l.price_minor} data-poc={isPoc ? "true" : undefined}>
                <th className="w-20 pr-2 text-right text-slate-300">{formatMinor(l.price_minor)}</th>
                <td className="w-full">
                  <div
                    className={`h-3 rounded-sm ${
                      isPoc ? "bg-amber-400" : inVa ? "bg-cyan-600" : "bg-slate-600"
                    }`}
                    style={{ width: `${(l.volume / max) * 100}%` }}
                    title={`${formatMinor(l.price_minor)}: ${l.volume}`}
                  />
                </td>
                <td className="w-24 pl-2 text-right text-slate-300">{formatVolume(l.volume)}</td>
                <td className="w-20 pl-2 text-slate-400">{marks.join(" ")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-1 text-xs text-slate-500">
        Amber = POC, cyan = value area, grey = outside the value area. Prices are lower bin edges.
      </p>
    </div>
  );
}

export function ProfileView({
  envelope,
  receivedAtUtc,
}: {
  envelope: ProfileEnvelope;
  receivedAtUtc: string;
}) {
  const r = envelope.result;
  return (
    <div className="space-y-3">
      <ProvenanceStrip
        envelope={envelope}
        receivedAtUtc={receivedAtUtc}
        facts={r ? profileFacts(r) : null}
      />
      {envelope.status === "UNAVAILABLE" || !r ? (
        <UnavailableNotice name="Volume profile" reasons={envelope.reasons} />
      ) : (
        <>
          {envelope.status === "DEGRADED" ? <DegradedNotice reasons={envelope.reasons} /> : null}
          <ReasonList title="Node reasons" items={r.nodes_reasons} />
          <ValueAreaFacts r={r} />
          <ProfileBars r={r} />
        </>
      )}
    </div>
  );
}

export function LevelsView({
  envelope,
  receivedAtUtc,
}: {
  envelope: LevelsEnvelope;
  receivedAtUtc: string;
}) {
  const r = envelope.result;
  const ib = envelope.initial_balance;
  return (
    <div className="space-y-3">
      <ProvenanceStrip
        envelope={envelope}
        receivedAtUtc={receivedAtUtc}
        facts={r ? profileFacts(r) : null}
      />
      {envelope.status === "UNAVAILABLE" || !r ? (
        <UnavailableNotice name="Session levels" reasons={envelope.reasons} />
      ) : (
        <>
          {envelope.status === "DEGRADED" ? <DegradedNotice reasons={envelope.reasons} /> : null}
          <ValueAreaFacts r={r} />
          <section aria-label="Initial balance" className="space-y-1">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-semibold text-slate-400">Initial balance</span>
              {ib ? <OFStatusBadge status={ib.status} /> : <Badge>not computed</Badge>}
            </div>
            <ReasonList title="Initial balance reasons" items={envelope.initial_balance_reasons ?? []} />
            {ib && ib.status !== "UNAVAILABLE" ? (
              <KeyValues
                rows={[
                  ["IB high", formatMinor(ib.high_minor)],
                  ["IB low", formatMinor(ib.low_minor)],
                  ["IB window (UTC)", `${ib.start_utc ?? "—"} to ${ib.end_utc ?? "—"}`],
                ]}
              />
            ) : null}
          </section>
          <section aria-label="Value area migration" className="space-y-1">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-semibold text-slate-400">Value-area migration</span>
              {envelope.migration_status ? (
                <OFStatusBadge status={envelope.migration_status} />
              ) : null}
              <span className="font-mono text-slate-200" data-testid="migration">
                {envelope.value_area_migration ?? "not computed"}
              </span>
            </div>
            <ReasonList title="Migration reasons" items={envelope.migration_reasons ?? []} />
            <p className="text-xs text-slate-400">
              Previous session {envelope.previous_session_date ?? "none"}; POC shift{" "}
              {envelope.poc_shift_minor === null || envelope.poc_shift_minor === undefined
                ? "not computed"
                : formatMinor(envelope.poc_shift_minor)}
              .
            </p>
          </section>
        </>
      )}
    </div>
  );
}

export function VolumeProfilePanel({ ctx }: { ctx: OrderFlowContext }) {
  const [fidelity, setFidelity] = useState<ProfileFidelity>("EXACT_TICK");
  const [timeframe, setTimeframe] = useState<Timeframe>("5m");
  const [rangeStart, setRangeStart] = useState("");
  const [rangeEnd, setRangeEnd] = useState("");
  const [alpha, setAlpha] = useState("0.70");
  const [ibMinutes, setIbMinutes] = useState("60");
  const profile = useQuantRequest<ProfileEnvelope>();
  const levels = useQuantRequest<LevelsEnvelope>();
  const base = contextParams(ctx, false);
  const sourceReady = Boolean(ctx.symbol.trim() && ctx.source_id.trim());
  const common = {
    fidelity,
    timeframe: fidelity === "INFERRED_COARSE" ? timeframe : undefined,
    alpha: alpha.trim(),
  };

  return (
    <PanelFrame
      title="Volume profile"
      subtitle="Volume at price with POC, value area, HVN/LVN, initial balance and value-area migration. EXACT_TICK uses trades; INFERRED_COARSE spreads OHLCV bar volume and is labelled inferred."
    >
      <MissingOrderFlowContext ctx={ctx} rangeOnly />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <SelectField label="Fidelity" value={fidelity} options={FIDELITIES} onChange={setFidelity} />
        {fidelity === "INFERRED_COARSE" ? (
          <SelectField
            label="Bar timeframe (coarse only)"
            value={timeframe}
            options={TIMEFRAMES}
            onChange={setTimeframe}
          />
        ) : (
          <p className="self-end text-xs text-slate-500">Bar timeframe: not used for EXACT_TICK</p>
        )}
        <Field label="Value-area share" value={alpha} onChange={setAlpha} />
        <Field label="Initial balance minutes" value={ibMinutes} onChange={setIbMinutes} />
        <Field label="Range start (UTC)" value={rangeStart} onChange={setRangeStart} />
        <Field label="Range end (UTC)" value={rangeEnd} onChange={setRangeEnd} />
      </div>
      <div className="flex flex-wrap gap-2">
        <RunButton
          label="Compute profile over range"
          disabled={
            !sourceReady || !allFilled(rangeStart, rangeEnd, alpha) || profile.state.phase === "loading"
          }
          onClick={() =>
            profile.run(() =>
              fetchVolumeProfile({
                ...base,
                ...common,
                range_start: toUtcIso(rangeStart),
                range_end: toUtcIso(rangeEnd),
              })
            )
          }
        />
        <RunButton
          label="Compute session levels"
          disabled={!contextReady(ctx) || !allFilled(alpha, ibMinutes) || levels.state.phase === "loading"}
          onClick={() =>
            levels.run(() =>
              fetchVolumeProfileLevels({
                ...contextParams(ctx),
                ...common,
                ib_minutes: ibMinutes.trim(),
              })
            )
          }
        />
      </div>
      <OFRequestStateView state={profile.state} name="Volume profile">
        {(envelope, receivedAtUtc) => (
          <ProfileView envelope={envelope} receivedAtUtc={receivedAtUtc} />
        )}
      </OFRequestStateView>
      <OFRequestStateView state={levels.state} name="Session levels">
        {(envelope, receivedAtUtc) => (
          <LevelsView envelope={envelope} receivedAtUtc={receivedAtUtc} />
        )}
      </OFRequestStateView>
    </PanelFrame>
  );
}
