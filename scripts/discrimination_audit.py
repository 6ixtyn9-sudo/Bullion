#!/usr/bin/env python3
"""Does a market's probability carry any information at all?

This is the acceptance test for the box-score backfill, and it exists because
"Brier went down" is not evidence that a model learned anything. A model that
publishes ``0.5 + noise`` where the noise is INDEPENDENT of the outcome scores

    E[brier] = 0.25 + Var(p)

which is worse than a coin flip purely from its own dispersion, while learning
nothing. That is not a hypothetical: measured 2026-12-07, ncaa_m spread read
``p|win = 0.559`` and ``p|loss = 0.559`` across 319 settled games — a
discrimination of exactly zero — with a Brier of 0.2600 against a dispersion
floor of 0.2570. The probability was not weakly informative; it carried nothing.

So the number that matters here is not the Brier. It is:

* ``discrimination`` = mean p on winners minus mean p on losers. Zero means the
  published probability is unrelated to the result. No calibration curve can
  repair it, because a monotone map cannot create ordering that is not there.
* ``excess`` = actual Brier minus the dispersion floor ``0.25 + Var(p)``. A
  model that is informative drives this NEGATIVE. A model that is dispersed and
  ignorant drives it positive.

Run it before and after any change to the fit's inputs (box scores, rest,
injuries). A change that does not move ``discrimination`` up has not taught the
model anything, whatever it did to the Brier.

Usage::

    python3 scripts/discrimination_audit.py
    python3 scripts/discrimination_audit.py --league ncaa_m --json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]

#: Home/over sides only. A two-way market publishes both sides from one
#: probability, so including the mirror row would count each fixture twice and
#: force every mean toward 0.5 by construction.
ANCHOR_SELECTIONS = frozenset({"home", "over"})

#: Floor on a side's probability variance. A side whose probabilities are
#: identical has zero sample variance, and an SE of zero would turn any gap
#: into "infinite" significance. 1e-4 is sd 0.01 — deliberately tiny, so it only
#: binds in the degenerate case and never inflates a real verdict.
MIN_SIDE_VARIANCE = 1e-4


def _settled_outcomes(lane_dir: Path) -> Dict[str, str]:
    """``forecast_id -> win|loss`` from the lane's rolling performance file."""
    perf_path = lane_dir / "auto_tickets_performance.json"
    if not perf_path.exists():
        return {}
    try:
        report = json.loads(perf_path.read_text(encoding="utf-8"))
    except (TypeError, ValueError):
        return {}
    outcomes: Dict[str, str] = {}
    for day in report.get("history") or []:
        if not isinstance(day, dict):
            continue
        for forecast_id, result in (day.get("candidate_pool_outcomes") or {}).items():
            if result in {"win", "loss"}:
                outcomes[str(forecast_id)] = str(result)
    return outcomes


def keyed_rows(lane_dir: Path) -> List[Tuple[Tuple[Any, ...], Tuple[str, float, int], Dict[str, Any]]]:
    """``(key, (market, probability, outcome), row)`` per settled fixture-side.

    The single extraction path this script and ``scripts/discrimination_delta.py``
    share: same candidate_pool rows, same anchor selections, same outcome join,
    same ``(game_id, market, line)`` dedup so a fixture re-frozen on two
    consecutive days contributes once (keying by ``forecast_id`` alone would
    let a postponed fixture enter twice). The full row rides along so the
    comparator can read provenance (book snapshot, source, platt) without
    re-deriving any of it.
    """
    outcomes = _settled_outcomes(lane_dir)
    if not outcomes:
        return []
    rows: Dict[Tuple[Any, ...], Tuple[str, float, int]] = {}
    payloads: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for path in sorted(lane_dir.glob("auto_tickets_*.json")):
        if "performance" in path.name:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (TypeError, ValueError):
            continue
        for row in payload.get("candidate_pool") or []:
            if not isinstance(row, dict):
                continue
            if str(row.get("selection")) not in ANCHOR_SELECTIONS:
                continue
            result = outcomes.get(str(row.get("forecast_id")))
            if result is None:
                continue
            probability = row.get("calibrated_probability")
            if not isinstance(probability, (int, float)) or isinstance(probability, bool):
                continue
            key = (row.get("game_id"), row.get("market"), row.get("line"))
            if key not in rows:
                rows[key] = (str(row.get("market")), float(probability),
                             1 if result == "win" else 0)
                payloads[key] = row
    return [(key, rows[key], payloads[key]) for key in rows]


