#!/usr/bin/env python3
"""Pre-registered discrimination gate for the box-score pace tilt.

Why this exists
---------------
``src/bullion/basketball_features.py`` and ``football_features.py`` implement a
margin tilt from stored box scores (offensive rating and possessions), and
``engines/basketball.py`` applies it for ``ncaa_m`` only. Both modules are
pre-registered and both are OFF in production: ``runner.box_features`` defaults
False, because the gate that was supposed to decide whether the feature survives
-- a seeded paired bootstrap over the same fixtures -- was retired on 2026-12-08
with the other one-off measurement scripts. This rebuilds that gate from
committed receipts, on the existing harness.

Method (fixed before any run -- do not adjust after seeing output)
-----------------------------------------------------------------
* Population: ``provenance='walk_forward_seed'`` moneyline/full_game rows joined
  to final games, restricted to the lane's current ``source`` tag (stale rows
  counted and reported, never scored) -- ``seed_calibration_trial.load_rows`` and
  ``score_rows``, unchanged.
* Arms: anchor = the stored raw probability (production, no tilt); tilt = the
  same probability with the pre-registered margin tilt applied.
* Tilt: ``margin += ((pp100_home - pp100_away) / 100) * (poss_home + poss_away) / 2``
  -- dimensionally honest, no fitted constant. Priors are each team's means over
  strictly earlier games carrying a stored box, ``MIN_PRIOR_GAMES = 3``; a cold
  prior returns ``None`` and the fixture is excluded from BOTH arms, because a
  paired test needs the same fixtures on both sides.
* Probability conversion: the engine prices ``prob_home = 1 - Phi(-margin/sigma)``,
  so the stored probability inverts exactly to ``margin/sigma = Phi^-1(p)`` on the
  home side and ``-Phi^-1(p)`` on the away side. Adding the tilt on the margin axis
  and converting back is then exact for that fixture's sigma.
* ``sigma`` is ``SIGMA_PRIORS[lane][0]``, the engine's own lane constant -- no new
  fitted parameter. The engine fits sigma per refit window and the fitted value
  runs WIDER than the prior (nba measured 14.26 against a prior of 11.5, +24%).
* THE VERDICT IS **NOT** SIGMA-ROBUST. This gate originally claimed otherwise,
  reasoning that a narrower sigma scales the tilt and its standard error
  together. That first-order argument only holds while tilt/sigma is small.
  MEASURED ON THE COMMITTED NOISE FIXTURE (``test_pace_feature_gate.py``, 200
  fixtures; offensive rating sd ~7, possessions ~68 so tilt sd ~6.7 margin
  points, outcome margin sd ~10, model sigma 13): delta +0.05807 / z +3.36 at
  sigma=8, +0.03194 / +2.68 at 12.5, +0.01659 / +2.14 at 20. Sigma moves the
  result materially. On a larger warehouse (480 fixtures) the same sweep took
  the noise arm from WORSE at sigma=8 (z +2.24) to NULL at sigma=12.5 (z +1.12)
  and z +0.23 at sigma=20 -- there the verdict flipped. The production lane
  prior is 12.5 and the engine's fitted sigma is wider, so the gate runs on the
  side of that boundary where the verdict is weaker. An earlier claim of "z
  moves at most 0.4" was an artifact of a synthetic whose tilt was small
  relative to sigma, and is withdrawn. ``test_sigma_moves_the_result_materially``
  pins the delta and z movement; the flip on the larger warehouse is recorded
  here because it is not pinned.
* Consequently ``delta`` is NOT a lower bound on the effect's sign either: at
  narrow sigma the amplified tilt can push probabilities past the outcome and
  degrade Brier for a correctly-signed tilt. The conservative direction is the
  only reliable one -- sigma mismatch biases toward WORSE/NULL, never toward a
  false CANDIDATE -- so a CANDIDATE survives sigma uncertainty while a NULL or
  WORSE does not license retiring the feature. Run the real gate at the fitted
  sigma as well as the prior -- ``--sigma`` overrides the lane prior, so both
  runs are one command apart -- before acting on a non-CANDIDATE verdict.
* Statistic: paired per-fixture Brier difference (tilt - anchor), fixture-clustered
  bootstrap, ``--draws`` resamples (default ``DRAWS``), seed 20261214.
* MDE80 is reported as a POST-HOC power figure, not a pre-registered threshold.
  It is derived from the same bootstrap's standard error, so it cannot be stated
  before the estimate and must not be read as one. What IS fixed before the run
  is the verdict rule above: CANDIDATE requires the paired CI to exclude zero in
  the improving direction, and that rule does not move once the numbers are seen.
* Anti-flattening guard: mean ``|p - 0.5|`` of the tilt arm must not fall below the
  anchor's. A tilt that wins by compressing predictions toward 50% is disqualified.
* Verdict per lane: CANDIDATE iff the paired CI excludes 0 in the improving
  direction and the spread guard passes; REJECTED (flattening) if the CI excludes
  0 but the guard fails; WORSE if the CI excludes 0 upward; NULL otherwise.
* Production scope: the engine applies the tilt for ``ncaa_m`` only, so that lane
  carries the verdict. Other basketball lanes are measured as context -- they are
  inert in production by the engine's own guard.
* MARKET COVERAGE, the limit that matters most: the tilt is added to
  ``expected_margin``, which feeds the moneyline at full strength and the spread
  at 0.20x after the 80% market anchor, but ``expected_total`` is never touched.
  This gate measures moneyline, where the tilt is strongest. Against that, the
  committed ncaa_m card exposure is 51 total / 17 spread / 16 moneyline legs --
  61% of it is a market the tilt cannot move at all. So a CANDIDATE here says the
  FEATURE has signal; it does not say the card would earn it. Do not read this
  gate as a green light for ``box_features`` without checking the total market
  separately, which this gate does not do.
* BOX AVAILABILITY LOOKAHEAD. Boxes are fetched in a separate, later backfill
  pass (``backfill.py`` selects ``WHERE box_json IS NULL``), and ``games``
  carries no box timestamp. This gate reconstructs priors under the SCORE
  availability cutoff (``RESULT_AVAILABLE_AFTER_HOURS``), so it can use a box
  that production would not yet have had at freeze. The direction is optimistic
  -- better priors than a live tick could have had -- and it is not quantifiable
  from the warehouse, so it is stated rather than corrected.

Read-only: the warehouse is opened ``mode=ro``. Nothing is written except the
optional ``--out`` JSON. stdlib only, no network.

Usage
-----
    python3 scripts/pace_feature_gate.py --db localdata/bullion.db \
        --out localdata/_backfill/pace_feature_gate.json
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

from bullion import basketball_features  # noqa: E402
from bullion.engines import normal_cdf, normal_ppf  # noqa: E402
from bullion.engines.basketball import SIGMA_PRIORS  # noqa: E402
from bullion.models import to_utc_z, utc_minus_hours  # noqa: E402
from bullion.store import RESULT_AVAILABLE_AFTER_HOURS  # noqa: E402

from seed_calibration_trial import (  # noqa: E402
    DRAWS,
    MDE80_FACTOR,
    fixture_units,
    load_rows,
    score_rows,
)


def _bootstrap(
    diffs: Sequence[float], rng: random.Random, draws: int
) -> Tuple[float, float, float, float]:
    """Same fixture-clustered bootstrap as ``seed_calibration_trial.bootstrap``,
    parameterized so ``--draws`` binds.

    That helper reads the module constant ``DRAWS`` and takes no count, so a
    ``--draws`` flag passed to it is decorative -- which is how this gate shipped
    its first validation run at 10,000 draws while reporting 2,000.
    """
    point = statistics.fmean(diffs)
    n = len(diffs)
    means = [statistics.fmean(diffs[rng.randrange(n)] for _ in range(n)) for _ in range(draws)]
    ordered = sorted(means)
    lo = ordered[int(0.025 * draws)]
    hi = ordered[int(0.975 * draws)]
    return point, lo, hi, statistics.stdev(means)

SEED = 20261214
#: Basketball lanes the tilt can price. The engine's own guard admits only
#: ``ncaa_m``, so that lane carries the verdict and the rest are context.
LANES = ("ncaa_m", "ncaa_w", "nba")
PRODUCTION_LANE = "ncaa_m"


# ---------------------------------------------------------------------------
# The tilt, computed the way the runner computes it
# ---------------------------------------------------------------------------


def _fixture_row(conn: sqlite3.Connection, game_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT game_id, scheduled_utc, home_team_id, away_team_id "
        "FROM games WHERE game_id=?",
        (game_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def _prior_rows(
    conn: sqlite3.Connection, league: str, team_id: str, before_utc: str, available_utc: str
) -> List[Dict[str, Any]]:
    """One team's settled finals under both walk-forward cut-offs.

    Mirrors ``Store.team_finals``: ``scheduled_utc < before_utc`` is the strict
    walk-forward rule (a fixture's prior never includes a game at the same
    instant) and ``scheduled_utc <= available_utc`` is the same result-availability
    delay, so a box-feature prior can never know a result the ratings fit could
    not have known at the same instant.
    """
    rows = conn.execute(
        """
        SELECT game_id, scheduled_utc, home_team_id, away_team_id
        FROM games
        WHERE league=? AND status='final' AND home_score IS NOT NULL
          AND scheduled_utc <= ? AND scheduled_utc < ?
          AND (home_team_id=? OR away_team_id=?)
        ORDER BY scheduled_utc
        """,
        (league, available_utc, before_utc, team_id, team_id),
    ).fetchall()
    return [dict(row) for row in rows]


def _box(conn: sqlite3.Connection, game_id: str, cache: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if game_id not in cache:
        row = conn.execute(
            "SELECT box_json FROM games WHERE game_id=?", (game_id,)
        ).fetchone()
        payload: Optional[Dict[str, Any]] = None
        if row is not None and row["box_json"]:
            try:
                loaded = json.loads(row["box_json"])
            except (TypeError, ValueError):
                loaded = None
            if isinstance(loaded, dict):
                payload = loaded
        cache[game_id] = payload
    return cache[game_id]


def tilt_inputs(
    conn: sqlite3.Connection,
    league: str,
    fixture: Dict[str, Any],
    box_cache: Dict[str, Any],
) -> Optional[Dict[str, float]]:
    """The two prior pairs the pre-registered margin tilt consumes, or ``None``.

    Same reduction the runner performs: every team's strictly-earlier stored
    boxes feed ``walk_forward_priors``, and the fixture itself is appended
    feature-less so the reducer computes priors under its own (game_id, team_id)
    keys. ``None`` means a cold prior, and the fixture is then inert.
    """
    available_utc = utc_minus_hours(fixture["scheduled_utc"], RESULT_AVAILABLE_AFTER_HOURS)
    rows: List[basketball_features.TeamGameFeatures] = []
    for team_id in (fixture["home_team_id"], fixture["away_team_id"]):
        for prior in _prior_rows(
            conn, league, team_id, fixture["scheduled_utc"], available_utc
        ):
            home_row, away_row = basketball_features.game_features_from_payload(
                prior["game_id"],
                to_utc_z(prior["scheduled_utc"]),
                _box(conn, prior["game_id"], box_cache),
                home_team_id=prior["home_team_id"],
                away_team_id=prior["away_team_id"],
            )
            for row in (home_row, away_row):
                if row is not None:
                    rows.append(row)
    for side, team_id, opponent_id in (
        ("home", fixture["home_team_id"], fixture["away_team_id"]),
        ("away", fixture["away_team_id"], fixture["home_team_id"]),
    ):
        rows.append(
            basketball_features.TeamGameFeatures(
                game_id=fixture["game_id"],
                team_id=team_id,
                opponent_team_id=opponent_id,
                scheduled_utc=to_utc_z(fixture["scheduled_utc"]),
                side=side,
                possessions=None,
                points_per_100_possessions=None,
            )
        )
    priors = basketball_features.walk_forward_priors(rows)
    return basketball_features.margin_tilt_inputs(
        priors, fixture["game_id"], fixture["home_team_id"], fixture["away_team_id"]
    )


def margin_tilt(bundle: Dict[str, float]) -> float:
    """The pre-registered tilt in margin points. No fitted constant."""
    return (
        (bundle["home_points_per_100_possessions"] - bundle["away_points_per_100_possessions"])
        / 100.0
    ) * ((bundle["home_possessions"] + bundle["away_possessions"]) / 2.0)


def tilted_probability(p: float, selection: str, tilt: float, sigma: float) -> float:
    """Apply a margin tilt to a stored moneyline probability.

    The engine prices ``prob_home = 1 - Phi(-margin/sigma)``, so the stored
    probability inverts exactly to ``margin/sigma = Phi^-1(p)`` on the home side
    and ``-Phi^-1(p)`` on the away side. Adding the tilt on the margin axis and
    converting back is exact for that fixture's sigma, and reduces to the identity
    when the tilt is zero.
    """
    z = normal_ppf(p)
    if selection == "home":
        return 1.0 - normal_cdf(-z - tilt / sigma)
    return normal_cdf(z - tilt / sigma)


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------


def brier_by_fixture(
    scored: Sequence[Dict[str, Any]], probs: Dict[str, float]
) -> Dict[str, float]:
    by_game = fixture_units(list(scored))
    return {
        game_id: statistics.fmean((probs[r["forecast_id"]] - r["y"]) ** 2 for r in members)
        for game_id, members in by_game.items()
        if members
    }


def spread(scored: Sequence[Dict[str, Any]], probs: Dict[str, float]) -> float:
    """Mean ``|p - 0.5|``: the anti-flattening guard's measurement."""
    return statistics.fmean(abs(probs[r["forecast_id"]] - 0.5) for r in scored)


