#!/usr/bin/env python3
"""Sweep ``fit_platt``'s ``prior_strength`` on the walk-forward finals population.

Why this exists
---------------
The calibration map that corrects each lane's probabilities is pulled toward
identity (a=1, b=0) by ``prior_strength``, a hand-set constant of 10.0 chosen
when a lane had ~90 live rows. With tens of thousands of seeded walk-forward
rows now available, that pull may be far too strong: four lanes carry holdout
calibration slopes above 1.1 (nhl 1.188, nfl 1.191, ncaa_m 1.117, ncaa_w 1.779),
which means their probabilities are compressed toward 50% — the model knows
more than it says, and the map is being held back from saying it.

This script answers one question: **does lowering ``prior_strength`` improve
out-of-sample Brier, and does it do so WITHOUT the fake win of flattening
predictions toward 50%?**

Method (fixed before any run — do not adjust after seeing output)
-----------------------------------------------------------------
* Population: ``provenance='walk_forward_seed'`` moneyline/full_game rows joined
  to final games, restricted to the lane's current ``source`` tag (stale rows
  from a superseded engine are counted and reported, never scored). Ties/pushes
  are dropped for every arm identically.
* Split: distinct SAST days, 80% train / 20% holdout (round-1 ``split_days``).
  The map is fitted on train only, then applied to holdout.
* Arms: ``prior_strength`` in {10.0 (anchor = production), 3.0, 1.0, 0.0}.
* Statistic: paired Brier difference per fixture, calibrated minus the anchor
  arm, with a fixture-clustered bootstrap (``--draws``, default 10k, seed
  20261214). MDE80 is a POST-HOC power figure derived from that bootstrap's own
  standard error, so it cannot be stated before the estimate and must not be read
  as a pre-registered threshold; the verdict rule is what is fixed in advance.
* Anti-flattening guard: mean ``|p - 0.5|`` of the arm's holdout probabilities
  must not fall below the anchor's. Expansion is the expected direction of a
  genuine gain here; flattening is the disqualifier.
* Residual compression: a second Platt fit on the arm's own holdout output.
  ``a_residual`` near 1.0 means the arm is well calibrated; above 1 means it is
  still too compressed, below 1 means it now overshoots.
* Verdict per arm: CANDIDATE iff the paired CI excludes 0 in the improving
  direction, the spread guard passes, and ``|a_residual - 1|`` beats the
  anchor's. Otherwise NULL (CI spans 0) or WORSE (CI excludes 0 upward).

Read-only: the warehouse is opened ``mode=ro``. Nothing is written except the
optional ``--out`` JSON. stdlib only, no network.

Usage
-----
    python3 scripts/prior_strength_sweep.py --db localdata/bullion.db \
        --out localdata/_backfill/prior_strength_sweep.json
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.calibration import fit_platt  # noqa: E402

from seed_calibration_trial import (  # noqa: E402
    DRAWS,
    LANES,
    MDE80_FACTOR,
    bootstrap,
    fixture_units,
    load_rows,
    score_rows,
)
from bullion.splits import split_days  # noqa: E402

SEED = 20261214
#: ``prior_strength`` grid. 10.0 is production (the anchor every delta is vs).
STRENGTHS: Tuple[float, ...] = (10.0, 3.0, 1.0, 0.0)


def split_rows(rows: Sequence[Dict[str, Any]], holdout_share: float = 0.20) -> Tuple[List, List]:
    """Chronological day split; never splits inside a day."""
    cutoff_index, _first = split_days(
        [(r["day"], r["p"], r["y"]) for r in rows], holdout_share=holdout_share
    )
    days = sorted({r["day"] for r in rows})
    holdout_days = set(days[cutoff_index:])
    train = [r for r in rows if r["day"] not in holdout_days]
    holdout = [r for r in rows if r["day"] in holdout_days]
    return train, holdout


def fit_map(train: Sequence[Dict[str, Any]], prior_strength: float) -> Tuple[float, float]:
    """Production Platt fit (per-fixture weights) at a given prior strength."""
    by_game = fixture_units(list(train))
    pairs = [(r["p"], r["y"]) for r in train]
    weights = [1.0 / len(by_game[r["game_id"]]) for r in train]
    return fit_platt(pairs, weights=weights, prior_strength=prior_strength)


def apply_map(rows: Sequence[Dict[str, Any]], a: float, b: float) -> Dict[str, float]:
    from bullion.calibration import logit, sigmoid

    return {r["forecast_id"]: sigmoid(a * logit(r["p"]) + b) for r in rows}


def brier_by_fixture(rows: Sequence[Dict[str, Any]], cal: Dict[str, float]) -> Dict[str, float]:
    by_game = fixture_units(list(rows))
    return {
        game_id: statistics.fmean(
            (cal[r["forecast_id"]] - r["y"]) ** 2 for r in members
        )
        for game_id, members in by_game.items()
        if members
    }


def residual_slope(rows: Sequence[Dict[str, Any]], cal: Dict[str, float]) -> float:
    """A second Platt slope on the arm's own output: 1.0 = well calibrated."""
    by_game = fixture_units(list(rows))
    pairs = [(cal[r["forecast_id"]], r["y"]) for r in rows]
    weights = [1.0 / len(by_game[r["game_id"]]) for r in rows]
    a, _b = fit_platt(pairs, weights=weights, prior_strength=0.0)
    return a


def spread(rows: Sequence[Dict[str, Any]], cal: Dict[str, float]) -> float:
    """Mean |p - 0.5|: the anti-flattening guard's measurement."""
    return statistics.fmean(abs(cal[r["forecast_id"]] - 0.5) for r in rows)


