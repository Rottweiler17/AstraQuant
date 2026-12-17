"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { fetchHealth } from "@/lib/api";
import type { HealthResponse } from "@/lib/types";

interface AppShellProps {
  children: ReactNode;
}

const NAV_ITEMS = [
  { href: "/data-health", label: "Data Health" },
  { href: "/capabilities", label: "Capability Coverage" },
  { href: "/instruments", label: "Instrument Master Explorer" },
  { href: "/contracts", label: "F&O Contract Coverage" },
  { href: "/quant", label: "Quant Analytics" },
  { href: "/orderflow", label: "Order Flow" },
] as const;

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((res) => {
        if (active) {
          setHealth(res);
          setHealthError(null);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setHealthError(err instanceof Error ? err.message : "Backend unreachable");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/90 px-6 py-4">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <Link href="/" className="text-lg font-bold tracking-tight text-cyan-300">
              AstraQuant Terminal
            </Link>
            <span className="rounded border border-emerald-700 bg-emerald-950 px-2 py-0.5 text-xs font-semibold text-emerald-300">
              {health?.execution_mode ?? "VIRTUAL_ONLY"}
            </span>
            {health ? (
              <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
                API: {health.status} (v{health.version})
              </span>
            ) : (
              <span className="rounded border border-rose-800 bg-rose-950 px-2 py-0.5 text-xs text-rose-300">
                {healthError ? "API Offline" : "Checking API..."}
              </span>
            )}
          </div>

          <nav className="flex flex-wrap items-center gap-2" aria-label="Primary Navigation">
            {NAV_ITEMS.map((item) => {
              const isActive =
                pathname === item.href || (pathname === "/" && item.href === "/data-health");
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`rounded px-3 py-1.5 text-sm font-medium transition ${
                    isActive
                      ? "bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/50"
                      : "text-slate-300 hover:bg-slate-800 hover:text-white"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-6">{children}</main>
    </div>
  );
}
