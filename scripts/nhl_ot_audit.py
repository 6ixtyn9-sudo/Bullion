#!/usr/bin/env python3
"""NHL overtime diagnosis: observed OT share and OT home-win share vs the priors.

The NHL engine carries two hand-set OT priors: ``OT_HOME_WIN_SHARE = 0.52``
(src/bullion/engines/nhl.py:46) and the docstring's "~22% of games reach
overtime" (src/bullion/engines/nhl.py:5). Neither had a measurement. This
instrument reads the backfilled NHL finals in the warehouse — classified by the
native period linescores the scoreboard parser stored — and reports:

* regulation-decided vs OT-decided vs OT-then-SO counts (a shootout adds a
  fifth linescore period, so ``overtime_periods >= 2`` means the shootout
  decided it);
* the observed OT share (all beyond-regulation games / classified finals),
  overall and by ESPN season;
* the observed share of OT-decided games the HOME team won — the direct
  estimate the ``0.52`` prior competes with;
* the engine's implied regulation-draw mass: under independent Poisson scoring
  at the observed league scoring level, ``P(home_goals == away_goals)`` — the
  mass the engine converts through ``OT_HOME_WIN_SHARE``. The gap between this
  implied mass and the observed OT share is the structural diagnosis: the
  model can only distribute OT through draws it actually predicts.

Diagnosis only: no proposal, no verdict. Finals whose ``periods_json`` is
empty are excluded and COUNTED (missing breakdown is a coverage gap, not an
OT/OT-absent vote).

Usage::

    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db
    python3 scripts/nhl_ot_audit.py --db localdata/bullion.db --json
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]


def load_finals(db_path: Path, league: str = "nhl") -> List[Dict[str, Any]]:
    """Every stored final for the league with its period breakdown flag."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT game_id, season, scheduled_utc, home_score, away_score,
                   overtime_periods, periods_json
            FROM games
            WHERE league = ? AND status = 'final'
              AND home_score IS NOT NULL AND away_score IS NOT NULL
            ORDER BY scheduled_utc
            """,
            (league,),
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "game_id": row[0],
            "season": row[1],
            "scheduled_utc": row[2],
            "home_score": row[3],
            "away_score": row[4],
            "overtime_periods": row[5],
            "has_periods": bool(row[6] and row[6] != "[]"),
        }
        for row in rows
    ]


def poisson_draw_mass(goals_per_team: float) -> float:
    """P(equal score) under independent Poisson(goals_per_team) per side."""
    if goals_per_team <= 0:
        return 0.0
    total = 0.0
    term = math.exp(-2.0 * goals_per_team)
    for k in range(0, 4 * int(goals_per_team) + 20):
        if k > 0:
            term *= goals_per_team * goals_per_team / (k * k)
        total += term
    return min(total, 1.0)


def audit(db_path: Path, league: str = "nhl") -> Dict[str, Any]:
    finals = load_finals(db_path, league)
    classified = [row for row in finals if row["has_periods"]]
    unclassified = len(finals) - len(classified)
    ot = [row for row in classified if row["overtime_periods"] >= 1]
    shootout = [row for row in ot if row["overtime_periods"] >= 2]
    ot_home_wins = sum(1 for row in ot if row["home_score"] > row["away_score"])
    ot_share = len(ot) / len(classified) if classified else None
    ot_home_share = ot_home_wins / len(ot) if ot else None
    mean_goals = (
        sum(row["home_score"] + row["away_score"] for row in classified) / (2 * len(classified))
        if classified
        else None
    )
    by_season: Dict[str, Dict[str, Any]] = {}
    for row in classified:
        season = str(row["season"] or "unknown")
        bucket = by_season.setdefault(
            season, {"classified": 0, "ot": 0, "ot_home_wins": 0}
        )
        bucket["classified"] += 1
        if row["overtime_periods"] >= 1:
            bucket["ot"] += 1
            if row["home_score"] > row["away_score"]:
                bucket["ot_home_wins"] += 1
    for season, bucket in by_season.items():
        bucket["ot_share"] = round(bucket["ot"] / bucket["classified"], 6) if bucket["classified"] else None
        bucket["ot_home_win_share"] = (
            round(bucket["ot_home_wins"] / bucket["ot"], 6) if bucket["ot"] else None
        )
    return {
        "league": league,
        "finals": len(finals),
        "classified_with_periods": len(classified),
        "missing_periods_excluded": unclassified,
        "regulation_decided": len(classified) - len(ot),
        "ot_decided": len(ot),
        "ot_decided_in_shootout": len(shootout),
        "observed_ot_share": round(ot_share, 6) if ot_share is not None else None,
        "observed_ot_home_win_share": (
            round(ot_home_share, 6) if ot_home_share is not None else None
        ),
        "engine_prior_ot_home_win_share": 0.52,
        "docstring_ot_share_claim": 0.22,
        "mean_goals_per_team": round(mean_goals, 4) if mean_goals else None,
        "poisson_draw_mass_at_observed_level": (
            round(poisson_draw_mass(mean_goals), 6) if mean_goals else None
        ),
        "by_season": by_season,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--league", default="nhl")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    report = audit(db_path, args.league)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    print(f"league={report['league']} finals={report['finals']} "
          f"classified={report['classified_with_periods']} "
          f"missing_periods={report['missing_periods_excluded']}")
    print(f"  regulation_decided={report['regulation_decided']} "
          f"ot_decided={report['ot_decided']} "
          f"(shootout={report['ot_decided_in_shootout']})")
    print(f"  observed OT share            = {report['observed_ot_share']}")
    print(f"  docstring claim              = {report['docstring_ot_share_claim']}")
    print(f"  observed OT home-win share   = {report['observed_ot_home_win_share']}")
    print(f"  engine OT_HOME_WIN_SHARE     = {report['engine_prior_ot_home_win_share']}")
    print(f"  mean goals/team              = {report['mean_goals_per_team']}")
    print(f"  Poisson draw mass at that level = "
          f"{report['poisson_draw_mass_at_observed_level']}")
    for season, bucket in sorted(report["by_season"].items()):
        print(f"  season {season}: classified={bucket['classified']} ot={bucket['ot']} "
              f"ot_share={bucket['ot_share']} ot_home_share={bucket['ot_home_win_share']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