def _rows(lane_dir: Path) -> List[Tuple[str, float, int]]:
    """``(market, probability, outcome)``, one entry per settled fixture-side.

    Built on :func:`keyed_rows` — the same extraction, minus the identity —
    so this audit and the paired comparator can never disagree about which
    rows are in the population.
    """
    return [stats for _key, stats, _row in keyed_rows(lane_dir)]


def audit_lane(lane_dir: Path, *, min_games: int = 15) -> Dict[str, Dict[str, Any]]:
    """Per-market discrimination and dispersion statistics for one lane."""
    by_market: Dict[str, List[Tuple[float, int]]] = defaultdict(list)
    for market, probability, outcome in _rows(lane_dir):
        by_market[market].append((probability, outcome))
    report: Dict[str, Dict[str, Any]] = {}
    for market, rows in sorted(by_market.items()):
        n = len(rows)
        if n < min_games:
            report[market] = {"n": n, "status": "insufficient_sample"}
            continue
        probabilities = [probability for probability, _ in rows]
        winners = [probability for probability, outcome in rows if outcome == 1]
        losers = [probability for probability, outcome in rows if outcome == 0]
        if not winners or not losers:
            report[market] = {"n": n, "status": "single_outcome"}
            continue
        mean = statistics.fmean(probabilities)
        variance = statistics.fmean((value - mean) ** 2 for value in probabilities)
        brier = statistics.fmean((p - y) ** 2 for p, y in rows)
        floor = 0.25 + variance
        discrimination = statistics.fmean(winners) - statistics.fmean(losers)
        # SE of the discrimination: two independent side means. Use the
        # OBSERVED side variance, not the Bernoulli bound.
        #
        # The Bernoulli form assumed each side's probabilities spread over the
        # whole [0,1] interval (variance 0.25). On a market whose probabilities
        # cluster tightly around 0.5 — which is exactly what a spread or total
        # publishes — that assumption overstates the SE by 3-5x and reports a
        # real gap as noise. This repository shipped that mistake: it read
        # eng.1 spread as z=+0.59 when the same join gives z=+2.60, and
        # dismissed every lane as "no signal" on the strength of it.
        #
        # The bound is kept as a floor so a degenerate side (every probability
        # identical) cannot manufacture an infinite z.
        variance_w = statistics.variance(winners) if len(winners) > 1 else 0.0
        variance_l = statistics.variance(losers) if len(losers) > 1 else 0.0
        variance_w = max(variance_w, MIN_SIDE_VARIANCE)
        variance_l = max(variance_l, MIN_SIDE_VARIANCE)
        se = (variance_w / len(winners) + variance_l / len(losers)) ** 0.5
        # Both conventions are published: a reader comparing against an older
        # report needs to know which number moved, and the crude bound remains
        # the conservative one for anything that gates.
        crude_se = (0.25 / len(winners) + 0.25 / len(losers)) ** 0.5
        report[market] = {
            "n": n,
            "status": "judged",
            "mean_probability": round(mean, 6),
            "sd_probability": round(variance ** 0.5, 6),
            "dispersion_floor": round(floor, 6),
            "brier": round(brier, 6),
            "excess_over_floor": round(brier - floor, 6),
            "discrimination": round(discrimination, 6),
            "discrimination_se": round(se, 6),
            "discrimination_z": round(discrimination / se, 3) if se else None,
            "discrimination_se_crude": round(crude_se, 6),
            "discrimination_z_crude": (
                round(discrimination / crude_se, 3) if crude_se else None
            ),
            # The honest verdict: a probability that does not separate winners
            # from losers is not a forecast, however well calibrated it looks.
            "informative": discrimination > 2.0 * se,
        }
    return report


