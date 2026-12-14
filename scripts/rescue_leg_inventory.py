#!/usr/bin/env python3
"""Count, per receipt day, the legs that reached the card through a rescue path.

Why this exists: the all-declined equal-split bug in the dial was reachable only
through legs that a rescue path admitted over a negative market record. That made
"is this corner live?" a question about receipts, and the answer was quoted once
as a bare number in a commit message — where it went stale the moment the next
day's receipts landed. A number that matters has to be printable on demand, with
its date attached.

Prints one row per (day, lane, market): pool size, eligible legs, and eligible
legs whose admission was a rescue path rather than a clean positive record.
Zero rescue legs on a day is a real answer — it means the corner was not
reachable that day, not that the code changed.

    python scripts/rescue_leg_inventory.py
    python scripts/rescue_leg_inventory.py --localdata localdata --as-of 2026-12-14
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

#: Provisional reasons that mean "the market's own record did not earn this
#: admission, something else did". A leg carrying one of these can be eligible
#: while the dial prices it at zero, which is the corner this script measures.
RESCUE_REASONS = (
    "shadow",
    "lane_profit",
    "beats_book",
)


def _is_rescue(reason: str) -> bool:
    return any(token in reason for token in RESCUE_REASONS)


def inventory(localdata: Path, *, as_of: Optional[str] = None) -> List[Dict[str, Any]]:
    """One row per (day, lane, market) receipt pool."""
    out: List[Dict[str, Any]] = []
    pattern = str(localdata / "*" / "auto_tickets_*_decision.json")
    for path in sorted(glob.glob(pattern)):
        try:
            decision = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            continue
        day = str(decision.get("date") or "")
        if as_of and day > as_of:
            continue
        lane = str(decision.get("league") or Path(path).parent.name)
        per_market: Counter = Counter()  # (market, reason) -> count
        pools: Dict[str, int] = {}
        eligible: Dict[str, int] = {}
        rescue: Dict[str, int] = {}
        for row in decision.get("candidate_pool") or []:
            market = str((row.get("book") or {}).get("market") or row.get("market") or "?")
            pools[market] = pools.get(market, 0) + 1
            eligibility = row.get("eligibility") or {}
            if not eligibility.get("acca_eligible"):
                continue
            eligible[market] = eligible.get(market, 0) + 1
            reasons = list(eligibility.get("provisional_reasons") or [])
            if any(_is_rescue(reason) for reason in reasons):
                rescue[market] = rescue.get(market, 0) + 1
                for reason in reasons:
                    if _is_rescue(reason):
                        per_market[(market, reason)] += 1
        for market in sorted(pools):
            out.append(
                {
                    "date": day,
                    "lane": lane,
                    "market": market,
                    "pool": pools[market],
                    "eligible": eligible.get(market, 0),
                    "rescue": rescue.get(market, 0),
                    "rescue_reasons": {
                        reason: count
                        for (key_market, reason), count in per_market.items()
                        if key_market == market
                    },
                }
            )
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--localdata", default="localdata", type=Path)
    parser.add_argument("--as-of", default=None, help="ignore receipts dated after this day")
    args = parser.parse_args(argv)

    rows = inventory(args.localdata, as_of=args.as_of)
    if not rows:
        print("no decision receipts found", file=sys.stderr)
        return 1
    print(
        "%-11s %-7s %-10s %5s %5s %6s"
        % ("date", "lane", "market", "pool", "elig", "rescue")
    )
    totals = Counter()
    for row in rows:
        totals["pool"] += row["pool"]
        totals["eligible"] += row["eligible"]
        totals["rescue"] += row["rescue"]
        if row["rescue"]:
            print(
                "%-11s %-7s %-10s %5d %5d %6d"
                % (
                    row["date"],
                    row["lane"],
                    row["market"],
                    row["pool"],
                    row["eligible"],
                    row["rescue"],
                )
            )
    print(
        "\ntotal: pool=%d eligible=%d rescue=%d (rows shown only where rescue > 0)"
        % (totals["pool"], totals["eligible"], totals["rescue"])
    )
    latest = max(row["date"] for row in rows)
    latest_rescue = sum(row["rescue"] for row in rows if row["date"] == latest)
    print("latest receipt day %s: rescue legs = %d" % (latest, latest_rescue))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
