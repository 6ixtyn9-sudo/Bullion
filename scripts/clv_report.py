#!/usr/bin/env python3
"""Closing-line value on the picks we already froze — read-only.

The prices are already in the warehouse: every lane run records a snapshot per
fixture per tick (``runner.py`` -> ``Store.record_quotes``), timestamped and
``pre_match``-flagged. This script only joins them to the settled receipts and
prints what it found, including what it could not find and why.

Nothing here writes. It opens the warehouse read-only, never touches a receipt,
and exits 0 on an empty store: "no cover yet" is the expected answer on the
first run, and it is a different answer from "the join is broken" only because
the counters are printed beside the medians.

Definitions live in ``bullion.clv`` (frozen / open / close / clv / late).

Examples
--------
    python3 scripts/clv_report.py                      # US lanes, summary
    python3 scripts/clv_report.py --lanes nba --detail  # per-leg rows
    python3 scripts/clv_report.py --json > /tmp/clv.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from bullion.clv import analyse  # noqa: E402
from bullion.store import Store  # noqa: E402

US_LANES = ("nba", "nfl", "nhl", "ncaa_m", "ncaa_w", "cfb")
SOCCER_LANES = ("eng.1", "esp.1", "fra.1", "ger.1", "ita.1", "uefa.champions")


def _print_summary(report: dict) -> None:
    print(
        f"legs {report['legs_total']}  games queried {report['games_queried']}  "
        f"gate n={report['gate_n']}"
    )
    head = (
        f"{'lane':<16}{'legs':>5}{'close':>7}{'open':>6}"
        f"{'med clv':>10}{'beat':>6}{'med late':>10}"
        f"{'snaps':>7}{'mins<tip':>10}{'book':>6}"
    )
    print(head)
    print("-" * len(head))
    for lane, row in report["lanes"].items():
        print(
            f"{lane:<16}{row['legs']:>5}{row['with_close']:>7}{row['with_open']:>6}"
            f"{_fmt(row['median_clv']):>10}{row['beat_close']:>6}"
            f"{_fmt(row['median_late']):>10}"
            f"{_fmt(row['median_snapshots'], 1):>7}"
            f"{_fmt(row['median_close_minutes_before_tip'], 0):>10}"
            f"{row['book_matched']:>6}"
        )
    print()
    # The zeros, itemised. This block is the point of the script.
    for lane, row in report["lanes"].items():
        missing = {
            key: row[key]
            for key in ("no_frozen", "no_game", "no_market", "no_line", "no_close_price")
            if row.get(key)
        }
        if missing:
            print(f"{lane}: unavailable legs {missing}  gate_met={row['gate_met']}")
        elif not row["gate_met"]:
            print(
                f"{lane}: every leg has a close, but {row['with_close']} < "
                f"{row['gate_n']} — gate not met"
            )


def _fmt(value, digits: int = 4) -> str:
    if value is None:
        return "-"
    return f"{value:.{digits}f}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(REPO / "localdata" / "bullion.db"))
    ap.add_argument("--localdata", default=str(REPO / "localdata"))
    ap.add_argument(
        "--lanes",
        default=",".join(US_LANES + SOCCER_LANES),
        help="Comma list. Default: every lane with receipts.",
    )
    ap.add_argument("--json", action="store_true", help="Machine-readable output.")
    ap.add_argument("--detail", action="store_true", help="Include per-leg rows.")
    args = ap.parse_args(argv)

    db_path = Path(args.db)
    if not db_path.exists():
        # Not an error: a cold checkout has no warehouse, and the honest answer
        # is "nothing to read", not a traceback.
        payload = {
            "warehouse": str(db_path),
            "exists": False,
            "legs_total": 0,
            "lanes": {},
            "note": "no warehouse: nothing captured to read yet",
        }
        print(json.dumps(payload, indent=1) if args.json else payload["note"])
        return 0

    store = Store(db_path)
    try:
        report = analyse(store, Path(args.localdata), args.lanes.split(","), detail=args.detail)
    finally:
        store.close()
    if args.json:
        print(json.dumps(report, indent=1, sort_keys=False))
    else:
        _print_summary(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
