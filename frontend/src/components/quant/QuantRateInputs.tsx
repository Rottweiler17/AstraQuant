"use client";

import type { RatePolicy } from "@/lib/quantTypes";

import { Field, SelectField } from "./QuantCommon";

export const RATE_POLICIES: readonly RatePolicy[] = [
  "RBI_TBILL_91D_LATEST_PUBLISHED",
  "FBIL_ON_MIBOR_LATEST_PUBLISHED",
  "USER_EXPLICIT_CONSTANT",
];

export interface RateInputState {
  readonly policy: RatePolicy;
  readonly explicitRate: string;
  readonly explicitReference: string;
  readonly researchOverride: boolean;
}

export const EMPTY_RATE_INPUT: RateInputState = {
  policy: "RBI_TBILL_91D_LATEST_PUBLISHED",
  explicitRate: "",
  explicitReference: "",
  researchOverride: false,
};

export function rateParams(rate: RateInputState): Record<string, string | boolean> {
  if (rate.policy === "USER_EXPLICIT_CONSTANT") {
    return {
      rate_policy: rate.policy,
      explicit_rate_cc: rate.explicitRate.trim(),
      explicit_reference: rate.explicitReference.trim(),
    };
  }
  return {
    rate_policy: rate.policy,
    allow_unverified_research_override: rate.researchOverride,
  };
}

export function rateInputReady(rate: RateInputState): boolean {
  return rate.policy !== "USER_EXPLICIT_CONSTANT"
    ? true
    : Boolean(rate.explicitRate.trim() && rate.explicitReference.trim());
}

/** Explicit rate policy: there is no default benchmark and no silent fallback rate. */
export function RateInputs({
  value,
  onChange,
}: {
  value: RateInputState;
  onChange: (next: RateInputState) => void;
}) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
      <SelectField
        label="Rate policy"
        value={value.policy}
        options={RATE_POLICIES}
        onChange={(policy) => onChange({ ...value, policy })}
      />
      {value.policy === "USER_EXPLICIT_CONSTANT" ? (
        <>
          <Field
            label="Explicit rate (continuous, decimal)"
            type="number"
            value={value.explicitRate}
            onChange={(explicitRate) => onChange({ ...value, explicitRate })}
          />
          <Field
            label="Explicit rate reference"
            value={value.explicitReference}
            placeholder="where this assumption comes from"
            onChange={(explicitReference) => onChange({ ...value, explicitReference })}
          />
        </>
      ) : (
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            aria-label="Allow unverified research override"
            checked={value.researchOverride}
            onChange={(e) => onChange({ ...value, researchOverride: e.target.checked })}
          />
          Allow UNVERIFIED rate (research override, result flagged DEGRADED)
        </label>
      )}
    </div>
  );
}
