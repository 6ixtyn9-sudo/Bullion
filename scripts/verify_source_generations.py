#!/usr/bin/env python3
"""Certify a lane's forecast_snapshots: exactly one engine generation, or not.

Reports, per lane: the source family its live forecasts carry, the seeded
generations present with row counts, live-row counts, and a verdict:
``single`` (exactly the current fingerprint), ``stale`` (one generation, not
the current one), ``mixed`` (more than one generation of the same family —
the f0f1bec stale-seed shape) or ``empty``.

Examples
--------
    python3 scripts/verify_source_generations.py
    python3 scripts/verify_source_generations.py --league cfb,nba --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.models import LEAGUES  # noqa: E402
from bullion.source_version import certify_lane_sources  # noqa: E402
from bullion.store import Store  # noqa: E402


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "localdata/bullion.db"))
    parser.add_argument("--league", default="all", help="lane key or comma list")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    lanes = (
        sorted(LEAGUES.keys())
        if args.league == "all"
        else [part.strip() for part in args.league.split(",") if part.strip()]
    )
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    if not db_path.exists():
        print(f"warehouse absent: {db_path} (a fresh clone has none; nothing to certify)")
        return 0
    reports = []
    with Store(db_path) as store:
        for lane in lanes:
            reports.append(certify_lane_sources(store, lane))
    if args.json:
        print(json.dumps(reports, indent=2, sort_keys=True))
        return 0
    for report in reports:
        print(
            f"{report['lane']:16} {report.get('verdict', '?'):8} "
            f"family={report.get('family', '-'):18} "
            f"current={report.get('current_fingerprint', '-')} "
            f"generations={report.get('generations', {})} "
            f"live_rows={report.get('live_rows', 0)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
