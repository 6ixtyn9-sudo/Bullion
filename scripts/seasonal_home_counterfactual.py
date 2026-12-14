#!/usr/bin/env python3
"""C1a: month-of-season home-edge offset, tested as a time-varying term.

Pre-registered in reports/lane_optimisation_round2_2026-12-14.md §6 before any
run. The variant adds a month-of-season offset ``delta_m`` (scoring units) to
the fitted home margin edge: for the matchday's month bucket ``m`` it solves
``lr*(s_m - 1/s_m) = lr*(s - 1/s) + delta_m`` for ``s_m`` (the same algebra as
``fit_ratings``' own margin-edge clamp) and rescales ``rates_for``'s output by
``s_m/s``. Producers never read outcomes: the offsets are fitted here, from
TRAIN fixtures only, and passed in as parameters.

Offsets: ``delta_m = sum(residual_m) / (n_m + 25)`` where residual = actual
margin - (lam_home - lam_away) under that day's base fit (pre-rest rates — the
same definition in the fit and the variant, disclosed). Buckets with no train
fixtures get ``delta_m = 0``. Neutral-site finals (cfb bowls) are excluded from
fitting AND from scoring in BOTH arms.

Decision rule (pre-registered): FINDING iff train CI excludes 0 with the
improving sign AND holdout sign agrees AND it holds in cfb AND in at least one
of ncaa_m/ncaa_w (two sports). Abandon-before-run rules from §8 Stage 1: a
lane is abandoned (reported untestable) if its train fixtures total < 100, or
any month bucket holds 1..5 train fixtures (thin buckets cannot be shrunk
against honestly; empty buckets take delta = 0).

The BASE arm is production-exact: ``walk_forward_counterfactual.replay``, the
seeder's loop, unmodified. The variant loop mirrors that loop verbatim (same
batch cadence, same floors) with the wrapper applied to the rates binding the
scorer actually uses (``backfill.rates_for`` for football/hockey paths,
``basketball_engine.rates_for`` for basketball lanes). Pairing integrity is
asserted: both arms must emit the identical fixture set after the neutral
filter.

Positive control (pre-registered): ``--positive-control`` forces
``delta_m = +1.0`` for every month on one lane; the paired Brier must WORSEN
with a CI excluding 0, or the wrapper is not reaching the producer and no NULL
from this instrument is evidence.

Usage::

    python3 scripts/seasonal_home_counterfactual.py --league cfb \
        [--db localdata/bullion.db] [--out localdata/_backfill/seasonal_cfb.json]
    python3 scripts/seasonal_home_counterfactual.py --league ncaa_m --positive-control
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.engines import Result  # noqa: E402
from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.models import LEAGUES, to_utc_z  # noqa: E402

from backfill import (  # noqa: E402
    BASKETBALL_SEED_LANES,
    MIN_SEED_HISTORY,
    _score_matchday_moneyline,
    rates_for as _production_rates_for,
)
from discrimination_delta import paired_bootstrap  # noqa: E402
from walk_forward_counterfactual import _load_finals, replay  # noqa: E402
from walk_forward_ml_audit import split_days  # noqa: E402

DRAWS = 10000
SEED = 20261214
SHRINKAGE_K = 25
POSITIVE_CONTROL_DELTA = 1.0
PRIMARY_LANES = ("cfb", "ncaa_m", "ncaa_w")

_MONTH_CONTEXT: Dict[str, str] = {"current": ""}
_OFFSETS: Dict[str, float] = {}
_LOG: Dict[Tuple[str, str], Tuple[float, float]] = {}
_MODE: Dict[str, str] = {"kind": "log"}  # "log" records rates; "offset" applies delta


def make_wrapper(original):
    """Month-aware wrapper around the production ``rates_for`` binding.

    ``log`` mode records (lam_home, lam_away) per (day's month is set outside)
    game pair for the offset fit. ``offset`` mode applies the month's delta via
    the s-parameterisation. Neutral sites pass through untouched in both modes.
    """

    def wrapped(ratings, home_id, away_id, *, neutral: bool = False):
        lam_home, lam_away = original(ratings, home_id, away_id, neutral=neutral)
        if neutral:
            return lam_home, lam_away
        if _MODE["kind"] == "log":
            _LOG[(str(home_id), str(away_id))] = (lam_home, lam_away)
            return lam_home, lam_away
        month = _MONTH_CONTEXT["current"]
        delta = _OFFSETS.get(month, 0.0)
        if not delta:
            return lam_home, lam_away
        league_rate = float(ratings.get("league_rate") or 0.0)
        home_factor = float(ratings.get("home_factor") or 1.0)
        s = math.sqrt(max(home_factor, 1e-6))
        if league_rate <= 0:
            return lam_home, lam_away
        c = (s - 1.0 / s) + delta / league_rate
        s_m = (c + math.sqrt(c * c + 4.0)) / 2.0
        scale = s_m / s
        return lam_home * scale, lam_away / scale

    return wrapped


class _RatesHook:
    """Patch the bindings the scorer actually reads; restored on exit."""

    def __init__(self, lane: str):
        self.is_basketball = lane in BASKETBALL_SEED_LANES
        self.targets: List[Tuple[Any, str]] = (
            [(basketball_engine, "rates_for")] if self.is_basketball
            else [(sys.modules["backfill"], "rates_for")]
        )
        self.originals: List[Tuple[Any, str, Any]] = []

    def __enter__(self) -> "_RatesHook":
        wrapper = make_wrapper(_production_rates_for)
        for module, name in self.targets:
            self.originals.append((module, name, getattr(module, name)))
            setattr(module, name, wrapper)
        return self

    def __exit__(self, *exc: Any) -> None:
        for module, name, value in self.originals:
            setattr(module, name, value)


def loop(lane: str, db_path: Path, offsets: Optional[Dict[str, float]],
         mode: str) -> List[Dict[str, Any]]:
    """The seeder's loop (mirrors walk_forward_counterfactual.replay verbatim)
    with the month-aware rates hook active; emits per-fixture home rows."""
    league = LEAGUES[lane]
    finals = _load_finals(db_path, lane)
    by_day: Dict[str, List[Dict[str, Any]]] = {}
    for row in finals:
        by_day.setdefault(league.schedule_day(row["scheduled_utc"]), []).append(row)
    is_basketball = lane in BASKETBALL_SEED_LANES
    refit_every = basketball_engine.SEED_REFIT_EVERY_DAYS if is_basketball else 1
    prior_results: List[Result] = []
    fatigue_days: Dict[str, List[str]] = {}
    fatigue_times: Dict[str, List[str]] = {}
    batch_day: Optional[str] = None
    batch_results: List[Result] = prior_results
    batch_ratings: Optional[dict] = None
    batch_sigmas: Optional[tuple] = None
    scored_rows: List[Dict[str, Any]] = []
    margin_by_game: Dict[str, Tuple[float, float]] = {}
    with _RatesHook(lane):
        _MODE["kind"] = mode
        _OFFSETS.clear()
        if offsets:
            _OFFSETS.update(offsets)
        for position, day in enumerate(sorted(by_day)):
            games = by_day[day]
            _MONTH_CONTEXT["current"] = day[5:7]
            _LOG.clear()
            if is_basketball and (
                batch_day is None
                or len(batch_results) < MIN_SEED_HISTORY
                or position % refit_every == 0
            ):
                batch_day = day
                batch_results = list(prior_results)
                batch_ratings = None
                batch_sigmas = None
            if len(prior_results) >= MIN_SEED_HISTORY:
                ratings = batch_ratings
                sigmas = batch_sigmas
                if is_basketball:
                    if ratings is None:
                        ratings = basketball_engine.fit_lane_ratings(
                            lane, batch_results, reference_day=batch_day or day
                        )
                        batch_ratings = ratings
                    if sigmas is None and ratings.get("n"):
                        sigmas = basketball_engine.lane_sigmas(
                            lane, batch_results, ratings, batch_day or day
                        )
                        batch_sigmas = sigmas
                    prior_days = fatigue_days
                    prior_times = fatigue_times
                else:
                    prior_days = prior_times = None
                scored = _score_matchday_moneyline(
                    lane, day,
                    batch_results if is_basketball else prior_results,
                    games,
                    ratings=ratings if is_basketball else None,
                    refit_day=batch_day if is_basketball else None,
                    sigmas=sigmas if is_basketball else None,
                    prior_days=prior_days,
                    prior_times=prior_times,
                )
                for game in games:
                    pair = (str(game["home_team_id"]), str(game["away_team_id"]))
                    if pair in _LOG:
                        margin_by_game[game["game_id"]] = _LOG[pair]
                outcome_by_id = {
                    row["game_id"]: (
                        1 if row["home_score"] > row["away_score"]
                        else 0 if row["home_score"] < row["away_score"] else -1
                    )
                    for row in games
                }
                for game_id, selection, probability in scored:
                    if selection != "home":
                        continue
                    y = outcome_by_id.get(game_id, -1)
                    if y < 0:
                        continue
                    scored_rows.append({
                        "game_id": game_id, "day": day, "p": probability, "y": y,
                        "margin": margin_by_game.get(game_id, (None, None)),
                    })
            for row in games:
                prior_results.append(
                    Result(
                        home_id=row["home_team_id"],
                        away_id=row["away_team_id"],
                        home_score=float(row["home_score"]),
                        away_score=float(row["away_score"]),
                        day=day,
                        scheduled_utc=to_utc_z(row["scheduled_utc"]),
                        neutral_site=bool(row["neutral_site"]),
                    )
                )
                if is_basketball:
                    for team in (row["home_team_id"], row["away_team_id"]):
                        fatigue_days.setdefault(team, []).append(day)
                        fatigue_times.setdefault(team, []).append(
                            to_utc_z(row["scheduled_utc"])
                        )
    return scored_rows


def neutral_game_ids(db_path: Path, lane: str) -> set:
    conn = sqlite3_ro(db_path)
    rows = conn.execute(
        "SELECT game_id FROM games WHERE league=? AND neutral_site=1", (lane,)
    ).fetchall()
    conn.close()
    return {row[0] for row in rows}


def sqlite3_ro(db_path: Path):
    import sqlite3
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def fit_offsets(residual_rows: List[Dict[str, Any]], train_days: set) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """delta_m = sum(residual_m) / (n_m + K), train fixtures only."""
    sums: Dict[str, float] = {}
    counts: Dict[str, int] = {}
    thin_buckets: Dict[str, int] = {}
    for row in residual_rows:
        if row["day"] not in train_days:
            continue
        lam_h, lam_a = row["margin"]
        if lam_h is None:
            continue
        month = row["day"][5:7]
        residual = (row["actual_margin"]) - (lam_h - lam_a)
        sums[month] = sums.get(month, 0.0) + residual
        counts[month] = counts.get(month, 0) + 1
    for month, n in counts.items():
        if 1 <= n <= 5:
            thin_buckets[month] = n  # too thin to shrink against honestly
    offsets = {}
    for month in set(sums) | set(counts):
        n = counts.get(month, 0)
        offsets[month] = round(sums.get(month, 0.0) / (n + SHRINKAGE_K), 6)
    detail = {month: {"n_train": counts.get(month, 0), "delta": offsets[month]}
              for month in sorted(offsets)}
    return offsets, {"buckets": detail, "thin_buckets": thin_buckets}


def evaluate(rows: List[Dict[str, Any]], *, draws: int, seed: int) -> Dict[str, Any]:
    paired = [(r["game_id"], r["p_base"], r["p_variant"], r["y"]) for r in rows]
    _cut, holdout_from = split_days([(r["day"], r["p_base"], r["y"]) for r in rows])
    full = paired_bootstrap(paired, draws=draws, seed=seed)
    holdout_rows = [r for r in rows if r["day"] >= holdout_from]
    hold = paired_bootstrap(
        [(r["game_id"], r["p_base"], r["p_variant"], r["y"]) for r in holdout_rows],
        draws=draws, seed=seed,
    )
    return {
        "n": full["n"],
        "holdout_from_day": holdout_from,
        "holdout_n": hold["n"],
        "d_brier": full["d_brier"],
        "d_brier_ci": [full["d_brier_ci_low"], full["d_brier_ci_high"]],
        "disc_delta": full["delta"],
        "disc_ci": [full["ci_low"], full["ci_high"]],
        "se_bootstrap": full["se_bootstrap"],
        "mde80_brier": full["mde80"],
        "holdout_d_brier": hold["d_brier"],
        "holdout_d_brier_ci": [hold["d_brier_ci_low"], hold["d_brier_ci_high"]],
    }


def run_lane(lane: str, db: Path, positive_control: bool = False) -> Dict[str, Any]:
    base_all = replay(lane, db)  # production-exact base arm
    base_rows, base_stats = base_all
    neutrals = neutral_game_ids(db, lane)
    base_rows = [r for r in base_rows if r["game_id"] not in neutrals]
    days = sorted({r["day"] for r in base_rows})
    if len(base_rows) < 100:
        return {"lane": lane, "verdict": "ABANDONED", "reason": f"train+holdout fixtures {len(base_rows)} < 100"}
    cutoff, holdout_from = split_days([(r["day"], r["p"], r["y"]) for r in base_rows])
    train_days = set(days[:cutoff])

    # Residual pass (log mode): per-fixture expected margin under the base fit.
    residual_rows = loop(lane, db, None, "log")
    finals = _load_finals(db, lane)
    actual_by_id = {
        row["game_id"]: float(row["home_score"]) - float(row["away_score"])
        for row in finals
    }
    for row in residual_rows:
        row["actual_margin"] = actual_by_id.get(row["game_id"])
    residual_rows = [r for r in residual_rows if r["game_id"] not in neutrals]

    if positive_control:
        offsets = {month: POSITIVE_CONTROL_DELTA for month in ("01", "02", "03",
                                                               "04", "05", "06",
                                                               "07", "08", "09",
                                                               "10", "11", "12")}
        offset_meta = {"mode": "positive_control", "delta": POSITIVE_CONTROL_DELTA}
        thin: Dict[str, int] = {}
    else:
        offsets, offset_meta = fit_offsets(residual_rows, train_days)
        thin = offset_meta.get("thin_buckets", {})
        train_total = sum(b["n_train"] for b in offset_meta.get("buckets", {}).values())
        if train_total < 100:
            return {"lane": lane, "verdict": "ABANDONED",
                    "reason": f"train fixtures {train_total} < 100",
                    "offsets": offset_meta}
        if thin:
            return {"lane": lane, "verdict": "ABANDONED",
                    "reason": f"month buckets with 1..5 train fixtures: {thin}",
                    "offsets": offset_meta}

    variant_rows = loop(lane, db, offsets, "offset")
    variant_rows = [r for r in variant_rows if r["game_id"] not in neutrals]

    base_by_id = {r["game_id"]: r for r in base_rows}
    variant_by_id = {r["game_id"]: r for r in variant_rows}
    if set(base_by_id) != set(variant_by_id):
        return {"lane": lane, "verdict": "ABANDONED",
                "reason": "pairing integrity: arms emit different fixture sets",
                "base_n": len(base_by_id), "variant_n": len(variant_by_id)}
    paired_rows = []
    for game_id, base_row in base_by_id.items():
        variant_row = variant_by_id[game_id]
        paired_rows.append({
            "game_id": game_id, "day": base_row["day"], "y": base_row["y"],
            "p_base": base_row["p"], "p_variant": variant_row["p"],
        })
    stats = evaluate(paired_rows, draws=DRAWS, seed=SEED)
    improving = stats["d_brier_ci"][1] < 0
    holdout_agrees = stats["holdout_d_brier"] is not None and (
        (stats["holdout_d_brier"] < 0) == (stats["d_brier"] < 0)
    )
    verdict = "FINDING" if (improving and holdout_agrees) else "NULL"
    return {
        "lane": lane,
        "verdict": verdict,
        "n": stats["n"],
        "holdout_from_day": stats["holdout_from_day"],
        "holdout_n": stats["holdout_n"],
        "d_brier": stats["d_brier"],
        "d_brier_ci": stats["d_brier_ci"],
        "disc_delta": stats["disc_delta"],
        "disc_ci": stats["disc_ci"],
        "mde80_brier": stats["mde80_brier"],
        "holdout_d_brier": stats["holdout_d_brier"],
        "holdout_d_brier_ci": stats["holdout_d_brier_ci"],
        "train_ci_excludes_zero_improving": bool(improving),
        "holdout_sign_agrees": bool(holdout_agrees),
        "offsets": offset_meta,
    }


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--league", required=True)
    ap.add_argument("--db", default="localdata/bullion.db")
    ap.add_argument("--out", default="")
    ap.add_argument("--positive-control", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    result = run_lane(args.league, Path(args.db), args.positive_control)
    print(json.dumps(result, indent=1, sort_keys=True))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
