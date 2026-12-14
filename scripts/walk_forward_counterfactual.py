#!/usr/bin/env python3
"""PRE-REGISTERED walk-forward counterfactual: re-price a lane's whole seeded
history under one engine-constant variant, paired per fixture.

This is the Phase-2/3 instrument for the hand-set constants the backfill can
actually reach (no historical prices exist, so spread/total ladders are out of
scope here — moneyline only, exactly like the seeder). For a lane's every
stored final it runs the production moneyline replay TWICE under ONE fixed
protocol — base (the engine constants as shipped) and variant (one constant
overridden on the command line) — mirroring ``seed_walk_forward_ml``'s loop
line for line: same strictly-prior-day results firewall, same basketball refit
cadence and frozen sigmas, same fatigue indexes, same ``MIN_SEED_HISTORY``
floor. Both passes share the loop, so the pair is a pure constant effect.

PRE-REGISTERED, before any variant run (2026-12-14, written here first):

* Population: every stored final of the lane whose matchday had at least
  ``MIN_SEED_HISTORY = 15`` strictly-prior finals. No price, no book, no
  provider input — the moneyline replay the seeder persists. Home-anchor rows
  only (one row per fixture; away side is the complement).
* Statistic (primary): paired delta in Brier score, ``mean((p_variant - y)^2 -
  (p_base - y)^2)``; negative = improvement. Paired bootstrap: resample
  FIXTURE KEYS with replacement, 10,000 draws, seed 20261214 — the SAME
  resampled multiset drives both sides in every draw.
* Decision rule (locked): adopt the variant only if the 95% percentile CI on
  the Brier delta excludes zero on the improvement side AND the holdout delta
  — holdout = the last 20% of the lane's distinct observed days, split by the
  ``walk_forward_ml_audit.split_days`` convention — has the same sign. A CI
  spanning zero is a NULL, never "promising"; nothing is re-fit after seeing
  outcomes.
* Secondary (reported, cannot overrule): paired discrimination delta
  (``disc = mean p|win - mean p|loss``) with its own CI and verdict.
* Power: the bootstrap delta sd is the realised standard error; the minimum
  detectable effect at 80% power is 2.80 x se, printed beside the verdict.
  ``--power-only`` prints n, se and MDE without issuing a verdict.

Overrides (one per run, parsed from ``--override key=value``):
``ot_home_win_share`` (nhl), ``prior_weight`` (lane's engine PRIOR_WEIGHTS
entry, or nhl.PRIOR_WEIGHT), ``max_home_margin_edge`` (float, or ``none`` for
the historical 1.35 rate clamp). Basketball sigma-prior binding is reported
from the base pass (fixtures scored in windows with <20 prior rows, where
``SIGMA_PRIORS`` actually binds) so the sigma priors can be judged as a NULL
candidate on evidence instead of intuition.

Needs the warehouse, NO ESPN network, writes nothing unless ``--out`` is given.

Usage::

    python3 scripts/walk_forward_counterfactual.py --league nhl \
        --override ot_home_win_share=0.5248 --db localdata/bullion.db
    python3 scripts/walk_forward_counterfactual.py --league cfb \
        --override prior_weight=4.0 --power-only
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.engines import Result  # noqa: E402
from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.engines import football as football_engine  # noqa: E402
from bullion.engines import nhl as nhl_engine  # noqa: E402
from bullion.models import LEAGUES, to_utc_z  # noqa: E402

from backfill import (  # noqa: E402
    BASKETBALL_SEED_LANES,
    MIN_SEED_HISTORY,
    _score_matchday_moneyline,
)
from discrimination_delta import paired_bootstrap  # noqa: E402
from walk_forward_ml_audit import split_days  # noqa: E402

#: Locked before any run (printed with every verdict).
DRAWS = 10000
SEED = 20261214

#: CLI keys vs the engine attribute each one actually overrides. The mapping is
#: explicit so an override that names no real constant fails loudly instead of
#: setting a dead attribute nothing reads (the silent no-op this bug once was).
_ATTRIBUTE_BY_KEY = {
    "ot_home_win_share": "OT_HOME_WIN_SHARE",
    "max_home_margin_edge": "MAX_HOME_MARGIN_EDGE",
}


def _lane_engine(lane: str):
    if lane in BASKETBALL_SEED_LANES:
        return basketball_engine
    if lane == "nhl":
        return nhl_engine
    return football_engine


class _Overrides:
    """One engine-constant override, applied to the engine module and restored.

    ``prior_weight`` writes the lane's entry in the engine's ``PRIOR_WEIGHTS``
    dict (inserting it if the lane has no entry); ``max_home_margin_edge`` and
    ``ot_home_win_share`` are plain module attributes. Restored in ``finally``
    so one failed run cannot leak a variant into the next.
    """

    def __init__(self, lane: str, spec: Optional[str]):
        self.engine = _lane_engine(lane)
        self.lane = lane
        self.spec = spec
        self.kind: Optional[str] = None
        self.value: Any = None
        self._original: Any = None
        if not spec:
            return
        key, _, raw = spec.partition("=")
        if key not in {"ot_home_win_share", "prior_weight", "max_home_margin_edge"}:
            raise ValueError(f"unknown override key {key!r}")
        self.kind = key
        self.attribute = _ATTRIBUTE_BY_KEY.get(key)
        if key == "max_home_margin_edge" and raw.strip().lower() == "none":
            self.value = None
        else:
            self.value = float(raw)
            if key == "ot_home_win_share" and not 0.0 <= self.value <= 1.0:
                raise ValueError("ot_home_win_share must be within [0, 1]")
        if self.kind not in (None, "prior_weight") and not hasattr(
            self.engine, self.attribute
        ):
            raise ValueError(
                f"engine {self.engine.__name__!r} has no attribute {self.attribute!r}"
            )

    def __enter__(self) -> "_Overrides":
        if self.kind == "prior_weight":
            weights = getattr(self.engine, "PRIOR_WEIGHTS", None)
            if weights is None:  # nhl keeps a module-level scalar instead
                self._original = ("attr", "PRIOR_WEIGHT", getattr(self.engine, "PRIOR_WEIGHT"))
                setattr(self.engine, "PRIOR_WEIGHT", self.value)
            else:
                self._original = ("entry", None, weights.get(self.lane))
                weights[self.lane] = self.value
        elif self.kind is not None:
            self._original = ("attr", self.attribute, getattr(self.engine, self.attribute, None))
            setattr(self.engine, self.attribute, self.value)
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._original is None:
            return
        where, attribute, value = self._original
        if where == "entry":
            weights = self.engine.PRIOR_WEIGHTS
            if value is None:
                weights.pop(self.lane, None)
            else:
                weights[self.lane] = value
        else:
            setattr(self.engine, attribute, value)

    def describe(self) -> Optional[str]:
        return self.spec


def _load_finals(db_path: Path, lane: str) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT game_id, scheduled_utc, home_team_id, away_team_id,
                   home_score, away_score, neutral_site
            FROM games
            WHERE league = ? AND status = 'final'
              AND home_score IS NOT NULL AND away_score IS NOT NULL
            ORDER BY scheduled_utc, game_id
            """,
            (lane,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(zip(("game_id", "scheduled_utc", "home_team_id", "away_team_id",
                      "home_score", "away_score", "neutral_site"), row)) for row in rows]


