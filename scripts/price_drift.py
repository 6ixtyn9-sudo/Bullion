#!/usr/bin/env python3
"""Price drift: what earlier delivery costs, read from the two ends we already keep.

Bullion's cutoff is the last scan that still starts fifteen minutes before the
first tip, so the US lanes freeze at 23:15Z for a 00:00Z tip -- 01:15 in
Johannesburg, and a card nobody can act on until the middle of the night.
Freezing earlier would deliver every lane in one evening window and would put
pre-23:15 tips back in the pool: the game that tipped at 15:00 ET is invisible to
a card that looks at 23:15.

The cost is that a price held for hours is a price that has had hours to move,
and the receipt is write-once, so the card cannot be repaired afterwards.

This does not re-measure prices. It reads the two endpoints the store already
defines and the calibration book already uses -- ``opening_pre_tip_side_prices``
(oldest pre-tip snapshot) and ``pre_tip_side_prices`` (newest) -- and reports how
far apart they are, in the model's own units: the share of fixture-lines that
moved by more than the edge is the share of the edge a wait would have spent.

It is an UPPER BOUND by construction. The open is earlier than any freeze hour
we would choose, so open-to-close is at least the movement an earlier freeze
would see. If that bound is already small next to the edge, moving the freeze is
safe; if it is large, the bound tells us nothing decisive and the answer has to
be measured directly.

READ ONLY. Saves nothing, commits nothing.

Examples
--------
    python3 scripts/price_drift.py
    python3 scripts/price_drift.py --leagues nba,ncaa_m --edge 0.05 --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.store import Store  # noqa: E402

DEFAULT_LEAGUES = "nhl,nfl,nba,ncaa_m,ncaa_w"


def drift_rows(store: Store, league: str) -> List[Dict]:
    """One row per fixture-market-line that has both an opening and a closing quote."""
    opening = store.opening_pre_tip_side_prices(league)
    closing = store.pre_tip_side_prices(league)
    rows: List[Dict] = []
    for key, close_prices in closing.items():
        open_prices = opening.get(key)
        if not open_prices:
            continue
        sides = set(open_prices) & set(close_prices)
        if not sides:
            continue
        moves = {
            side: abs(close_prices[side] - open_prices[side]) / open_prices[side]
            for side in sides
        }
        game_id, market, line = key
        rows.append(
            {
                "game_id": game_id,
                "market": str(market),
                "line": line,
                "drift": round(max(moves.values()), 6),
                "opening": {side: round(open_prices[side], 4) for side in sorted(sides)},
                "closing": {side: round(close_prices[side], 4) for side in sorted(sides)},
            }
        )
    return rows


def _quantile(values: List[float], q: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = q * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def summarise(rows: List[Dict], *, edge: float) -> Dict:
    drifts = [row["drift"] for row in rows]
    return {
        "observations": len(rows),
        "fixtures": len({row["game_id"] for row in rows}),
        "drift_median": _quantile(drifts, 0.5),
        "drift_p75": _quantile(drifts, 0.75),
        "drift_p90": _quantile(drifts, 0.9),
        "share_over_edge": (
            sum(1 for value in drifts if value >= edge) / len(drifts) if drifts else None
        ),
        "share_over_1pct": (
            sum(1 for value in drifts if value >= 0.01) / len(drifts) if drifts else None
        ),
        "share_over_2pct": (
            sum(1 for value in drifts if value >= 0.02) / len(drifts) if drifts else None
        ),
    }


def market_breakdown(rows: List[Dict]) -> List[Dict]:
    by_market: Dict[str, List[float]] = {}
    for row in rows:
        by_market.setdefault(row["market"], []).append(row["drift"])
    return [
        {
            "market": market,
            "observations": len(values),
            "drift_median": _quantile(values, 0.5),
            "drift_p90": _quantile(values, 0.9),
        }
        for market, values in sorted(by_market.items())
    ]


def _pct(value: Optional[float]) -> str:
    return "  n/a" if value is None else f"{value * 100:5.2f}%"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "localdata/bullion.db"))
    parser.add_argument("--leagues", default=DEFAULT_LEAGUES)
    parser.add_argument(
        "--edge",
        type=float,
        default=0.03,
        help="model edge in fractional price terms; the share moving this much is the cost",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    leagues = [item.strip() for item in args.leagues.split(",") if item.strip()]
    db_path = Path(args.db)
    if not db_path.exists():
        note = "warehouse absent; it lives in the Actions cache and not in the repo"
        print(json.dumps({"db": str(db_path), "present": False, "note": note}, indent=2)
              if args.json else note)
        return 0

    report: Dict[str, Dict] = {}
    with Store(db_path) as store:
        for league in leagues:
            rows = drift_rows(store, league)
            report[league] = {
                "fixtures": len({row["game_id"] for row in rows}),
                "summary": summarise(rows, edge=args.edge),
                "markets": market_breakdown(rows),
            }

    payload = {
        "db": str(db_path),
        "present": True,
        "edge": args.edge,
        "bound": "opening-to-close; an earlier freeze costs at most this",
        "leagues": report,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print("PRICE DRIFT — how far the line travels from open to close")
    print("=" * 74)
    print(f"warehouse {db_path} · edge {args.edge:.1%}")
    print("Upper bound: the open is earlier than any freeze hour, so a 7-hour")
    print("freeze costs at most this much, and usually less.")
    for league, data in report.items():
        summary = data["summary"]
        if not summary["observations"]:
            print(f"\n{league}: no fixture with both an opening and a closing quote")
            continue
        print(
            f"\n{league}  {data['fixtures']} fixtures · {summary['observations']} lines"
        )
        print(
            f"  median {_pct(summary['drift_median'])}  p75 {_pct(summary['drift_p75'])}"
            f"  p90 {_pct(summary['drift_p90'])}"
        )
        print(
            f"  moved ≥ edge: {_pct(summary['share_over_edge'])}"
            f"   ≥1%: {_pct(summary['share_over_1pct'])}"
            f"   ≥2%: {_pct(summary['share_over_2pct'])}"
        )
        for row in data["markets"]:
            print(
                f"    {row['market']:<10s} median {_pct(row['drift_median'])}"
                f"  p90 {_pct(row['drift_p90'])}  n={row['observations']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
