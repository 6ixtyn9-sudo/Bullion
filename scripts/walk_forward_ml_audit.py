#!/usr/bin/env python3
"""Walk-forward moneyline audit over the seeded warehouse rows (db-side).

``scripts/discrimination_audit.py`` judges the probabilities the lanes actually
published on paper cards; its population is the settled receipt rows, which cap
out at a few dozen legs per lane. The backfill seeder replays the production
moneyline over every stored final with strictly-prior-day fits and persists the
rows under ``provenance='walk_forward_seed'`` — thousands of settled fixtures
per lane that never had a price. This instrument audits THOSE rows, so a lane's
moneyline can be diagnosed (bias vs dispersion, level vs ordering) on the same
population a proposal would be tested on.

Diagnosis only: this script decides nothing and gates nothing. It reuses the
audit's conventions (home-anchor rows only, observed side-variance SE, the
1e-4 variance floor) so its numbers are directly comparable with the paper
ledger's; the join is ``forecast_snapshots`` x ``games`` finals, deduped to one
row per fixture. Tied finals are excluded from moneyline statistics and
counted, never silently dropped.

Split convention (fixed here, reused by every Phase-3 test): the lane's
distinct ``observed_day`` values sorted ascending; the last 20% of days
(rounded down: ``cutoff = floor(0.8 * len(days))``) are the HOLDOUT, the rest
the TRAIN. A fixture's side is decided by its own day, never by position in a
result list, so train and holdout can never share a day.

Usage::

    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league ncaa_m
    python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league all --json
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]

#: Same floor the receipt-side audit uses: a degenerate side must not
#: manufacture an infinite z.
MIN_SIDE_VARIANCE = 1e-4


def load_rows(db_path: Path, league: str) -> Tuple[List[Tuple[str, float, int]], int]:
    """``(day, p_home, home_win)`` rows + the tied-final count for one lane."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT f.game_id, f.observed_day, f.raw_probability,
                   g.home_score, g.away_score
            FROM forecast_snapshots AS f
            JOIN games AS g ON g.game_id = f.game_id
            WHERE f.league = ? AND f.provenance = 'walk_forward_seed'
              AND f.market = 'moneyline' AND f.selection = 'home'
              AND g.status = 'final'
              AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
            ORDER BY f.game_id
            """,
            (league,),
        ).fetchall()
    finally:
        conn.close()
    by_game: Dict[str, Tuple[str, float, int, int]] = {}
    tied = 0
    for game_id, day, probability, home_score, away_score in rows:
        if game_id in by_game:
            continue  # one row per fixture: a re-seeded game cannot vote twice
        if abs(home_score - away_score) < 1e-9:
            tied += 1
            continue
        by_game[game_id] = (str(day), float(probability), 1 if home_score > away_score else 0, 0)
    return [(day, p, y) for day, p, y, _n in by_game.values()], tied


def split_days(rows: List[Tuple[str, float, int]], *, holdout_share: float = 0.20) -> Tuple[int, str]:
    """The day count and the first holdout day of the fixed 80/20 day split."""
    days = sorted({day for day, _p, _y in rows})
    cutoff = math.floor(len(days) * (1.0 - holdout_share))
    return cutoff, (days[cutoff] if cutoff < len(days) else "")


def _market_stats(rows: List[Tuple[float, int]]) -> Dict[str, Any]:
    n = len(rows)
    probabilities = [p for p, _y in rows]
    winners = [p for p, y in rows if y == 1]
    losers = [p for p, y in rows if y == 0]
    if not winners or not losers:
        return {"n": n, "status": "single_outcome"}
    realised = len(winners) / n
    mean = statistics.fmean(probabilities)
    brier = statistics.fmean((p - y) ** 2 for p, y in rows)
    log_loss = -statistics.fmean(
        math.log(max(p, 1e-12)) if y == 1 else math.log(max(1.0 - p, 1e-12))
        for p, y in rows
    )
    discrimination = statistics.fmean(winners) - statistics.fmean(losers)
    variance_w = max(statistics.variance(winners) if len(winners) > 1 else 0.0, MIN_SIDE_VARIANCE)
    variance_l = max(statistics.variance(losers) if len(losers) > 1 else 0.0, MIN_SIDE_VARIANCE)
    se = (variance_w / len(winners) + variance_l / len(losers)) ** 0.5
    level_se = (max(realised * (1.0 - realised), 1e-9) / n) ** 0.5
    return {
        "n": n,
        "status": "judged",
        "home_win_rate": round(realised, 6),
        "mean_p": round(mean, 6),
        "level_error": round(mean - realised, 6),
        "level_error_z": round((mean - realised) / level_se, 3) if level_se else None,
        "brier": round(brier, 6),
        "log_loss": round(log_loss, 6),
        "discrimination": round(discrimination, 6),
        "discrimination_se": round(se, 6),
        "discrimination_z": round(discrimination / se, 3) if se else None,
    }


def audit(db_path: Path, league: str) -> Dict[str, Any]:
    rows, tied = load_rows(db_path, league)
    if not rows:
        return {"league": league, "n": 0, "tied_finals_excluded": tied, "status": "no_rows"}
    cutoff, holdout_from = split_days(rows)
    train = [(p, y) for day, p, y in rows if day < holdout_from or not holdout_from]
    holdout = [(p, y) for day, p, y in rows if holdout_from and day >= holdout_from]
    return {
        "league": league,
        "n": len(rows),
        "tied_finals_excluded": tied,
        "days": len({day for day, _p, _y in rows}),
        "holdout_from_day": holdout_from,
        "train_n": len(train),
        "holdout_n": len(holdout),
        "train": _market_stats(train),
        "holdout": _market_stats(holdout) if holdout else {"n": 0, "status": "empty"},
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--league", default="all", help="lane key, or 'all'")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    leagues = (
        ["nba", "ncaa_m", "ncaa_w", "wnba", "cfb", "nfl", "nhl"]
        if args.league == "all"
        else [args.league]
    )
    report = {league: audit(db_path, league) for league in leagues}
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    header = (
        f"{'lane':9s} {'split':8s} {'n':>6s} {'p(home)':>8s} {'mean_p':>7s} "
        f"{'lvl_err':>8s} {'z':>6s} {'brier':>7s} {'logloss':>8s} {'discr':>8s} {'z_d':>6s}"
    )
    print(header)
    print("-" * len(header))
    for league, stats in report.items():
        for split in ("train", "holdout"):
            block = stats.get(split) or {}
            if block.get("status") or not block.get("n"):
                continue
            print(
                f"{league:9s} {split:8s} {block['n']:6d} {block['home_win_rate']:8.4f} "
                f"{block['mean_p']:7.4f} {block['level_error']:+8.4f} "
                f"{block['level_error_z']:+6.2f} {block['brier']:7.4f} "
                f"{block['log_loss']:8.4f} {block['discrimination']:+8.4f} "
                f"{block['discrimination_z']:+6.2f}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