def level_audit(lane_dir: Path, *, min_games: int = 15) -> Dict[str, Dict[str, Any]]:
    """Is the published probability at the right LEVEL, not just ordered?

    Discrimination asks "does a higher probability mean a likelier win". Level
    asks "is a 0.74 probability right 74% of the time". They fail independently
    and they need different fixes: a level error is what ``calibrate`` exists
    to repair, while a discrimination error cannot be repaired by any monotone
    map at all.

    Measured 2026-12-07, ncaa_m moneyline published a mean 0.7389 against a
    realised home win rate of 0.6296 — a +0.109 level error at z = +3.11 on 189
    legs, on the lane with the most data in the system — while the same lane's
    PAIRED benchmark differed from the same realised rate by -0.014. The book
    was level-correct and the model was not, which is why ``beats_book`` is a
    paired-Brier comparison and not a test of ordering.

    Reads the anchor side only (home / over), matching :func:`audit_lane`: a
    two-way market publishes both sides from one probability, so both would
    count each fixture twice.
    """
    by_market: Dict[str, List[Tuple[float, int]]] = defaultdict(list)
    for market, probability, outcome in _rows(lane_dir):
        by_market[market].append((probability, outcome))
    report: Dict[str, Dict[str, Any]] = {}
    for market, rows in sorted(by_market.items()):
        n = len(rows)
        if n < min_games:
            report[market] = {"n": n, "status": "insufficient_sample"}
            continue
        realised = sum(outcome for _, outcome in rows) / n
        predicted = statistics.fmean(probability for probability, _ in rows)
        error = predicted - realised
        se = (max(realised * (1.0 - realised), 1e-9) / n) ** 0.5
        report[market] = {
            "n": n,
            "status": "judged",
            "realised_rate": round(realised, 6),
            "mean_probability": round(predicted, 6),
            "level_error": round(error, 6),
            "level_error_se": round(se, 6),
            "level_error_z": round(error / se, 3) if se else None,
            # |z| > 2 on this sample is the flag that a monotone correction is
            # owed; below it the level is indistinguishable from correct.
            "level_wrong": abs(error / se) > 2.0 if se else False,
        }
    return report


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--league", default="all", help="a lane folder name, or 'all'")
    parser.add_argument("--min-games", type=int, default=15)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    lanes = (
        sorted(path for path in localdata.iterdir() if path.is_dir())
        if args.league == "all"
        else [localdata / args.league]
    )
    result: Dict[str, Any] = {}
    levels: Dict[str, Any] = {}
    for lane_dir in lanes:
        if not (lane_dir / "auto_tickets_performance.json").exists():
            continue
        report = audit_lane(lane_dir, min_games=args.min_games)
        if report:
            result[lane_dir.name] = report
        level = level_audit(lane_dir, min_games=args.min_games)
        if level:
            levels[lane_dir.name] = level

    if args.json:
        print(json.dumps({"discrimination": result, "level": levels}, indent=2,
                         sort_keys=True))
        return 0

    print(
        "Discrimination = mean p on winners - mean p on losers.\n"
        "Zero means the published probability is unrelated to the result:\n"
        "no calibration curve can repair an ordering that is not there.\n"
        "excess = brier - (0.25 + Var(p)); informative models drive it negative.\n"
    )
    header = (
        f"{'lane':9s} {'market':9s} {'n':>5s} {'discr':>7s} {'z':>6s} "
        f"{'floor':>7s} {'brier':>7s} {'excess':>7s}  verdict"
    )
    print(header)
    print("-" * len(header))
    for lane, markets in result.items():
        for market, stats in markets.items():
            if stats.get("status") != "judged":
                print(f"{lane:9s} {market:9s} {stats['n']:5d} "
                      f"{'':>7s} {'':>6s} {'':>7s} {'':>7s} {'':>7s}  {stats['status']}")
                continue
            verdict = "INFORMATIVE" if stats["informative"] else "no signal"
            print(
                f"{lane:9s} {market:9s} {stats['n']:5d} "
                f"{stats['discrimination']:+7.4f} {stats['discrimination_z']:+6.2f} "
                f"{stats['dispersion_floor']:7.4f} {stats['brier']:7.4f} "
                f"{stats['excess_over_floor']:+7.4f}  {verdict}"
            )

    print(
        "\nLevel = is the published probability right at the rate it claims?\n"
        "A level error is repairable by calibration; a discrimination error is not."
    )
    lheader = (
        f"{'lane':9s} {'market':9s} {'n':>5s} {'realised':>9s} {'model':>7s} "
        f"{'error':>8s} {'z':>6s}  verdict"
    )
    print()
    print(lheader)
    print("-" * len(lheader))
    for lane, markets in levels.items():
        for market, stats in markets.items():
            if stats.get("status") != "judged":
                continue
            verdict = "LEVEL WRONG" if stats["level_wrong"] else "level ok"
            print(
                f"{lane:9s} {market:9s} {stats['n']:5d} "
                f"{stats['realised_rate']:9.3f} {stats['mean_probability']:7.3f} "
                f"{stats['level_error']:+8.4f} {stats['level_error_z']:+6.2f}  {verdict}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
