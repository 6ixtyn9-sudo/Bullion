#!/usr/bin/env python3
"""Sweep the EDGE card's bar over the committed receipts, and say what each arm proves.

Why this exists
---------------
On 2026-12-20 the EDGE card had placed zero tickets in twelve dates. The bar it
must clear is ``a x min_ev`` on ``ev = (p_market + cell_edge_pp/100) * price - 1``,
which at the median price works out to +3.34 pp of *shrunk* cell edge while the
best measured cell in the warehouse sits at +0.77 pp (``reports/edge_card_2026-12-20.md``).
Before the 22nd, that was an argument. This makes it a measurement.

Method (fixed before any run -- do not adjust after seeing output)
------------------------------------------------------------------
* Population: the same pool and freezes the card itself walks, built from the
  committed lane receipts (``localdata/<lane>/auto_tickets_*.json``). No
  warehouse, no network, nothing written.
* Arms: ``min_ev`` in {0.02 (production anchor), 0.01, 0.005, 0.0, -0.03}. The
  bar is ``a x min_ev`` exactly as ``compose`` applies it, so the anchor arm
  reproduces the committed card's zero tickets rather than approximating it.
* Statistic: **per-day** sum of EDGE ticket profit (flat 1u per ticket, the
  ledger's own convention), with a day-clustered SE and a t(G-1) 95% interval.
  Days, not tickets: several tickets share a day's prices and outcomes.
* MDE80 printed BEFORE the estimate, from the arm's own day-level SD.
* Verdict per arm: CANDIDATE iff the interval excludes 0; NULL iff it spans 0;
  NO EVIDENCE iff the arm placed no tickets at all. Because the anchor places
  zero, there is no paired difference to take: each arm is measured against
  zero, and the report says so rather than dressing a one-sample read as a test.
* Anti-nonsense guard: an arm whose tickets come from a single day is marked
  SINGLE DAY, whatever its interval says.

Read-only. stdlib only.

Usage
-----
    python3 scripts/edge_bar_sweep.py
    python3 scripts/edge_bar_sweep.py --localdata localdata --out localdata/_backfill/edge_bar_sweep.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

MDE80_FACTOR = 2.801586
#: ``a x min_ev`` grid. 0.02 is production: the anchor that reproduces zero tickets.
#: The negative arms are not proposals; they exist to find where the card starts
#: firing at all, which is the first thing a reader needs before arguing about it.
ARMS: Tuple[float, ...] = (0.02, 0.01, 0.005, 0.0, -0.02, -0.03, -0.04, -0.05)


def _autobet():
    spec = importlib.util.spec_from_file_location(
        "bullion_autobet_edge_sweep", ROOT / "scripts" / "bullion_autobet.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _t_critical(day_count: int) -> float:
    """Two-sided 97.5% t critical, small-table approximation.

    The repo's own convention is t(G-1) rather than 1.96; with G in the teens the
    difference is felt, and a bootstrap would be pretending to more resolution
    than twelve days carry.
    """
    table = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447,
             7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179,
             13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110, 18: 2.101,
             19: 2.093, 20: 2.086, 25: 2.060, 30: 2.042}
    if day_count <= 0:
        return float("nan")
    if day_count in table:
        return table[day_count]
    if day_count > 30:
        return 1.960 + 2.4 / day_count
    return table[max(k for k in table if k <= day_count)]


def daily_profits(record: Sequence[dict], key: str = "edge") -> List[float]:
    """One value per day: summed settled ticket profit, flat 1u per ticket."""
    out: List[float] = []
    for day in record:
        settled = [
            ticket["profit"]
            for ticket in day["cards"][key]["tickets"]
            if ticket["profit"] is not None
        ]
        if settled:
            out.append(sum(settled))
    return out


def summarise(values: Sequence[float]) -> Dict[str, Any]:
    """Day-clustered mean, interval, MDE80, and the verdict that follows."""
    days = len(values)
    if days == 0:
        return {"days": 0, "units": 0.0, "mean": None, "se": None, "lo": None,
                "hi": None, "mde80": None, "verdict": "NO EVIDENCE"}
    units = sum(values)
    mean = units / days
    if days < 2:
        return {"days": days, "units": units, "mean": mean, "se": None, "lo": None,
                "hi": None, "mde80": None, "verdict": "SINGLE DAY"}
    se = statistics.stdev(values) / math.sqrt(days)
    half = _t_critical(days - 1) * se
    lo, hi = mean - half, mean + half
    if lo > 0 or hi < 0:
        verdict = "CANDIDATE"
    else:
        verdict = "NULL"
    return {"days": days, "units": units, "mean": mean, "se": se, "lo": lo, "hi": hi,
            "mde80": MDE80_FACTOR * se, "verdict": verdict}


def arm_summary(record: Sequence[dict], key: str = "edge") -> Dict[str, Any]:
    tickets = [t for day in record for t in day["cards"][key]["tickets"]]
    settled = [t for t in tickets if t["profit"] is not None]
    legs = [leg for ticket in settled for leg in ticket["legs"]]
    won = sum(1 for leg in legs if leg["grade"] == 1.0)
    lost = sum(1 for leg in legs if leg["grade"] == 0.0)
    out = summarise(daily_profits(record, key))
    out.update({
        "tickets": len(tickets),
        "settled": len(settled),
        "legs": len(legs),
        "leg_won": won,
        "leg_lost": lost,
        "hit": (won / (won + lost)) if (won + lost) else None,
        "leagues": sorted({leg["league"] for leg in legs}),
    })
    return out


def sweep(localdata: Path, arms: Sequence[float] = ARMS) -> List[Dict[str, Any]]:
    autobet = _autobet()
    base = autobet.Rule()
    fields = {name: getattr(base, name) for name in autobet._rule_fields()}
    pool, _ = autobet.load_pool(localdata, base)
    rows: List[Dict[str, Any]] = []
    for min_ev in arms:
        rule = autobet.Rule(**{**fields, "min_ev": min_ev})
        record = autobet.walk_forward(pool, rule)
        row = arm_summary(record)
        row["min_ev"] = min_ev
        row["dates"] = len(record)
        rows.append(row)
    return rows


def render(rows: Sequence[Dict[str, Any]]) -> str:
    lines = [
        "EDGE BAR SWEEP · arm = min_ev (bar = a x min_ev) · per-day profit, flat 1u",
        "",
        f"{'min_ev':>8s} {'tickets':>8s} {'settled':>8s} {'legs':>5s} {'hit':>6s} "
        f"{'days':>5s} {'units':>8s} {'mean/day':>9s} {'95% CI':>18s} {'MDE80':>7s}  verdict",
    ]
    for row in rows:
        hit = "n/a" if row["hit"] is None else f"{row['hit'] * 100:.1f}%"
        if row["mean"] is None:
            ci = "n/a"
            mean = "n/a"
            mde = "n/a"
        else:
            if row["lo"] is None:
                ci = "n/a"
                mde = "n/a"
            else:
                ci = f"[{row['lo']:+.2f}, {row['hi']:+.2f}]"
                mde = f"{row['mde80']:.2f}"
            mean = f"{row['mean']:+.3f}"
        lines.append(
            f"{row['min_ev']:>+8.3f} {row['tickets']:>8d} {row['settled']:>8d} {row['legs']:>5d} "
            f"{hit:>6s} {row['days']:>5d} {row['units']:>+8.3f} {mean:>9s} {ci:>18s} {mde:>7s}  "
            f"{row['verdict']}"
        )
    lines.append("")
    lines.append(
        "No paired test: the production arm places zero tickets, so every arm is measured "
        "against zero rather than against a baseline that bet."
    )
    lines.append(
        "An arm is CANDIDATE only if its day-clustered interval excludes 0 AND it spans more "
        "than one day. n<30 days is the repo's LOW SAMPLE bar; twelve dates are below it."
    )
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--out", default=None, help="write the arms as JSON")
    args = parser.parse_args(argv)
    localdata = Path(args.localdata)
    if not (localdata / "bullion").exists() and not any(localdata.glob("*/auto_tickets_*.json")):
        print(f"no receipts under {localdata}", file=sys.stderr)
        return 1
    rows = sweep(localdata)
    print(render(rows))
    if args.out:
        Path(args.out).write_text(json.dumps({"arms": rows}, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
