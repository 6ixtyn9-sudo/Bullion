"""P1 acceptance harness: what the margin bound costs and fixes, on one lane.

The margin bound (``MAX_HOME_MARGIN_EDGE``) changes two things at once: the
implied margin edge the fitted home factor publishes, and the leg supply the
gates see. On the lane where every in-band positive-edge leg was already
gated out by ``worse_than_book`` (ncaa_m moneyline, 2026-12: 117 such legs),
"edge preserved" is a live constraint, not a formality — so the acceptance
printout must show BOTH, beside the location read, for the SAME fixtures,
with the bound on and off.

This script prints exactly that: per variant (bound on = the engine constant,
bound off = ``None``, the historical 1.35 rate clamp), over one day's card:

* games priced / ML legs emitted;
* ML legs with positive claimed edge (``p * O - 1 > 0``), and how many of
  them sit inside the leg band (default 1.20-3.00);
* mean model probability minus the two-sided devigged book probability on
  the moneyline (location; positive = over-confidence in favourites/home);
* mean ``expected_margin`` (the home-oriented fixture margin);
* the per-game clamp pair: the disclosed ``home_factor`` (bound on) beside
  the unbounded fit's and ``hf_max``, with the margin shave the bound
  applies - the disclosure a receipt's ``model_fit`` cannot give, since the
  engine clamps before writing and ``home_factor == home_factor_max`` is
  the signature of an active bound whether the underlying fit wanted 1.10
  or 1.23.

It measures the model layer only: the gate layer (``worse_than_book``, caps,
cutoffs) is unchanged by P1, so any supply difference comes from the changed
probabilities alone.

Usage (on a machine that has the warehouse ``--db`` used by ``daily.py``):

    python scripts/home_edge_acceptance.py --db localdata/bullion.db --lane ncaa_m

``--day`` defaults to the latest day that has games in the store for the lane.
Writes nothing unless ``--out`` is given (JSON evidence file).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.engines import football as football_engine  # noqa: E402
from bullion.engines import nhl as nhl_engine  # noqa: E402
from bullion.engines import soccer as soccer_engine  # noqa: E402
from bullion.models import LEAGUES  # noqa: E402
from bullion.runner import _results as lane_results  # noqa: E402  (the exact Game->Result mapping a live tick uses)
from bullion.store import Store  # noqa: E402
from bullion.tickets import attach_quotes  # noqa: E402

ENGINES = {
    "basketball": basketball_engine,
    "football": football_engine,
    "hockey": nhl_engine,
    "soccer": soccer_engine,
}


def _ml_devig(quotes: List[Any]) -> Optional[float]:
    """Two-sided multiplicative devig of the moneyline, home-side probability."""
    ml = [q for q in quotes if q.market == "moneyline" and q.pre_match]
    home = [1.0 / float(q.side_prices["home"]) for q in ml if q.side_prices.get("home")]
    away = [1.0 / float(q.side_prices["away"]) for q in ml if q.side_prices.get("away")]
    if not home or not away:
        return None
    # The newest snapshot per side wins; quotes arrive ordered, so last is latest.
    p_home, p_away = home[-1], away[-1]
    total = p_home + p_away
    return p_home / total if total > 0 else None


def _stats(priced: List[Any]) -> Dict[str, Any]:
    ml = [row for row in priced if row.market == "moneyline"]
    with_price = [row for row in ml if row.decimal_price is not None]
    positive = [
        row for row in with_price
        if row.raw_probability * row.decimal_price - 1.0 > 0.0
    ]
    in_band = [
        row for row in positive if 1.20 <= row.decimal_price <= 3.00
    ]
    margins = [row.expected_margin for row in ml if row.expected_margin is not None]
    return {
        "games_priced": len({row.game_id for row in priced}),
        "ml_legs": len(ml),
        "positive_claimed_edge": len(positive),
        "positive_in_band": len(in_band),
        "mean_expected_margin": (
            round(sum(margins) / len(margins), 4) if margins else None
        ),
    }


def _location(priced: List[Any], quotes_by_game: Dict[str, List[Any]]) -> Optional[float]:
    """Mean model home probability minus devigged book home probability."""
    deltas = []
    seen = set()
    for row in priced:
        if row.market != "moneyline" or row.selection != "home":
            continue
        if row.game_id in seen:
            continue
        seen.add(row.game_id)
        book_home = _ml_devig(quotes_by_game.get(row.game_id) or [])
        if book_home is not None:
            deltas.append(row.raw_probability - book_home)
    return round(sum(deltas) / len(deltas), 4) if deltas else None


def _round_mean(values) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 6) if vals else None


def _shave_pair(
    on_fits: Dict[str, Dict[str, Any]],
    off_fits: Dict[str, Dict[str, Any]],
    on_priced: List[Any],
    off_priced: List[Any],
) -> Dict[str, Any]:
    """The per-fixture clamp pair a receipt cannot show.

    The engine clamps ``home_factor = min(home_factor, hf_max)`` before the
    receipt is written, so a disclosed ``home_factor == home_factor_max`` is
    the signature of an active bound but cannot say whether the underlying fit
    wanted 1.10 or 1.23. This joins the bound-on and bound-off runs per game
    and discloses both values beside ``hf_max`` and the margin shave.
    """

    def margins(priced: List[Any]) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for row in priced:
            if row.market == "moneyline" and row.expected_margin is not None:
                out.setdefault(row.game_id, row.expected_margin)
        return out

    margin_on, margin_off = margins(on_priced), margins(off_priced)
    rows: List[Dict[str, Any]] = []
    for gid, fit in on_fits.items():
        fit_off = off_fits.get(gid)
        if fit_off is None or gid not in margin_on or gid not in margin_off:
            continue
        rows.append(
            {
                "game_id": gid,
                "home_factor_disclosed": fit.get("home_factor"),
                "home_factor_unbounded": fit_off.get("home_factor"),
                "home_factor_max": fit.get("home_factor_max"),
                "shave_pts": round(margin_off[gid] - margin_on[gid], 4),
            }
        )
    clamped = [
        r
        for r in rows
        if r["home_factor_unbounded"] is not None
        and r["home_factor_max"] is not None
        and r["home_factor_unbounded"] > r["home_factor_max"]
    ]
    shaves = [r["shave_pts"] for r in rows]
    return {
        "n_paired": len(rows),
        "n_clamped": len(clamped),
        "home_factor_max": rows[0]["home_factor_max"] if rows else None,
        "home_factor_disclosed_mean": _round_mean(r["home_factor_disclosed"] for r in rows),
        "home_factor_unbounded_mean": _round_mean(r["home_factor_unbounded"] for r in rows),
        "home_factor_unbounded_max": max(
            (r["home_factor_unbounded"] for r in rows if r["home_factor_unbounded"] is not None),
            default=None,
        ),
        "shave_pts_mean": _round_mean(shaves),
        "shave_pts_max": round(max(shaves), 4) if shaves else None,
        "note": (
            "home_factor_disclosed comes from the bound-on run and equals "
            "min(home_factor_unbounded, home_factor_max) by the engine clamp "
            "(engines/__init__.py); shave_pts is bound_off margin minus "
            "bound_on margin - the margin the bound removes from that fixture."
        ),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", required=True, help="path to the warehouse SQLite db")
    parser.add_argument("--lane", default="ncaa_m", help="lane key (default ncaa_m)")
    parser.add_argument("--day", default=None, help="schedule day (YYYY-MM-DD); default: latest day with games")
    parser.add_argument("--as-of", default=None, help="as-of UTC for settled results; default: now")
    parser.add_argument("--out", default=None, help="optional JSON evidence path")
    args = parser.parse_args(argv)

    league = LEAGUES.get(args.lane)
    if league is None:
        print(f"unknown lane {args.lane!r}; known: {sorted(LEAGUES)}", file=sys.stderr)
        return 2
    engine = ENGINES[league.sport.value]

    with Store(args.db) as store:
        day = args.day
        if day is None:
            games_all = store.games_for_league(args.lane, None)
            if not games_all:
                print(f"no games for lane {args.lane} in {args.db}", file=sys.stderr)
                return 1
            # The slate-day convention the store itself filters on (ET for US
            # sports, SAST for soccer), not the UTC date.
            day = max(league.schedule_day(g.scheduled_utc) for g in games_all)
        games = store.games_for_league(args.lane, day)
        if not games:
            print(f"no games on {day} for lane {args.lane}", file=sys.stderr)
            return 1
        as_of = args.as_of or max(g.scheduled_utc for g in games)
        results = lane_results(store, league, as_of)
        quotes_by_game = {
            game.game_id: store.quotes_for_game(game.game_id) for game in games
        }

        def run(bound: Optional[float]) -> Tuple[List[Any], Dict[str, Dict[str, Any]]]:
            original = getattr(engine, "MAX_HOME_MARGIN_EDGE", None)
            setattr(engine, "MAX_HOME_MARGIN_EDGE", bound)
            fits: Dict[str, Dict[str, Any]] = {}
            try:
                priced = []
                for game in games:
                    forecasts = engine.forecast(
                        game,
                        quotes_by_game.get(game.game_id) or [],
                        results=results,
                        reference_day=day,
                    )
                    if forecasts:
                        fit = getattr(forecasts[0], "fit_params", None)
                        if fit:
                            fits[game.game_id] = dict(fit)
                        priced.extend(
                            attach_quotes(forecasts, quotes_by_game.get(game.game_id) or [])
                        )
                return priced, fits
            finally:
                setattr(engine, "MAX_HOME_MARGIN_EDGE", original)

        on, on_fits = run(getattr(engine, "MAX_HOME_MARGIN_EDGE", None))
        off, off_fits = run(None)

    evidence = {
        "lane": args.lane,
        "day": day,
        "engine_constant": getattr(engine, "MAX_HOME_MARGIN_EDGE", None),
        "bound_on": {**_stats(on), "location_vs_devig": _location(on, quotes_by_game)},
        "bound_off": {**_stats(off), "location_vs_devig": _location(off, quotes_by_game)},
        "home_factor_pair": _shave_pair(on_fits, off_fits, on, off),
        "note": (
            "bound_on prices with the engine constant; bound_off is the same "
            "card with max_home_margin_edge=None (historical 1.35 rate clamp) - "
            "the unbounded re-fit. home_factor_pair discloses the per-game "
            "(disclosed, unbounded, hf_max) triple and the margin shave: a "
            "receipt's model_fit alone cannot show whether the clamp is active "
            "or how much edge it removes. Gate layer unchanged; supply "
            "differences come from the probabilities alone."
        ),
    }
    print(json.dumps(evidence, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
