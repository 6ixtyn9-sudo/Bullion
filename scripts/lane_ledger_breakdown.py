#!/usr/bin/env python3
"""Where a lane's settled paper legs concentrate: market, side, band.

Phase-1 diagnosis instrument. ``scripts/discrimination_audit.py`` answers "is
the probability informative" per market; it does not say WHERE the settled
legs sit — which market, which selection side, which line band and which
decimal-price band produced the wins and losses. This script reads the same
committed receipts the audit reads (``keyed_rows`` plus the outcome map) and
prints one n-per-cell breakdown per lane, so a loss concentration is visible
with n on every cell. Small cells (n < 30) print the ``[LOW SAMPLE]`` flag and
carry no claim.

Bands are fixed before running (they are display bins, not fitted): line
bands |line| <= 5, 5 < |line| <= 10, |line| > 10 for spread/total; price bands
decimal < 1.5 (heavy favourite), 1.5-2.5, 2.5-4.0, > 4.0 (longshot). A row
without a decimal price lands in "no_price" and is counted.

Usage::

    python3 scripts/lane_ledger_breakdown.py --league ncaa_m
    python3 scripts/lane_ledger_breakdown.py --league all --json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from discrimination_audit import keyed_rows  # noqa: E402


def line_band(line: Optional[float]) -> str:
    if line is None:
        return "no_line"
    magnitude = abs(line)
    if magnitude <= 5:
        return "|line|<=5"
    if magnitude <= 10:
        return "5<|line|<=10"
    return "|line|>10"


def price_band(price: Optional[float]) -> str:
    if price is None:
        return "no_price"
    if price < 1.5:
        return "<1.50"
    if price < 2.5:
        return "1.50-2.50"
    if price < 4.0:
        return "2.50-4.00"
    return ">=4.00"


def breakdown(lane_dir: Path) -> Dict[str, Any]:
    """n, wins, flat-stake P/L proxy per market x side, and per band."""
    cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
        lambda: {"n": 0, "win": 0, "loss": 0}
    )
    line_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
        lambda: {"n": 0, "win": 0, "loss": 0}
    )
    price_cells: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
        lambda: {"n": 0, "win": 0, "loss": 0}
    )
    for key, stats, row in keyed_rows(lane_dir):
        market, _probability, outcome = stats
        selection = str(row.get("selection"))
        price = (row.get("book") or {}).get("selected_decimal_price")
        for table, band in (
            (cells, selection),
            (line_cells, line_band(key[2])),
            (price_cells, price_band(price)),
        ):
            bucket = table[(market, band)]
            bucket["n"] += 1
            bucket["win" if outcome == 1 else "loss"] += 1
    return {
        "by_side": _render(cells),
        "by_line_band": _render(line_cells),
        "by_price_band": _render(price_cells),
    }


def _render(cells: Dict[Tuple[str, str], Dict[str, int]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for (market, band), bucket in sorted(cells.items()):
        entry = dict(bucket)
        entry["win_rate"] = (
            round(bucket["win"] / bucket["n"], 4) if bucket["n"] else None
        )
        entry["low_sample"] = bucket["n"] < 30
        out[f"{market}|{band}"] = entry
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--league", default="all", help="lane folder name, or 'all'")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    lanes = (
        sorted(path for path in localdata.iterdir() if path.is_dir())
        if args.league == "all"
        else [localdata / args.league]
    )
    report: Dict[str, Any] = {}
    for lane_dir in lanes:
        if not (lane_dir / "auto_tickets_performance.json").exists():
            continue
        data = breakdown(lane_dir)
        if any(data[table] for table in data):
            report[lane_dir.name] = data
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    for lane, tables in report.items():
        print(f"== {lane} ==")
        for title, table in (
            ("market x selection side", tables["by_side"]),
            ("market x line band", tables["by_line_band"]),
            ("market x price band", tables["by_price_band"]),
        ):
            print(f"  -- {title}")
            print(f"  {'cell':24s} {'n':>4s} {'W':>3s} {'L':>3s} {'win%':>6s}  flag")
            for cell, bucket in table.items():
                flag = "[LOW SAMPLE]" if bucket["low_sample"] else ""
                win_rate = bucket["win_rate"]
                rate = f"{win_rate:.3f}" if win_rate is not None else "-"
                print(
                    f"  {cell:24s} {bucket['n']:4d} {bucket['win']:3d} "
                    f"{bucket['loss']:3d} {rate:>6s}  {flag}"
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
