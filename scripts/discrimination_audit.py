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


def _rows(lane_dir: Path) -> List[Tuple[str, float, int]]:
    """``(market, probability, outcome)``, one entry per settled fixture-side.

    Keyed by ``(game_id, market, line)`` so a fixture re-frozen on two
    consecutive days contributes once. Keying by ``forecast_id`` alone would let
    a postponed fixture enter twice.
    """
    outcomes = _settled_outcomes(lane_dir)
    if not outcomes:
        return []
    rows: Dict[Tuple[Any, ...], Tuple[str, float, int]] = {}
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
            rows.setdefault(key, (str(row.get("market")), float(probability),
                                  1 if result == "win" else 0))
    return list(rows.values())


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
        # SE of the discrimination: two independent side means on a Bernoulli
        # variance of at most 0.25. Deliberately crude — it exists to stop a
        # 0.02 gap on 40 games being reported as signal, not to be a test.
        se = (0.25 / len(winners) + 0.25 / len(losers)) ** 0.5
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
            # The honest verdict: a probability that does not separate winners
            # from losers is not a forecast, however well calibrated it looks.
            "informative": discrimination > 2.0 * se,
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
    for lane_dir in lanes:
        if not (lane_dir / "auto_tickets_performance.json").exists():
            continue
        report = audit_lane(lane_dir, min_games=args.min_games)
        if report:
            result[lane_dir.name] = report

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
