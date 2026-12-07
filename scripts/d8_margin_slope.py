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
        print(f"  [spread_main_line sigma-free] n={n_r}: margin ~ {slope:.4f} * line"
              f" + {intercept:+.2f}  (r2={r2:.4f}, line sign x{sign:+.0f})"
              f"  mean(model-line)={gap:+.2f} pts")
        routes["spread_main_line"] = {
            "n": n_r, "slope": round(slope, 4), "intercept": round(intercept, 2),
            "r2": round(r2, 4), "line_sign": int(sign),
            "mean_model_minus_line": round(gap, 2),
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
    args = parser.parse_args(argv)
    analyse(args.localdata, args.lane, args.out)
    return 0


if __name__ == "__main__":
    main()
