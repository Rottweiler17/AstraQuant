"use client";

import { useCallback, useRef, useState, type ReactNode } from "react";

import { QuantApiError } from "@/lib/api";
import type { DataWindowView, ProbabilityMeasure, RateProvenance } from "@/lib/quantTypes";

// ------------------------------------------------------------------------------ request state
export type RequestState<T> =
  | { readonly phase: "idle" }
  | { readonly phase: "loading" }
  | { readonly phase: "success"; readonly data: T; readonly receivedAtUtc: string }
  | { readonly phase: "error"; readonly error: QuantApiError };

/** Run a request on demand. A newer request supersedes an older one (no stale results shown). */
export function useQuantRequest<T>(): {
  state: RequestState<T>;
  run: (request: () => Promise<T>) => void;
} {
  const [state, setState] = useState<RequestState<T>>({ phase: "idle" });
  const latest = useRef(0);
  const run = useCallback((request: () => Promise<T>) => {
    const id = latest.current + 1;
    latest.current = id;
    setState({ phase: "loading" });
    request()
      .then((data) => {
        if (latest.current === id) {
          setState({ phase: "success", data, receivedAtUtc: new Date().toISOString() });
        }
      })
      .catch((err: unknown) => {
        if (latest.current !== id) return;
        const error =
          err instanceof QuantApiError
            ? err
            : new QuantApiError("Unexpected client error", {
                httpStatus: 0,
                code: "CLIENT_ERROR",
                kind: "SERVER_ERROR",
              });
        setState({ phase: "error", error });
      });
  }, []);
  return { state, run };
}

// ------------------------------------------------------------------------------- formatting
/** Format a backend number; `null` is "not computed" and is never shown as 0. */
export function fmt(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "not computed";
  return value.toLocaleString("en-IN", {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  });
}

export function pct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "not computed";
  return `${(value * 100).toFixed(digits)} %`;
}

export function ts(value: string | null | undefined): string {
  return value ? value.replace("T", " ").replace("Z", " UTC").replace("+00:00", " UTC") : "—";
}

// ------------------------------------------------------------------------------------ badges
const STATUS_STYLES: Readonly<Record<string, string>> = {
  VALID: "border-emerald-700 bg-emerald-950 text-emerald-300",
  DEGRADED: "border-amber-700 bg-amber-950 text-amber-300",
};
const FAILED_STYLE = "border-rose-800 bg-rose-950 text-rose-300";

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  return (
    <span
      data-testid="status-badge"
      className={`rounded border px-2 py-0.5 text-xs font-semibold ${
        STATUS_STYLES[status] ?? FAILED_STYLE
      }`}
    >
      {label ? `${label}: ` : ""}
      {status}
    </span>
  );
}

/** P (real-world, risk) and Q (risk-neutral, valuation only) are always labelled explicitly. */
export function MeasureBadge({ measure }: { measure: ProbabilityMeasure }) {
  return measure === "Q" ? (
    <span
      data-testid="measure-badge"
      className="rounded border border-violet-700 bg-violet-950 px-2 py-0.5 text-xs font-semibold text-violet-200"
    >
      Q-MEASURE · RISK-NEUTRAL · VALUATION ONLY
    </span>
  ) : (
    <span
      data-testid="measure-badge"
      className="rounded border border-sky-700 bg-sky-950 px-2 py-0.5 text-xs font-semibold text-sky-200"
    >
      P-MEASURE · REAL-WORLD · RISK SCENARIOS
    </span>
  );
}

export function TagList({ title, items }: { title: string; items: readonly string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="text-xs">
      <span className="font-semibold text-slate-400">{title}: </span>
      {items.map((item) => (
        <span
          key={item}
          className="mr-1 inline-block rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-300"
        >
          {item}
        </span>
      ))}
    </div>
  );
}