def sweep_lane(
    conn: sqlite3.Connection, lane: str, draws: int, seed: int = SEED
) -> Dict[str, Any]:
    """One lane's sweep.

    Seeds its OWN RNG rather than sharing one across lanes, so a lane's interval
    does not depend on which lanes ran before it. The gate in
    scripts/pace_feature_gate.py had the same defect and fixed it the same way.
    """
    rng = random.Random(seed)
    rows, stale = load_rows(conn, lane)
    scored = score_rows(rows, lane)
    if len(scored) < 200:
        return {"lane": lane, "status": "unmeasurable", "rows": len(scored), "stale": stale}
    train, holdout = split_rows(scored)
    if not train or not holdout:
        return {"lane": lane, "status": "unmeasurable", "rows": len(scored), "stale": stale}

    # Context: the slope of the UNCALIBRATED holdout probabilities. If this is
    # also > 1, the compression is real and the map is the tool that fixes it;
    # if the fitted arms leave a residual slope > 1 while this is ~1, the model
    # is fine and the map is the problem.
    raw_slope = fit_platt(
        [(r["p"], r["y"]) for r in holdout],
        weights=[1.0 / len(fixture_units(list(holdout))[r["game_id"]]) for r in holdout],
        prior_strength=0.0,
    )[0]

    arms: Dict[str, Any] = {}
    anchor_brier: Optional[Dict[str, float]] = None
    anchor_spread: Optional[float] = None
    for strength in STRENGTHS:
        a, b = fit_map(train, strength)
        cal = apply_map(holdout, a, b)
        brier = brier_by_fixture(holdout, cal)
        a_res = residual_slope(holdout, cal)
        sp = spread(holdout, cal)
        arms[f"{strength:g}"] = {
            "prior_strength": strength,
            "a_train": round(a, 6),
            "b_train": round(b, 6),
            "a_residual_holdout": round(a_res, 6),
            "spread": round(sp, 6),
            "brier_holdout": round(statistics.fmean(brier.values()), 6),
            "n_holdout_fixtures": len(brier),
        }
        if anchor_brier is None:
            anchor_brier, anchor_spread = brier, sp

    assert anchor_brier is not None and anchor_spread is not None
    for label, arm in arms.items():
        if arm["prior_strength"] == STRENGTHS[0]:
            arm.update({"delta_vs_anchor": 0.0, "ci": [0.0, 0.0], "mde80": 0.0,
                        "verdict": "ANCHOR (production)"})
            continue
        a, b = fit_map(train, arm["prior_strength"])
        cal = apply_map(holdout, a, b)
        diffs = [
            brier_by_fixture(holdout, cal)[game] - anchor_brier[game]
            for game in anchor_brier
        ]
        point, lo, hi, se = bootstrap(diffs, rng, draws)
        mde80 = MDE80_FACTOR * se
        guard_ok = arm["spread"] >= anchor_spread
        slope_ok = abs(arm["a_residual_holdout"] - 1.0) < abs(
            arms[f"{STRENGTHS[0]:g}"]["a_residual_holdout"] - 1.0
        )
        if hi < 0 and guard_ok and slope_ok:
            verdict = "CANDIDATE"
        elif hi < 0 and not guard_ok:
            verdict = "REJECTED (flattening)"
        elif hi < 0:
            verdict = "REJECTED (slope worse)"
        elif lo > 0:
            verdict = "WORSE"
        else:
            verdict = "NULL"
        arm.update({
            "delta_vs_anchor": round(point, 6),
            "ci": [round(lo, 6), round(hi, 6)],
            "mde80": round(mde80, 6),
            "verdict": verdict,
        })
    return {
        "lane": lane,
        "status": "measured",
        "rows": len(scored),
        "stale_source_excluded": stale,
        "a_raw_holdout": round(raw_slope, 6),
        "train_fixtures": len({r["game_id"] for r in train}),
        "holdout_fixtures": len({r["game_id"] for r in holdout}),
        "arms": arms,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(ROOT / "localdata" / "bullion.db"))
    ap.add_argument("--out", default=None, help="write the full JSON result here")
    ap.add_argument("--lanes", default=",".join(LANES))
    ap.add_argument("--draws", type=int, default=DRAWS)
    args = ap.parse_args(argv)

    db = Path(args.db)
    if not db.exists() or db.stat().st_size == 0:
        print(f"warehouse missing or empty: {db}", file=sys.stderr)
        return 2
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    lanes = [lane.strip() for lane in args.lanes.split(",") if lane.strip()]

    results = []
    for lane in lanes:
        try:
            results.append(sweep_lane(conn, lane, args.draws))
        except Exception as exc:  # one bad lane must not void the run
            results.append({"lane": lane, "status": f"error: {type(exc).__name__}: {exc}"})
    conn.close()

    payload = {"schema": "bullion.prior_strength_sweep", "seed": SEED, "results": results}
    for lane in results:
        if lane.get("status") != "measured":
            print(f"{lane['lane']:<8} {lane.get('status')}")
            continue
        print(
            f"\n{lane['lane']:<8} rows={lane['rows']} "
            f"train_fx={lane['train_fixtures']} holdout_fx={lane['holdout_fixtures']} "
            f"stale_excluded={lane['stale_source_excluded']} "
            f"raw_slope={lane['a_raw_holdout']:.4f}"
        )
        for label, arm in lane["arms"].items():
            print(
                f"  ps={label:<5} a={arm['a_train']:<8.4f} "
                f"a_res={arm['a_residual_holdout']:<8.4f} "
                f"spread={arm['spread']:.4f} brier={arm['brier_holdout']:.6f} "
                f"d={arm['delta_vs_anchor']:+.6f} ci=[{arm['ci'][0]:+.6f},{arm['ci'][1]:+.6f}] "
                f"mde80={arm['mde80']:.6f} -> {arm['verdict']}"
            )
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                                  encoding="utf-8")
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
