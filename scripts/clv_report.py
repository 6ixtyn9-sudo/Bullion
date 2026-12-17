#!/usr/bin/env python3
"""Closing-line value on the picks we already froze — read-only.

The prices are already in the warehouse: every lane run records a snapshot per
fixture per tick (``runner.py`` -> ``Store.record_quotes``), timestamped and
``pre_match``-flagged. This script only joins them to the settled receipts and
prints what it found, including what it could not find and why.

It never touches a receipt and never writes to the warehouse; it opens read-only
and exits 0 on an empty store. "No cover yet" is the expected answer on the
first run, and it is a different answer from "the join is broken" only because
the counters are printed beside the medians.

It does leave evidence on the tree: one JSON per SAST day under
``localdata/_backfill/clv_<day>.json``, carrying the per-leg rows behind the
table. Printing to a CI log is not evidence anyone can check later — the log
expires and, in some networks, cannot be fetched at all — and this repository's
rule is that a number you cannot hand over the data and the script for is a
number you cannot claim. The file is written by the ordinary
"Commit localdata artifacts" step that already runs after it; no workflow change
is involved. ``--no-out`` suppresses it for a local look.

Definitions live in ``bullion.clv`` (frozen / open / close / clv / late).

Examples
--------
    python3 scripts/clv_report.py                      # US + soccer, summary
    python3 scripts/clv_report.py --lanes nba --detail  # per-leg rows on stdout
    python3 scripts/clv_report.py --json --no-out       # machine-readable, no file
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from bullion.clv import analyse  # noqa: E402
from bullion.models import now_utc, sast_day  # noqa: E402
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
    ap.add_argument("--detail", action="store_true", help="Include per-leg rows on stdout.")
    ap.add_argument(
        "--out",
        default="",
        help="Evidence file. Default: localdata/_backfill/clv_<SAST day>.json",
    )
    ap.add_argument(
        "--no-out",
        action="store_true",
        help="Print only; leave nothing on the tree (a local look).",
    )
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
        # One pass, always with the per-leg rows: the table is a summary of the
        # evidence, so the evidence has to be built before the summary is shown.
        report = analyse(store, Path(args.localdata), args.lanes.split(","), detail=True)
    finally:
        store.close()

    if not args.no_out:
        out_path = Path(args.out) if args.out else (
            Path(args.localdata) / "_backfill" / f"clv_{sast_day(now_utc())}.json"
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "captured_utc": now_utc(),
            "warehouse": str(db_path),
            **report,
        }
        out_path.write_text(json.dumps(payload, indent=1, sort_keys=False) + "\n")
        print(f"evidence: {out_path}")

    shown = report if args.detail else {k: v for k, v in report.items() if k != "legs"}
    if args.json:
        print(json.dumps(shown, indent=1, sort_keys=False))
    else:
        _print_summary(shown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
