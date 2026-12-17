#!/usr/bin/env python3
"""Price-only tick: record the board's quotes and freeze nothing.

The lane runner already records a quote snapshot on every tick
(``runner.py:787``, ``Store.record_quotes``), so the warehouse accumulates a
price series without any new machinery. What it cannot do is record a snapshot
between 18:15 and 01:15 ET, because nothing runs then — and that window holds
every NBA prime tip and most of a college card. This script is the capture half
of a lane run with the selection half removed: discover the slate, upsert the
games, store the quotes, stop.

It never selects, never stakes, never writes a receipt, never settles anything.
Run it from a dispatch whose payload says ``mode: price_only`` so the workflow
keeps the runner steps out of that tick; a 03:15 SAST dispatch is the first
tick of a new SAST day and would otherwise freeze tomorrow's card four hours
early.

Examples
--------
    python3 scripts/price_tick.py                       # US lanes, today SAST
    python3 scripts/price_tick.py --lanes nba,ncaa_m
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from bullion.espn import EspnClient, discover  # noqa: E402
from bullion.models import LEAGUES, parse_utc, sast_day, to_utc_z  # noqa: E402
from bullion.store import Store  # noqa: E402

US_LANES = ("nba", "nfl", "nhl", "ncaa_m", "ncaa_w", "cfb")


def run(
    store: Store,
    client: Any,
    lanes: Iterable[str],
    day: str,
    observed_utc: str,
) -> Dict[str, Any]:
    """Record one snapshot of every lane's board. Returns a per-lane census.

    Per-lane failures are collected, never raised: a feed outage in one lane
    must not cost the other five their snapshot.
    """
    census: Dict[str, Any] = {"day": day, "observed_utc": observed_utc, "lanes": {}}
    for lane in lanes:
        league = LEAGUES.get(lane)
        if league is None:
            census["lanes"][lane] = {"error": "unknown lane"}
            continue
        try:
            board = discover(client, league, day, observed_utc)
            for game in board.games:
                store.upsert_game(game)
            recorded = store.record_quotes(board.quotes, league.key)
        except Exception as exc:  # noqa: BLE001 - capture never fails the tick
            census["lanes"][lane] = {"error": f"{type(exc).__name__}: {exc}"[:160]}
            continue
        census["lanes"][lane] = {
            "games": len(board.games),
            "quotes": len(board.quotes),
            "recorded": recorded,
            "gaps": len(board.gaps),
        }
    return census


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lanes", default=",".join(US_LANES))
    ap.add_argument("--day", default="", help="SAST day (YYYY-MM-DD); default: today SAST")
    ap.add_argument("--db", default=str(REPO / "localdata" / "bullion.db"))
    ap.add_argument("--as-of", default="", help="UTC instant override (testing)")
    args = ap.parse_args(argv)

    now = parse_utc(args.as_of) if args.as_of else datetime.now(timezone.utc)
    observed_utc = to_utc_z(now)
    day = args.day or sast_day(observed_utc)

    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    store = Store(db_path)
    try:
        census = run(store, EspnClient.live(), args.lanes.split(","), day, observed_utc)
    finally:
        store.close()
    print(json.dumps(census, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
