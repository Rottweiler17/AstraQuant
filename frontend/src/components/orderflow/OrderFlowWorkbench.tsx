"use client";

import { useState } from "react";

import { Field } from "../quant/QuantCommon";
import { DeltaCvdPanel } from "./DeltaCvdPanel";
import { FootprintPanel } from "./FootprintPanel";
import type { OrderFlowContext } from "./OrderFlowCommon";
import { VolumeProfilePanel } from "./VolumeProfilePanel";

/** Sprint 4 slice 4.4: read-only order-flow views over the slice 4.3 API. */
export function OrderFlowWorkbench() {
  const [ctx, setCtx] = useState<OrderFlowContext>({
    symbol: "",
    source_id: "",
    session_date: "",
    as_of: "",
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Order Flow</h1>
        <p className="text-sm text-slate-400">
          Footprint, delta, CVD and volume profile computed by the backend on request from an
          entitled source. Inferred buy/sell sides are labelled inferred, unknown-side volume stays
          visible, and missing capability or data is shown as unavailable. No orders, no execution.
        </p>
      </div>

      <section
        aria-label="Order-flow context"
        className="space-y-2 rounded border border-cyan-900 bg-slate-900 p-4"
      >
        <h2 className="text-sm font-semibold uppercase tracking-wider text-cyan-300">
          Instrument, source and session
        </h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <Field
            label="Instrument (canonical symbol)"
            value={ctx.symbol}
            onChange={(symbol) => setCtx({ ...ctx, symbol })}
          />
          <Field
            label="Data source id"
            value={ctx.source_id}
            onChange={(source_id) => setCtx({ ...ctx, source_id })}
          />
          <Field
            label="Session date"
            value={ctx.session_date}
            placeholder="2025-01-06"
            onChange={(session_date) => setCtx({ ...ctx, session_date })}
          />
          <Field
            label="Data as of (UTC, optional)"
            value={ctx.as_of}
            placeholder="now"
            onChange={(as_of) => setCtx({ ...ctx, as_of })}
          />
        </div>
      </section>

      <FootprintPanel ctx={ctx} />
      <DeltaCvdPanel ctx={ctx} />
      <VolumeProfilePanel ctx={ctx} />
    </div>
  );
}