/** Status line for any engine result: status, reason, warnings and disclosures. */
export function ResultStatus({
  label,
  status,
  reason,
  warnings,
  disclosures,
}: {
  label: string;
  status: string;
  reason: string | null;
  warnings: readonly string[];
  disclosures?: readonly string[];
}) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={status} label={label} />
        {reason ? <span className="text-xs text-slate-400">{reason}</span> : null}
      </div>
      <TagList title="Warnings" items={warnings} />
      <TagList title="Disclosures" items={disclosures ?? []} />
    </div>
  );
}

// ------------------------------------------------------------------------------- key/values
export function KeyValues({ rows }: { rows: ReadonlyArray<readonly [string, ReactNode]> }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k} className="flex justify-between gap-3 border-b border-slate-800/60 py-0.5">
          <dt className="text-slate-400">{k}</dt>
          <dd className="text-right font-mono text-slate-100">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

// -------------------------------------------------------------------------------- provenance
export function DataWindowCard({ data }: { data: DataWindowView }) {
  return (
    <section
      aria-label="Data provenance"
      className="rounded border border-slate-800 bg-slate-950/60 p-3"
    >
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
        <span className="font-semibold uppercase tracking-wider text-slate-400">Data window</span>
        {data.is_synthetic ? (
          <span className="rounded border border-amber-700 bg-amber-950 px-2 py-0.5 font-semibold text-amber-300">
            SYNTHETIC
          </span>
        ) : null}
        <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-slate-300">
          OBSERVED BARS · point-in-time
        </span>
      </div>
      <KeyValues
        rows={[
          ["Instrument", `${data.canonical_symbol} (${data.asset_class})`],
          ["Data source", data.provider_name],
          ["Timeframe", data.timeframe],
          ["Entitlement (permitted use)", data.permitted_use],
          ["As of", ts(data.as_of_utc)],
          ["Bars used", String(data.n_bars)],
          ["First bar", ts(data.first_bar_ts_utc)],
          ["Last bar (freshness)", ts(data.last_bar_ts_utc)],
          ["Quality-flagged bars", String(data.quality_flagged_bars)],
          ["Source reference", data.source_reference],
          ["Facade version", data.facade_version],
        ]}
      />
    </section>
  );
}

export function RateProvenanceCard({ rate, title }: { rate: RateProvenance; title?: string }) {
  return (
    <section
      aria-label="Rate provenance"
      className="rounded border border-slate-800 bg-slate-950/60 p-3"
    >
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
        <span className="font-semibold uppercase tracking-wider text-slate-400">
          {title ?? "Discount rate"}
        </span>
        <StatusBadge status={rate.verification_status === "VERIFIED" ? "VALID" : "DEGRADED"} />
        <span className="text-slate-400">{rate.verification_status}</span>
        {rate.is_synthetic_or_manual ? (
          <span className="rounded border border-amber-700 bg-amber-950 px-2 py-0.5 text-amber-300">
            MANUAL / SYNTHETIC
          </span>
        ) : null}
      </div>
      <KeyValues
        rows={[
          ["Policy", rate.policy],
          ["Benchmark", rate.benchmark_id],
          ["Rate (continuous)", pct(rate.rate_cc, 4)],
          ["Raw yield (%)", rate.raw_yield_pct ?? "—"],
          ["Published", ts(rate.publication_ts_utc)],
          ["Observation date", rate.observation_date ?? "—"],
          ["Term matched", rate.is_term_matched ? "yes" : "no (proxy)"],
          ["Source reference", rate.source_reference],
        ]}
      />
    </section>
  );
}