def replay(lane: str, db_path: Path, override: Optional[_Overrides] = None
           ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """The seeder's loop, one pass, emitting per-fixture home probabilities."""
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
    tied = 0
    sigma_prior_fixtures = 0
    with override or _Overrides(lane, None):
        for position, day in enumerate(sorted(by_day)):
            games = by_day[day]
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
                    if len(batch_results) < 20:
                        sigma_prior_fixtures += len(games)
                    # Fatigue is schedule context, not a fit parameter: the
                    # seeder reads every final strictly before THIS matchday,
                    # including ones that settled inside the refit window, so
                    # the indexes stay incremental over prior_results (they are
                    # appended below after the day is scored), never the frozen
                    # window snapshot.
                    prior_days = fatigue_days
                    prior_times = fatigue_times
                else:
                    prior_days = prior_times = None
                scored = _score_matchday_moneyline(
                    lane,
                    day,
                    batch_results if is_basketball else prior_results,
                    games,
                    ratings=ratings if is_basketball else None,
                    refit_day=batch_day if is_basketball else None,
                    sigmas=sigmas if is_basketball else None,
                    prior_days=prior_days,
                    prior_times=prior_times,
                )
                outcome_by_id = {
                    row["game_id"]: (
                        1 if row["home_score"] > row["away_score"]
                        else 0 if row["home_score"] < row["away_score"] else -1
                    )
                    for row in games
                }
                for game_id, selection, probability in scored:
                    if selection != "home":
                        continue  # away side is the complement; one row per fixture
                    y = outcome_by_id.get(game_id, -1)
                    if y < 0:
                        tied += 1
                        continue
                    scored_rows.append({"game_id": game_id, "day": day, "p": probability, "y": y})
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
                    fatigue_days.setdefault(row["home_team_id"], []).append(day)
                    fatigue_days.setdefault(row["away_team_id"], []).append(day)
                    fatigue_times.setdefault(row["home_team_id"], []).append(
                        to_utc_z(row["scheduled_utc"])
                    )
                    fatigue_times.setdefault(row["away_team_id"], []).append(
                        to_utc_z(row["scheduled_utc"])
                    )
    stats = {
        "fixtures": len(scored_rows),
        "tied_excluded": tied,
        "sigma_prior_bind_fixtures": sigma_prior_fixtures if is_basketball else None,
    }
    return scored_rows, stats


def evaluate(rows: List[Dict[str, Any]], *, draws: int, seed: int) -> Dict[str, Any]:
    """The pre-registered paired evaluation of one variant against its base."""
    paired = [
        (row["game_id"], row["p_base"], row["p_variant"], row["y"]) for row in rows
    ]
    _cutoff, holdout_from = split_days(
        [(row["day"], row["p_base"], row["y"]) for row in rows]
    )
    full = paired_bootstrap(paired, draws=draws, seed=seed)
    holdout_rows = [
        (gid, pb, pv, y)
        for (gid, pb, pv, y), row in zip(paired, rows)
        if row["day"] >= holdout_from
    ]
    holdout = paired_bootstrap(holdout_rows, draws=draws, seed=seed)
    return {
        "n": full["n"],
        "holdout_from_day": holdout_from,
        "holdout_n": holdout["n"],
        "disc_delta": full["delta"],
        "disc_ci": [full["ci_low"], full["ci_high"]],
        "disc_verdict": full["verdict"],
        "d_brier": full["d_brier"],
        "d_brier_ci": [full["d_brier_ci_low"], full["d_brier_ci_high"]],
        "se_bootstrap": full["se_bootstrap"],
        "mde80_brier": full["mde80"],
        "holdout_d_brier": holdout["d_brier"],
        "holdout_d_brier_ci": [holdout["d_brier_ci_low"], holdout["d_brier_ci_high"]],
        "draws": draws,
        "seed": seed,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--league", required=True)
    parser.add_argument("--override", required=False, default=None,
                        help="key=value; key in ot_home_win_share|prior_weight|max_home_margin_edge")
    parser.add_argument("--out", default=None, help="optional paired JSONL (game_id, day, p_base, p_variant, y)")
    parser.add_argument("--power-only", action="store_true")
    parser.add_argument("--draws", type=int, default=DRAWS)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    override = _Overrides(args.league, args.override)
    base_rows, base_stats = replay(args.league, db_path)
    variant_rows, _variant_stats = replay(args.league, db_path, override=override)
    by_id_base = {row["game_id"]: row for row in base_rows}
    by_id_variant = {row["game_id"]: row for row in variant_rows}
    shared = sorted(set(by_id_base) & set(by_id_variant))
    rows = [
        {
            "game_id": gid,
            "day": by_id_base[gid]["day"],
            "p_base": by_id_base[gid]["p"],
            "p_variant": by_id_variant[gid]["p"],
            "y": by_id_base[gid]["y"],
        }
        for gid in shared
    ]
    result = evaluate(rows, draws=args.draws, seed=args.seed)
    result["league"] = args.league
    result["override"] = override.describe()
    result["base_pass"] = base_stats
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = ROOT / args.out
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    print(f"league={args.league} override={override.describe()!r} "
          f"draws={result['draws']} seed={result['seed']}")
    print(f"  fixtures={result['n']} holdout_from={result['holdout_from_day']} "
          f"holdout_n={result['holdout_n']}")
    print(f"  base_pass: {base_stats}")
    print(f"  disc delta = {result['disc_delta']:+.6f}  95% CI "
          f"[{result['disc_ci'][0]:+.6f}, {result['disc_ci'][1]:+.6f}]  "
          f"{result['disc_verdict']}")
    print(f"  d_brier    = {result['d_brier']:+.6f}  95% CI "
          f"[{result['d_brier_ci'][0]:+.6f}, {result['d_brier_ci'][1]:+.6f}]")
    print(f"  se(bootstrap) = {result['se_bootstrap']:.6f}  "
          f"MDE80(brier) = {result['mde80_brier']:+.6f}")
    print(f"  holdout d_brier = {result['holdout_d_brier']:+.6f}  95% CI "
          f"[{result['holdout_d_brier_ci'][0]:+.6f}, "
          f"{result['holdout_d_brier_ci'][1]:+.6f}]")
    if args.power_only:
        print("  power-only: no verdict issued by design")
        return 0
    ci_low, ci_high = result["d_brier_ci"]
    sign_base = (result["d_brier"] > 0) - (result["d_brier"] < 0)
    sign_holdout = (result["holdout_d_brier"] > 0) - (result["holdout_d_brier"] < 0)
    adopt = ci_high < 0 and sign_base < 0 and sign_holdout == sign_base
    print(f"  VERDICT (pre-registered): {'ADOPT' if adopt else 'NULL'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
