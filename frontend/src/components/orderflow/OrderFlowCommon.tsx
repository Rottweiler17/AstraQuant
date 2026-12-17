"use client";

import type { ReactNode } from "react";

import type { RequestState } from "../quant/QuantCommon";

import type { QuantParams } from "@/lib/api";
import type { OrderFlowEnvelope, OrderFlowStatus } from "@/lib/orderflowTypes";

import { RequestStateView, toUtcIso, ts } from "../quant/QuantCommon";

// ------------------------------------------------------------------------------- formatting
const MINOR_PER_RUPEE = 100;

/** Format integer minor units (paise) as rupees with exact integer arithmetic. */
export function formatMinor(minor: number | null | undefined): string {
  if (minor === null || minor === undefined || !Number.isSafeInteger(minor)) return "—";
  const sign = minor < 0 ? "-" : "";
  const abs = Math.abs(minor);
  const whole = Math.floor(abs / MINOR_PER_RUPEE);
  const frac = String(abs % MINOR_PER_RUPEE).padStart(2, "0");
  return `${sign}${whole}.${frac}`;
}

/** Format an integer volume; never turns a missing value into 0. */
export function formatVolume(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-IN");
}

/**
 * Shift a non-negative decimal string two places (share -> percent) without floating point:
 * "0.001333" -> "0.1333 %". Anything that is not a plain decimal is shown as given.
 */
export function formatShare(share: string | null | undefined): string {
  if (share === null || share === undefined) return "not computed";
  const m = /^([0-9]+)(?:\.([0-9]+))?$/.exec(share);
  if (!m) return share;
  const intPart = m[1] ?? "0";
  const frac = (m[2] ?? "").padEnd(2, "0");
  const whole = `${intPart}${frac.slice(0, 2)}`.replace(/^0+(?=\d)/, "");
  const rest = frac.slice(2).replace(/0+$/, "");
  return `${whole}${rest ? `.${rest}` : ""} %`;
}

// ------------------------------------------------------------------------------ provenance
export interface AggressorBasis {
  readonly label: string;
  readonly observed: boolean;
  readonly methods: readonly string[];
}

/**
 * How buy/sell sides were obtained. Only `OBSERVED` is exchange-observed; every `INFERRED_*`
 * method (including order-match, D-S2) is inferred, and `NONE` leaves the side unknown.
 */
export function aggressorBasis(
  methods: Readonly<Record<string, string>> | null | undefined
): AggressorBasis {
  const keys = Object.keys(methods ?? {}).sort();
  if (keys.length === 0) return { label: "NO CLASSIFIED VOLUME", observed: false, methods: keys };
  // Fail closed: observed only when every method is OBSERVED (an unknown key is not observed).
  if (keys.every((k) => k === "OBSERVED")) {
    return { label: "OBSERVED", observed: true, methods: keys };
  }
  const parts: string[] = [];
  if (keys.includes("OBSERVED")) parts.push("OBSERVED");
  if (keys.some((k) => k.startsWith("INFERRED_"))) parts.push("INFERRED");
  if (keys.includes("NONE")) parts.push("SIDE UNKNOWN");
  if (keys.some((k) => k !== "OBSERVED" && k !== "NONE" && !k.startsWith("INFERRED_"))) {
    parts.push("UNRECOGNISED");
  }
  const label =
    parts.length === 1
      ? parts[0] === "UNRECOGNISED"
        ? "UNRECOGNISED BASIS"
        : (parts[0] ?? "UNRECOGNISED BASIS")
      : `MIXED: ${parts.join(" + ")}`;
  return { label, observed: false, methods: keys };
}

const STATUS_STYLES: Readonly<Record<OrderFlowStatus, string>> = {
  OK: "border-emerald-700 bg-emerald-950 text-emerald-300",
  DEGRADED: "border-amber-700 bg-amber-950 text-amber-300",
  UNAVAILABLE: "border-slate-600 bg-slate-800 text-slate-200",
};

export function OFStatusBadge({ status, label }: { status: OrderFlowStatus; label?: string }) {
  return (
    <span
      data-testid="of-status-badge"
      className={`rounded border px-2 py-0.5 text-xs font-semibold ${STATUS_STYLES[status]}`}
    >
      {label ? `${label}: ` : ""}
      {status}
    </span>
  );
}

