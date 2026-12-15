#!/usr/bin/env python3
"""Price drift: what an early freeze would cost, in the price you'd have got.

The question this answers is specific. Bullion's cutoff is the last scan that
still starts fifteen minutes before the first tip, so the US lanes freeze at
23:15Z with a 00:00Z tip -- 01:15 in Johannesburg, and holding a card you cannot
see until the middle of the night. Freezing earlier would deliver every lane in
one evening window instead, and would put games that tip before 23:15 back into
the pool. Neither of those is free: a price held for seven hours instead of one
is a price that has had seven more hours to move, and the receipt is write-once,
so the card cannot be repaired afterwards.

So the cost is measured rather than argued. For every pre-match snapshot series
(same game, market, line, book), this compares the price as of ``--lead-hours``
before the tip -- what an early freeze would have used -- against the price at
the close, which is what the current rule gets. The difference is what "earlier"
costs, in the model's own units: the share of fixtures that moved by more than
``--edge`` is the share where the edge would have been spent on the wait.

READ ONLY. It opens the warehouse the same way the other instruments do, saves
nothing, and commits nothing. The warehouse is gitignored and lives in the
Actions cache, so it exists in CI (``warehouse_query``) and not on a laptop --
an empty store is a real answer here and prints as ``no snapshots``, never as a
zero that looks like a measurement.

Examples
--------
    python3 scripts/price_drift.py
    python3 scripts/price_drift.py --lead-hours 4 --lead-hours 7 --lead-hours 12
    python3 scripts/price_drift.py --leagues nba,ncaa_m --json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.store import Store  # noqa: E402

DEFAULT_LEAGUES = "nhl,nfl,nba,ncaa_m,ncaa_w"


def parse_utc(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def usable_prices(payload: str) -> Dict[str, float]:
    """``{side: price}`` from a snapshot, dropping anything not a real price."""
    try:
        raw = json.loads(payload or "{}")
    except (TypeError, ValueError):
        return {}
    out: Dict[str, float] = {}
    for side, value in raw.items():
        try:
            price = float(value)
        except (TypeError, ValueError):
            continue
        if price > 1.0:
            out[str(side)] = price
    return out


def snapshot_series(store: Store, league: str, *, days: int) -> List[Dict]:
    """Every pre-match snapshot series for the league's recent fixtures."""
    horizon = (
        datetime.now(timezone.utc) - timedelta(days=days)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = store.conn.execute(
        """
        SELECT bs.game_id AS game_id, bs.market AS market, bs.line AS line,
               bs.book AS book, bs.observed_utc AS observed_utc,
               bs.prices_json AS prices_json, g.scheduled_utc AS scheduled_utc
        FROM book_snapshots bs
        JOIN games g ON g.game_id = bs.game_id
        WHERE bs.league = ? AND bs.pre_match = 1
          AND g.scheduled_utc >= ?
          AND bs.observed_utc < g.scheduled_utc
        ORDER BY bs.game_id, bs.market, bs.line, bs.book, bs.observed_utc
        """,
        (league, horizon),
    ).fetchall()
    series: Dict[Tuple[str, str, Optional[float], str], Dict] = {}
    for row in rows:
        key = (row["game_id"], row["market"], row["line"], row["book"])
        entry = series.setdefault(
            key,
            {
                "game_id": row["game_id"],
                "market": row["market"],
                "line": row["line"],
                "book": row["book"],
                "tip": row["scheduled_utc"],
                "snapshots": [],
            },
        )
        prices = usable_prices(row["prices_json"])
        if len(prices) < 2:
            continue
        entry["snapshots"].append((row["observed_utc"], prices))
    return [entry for entry in series.values() if len(entry["snapshots"]) >= 2]


def _price_at(series: Dict, when: datetime) -> Optional[Tuple[str, Dict[str, float]]]:
    """The newest snapshot observed at or before ``when``."""
    chosen: Optional[Tuple[str, Dict[str, float]]] = None
    for observed, prices in series["snapshots"]:
        moment = parse_utc(observed)
        if moment is None or moment > when:
            continue
        chosen = (observed, prices)
    return chosen


def drift_for_lead(series: List[Dict], lead_hours: float) -> List[Dict]:
    """One row per (game, market, book) with a comparable early and close quote."""
    out: List[Dict] = []
    for item in series:
        tip = parse_utc(item["tip"])
        if tip is None:
            continue
        early = _price_at(item, tip - timedelta(hours=lead_hours))
        close = item["snapshots"][-1]
        if early is None:
            continue
        early_at, early_prices = early
        close_at, close_prices = close
        if parse_utc(close_at) is None or parse_utc(early_at) is None:
            continue
        if parse_utc(close_at) <= parse_utc(early_at):
            continue  # nothing moved because nothing was observed twice
        sides = set(early_prices) & set(close_prices)
        if not sides:
            continue
        moves = {
            side: abs(close_prices[side] - early_prices[side]) / early_prices[side]
            for side in sides
        }
        out.append(
            {
                "game_id": item["game_id"],
                "market": item["market"],
                "line": item["line"],
                "book": item["book"],
                "lead_hours": lead_hours,
                "hours_held": round(
                    (parse_utc(close_at) - parse_utc(early_at)).total_seconds() / 3600.0, 2
                ),
                "drift": round(max(moves.values()), 6),
                "drift_mean": round(sum(moves.values()) / len(moves), 6),
                "early_at": early_at,
                "close_at": close_at,
            }
        )
    return out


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
    """What the wait costs, per lead: quantiles and the share that eats the edge."""
    by_lead: Dict[float, List[Dict]] = {}
    for row in rows:
        by_lead.setdefault(float(row["lead_hours"]), []).append(row)
    out: Dict[str, Dict] = {}
    for lead in sorted(by_lead):
        rows_for_lead = by_lead[lead]
        drifts = [row["drift"] for row in rows_for_lead]
        hours = [row["hours_held"] for row in rows_for_lead]
        out[f"{lead:g}"] = {
            "lead_hours": lead,
            "observations": len(rows_for_lead),
            "fixtures": len({row["game_id"] for row in rows_for_lead}),
            "median_hours_held": round(statistics.median(hours), 2) if hours else None,
            "drift_median": _quantile(drifts, 0.5),
            "drift_p75": _quantile(drifts, 0.75),
            "drift_p90": _quantile(drifts, 0.90),
            "share_over_edge": (
                sum(1 for value in drifts if value >= edge) / len(drifts)
                if drifts
                else None
            ),
            "share_over_1pct": (
                sum(1 for value in drifts if value >= 0.01) / len(drifts) if drifts else None
            ),
            "share_over_2pct": (
                sum(1 for value in drifts if value >= 0.02) / len(drifts) if drifts else None
            ),
        }
    return out


def market_breakdown(rows: List[Dict]) -> List[Dict]:
    by_market: Dict[str, List[float]] = {}
    for row in rows:
        by_market.setdefault(str(row["market"]), []).append(row["drift"])
    return [
        {
            "market": market,
            "observations": len(values),
            "drift_median": _quantile(values, 0.5),
            "drift_p90": _quantile(values, 0.90),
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
        "--lead-hours",
        type=float,
        action="append",
        default=None,
        help="hours before tip the early freeze would use (repeatable; default 7)",
    )
    parser.add_argument("--days", type=int, default=21)
    parser.add_argument(
        "--edge",
        type=float,
        default=0.03,
        help="model edge in fractional price terms; the share moving this much is the cost",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    leads = args.lead_hours or [7.0]
    leagues = [item.strip() for item in args.leagues.split(",") if item.strip()]
    db_path = Path(args.db)
    if not db_path.exists():
        payload = {
            "db": str(db_path),
            "present": False,
            "note": "warehouse absent; it lives in the Actions cache and not in the repo",
            "leagues": leagues,
        }
        print(json.dumps(payload, indent=2) if args.json else payload["note"])
        return 0

    report: Dict[str, Dict] = {}
    with Store(db_path) as store:
        for league in leagues:
            series = snapshot_series(store, league, days=args.days)
            rows: List[Dict] = []
            for lead in leads:
                rows.extend(drift_for_lead(series, lead))
            report[league] = {
                "series": len(series),
                "leads": summarise(rows, edge=args.edge),
                "markets": market_breakdown(rows),
            }

    payload = {
        "db": str(db_path),
        "present": True,
        "edge": args.edge,
        "days": args.days,
        "leagues": report,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print("PRICE DRIFT — what freezing early costs, share of fixtures by move size")
    print("=" * 78)
    print(f"warehouse {db_path} · last {args.days} days · edge {args.edge:.1%}")
    for league, data in report.items():
        if not data["leads"]:
            print(f"\n{league}: no snapshots to compare (empty or one snapshot per line)")
            continue
        print(f"\n{league}  ({data['series']} snapshot series)")
        print("  lead   held    median    p75     p90   ≥edge  ≥1%   ≥2%   n")
        for key, row in data["leads"].items():
            print(
                f"  {row['lead_hours']:>4g}h {row['median_hours_held'] or 0:5.1f}h"
                f"  {_pct(row['drift_median'])} {_pct(row['drift_p75'])}"
                f" {_pct(row['drift_p90'])}"
                f"  {_pct(row['share_over_edge'])} {_pct(row['share_over_1pct'])}"
                f" {_pct(row['share_over_2pct'])}  {row['observations']}"
            )
        for row in data["markets"]:
            print(
                f"    {row['market']:<10s} median {_pct(row['drift_median'])}"
                f"  p90 {_pct(row['drift_p90'])}  n={row['observations']}"
            )
    print("\nReading it: 'share ≥ edge' is the share of fixture-lines whose price")
    print("moved by more than the model claims to beat it. That is the part of")
    print("the edge an earlier freeze would have spent on the wait.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