// ------------------------------------------------------------------------------ state views
export function RequestStateView<T>({
  state,
  name,
  children,
}: {
  state: RequestState<T>;
  name: string;
  children: (data: T, receivedAtUtc: string) => ReactNode;
}) {
  if (state.phase === "idle") {
    return (
      <p className="text-sm text-slate-500" data-testid="empty-state">
        No {name} result yet. Enter the inputs and run; nothing is pre-filled or simulated.
      </p>
    );
  }
  if (state.phase === "loading") {
    return (
      <p className="text-sm text-slate-400" role="status">
        Computing {name}...
      </p>
    );
  }
  if (state.phase === "error") {
    const e = state.error;
    const unavailable = e.kind === "UNAVAILABLE";
    return (
      <div
        role="alert"
        className={`rounded border p-3 text-sm ${
          unavailable
            ? "border-slate-600 bg-slate-900 text-slate-200"
            : "border-rose-800 bg-rose-950/60 text-rose-200"
        }`}
      >
        <p className="font-semibold">
          {unavailable
            ? `${name} unavailable`
            : e.kind === "INVALID_INPUT"
              ? `${name} request rejected`
              : `${name} failed`}{" "}
          <span className="font-mono text-xs">({e.code})</span>
        </p>
        <p className="mt-1">{e.message}</p>
        {e.issues.length > 0 ? (
          <ul className="mt-1 list-disc pl-5 text-xs">
            {e.issues.map((issue) => (
              <li key={`${issue.loc.join(".")}-${issue.msg}`}>
                <span className="font-mono">{issue.loc.slice(1).join(".")}</span>: {issue.msg}
              </li>
            ))}
          </ul>
        ) : null}
        {unavailable ? (
          <p className="mt-1 text-xs text-slate-400">
            No value is substituted when data, rates or entitlements are missing.
          </p>
        ) : null}
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <p className="text-xs text-slate-500">Computed at {ts(state.receivedAtUtc)}</p>
      {children(state.data, state.receivedAtUtc)}
    </div>
  );
}

// ------------------------------------------------------------------------------------ forms
export function Field({
  label,
  value,
  onChange,
  placeholder,
  type = "text",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  type?: "text" | "number";
}) {
  return (
    <label className="text-xs text-slate-300">
      {label}
      <input
        aria-label={label}
        type={type}
        value={value}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm text-white"
      />
    </label>
  );
}

export function SelectField<V extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: V;
  options: readonly V[];
  onChange: (value: V) => void;
}) {
  return (
    <label className="text-xs text-slate-300">
      {label}
      <select
        aria-label={label}
        value={value}
        onChange={(e) => {
          const next = options.find((o) => o === e.target.value);
          if (next !== undefined) onChange(next);
        }}
        className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm text-white"
      >
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </label>
  );
}

export function RunButton({
  label,
  disabled,
  onClick,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="rounded bg-cyan-600 px-3 py-1.5 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:bg-slate-700 disabled:text-slate-400"
    >
      {label}
    </button>
  );
}

export function PanelFrame({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={title}
      className="space-y-4 rounded border border-slate-800 bg-slate-900 p-4"
    >
      <header>
        <h2 className="text-lg font-semibold text-white">{title}</h2>
        <p className="text-xs text-slate-400">{subtitle}</p>
      </header>
      {children}
    </section>
  );
}

/** Convert a `datetime-local`-style or ISO entry to an explicit UTC ISO string (`...Z`). */
export function toUtcIso(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return "";
  return /[zZ]|[+-]\d\d:\d\d$/.test(trimmed) ? trimmed : `${trimmed}Z`;
}

// ----------------------------------------------------------------------------- data context
export interface DataContext {
  readonly canonical_symbol: string;
  readonly source_id: string;
  readonly as_of_utc: string;
  readonly timeframe: string;
}

export function dataContextReady(ctx: DataContext): boolean {
  return Boolean(ctx.canonical_symbol.trim() && ctx.source_id.trim() && ctx.as_of_utc.trim());
}

export function dataContextParams(ctx: DataContext): Record<string, string> {
  return {
    canonical_symbol: ctx.canonical_symbol.trim(),
    source_id: ctx.source_id.trim(),
    as_of_utc: toUtcIso(ctx.as_of_utc),
    timeframe: ctx.timeframe.trim(),
  };
}

export function MissingContextNote({ ctx }: { ctx: DataContext }) {
  return dataContextReady(ctx) ? null : (
    <p className="text-xs text-amber-300">
      Set the instrument, entitled data source and as-of time in the data context above first.
    </p>
  );
}
