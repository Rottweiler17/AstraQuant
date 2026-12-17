"""Slice 4.3 latency measurement for compute on read (SPRINT4_ARCHITECTURE §3 budget).

Times the engine path the facade runs for one session of one instrument on synthetic trades:
normalize -> classify (tick rule) -> footprint (5-minute bars) -> session CVD -> exact profile.
Database and store I/O are excluded (an in-memory list is used). Synthetic data only.

Usage (repo root): uv run --frozen python -m scripts.benchmarks.orderflow_compute_on_read 50000
"""

import sys
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from backend.app.domain.market_data import TickTradeRecord
from backend.app.services.orderflow import (
    ClassificationParams,
    FootprintParams,
    ProfileParams,
    SessionSpec,
    build_exact_profile,
    build_footprint,
    classify_trades,
    compute_cvd,
    normalize_trades,
)

SOURCE = UUID("00000000-0000-0000-0000-00000000be4c")
DAY = date(2025, 1, 6)
START = datetime(2025, 1, 6, 3, 45, tzinfo=UTC)
END = datetime(2025, 1, 6, 10, 0, tzinfo=UTC)


def records(n: int) -> list[TickTradeRecord]:
    span_us = int((END - START).total_seconds() * 1_000_000)
    out = []
    for i in range(n):
        price = Decimal("23500.00") + Decimal("0.05") * (((i * 7919) % 401) - 200)
        out.append(
            TickTradeRecord(
                ts_exchange_utc=START + timedelta(microseconds=i * span_us // n),
                exchange_seq_id=i + 1,
                canonical_symbol="BENCH-FUT-SYN",
                price=float(price),
                price_exact=price,
                qty=1 + i % 5,
                source_id=SOURCE,
                source_stream_id="trades",
            )
        )
    return out


def run(n: int) -> dict[str, float]:
    recs = records(n)
    session = SessionSpec(DAY, "REGULAR", START, END, 5, 75)
    t: dict[str, float] = {}
    t0 = time.perf_counter()
    trades, _ = normalize_trades(
        recs, quantity_unit="LOTS", lot_size_for=lambda r: 75, is_synthetic=True
    )
    t["normalize"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    cls = classify_trades(trades, sessions=[session], params=ClassificationParams())
    t["classify"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    fp = build_footprint(cls, session=session, params=FootprintParams(v_min_lots=2))
    t["footprint"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    compute_cvd([fp])
    t["cvd"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    build_exact_profile(trades, sessions=[session], params=ProfileParams())
    t["profile"] = time.perf_counter() - t0
    t["total"] = sum(t.values())
    return t


if __name__ == "__main__":
    for arg in sys.argv[1:] or ["50000"]:
        n = int(arg)
        res = run(n)
        parts = ", ".join(f"{k} {v:.2f}s" for k, v in res.items())
        per_m = res["total"] / n * 1_000_000
        print(f"{n} trades: {parts}; {per_m:.1f}s per million trades")