def gate_lane(
    conn: sqlite3.Connection,
    lane: str,
    draws: int,
    seed: int = SEED,
    sigma: Optional[float] = None,
) -> Dict[str, Any]:
    """One lane's gate.

    Seeds its OWN RNG rather than sharing one across lanes. ``seed_calibration_
    trial.trial_lane`` seeds per lane, and sharing one stream here made the
    pre-registered verdict depend on the ``--lanes`` argument: the same
    warehouse and the same seed give ncaa_m CI [-0.072230, -0.040037] when it
    runs first and [-0.072499, -0.039658] when another lane runs before it.
    """
    rng = random.Random(seed)
    rows, stale = load_rows(conn, lane)
    scored = score_rows(rows, lane)
    if len(scored) < 200:
        return {
            "lane": lane,
            "status": "unmeasurable",
            "rows": len(scored),
            "stale_source_excluded": stale,
        }

    by_id = {str(row["forecast_id"]): row for row in rows}
    for row in scored:
        row["selection"] = str(by_id[row["forecast_id"]]["selection"])

    # ``tilted_probability`` treats anything that is not "home" as away, so a
    # non-basketball selection fed through ``--lanes`` would be silently inverted
    # rather than rejected. Basketball moneyline is home/away only; refuse
    # anything else instead of producing confident nonsense.
    bad = sorted({row["selection"] for row in scored} - {"home", "away"})
    if bad:
        return {
            "lane": lane,
            "status": f"unsupported selections {bad}; this gate is basketball moneyline only",
            "rows": len(scored),
            "stale_source_excluded": stale,
        }

    # ``sigma`` overrides the lane prior so the gate can be run at the engine's
    # FITTED sigma as well, which the docstring requires before acting on a
    # non-CANDIDATE verdict. Without this flag that instruction is unexecutable.
    lane_sigma = sigma if sigma is not None else SIGMA_PRIORS[lane][0]
    box_cache: Dict[str, Any] = {}

    tilt_probs: Dict[str, float] = {}
    cold = 0
    for row in scored:
        fixture = _fixture_row(conn, row["game_id"])
        bundle = (
            tilt_inputs(conn, lane, fixture, box_cache) if fixture is not None else None
        )
        if bundle is None:
            cold += 1
            continue
        tilt = margin_tilt(bundle)
        tilt_probs[row["forecast_id"]] = tilted_probability(
            row["p"], row["selection"], tilt, lane_sigma
        )

    # A paired test needs the same fixtures on both sides, so the anchor arm is
    # restricted to the fixtures the tilt could price.
    paired = [row for row in scored if row["forecast_id"] in tilt_probs]
    if len(paired) < 200:
        return {
            "lane": lane,
            "status": "unmeasurable",
            "rows": len(scored),
            "paired_rows": len(paired),
            "cold_priors": cold,
            "stale_source_excluded": stale,
        }

    anchor_probs = {row["forecast_id"]: row["p"] for row in paired}
    anchor_brier = brier_by_fixture(paired, anchor_probs)
    tilt_brier = brier_by_fixture(paired, tilt_probs)
    common = [game for game in anchor_brier if game in tilt_brier]
    diffs = [tilt_brier[game] - anchor_brier[game] for game in common]

    point, lo, hi, se = _bootstrap(diffs, rng, draws)
    mde80 = MDE80_FACTOR * se
    anchor_spread = spread(paired, anchor_probs)
    tilt_spread = spread(paired, tilt_probs)
    guard_ok = tilt_spread >= anchor_spread

    if hi < 0 and guard_ok:
        verdict = (
            "CANDIDATE (survives sigma mismatch, which only biases toward NULL/WORSE; "
            "total market untouched -- see MARKET COVERAGE)"
        )
    elif hi < 0 and not guard_ok:
        verdict = "REJECTED (flattening)"
    elif lo > 0:
        verdict = "WORSE"
    else:
        verdict = "NULL"

    return {
        "lane": lane,
        "status": "measured",
        "production_arm": lane == PRODUCTION_LANE,
        "rows": len(scored),
        "paired_rows": len(paired),
        "paired_fixtures": len(common),
        "cold_priors": cold,
        "stale_source_excluded": stale,
        "sigma": lane_sigma,
        "sigma_override": sigma is not None,
        # A degenerate population (every fixture a home win, say) produces a
        # confident verdict on garbage. Report the base rate so the first real
        # run cannot look normal when it is not.
        "outcome_base_rate": round(statistics.fmean(row["y"] for row in paired), 6),
        "outcome_counts": {
            "win": sum(1 for row in paired if row["y"] == 1),
            "loss": sum(1 for row in paired if row["y"] == 0),
        },
        "anchor_brier": round(statistics.fmean(anchor_brier.values()), 6),
        "tilt_brier": round(statistics.fmean(tilt_brier.values()), 6),
        "anchor_spread": round(anchor_spread, 6),
        "tilt_spread": round(tilt_spread, 6),
        "delta": round(point, 6),
        "ci": [round(lo, 6), round(hi, 6)],
        "mde80": round(mde80, 6),
        "guard_ok": guard_ok,
        "verdict": verdict,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(ROOT / "localdata" / "bullion.db"))
    ap.add_argument("--out", default=None, help="write the full JSON result here")
    ap.add_argument("--lanes", default=",".join(LANES))
    ap.add_argument("--draws", type=int, default=DRAWS)
    ap.add_argument(
        "--sigma",
        type=float,
        default=None,
        help=(
            "override the margin sigma for every lane; run the gate at the "
            "engine's fitted sigma as well as the lane prior before acting on a "
            "non-CANDIDATE verdict. Applies to EVERY lane in the run, so a "
            "multi-lane fitted-sigma run mixes lane priors"
        ),
    )
    args = ap.parse_args(argv)

    db = Path(args.db)
    if not db.exists() or db.stat().st_size == 0:
        print(f"warehouse missing or empty: {db}", file=sys.stderr)
        return 2
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    if args.sigma is not None and args.sigma <= 0:
        print(
            f"  --sigma must be positive, got {args.sigma}: sigma divides the tilt, "
            "so a negative value inverts the verdict and zero divides by it",
            file=sys.stderr,
        )
        return 2
    lanes = [lane.strip() for lane in args.lanes.split(",") if lane.strip()]

    results = []
    for lane in lanes:
        try:
            results.append(gate_lane(conn, lane, args.draws, sigma=args.sigma))
        except Exception as exc:  # one bad lane must not void the run
            results.append({"lane": lane, "status": f"error: {type(exc).__name__}: {exc}"})
    conn.close()

    payload = {
        "schema": "bullion.pace_feature_gate",
        "seed": SEED,
        "draws": args.draws,
        "production_lane": PRODUCTION_LANE,
        "results": results,
    }
    for lane in results:
        if lane.get("status") != "measured":
            print(f"{lane['lane']:<8} {lane.get('status')} rows={lane.get('rows')}")
            continue
        mark = " *production*" if lane["production_arm"] else ""
        print(
            f"\n{lane['lane']:<8} rows={lane['rows']} paired={lane['paired_rows']} "
            f"fx={lane['paired_fixtures']} cold={lane['cold_priors']} "
            f"stale={lane['stale_source_excluded']} sigma={lane['sigma']}{mark}\n"
            f"  outcome base rate={lane['outcome_base_rate']:.4f} "
            f"({lane['outcome_counts']['win']}W-{lane['outcome_counts']['loss']}L)"
        )
        print(
            f"  anchor brier={lane['anchor_brier']:.6f} spread={lane['anchor_spread']:.4f}  "
            f"tilt brier={lane['tilt_brier']:.6f} spread={lane['tilt_spread']:.4f}"
        )
        print(
            f"  d={lane['delta']:+.6f} ci=[{lane['ci'][0]:+.6f},{lane['ci'][1]:+.6f}] "
            f"mde80={lane['mde80']:.6f} guard={'ok' if lane['guard_ok'] else 'FAIL'} "
            f"-> {lane['verdict']}"
        )
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
