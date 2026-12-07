"""D8 evidence harness: the margin slope the shrinkage prior is judged by.

The shrinkage prior (``PRIOR_WEIGHTS``) decides how hard fitted ratings are
pulled toward the league average, and its failure mode is a slope: a heavily
shrunk fit's ``expected_margin`` responds to the market's read of the same
fixture at a fraction of the strength it should. P1 bounded the INTERCEPT of
that line (the home over-pricing, ``MAX_HOME_MARGIN_EDGE``); D8 is the slope.

This script computes the slope from the committed receipts alone - no
warehouse, no ESPN. Per unique game (a game repriced on several days keeps
its latest pool row):

* model margin   = ``expected_margin`` (home-oriented, identical on every row
  of the fixture);
* market margin, spread route = the pre-tip main spread ``line`` - the market
  margin itself, no dispersion assumption needed. This is the headline number;
* market margin, ML route = the devigged home moneyline probability pushed
  through the model's own ``normal_ppf`` at the lane's sigma prior, and again
  at the sigma the receipts imply, reported as a sensitivity band;
* the receipts' ML rows are exactly ``Phi(margin / sigma)``, so the empirical
  sigma is recovered first (OLS of ``Phi^-1(raw_p_home)`` on the model margin);
* mean(expected_margin - market margin) is the home over-pricing P1 bounded.

Usage (from the repository root, on the committed receipts):

    python scripts/d8_margin_slope.py --localdata localdata --lane ncaa_m

Writes nothing unless ``--out`` is given (JSON evidence file).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from bullion.engines import normal_ppf  # noqa: E402

SIGMA_PRIORS = {"nba": 11.5, "wnba": 11.0, "ncaa_m": 12.5, "ncaa_w": 14.0}


def ols(xs: List[float], ys: List[float]) -> Tuple[int, float, float, float]:
    """``(n, intercept, slope, r2)`` of ``ys ~ a + b * xs``."""
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x
    syy = sum((y - mean_y) ** 2 for y in ys)
    return n, intercept, slope, (sxy * sxy) / (sxx * syy)


def se_slope(xs: List[float], ys: List[float], slope: float) -> Tuple[Optional[float], Optional[float]]:
    """OLS standard error of ``slope`` and the ~2-sigma minimum detectable effect.

    ``slope`` must be the OLS slope of ``ys ~ xs`` in the SAME orientation as
    the (xs, ys) passed here - mixing a sign-flipped slope with raw-orientation
    covariance adds instead of subtracting in SSE and inflates the se.
    """
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    syy = sum((y - mean_y) ** 2 for y in ys)
    sse = syy - slope * sxy
    if n <= 2 or sxx <= 0.0 or sse <= 0.0:
        return None, None
    se = (sse / (n - 2) / sxx) ** 0.5
    return se, 2.0 * se


def paired_rows(
    games_old: Dict[str, Dict[str, Any]], games_new: Dict[str, Dict[str, Any]]
) -> Tuple[List[float], List[float], List[float], int, float]:
    """Per-fixture ``(line, model_old, model_new)`` for games present in both.

    The line is the OLD generation's main spread line, sign-normalized by the
    old spread regression; games whose main line moved between generations are
    skipped, so the paired delta measures the model's response at fixed x and
    not market movement.
    """
    probe = []
    for game in games_old.values():
        anchor = game.get("_spread_main")
        row = game.get("_ml_any")
        if anchor is None or row is None or not row.get("expected_margin"):
            continue
        probe.append((anchor["book"]["line"], row["expected_margin"]))
    sign = 1.0
    if len(probe) > 10:
        _, _, b_probe, _ = ols([p[0] for p in probe], [p[1] for p in probe])
        sign = 1.0 if b_probe > 0 else -1.0
    lines: List[float] = []
    old: List[float] = []
    new: List[float] = []
    skipped = 0
    for gid, game in games_old.items():
        game_new = games_new.get(gid)
        if game_new is None:
            continue
        anchor, row = game.get("_spread_main"), game.get("_ml_any")
        anchor_n, row_n = game_new.get("_spread_main"), game_new.get("_ml_any")
        if anchor is None or row is None or anchor_n is None or row_n is None:
            continue
        if not row.get("expected_margin") or not row_n.get("expected_margin"):
            continue
        line = anchor["book"]["line"]
        if line != anchor_n["book"]["line"]:
            skipped += 1
            continue
        lines.append(sign * line)
        old.append(row["expected_margin"])
        new.append(row_n["expected_margin"])
    return lines, old, new, skipped, sign


def paired_compare(
    lines: List[float],
    old: List[float],
    new: List[float],
    boots: int = 2000,
    seed: int = 20261206,
) -> Dict[str, Any]:
    """Bootstrap the slope delta over the SAME fixtures (seeded, deterministic).

    Two independent slope estimates on one window share the fixture draw, so
    their difference is decided by which fixtures happened to be in the window;
    resampling fixtures keeps the draw identical across the pair and gives the
    delta a standard error and a paired z. Grade: z >= 2 = confirmed; anything
    less is recorded as direction-consistent-but-not-confirmed, never as proof.
    When the delta is materially positive, ``n_eff_implied`` reads the effective
    sample off the result via the proportional relative form (lifting the
    internal slope from n/(n+6) to n/(n+2) is a factor (n+6)/(n+2), so
    delta/b_old = 4/(n+2) and n = 4*b_old/delta - 2). At a null it is None: a
    null cannot distinguish underpowered from refuted - the REJECT clause
    (Brier regression, material decrease) is the only refutation path.
    """
    n, _, b_o, _ = ols(lines, old)
    _, _, b_n, _ = ols(lines, new)
    rng = random.Random(seed)
    size = len(lines)
    deltas = []
    for _ in range(boots):
        pick = [rng.randrange(size) for _ in range(size)]
        xs = [lines[i] for i in pick]
        _, _, d_old, _ = ols(xs, [old[i] for i in pick])
        _, _, d_new, _ = ols(xs, [new[i] for i in pick])
        deltas.append(d_new - d_old)
    mean = sum(deltas) / boots
    sd = (sum((d - mean) ** 2 for d in deltas) / boots) ** 0.5
    delta = b_n - b_o
    z = delta / sd if sd > 0 else 0.0
    implied = 4.0 * b_o / delta - 2.0 if delta > 0 else None
    return {
        "n": n,
        "slope_old": round(b_o, 4),
        "slope_new": round(b_n, 4),
        "delta": round(delta, 4),
        "delta_se": round(sd, 4),
        "paired_z": round(z, 2),
        "mde_2sigma": round(2 * sd, 4) if sd else None,
        "n_eff_implied": round(implied, 1) if implied is not None else None,
        "boots": boots,
        "seed": seed,
        "grade": "confirmed" if z >= 2.0 else "direction consistent, not confirmed",
    }


def lane_games(localdata: Path, lane: str) -> Dict[str, Dict[str, Any]]:
    """``game_id`` -> the freshest receipt rows of each kind for that game."""
    games: Dict[str, Dict[str, Any]] = defaultdict(dict)
    day_of: Dict[str, str] = defaultdict(str)
    for fp in sorted(glob.glob(str(localdata / lane / "auto_tickets_*_no_bet.json"))):
        payload = json.load(open(fp))
        day = str(payload.get("date", os.path.basename(fp)))
        for row in payload.get("candidate_pool", []):
            gid = str(row["game_id"])
            if day_of[gid] > day:
                continue
            day_of[gid] = day
            book = row.get("book") or {}
            games[gid]["_ml_any"] = row if row.get("market") == "moneyline" else games[gid].get("_ml_any")
            if row.get("market") == "moneyline" and row.get("selection") == "home":
                games[gid]["_ml_home"] = row
            if (
                row.get("market") == "spread"
                and book.get("main_line")
                and book.get("line") is not None
            ):
                games[gid]["_spread_main"] = row
    return games


def analyse(localdata: Path, lane: str, out: Optional[str]) -> Dict[str, Any]:
    games = lane_games(localdata, lane)
    sigma_prior = SIGMA_PRIORS.get(lane)

    # The model's own ML mapping is Phi(margin / sigma); recover the sigma the
    # receipts actually used before quoting any ML-route slope.
    xs: List[float] = []
    ys: List[float] = []
    for game in games.values():
        row = game.get("_ml_home")
        if row is None or not row.get("expected_margin"):
            continue
        p = row.get("raw_probability")
        if not p or not (1e-6 < p < 1 - 1e-6):
            continue
        xs.append(row["expected_margin"])
        ys.append(normal_ppf(p))
    n, _, inv_sigma, r2 = ols(xs, ys)
    sigma_empirical = 1.0 / inv_sigma
    print(f"\n=== {lane}: model sigma implied by the receipts ===")
    print(
        f"  n={n}  sigma_eff={sigma_empirical:.2f}"
        f"  (engine sigma prior: {sigma_prior})  r2={r2:.4f}"
    )

    def market_rows(sigma: float) -> Tuple[List[float], List[float]]:
        model, market = [], []
        for game in games.values():
            row = game.get("_ml_any")
            if row is None or not row.get("expected_margin"):
                continue
            prices = (row.get("book") or {}).get("side_prices") or {}
            home, away = prices.get("home"), prices.get("away")
            if not home or not away or home <= 1 or away <= 1:
                continue
            devig_home = (1.0 / home) / (1.0 / home + 1.0 / away)
            model.append(row["expected_margin"])
            market.append(sigma * normal_ppf(devig_home))
        return model, market

    routes: Dict[str, Any] = {
        "sigma_prior": sigma_prior,
        "sigma_empirical": round(sigma_empirical, 3),
        "n_games_sigma_fit": n,
    }
    for label, sigma in (
        (f"ml_devig_sigma_prior_{sigma_prior}", sigma_prior),
        (f"ml_devig_sigma_empirical_{sigma_empirical:.2f}", sigma_empirical),
    ):
        model, market = market_rows(float(sigma))
        if len(model) <= 10:
            continue
        n_r, intercept, slope, r2 = ols(market, model)
        gap = sum(m - k for m, k in zip(model, market)) / n_r
        print(f"  [{label}] n={n_r}: margin ~ {slope:.4f} * market + {intercept:+.2f}"
              f"  (r2={r2:.4f})  mean(model-market)={gap:+.2f} pts")
        routes[label] = {
            "n": n_r, "slope": round(slope, 4), "intercept": round(intercept, 2),
            "r2": round(r2, 4), "mean_model_minus_market": round(gap, 2),
        }

    # The sigma-free headline: the main spread line IS the market margin.
    model, market = [], []
    for game in games.values():
        anchor = game.get("_spread_main")
        row = game.get("_ml_any")
        if anchor is None or row is None or not row.get("expected_margin"):
            continue
        model.append(row["expected_margin"])
        market.append(anchor["book"]["line"])
    if len(model) > 10:
        n_r, intercept, slope, r2 = ols(market, model)
        sign = 1.0 if slope > 0 else -1.0
        n_r, intercept, slope, r2 = ols([sign * k for k in market], model)
        gap = sum(m - sign * k for m, k in zip(model, market)) / n_r
        se, mde = se_slope([sign * k for k in market], model, slope)
        se_txt = f", se(b)={se:.4f}, MDE@2s={mde:.4f} ({mde / abs(slope):.0%} rel)" if se else ""
        print(f"  [spread_main_line sigma-free] n={n_r}: margin ~ {slope:.4f} * line"
              f" + {intercept:+.2f}  (r2={r2:.4f}, line sign x{sign:+.0f}{se_txt})"
              f"  mean(model-line)={gap:+.2f} pts")
        routes["spread_main_line"] = {
            "n": n_r, "slope": round(slope, 4), "intercept": round(intercept, 2),
            "r2": round(r2, 4), "line_sign": int(sign),
            "mean_model_minus_line": round(gap, 2),
            "slope_se": round(se, 4) if se else None,
            "mde_2sigma": round(mde, 4) if mde else None,
        }
    else:
        print("  [spread_main_line] too few main-line rows in the receipts")

    if out:
        with open(out, "w") as fh:
            json.dump({"lane": lane, "routes": routes}, fh, indent=2)
    return routes


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--localdata", default="localdata", type=Path)
    parser.add_argument("--lane", default="ncaa_m")
    parser.add_argument("--out", default=None, help="write the evidence as JSON")
    parser.add_argument(
        "--compare-with", default=None, type=Path,
        help="second localdata root holding the other receipt generation; pairs "
        "per fixture and bootstraps the slope delta (the acceptance printout)",
    )
    parser.add_argument("--boots", default=2000, type=int)
    parser.add_argument("--seed", default=20261206, type=int)
    args = parser.parse_args(argv)
    routes = analyse(args.localdata, args.lane, args.out if not args.compare_with else None)
    if args.compare_with:
        games_old = lane_games(args.localdata, args.lane)
        games_new = lane_games(args.compare_with, args.lane)
        lines, old, new, skipped, _ = paired_rows(games_old, games_new)
        print(f"\n=== {args.lane}: paired slope comparison (same fixtures, two generations) ===")
        if len(lines) > 10:
            comp = paired_compare(lines, old, new, boots=args.boots, seed=args.seed)
            comp["skipped_line_moves"] = skipped
            print(f"  n_paired={comp['n']} (skipped {skipped} line moves)"
                  f"  slope {comp['slope_old']} -> {comp['slope_new']}"
                  f"  delta={comp['delta']:+.4f}")
            print(f"  bootstrap(B={comp['boots']}, seed={comp['seed']}):"
                  f"  delta se={comp['delta_se']}  paired z={comp['paired_z']:+.2f}"
                  f"  MDE@2sigma={comp['mde_2sigma']}")
            print(f"  implied n_eff = 4*slope_old/delta - 2 = {comp['n_eff_implied']}"
                  f"  (None at a null: underpowered vs refuted is not decidable here)")
            print(f"  grade: {comp['grade']} (confirmed only at paired z>=2)")
            if args.out:
                payload = {"lane": args.lane, "routes": routes, "paired_comparison": comp}
                Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        else:
            print(f"  too few paired fixtures with an unchanged main line ({len(lines)})")
    return 0


if __name__ == "__main__":
    main()