export function Badge({
  children,
  tone = "slate",
  testId,
  title,
}: {
  children: ReactNode;
  tone?: "slate" | "amber" | "sky" | "violet" | "emerald";
  testId?: string;
  title?: string;
}) {
  const tones = {
    slate: "border-slate-700 bg-slate-800 text-slate-200",
    amber: "border-amber-700 bg-amber-950 text-amber-300",
    sky: "border-sky-700 bg-sky-950 text-sky-200",
    violet: "border-violet-700 bg-violet-950 text-violet-200",
    emerald: "border-emerald-700 bg-emerald-950 text-emerald-300",
  } as const;
  return (
    <span
      data-testid={testId}
      title={title}
      className={`rounded border px-2 py-0.5 text-xs font-semibold ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

export function ReasonList({ title, items }: { title: string; items: readonly string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="text-xs" data-testid={`reasons-${title.toLowerCase().replace(/\W+/g, "-")}`}>
      <span className="font-semibold text-slate-400">{title}: </span>
      {[...items].sort().map((r) => (
        <span
          key={r}
          className="mr-1 inline-block rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-300"
        >
          {r}
        </span>
      ))}
    </div>
  );
}

export interface ResultFacts {
  /** Observed/inferred basis of the buy/sell split, or of the profile volume. */
  readonly basis: ReactNode;
  readonly fidelity: string;
  /** `undefined` when the result ignores trade side by design (volume profile). */
  readonly unknownShare: string | null | undefined;
  readonly calculationVersion: string | null;
  readonly inputHash: string | null;
  readonly capabilityTier: string | null;
}

/**
 * The data-fidelity strip every order-flow view shows (MASTER_ARCHITECTURE §5.3, acceptance
 * §5): status, reasons, source, tier, observed/inferred, fidelity, unknown share, calculation
 * version, as-of time and when it was computed.
 */
export function ProvenanceStrip<R>({
  envelope,
  facts,
  receivedAtUtc,
}: {
  envelope: OrderFlowEnvelope<R>;
  facts: ResultFacts | null;
  receivedAtUtc: string;
}) {
  const p = envelope.provenance;
  const req = envelope.request;
  const asOf = typeof req.as_of === "string" ? req.as_of : null;
  const str = (key: string): string | null => {
    const v = req[key];
    return typeof v === "string" || typeof v === "number" ? String(v) : null;
  };
  const scope =
    str("session_date") !== null
      ? `session ${str("session_date")}`
      : `range ${ts(str("range_start"))} to ${ts(str("range_end"))}`;
  const bars = str("bar_minutes");
  return (
    <section
      aria-label="Data provenance"
      className="space-y-2 rounded border border-slate-800 bg-slate-950/60 p-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <OFStatusBadge status={envelope.status} />
        {p ? (
          <>
            <Badge testId="source-badge" title={`source ${p.source_id}`}>
              Source: {p.provider_name}
            </Badge>
            <Badge testId="tier-badge">Tier: {facts?.capabilityTier ?? p.capability_tier}</Badge>
            {p.is_synthetic ? (
              <Badge tone="amber" testId="synthetic-badge">
                SYNTHETIC DATA
              </Badge>
            ) : null}
          </>
        ) : (
          <Badge testId="source-badge">Source: not resolved</Badge>
        )}
        {facts ? (
          <>
            <span data-testid="basis-badge">{facts.basis}</span>
            <Badge tone="sky" testId="fidelity-badge">
              Fidelity: {facts.fidelity}
            </Badge>
          </>
        ) : null}
      </div>
      <ReasonList title="Reasons" items={envelope.reasons} />
      <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
        <Fact
          k="Instrument"
          v={`${p?.canonical_symbol ?? str("symbol") ?? "—"}, ${scope}${bars ? `, ${bars}-minute bars` : ""}`}
        />
        <Fact
          k="Unknown-side share"
          v={
            facts?.unknownShare === undefined
              ? "n/a (side-agnostic)"
              : facts
                ? formatShare(facts.unknownShare)
                : "—"
          }
        />
        <Fact k="Calculation version" v={facts?.calculationVersion ?? "—"} />
        <Fact k="Facade version" v={p?.facade_version ?? "—"} />
        <Fact k="Data as of (cut-off)" v={ts(asOf)} />
        <Fact k="Freshness" v={freshness(asOf, receivedAtUtc)} />
        <Fact k="Received at (client)" v={ts(receivedAtUtc)} />
        <Fact k="Entitlement" v={p?.entitlement_id ?? "—"} />
        <Fact
          k="Input hash"
          v={facts?.inputHash ? `${facts.inputHash.slice(0, 16)}…` : "—"}
          title={facts?.inputHash ?? undefined}
        />
        {envelope.failed_session_date ? (
          <Fact k="Failed session" v={envelope.failed_session_date} />
        ) : null}
      </dl>
    </section>
  );
}

/** Age of the data cut-off when the response arrived (minutes, hours or days). */
export function freshness(asOf: string | null, receivedAtUtc: string): string {
  if (!asOf) return "unknown";
  const age = Date.parse(receivedAtUtc) - Date.parse(asOf);
  if (!Number.isFinite(age)) return "unknown";
  if (age < 0) return "cut-off after receipt (clock skew)";
  const minutes = Math.floor(age / 60000);
  if (minutes < 2) return "live (cut-off within 2 minutes)";
  if (minutes < 120) return `historical cut-off, ${minutes} minutes old`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `historical cut-off, ${hours} hours old`;
  return `historical cut-off, ${Math.floor(hours / 24)} days old`;
}

function Fact({ k, v, title }: { k: string; v: string; title?: string }) {
  return (
    <div className="flex justify-between gap-3 border-b border-slate-800/60 py-0.5">
      <dt className="text-slate-400">{k}</dt>
      <dd className="text-right font-mono text-slate-100" title={title}>
        {v}
      </dd>
    </div>
  );
}

/** Aggressor basis badge shared by footprint, delta and CVD. */
export function BasisBadge({ methods }: { methods: Readonly<Record<string, string>> }) {
  const basis = aggressorBasis(methods);
  return (
    <Badge
      tone={basis.observed ? "emerald" : "violet"}
      testId="aggressor-basis"
      title={basis.methods.join(", ")}
    >
      Side: {basis.label}
      {basis.methods.length > 0 ? ` (${basis.methods.join(", ")})` : ""}
    </Badge>
  );
}

/** Shown in place of a result when the backend answered UNAVAILABLE. Nothing is substituted. */
export function UnavailableNotice({ name, reasons }: { name: string; reasons: readonly string[] }) {
  return (
    <div
      role="alert"
      data-testid="unavailable-notice"
      className="rounded border border-slate-600 bg-slate-900 p-3 text-sm text-slate-200"
    >
      <p className="font-semibold">
        {name} unavailable{" "}
        <span className="font-mono text-xs">({[...reasons].sort().join(", ") || "no reason"})</span>
      </p>
      <p className="mt-1 text-xs text-slate-400">
        No value is substituted when capability, entitlement, reference data or trades are missing.
      </p>
    </div>
  );
}

/** Banner for a DEGRADED result: the values are shown, with the reasons, never silently. */
export function DegradedNotice({ reasons }: { reasons: readonly string[] }) {
  return (
    <div
      role="note"
      data-testid="degraded-notice"
      className="rounded border border-amber-700 bg-amber-950/40 p-2 text-xs text-amber-200"
    >
      Degraded result: {[...reasons].sort().join(", ")}. Values are shown with these caveats.
    </div>
  );
}

/**
 * Request state for order-flow views: idle, loading and error as in the quant views; a result
 * is rendered with its provenance strip, which shows the data cut-off, freshness and the
 * client receipt time (no "computed at" line, since the server does not report one).
 */
export function OFRequestStateView<T>({
  state,
  name,
  children,
}: {
  state: RequestState<T>;
  name: string;
  children: (data: T, receivedAtUtc: string) => ReactNode;
}) {
  if (state.phase === "success") {
    return <div className="space-y-3">{children(state.data, state.receivedAtUtc)}</div>;
  }
  return (
    <RequestStateView state={state} name={name}>
      {children}
    </RequestStateView>
  );
}

// --------------------------------------------------------------------------- shared context
export interface OrderFlowContext {
  readonly symbol: string;
  readonly source_id: string;
  readonly session_date: string;
  /** Optional; empty means "now" on the backend. */
  readonly as_of: string;
}

export function contextReady(ctx: OrderFlowContext): boolean {
  return Boolean(ctx.symbol.trim() && ctx.source_id.trim() && ctx.session_date.trim());
}

export function contextParams(ctx: OrderFlowContext, withSession = true): QuantParams {
  return {
    symbol: ctx.symbol.trim(),
    source_id: ctx.source_id.trim(),
    session_date: withSession ? ctx.session_date.trim() : undefined,
    as_of: ctx.as_of.trim() ? toUtcIso(ctx.as_of) : undefined,
  };
}

/** True when every listed field has a value (cleared fields never fall back silently). */
export function allFilled(...values: readonly string[]): boolean {
  return values.every((v) => v.trim() !== "");
}

export function MissingOrderFlowContext({
  ctx,
  rangeOnly = false,
}: {
  ctx: OrderFlowContext;
  /** True for views that need no session date (the range profile). */
  rangeOnly?: boolean;
}) {
  if (contextReady(ctx)) return null;
  return (
    <p className="text-xs text-amber-300">
      {rangeOnly
        ? "Set the instrument and entitled data source above; the range profile needs no session date, session levels do."
        : "Set the instrument, entitled data source and session date in the context above first."}
    </p>
  );
}
