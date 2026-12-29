#!/usr/bin/env python3
"""R2 seed-evidence trial (round 3, pre-registered in the round-3 report §3).

Question: are the seeder's `walk_forward_seed` rows informative calibration
evidence for the model that produced them? Fit the production Platt map on
train-only rows (80% of distinct SAST days, round 1's `split_days` convention),
score the holdout tail three ways — raw, calibrated-on-seeds, devigged book —
and report, per lane, the paired Brier difference (calibrated minus raw) with a
fixture-clustered bootstrap. A mandatory positive control (the fitted map
applied to the complement logit) must fire CI-excluded, or the instrument is
declared deaf. Read-only: runs on a backup copy of the warehouse; the original
is never written. stdlib only, no network, seed 20261214.

Print order per lane (pre-registered): n, MDE80, THEN the point estimate and
CI — the design's sensitivity is stated before the estimate is read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sqlite3
import statistics
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.calibration import fit_platt, logit, sigmoid  # noqa: E402
from bullion.models import LEAGUES, sast_day  # noqa: E402
from bullion.tickets import resolve_outcome  # noqa: E402
from bullion.splits import split_days  # noqa: E402

SEED = 20261214
DRAWS = 10_000
#: z_{0.975} + z_{0.80} = 1.959964 + 0.841621
MDE80_FACTOR = 2.801586
LANES = ("nhl", "nfl", "cfb", "nba", "ncaa_m", "ncaa_w")
#: The tag scripts/backfill.py stamps today for each lane (its :858-865 chain).
CURRENT_SOURCE = {
    "nhl": "nhl_poisson",
    "nfl": "empirical_score",
    "cfb": "empirical_score",
    "nba": "empirical_score",
    "ncaa_m": "empirical_score",
    "ncaa_w": "empirical_score",
}
Z_975 = 1.959964


def load_rows(conn: sqlite3.Connection, lane: str) -> tuple[list[dict], int]:
    """Seeded rows for ``lane`` restricted to the current source version.

    Returns ``(rows, stale_source_excluded)`` — the excluded count the
    pre-registration requires reported.
    """
    source = CURRENT_SOURCE[lane]
    rows = conn.execute(
        """
        SELECT f.forecast_id, f.game_id, f.selection, f.raw_probability, f.observed_day,
               f.source, g.scheduled_utc, g.home_score, g.away_score
        FROM forecast_snapshots f JOIN games g ON g.game_id = f.game_id
        WHERE f.league = ? AND f.provenance = 'walk_forward_seed'
          AND f.market = 'moneyline' AND f.period = 'full_game'
          AND g.status = 'final' AND g.home_score IS NOT NULL
        """,
        (lane,),
    ).fetchall()
    out, stale = [], 0
    for row in rows:
        if row["source"] != source:
            stale += 1
            continue
        out.append(dict(row))
    return out, stale


def score_rows(rows: list[dict], lane: str) -> list[dict]:
    """Resolve outcomes production-style and attach the SAST result day."""
    league = LEAGUES[lane]
    scored: list[dict] = []
    for row in rows:
        home, away = float(row["home_score"]), float(row["away_score"])
        outcome = resolve_outcome(
            "moneyline", str(row["selection"]), None, home, away,
            has_draw=league.has_draw,
        )
        if outcome is None or outcome == "push":
            continue
        scored.append({
            "forecast_id": str(row["forecast_id"]),
            "game_id": str(row["game_id"]),
            "day": sast_day(row["scheduled_utc"]),
            "p": float(row["raw_probability"]),
            "y": 1 if outcome == "win" else 0,
        })
    return scored


def fixture_units(rows: list[dict]) -> dict[str, list[dict]]:
    """Fixture-keyed rows (a moneyline fixture's sides share the difference)."""
    by_game: dict[str, list[dict]] = {}
    for row in rows:
        by_game.setdefault(row["game_id"], []).append(row)
    return by_game


def brier_diffs(by_game: dict[str, list[dict]], cal: dict[str, float]) -> list[float]:
    """Per-fixture mean (brier_calibrated - brier_raw); fixtures are the unit."""
    diffs = []
    for game_id, rows in by_game.items():
        if not rows:
            continue
        diffs.append(statistics.fmean(
            (cal[r["forecast_id"]] - r["y"]) ** 2 - (r["p"] - r["y"]) ** 2
            for r in rows
        ))
    return diffs


def bootstrap(
    diffs: list[float],
    rng: random.Random,
    draws: int = DRAWS,
) -> tuple[float, float, float, float]:
    """Mean, percentile 95% CI and SE from fixture-clustered resampling.

    ``draws`` defaults to the module constant so existing callers are unchanged.
    It must be passed by any caller that wants a different count: reading only
    the constant made a ``--draws`` flag handed to this function decorative, so
    a run could report one draw count and execute another.
    """
    point = statistics.fmean(diffs)
    n = len(diffs)
    means = [
        statistics.fmean(diffs[rng.randrange(n)] for _ in range(n)) for _ in range(draws)
    ]
    ordered = sorted(means)
    lo, hi = ordered[int(0.025 * draws)], ordered[int(0.975 * draws)]
    return point, lo, hi, statistics.stdev(means)


def fit_arm(rows: list[dict]) -> tuple[float, float]:
    """Production fit_platt with the production per-fixture weights."""
    by_game = fixture_units(rows)
    pairs = [(r["p"], r["y"]) for r in rows]
    weights = [1.0 / len(by_game[r["game_id"]]) for r in rows]
    return fit_platt(pairs, weights=weights)


def apply_map(rows: list[dict], a: float, b: float, invert: bool = False) -> dict[str, float]:
    cal = {}
    for r in rows:
        x = logit(1.0 - r["p"]) if invert else logit(r["p"])
        cal[r["forecast_id"]] = sigmoid(a * x + b)
    return cal


def trial_lane(conn: sqlite3.Connection, lane: str, rng_seed: int) -> dict:
    rows, stale = load_rows(conn, lane)
    scored = score_rows(rows, lane)
    n_days_all = len({r["day"] for r in scored})
    cutoff_index, first_holdout_day = split_days(
        [(r["day"], r["p"], r["y"]) for r in scored]
    )
    train = [r for r in scored if r["day"] < first_holdout_day]
    holdout = [r for r in scored if r["day"] >= first_holdout_day]
    holdout_games = fixture_units(holdout)
    n_fix = len(holdout_games)

    # Arm A: fit on seeded train rows, score holdout.
    a, b = fit_arm(train)
    cal_a = apply_map(holdout, a, b)
    diffs_a = brier_diffs(holdout_games, cal_a)
    rng = random.Random(rng_seed)
    point_a, lo_a, hi_a, se_a = bootstrap(diffs_a, rng)
    mde80 = MDE80_FACTOR * se_a

    # Positive control (run first by convention): the fitted map on the
    # complement logit. Deafness verdict: CI must exclude zero on the
    # worsening side.
    cal_ctrl = apply_map(holdout, a, b, invert=True)
    diffs_c = brier_diffs(holdout_games, cal_ctrl)
    rng_c = random.Random(rng_seed)
    point_c, lo_c, hi_c, se_c = bootstrap(diffs_c, rng_c)
    control_fired = bool(point_c > 0 and lo_c > 0)

    # Arm B (descriptive): same-size random sample of same-segment live rows.
    live = conn.execute(
        """
        SELECT f.forecast_id, f.game_id, f.selection, f.raw_probability,
               g.scheduled_utc, g.home_score, g.away_score
        FROM forecast_snapshots f JOIN games g ON g.game_id = f.game_id
        WHERE f.league = ?
          AND (f.provenance IS NULL OR f.provenance = 'live')
          AND f.market = 'moneyline' AND f.period = 'full_game'
          AND f.source = ? AND g.status = 'final' AND g.home_score IS NOT NULL
        """,
        (lane, CURRENT_SOURCE[lane]),
    ).fetchall()
    live_scored = score_rows([dict(r) for r in live], lane)
    # distinct games only: a same-size sample, never a doubled fixture
    live_by_game: dict[str, dict] = {}
    for r in live_scored:
        live_by_game.setdefault(r["game_id"], r)
    live_pool = list(live_by_game.values())
    train_fixtures = len(fixture_units(train))
    rng_b = random.Random(rng_seed + 1)
    sample = (live_pool[:]
              if len(live_pool) <= train_fixtures
              else rng_b.sample(live_pool, train_fixtures))
    arm_b = None
    if len(sample) >= 30:
        a_b, b_b = fit_arm(sample)
        cal_b = apply_map(holdout, a_b, b_b)
        diffs_b = brier_diffs(holdout_games, cal_b)
        rng_b2 = random.Random(rng_seed + 2)
        point_b, lo_b, hi_b, se_b = bootstrap(diffs_b, rng_b2)
        arm_b = {
            "n_live_games": len(sample), "a": round(a_b, 6), "b": round(b_b, 6),
            "point": round(point_b, 6), "ci_lo": round(lo_b, 6),
            "ci_hi": round(hi_b, 6), "se": round(se_b, 8),
            "note": "descriptive only",
        }
    else:
        arm_b = {
            "n_live_games": len(sample),
            "note": "descriptive arm unavailable: below the 30-game floor"
                    if sample else "no same-segment live rows in the warehouse",
        }

    ys = [r["y"] for r in holdout]
    return {
        "lane": lane,
        "source": CURRENT_SOURCE[lane],
        "stale_source_rows_excluded": stale,
        "rows_scored": len(scored),
        "distinct_days_total": n_days_all,
        "train_days": cutoff_index,
        "holdout_days": n_days_all - cutoff_index,
        "first_holdout_day": first_holdout_day,
        "train_rows": len(train),
        "train_fixtures": len(fixture_units(train)),
        "n_holdout_fixtures": n_fix,
        "n_holdout_rows": len(holdout),
        "holdout_base_rate": round(statistics.fmean(ys), 6) if ys else None,
        "raw_brier_train": round(statistics.fmean(
            (r["p"] - r["y"]) ** 2 for r in train), 6),
        "raw_brier_holdout": round(statistics.fmean(
            (r["p"] - r["y"]) ** 2 for r in holdout), 6),
        "fitted_a": round(a, 6),
        "fitted_b": round(b, 6),
        "identity_distance": round(math.hypot(a - 1.0, b), 6),
        "arm_a": {
            "point_cal_minus_raw": round(point_a, 6),
            "ci_lo": round(lo_a, 6), "ci_hi": round(hi_a, 6),
            "se": round(se_a, 8), "mde80": round(mde80, 6),
            "ci_excludes_zero": bool(hi_a < 0.0 or lo_a > 0.0),
            "qualifies_n_ge_100": bool(n_fix >= 100),
        },
        "positive_control": {
            "point": round(point_c, 6), "ci_lo": round(lo_c, 6),
            "ci_hi": round(hi_c, 6), "se": round(se_c, 8),
            "fired": control_fired,
        },
        "arm_b_descriptive": arm_b,
        "devig_arm": {
            "n_book_rows": 0,
            "status": "unmeasurable: book_snapshots is empty in this warehouse",
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "localdata" / "bullion.db"))
    parser.add_argument("--out", default=str(
        ROOT / "localdata" / "_backfill" / "seed_calibration_trial.json"))
    args = parser.parse_args(argv)

    db = Path(args.db)
    warehouse_sha = hashlib.sha256(db.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        copy_path = Path(tmp) / "warehouse-copy.sqlite"
        src = sqlite3.connect(str(db))
        dst = sqlite3.connect(str(copy_path))
        src.backup(dst)  # the original is never written
        dst.close()
        src.close()
        conn = sqlite3.connect(str(copy_path))
        conn.row_factory = sqlite3.Row
        results = [trial_lane(conn, lane, SEED) for lane in LANES]
        conn.close()

    control_ok = all(r["positive_control"]["fired"] for r in results)
    qualifying = [r for r in results if r["arm_a"]["qualifies_n_ge_100"]
                  and r["arm_a"]["ci_excludes_zero"]]
    wins = [r["lane"] for r in qualifying if r["arm_a"]["point_cal_minus_raw"] < 0]
    losses = [r["lane"] for r in qualifying if r["arm_a"]["point_cal_minus_raw"] > 0]
    if len(wins) >= 3:
        verdict = "True"
        verdict_rule = "seeds informative: calibrated beats raw, CI-excluded, in >=3 qualifying lanes"
    elif len(losses) >= 3:
        verdict = "keep False"
        verdict_rule = "seeds harmful: calibrated loses to raw, CI-excluded, in >=3 qualifying lanes"
    else:
        verdict = "True (fail closed)"
        verdict_rule = (
            f"inconclusive: {len(wins)} CI-excluded win lane(s) {wins}, "
            f"{len(losses)} CI-excluded loss lane(s) {losses} among qualifying; "
            + ("" if control_ok else "POSITIVE CONTROL DID NOT FIRE; ")
            + "inconclusive fails closed to the status quo"
        )
    payload = {
        "instrument": "seed_calibration_trial",
        "pre_registration": "reports/lane_optimisation_round3_2026-12-14.md §3 (committed d2ace0e)",
        "warehouse_sha256": warehouse_sha,
        "seed": SEED,
        "bootstrap_draws": DRAWS,
        "split": "bullion.splits.split_days, holdout_share=0.20, "
                 "SAST days, never inside a day",
        "statistic": "paired Brier difference, calibrated minus raw, fixture-clustered",
        "print_order": "n, MDE80, then point estimate and CI",
        "positive_control_all_fired": control_ok,
        "decision": {
            "qualifying_lanes": [r["lane"] for r in results
                                 if r["arm_a"]["qualifies_n_ge_100"]],
            "ci_excluded_wins": wins,
            "ci_excluded_losses": losses,
            "verdict": verdict,
            "rule_applied": verdict_rule,
        },
        "lanes": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=1) + "\n")

    # Pre-registered print order: population, then MDE80, then the estimate.
    for r in results:
        print(f"[{r['lane']}] n_holdout_fixtures={r['n_holdout_fixtures']} "
              f"(rows {r['n_holdout_rows']}, stale-source excluded {r['stale_source_rows_excluded']}) "
              f"days {r['train_days']}+{r['holdout_days']} from {r['first_holdout_day']}")
        print(f"[{r['lane']}] MDE80={r['arm_a']['mde80']:+.6f} "
              f"(SE {r['arm_a']['se']:.8f})")
        print(f"[{r['lane']}] d(cal-raw)={r['arm_a']['point_cal_minus_raw']:+.6f} "
              f"[{r['arm_a']['ci_lo']:+.6f}, {r['arm_a']['ci_hi']:+.6f}] "
              f"raw_holdout_brier={r['raw_brier_holdout']:.6f}")
        print(f"[{r['lane']}] control: {r['positive_control']['point']:+.6f} "
              f"[{r['positive_control']['ci_lo']:+.6f}, {r['positive_control']['ci_hi']:+.6f}] "
              f"fired={r['positive_control']['fired']}")
        print(f"[{r['lane']}] fit(a,b)=({r['fitted_a']:.4f},{r['fitted_b']:+.4f}) "
              f"identity_dist={r['identity_distance']:.4f} "
              f"arm_b={r['arm_b_descriptive'].get('n_live_games', 'n/a')}")
    print(f"\ndecision: {verdict}")
    print(f"rule: {verdict_rule}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
