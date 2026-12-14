#!/usr/bin/env python3
"""Quote coverage: per lane and book, what the price store actually holds.

Answers, per (lane, book): fixtures with >= 1 quote, fixtures with a usable
close, fixtures that cannot be judged (no kick-off on record), and snapshot
counts. "Usable close" is the READ-TIME definition (see
Store.quote_close_coverage): the newest pre-tip snapshot from that book with
two usable prices, observed strictly before kick-off minus --close-window-minutes.
A stored close column would be a retro-fill waiting to happen; there is none.

Zero coverage prints as zero: every lane asked about gets a row, even when the
store holds nothing at all.

Examples
--------
    python3 scripts/price_coverage.py
    python3 scripts/price_coverage.py --league nhl,nba --close-window-minutes 60
    python3 scripts/price_coverage.py --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.models import LEAGUES  # noqa: E402
from bullion.store import Store  # noqa: E402

ZERO = {
    "league": "",
    "book": "(no snapshots)",
    "fixtures_with_quote": 0,
    "fixtures_with_usable_close": 0,
    "fixtures_unjudged": 0,
    "snapshots": 0,
}


def coverage_rows(store: Store, close_window_minutes: float, leagues: List[str]) -> List[Dict]:
    """One row per (lane, book); lanes asked about but absent print as zero."""
    rows = store.quote_close_coverage(close_window_minutes=close_window_minutes)
    by_lane: Dict[str, List[Dict]] = {}
    for row in rows:
        by_lane.setdefault(row["league"], []).append(row)
    out: List[Dict] = []
    for lane in leagues:
        lane_rows = sorted(by_lane.get(lane, []), key=lambda r: r["book"])
        if lane_rows:
            out.extend(lane_rows)
        else:
            out.append({**ZERO, "league": lane})
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "localdata/bullion.db"))
    parser.add_argument(
        "--league",
        default="all",
        help="lane key or comma list; 'all' asks every lane in LEAGUES",
    )
    parser.add_argument(
        "--close-window-minutes",
        type=float,
        default=0.0,
        help="the close = last usable snapshot strictly before kick-off minus this window",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if args.league == "all":
        leagues = sorted(LEAGUES.keys())
    else:
        leagues = [part.strip() for part in args.league.split(",") if part.strip()]

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    if not db_path.exists():
        # An absent warehouse is a real answer, not an error: the capture path
        # has simply never run on this machine.
        rows = [{**ZERO, "league": lane} for lane in leagues]
    else:
        with Store(db_path) as store:
            rows = coverage_rows(store, args.close_window_minutes, leagues)

    if args.json:
        print(json.dumps({"close_window_minutes": args.close_window_minutes,
                          "rows": rows}, indent=2, sort_keys=True))
        return 0
    header = f"{'lane':16} {'book':22} {'>=1 quote':>9} {'usable close':>12} {'unjudged':>9} {'snapshots':>9}"
    print(header)
    for row in rows:
        print(
            f"{row['league']:16} {row['book']:22} "
            f"{row['fixtures_with_quote']:>9} {row['fixtures_with_usable_close']:>12} "
            f"{row['fixtures_unjudged']:>9} {row['snapshots']:>9}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
