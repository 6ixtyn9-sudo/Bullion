#!/usr/bin/env python3
"""Re-price the settled receipt rows of one lane under the box-feature tilt.

Produces the "after" side for ``scripts/discrimination_delta.py``. For every
settled ``(game_id, market, line)`` row the discrimination audit reads, this
script rebuilds the fixture's inputs from the warehouse AS OF ITS OWN CAPTURE
INSTANT (the receipt's pre-tip ``observed_utc``) and re-runs the production
empirical forecast twice — tilt off and tilt on — under ONE fixed protocol:

* ``results`` = ``runner._results(store, league, as_of=observed_utc)`` — the
  same settled-finals population the fit used, rebuilt from the warehouse;
* ``quotes`` = one synthetic pre-tip book quote carrying the receipt's OWN
  main line and side prices, so the college anchoring anchors to the line the
  row was priced on;
* ``box_features`` = ``runner._basketball_box_tilt(...)``, walk-forward priors
  from stored boxes of strictly-earlier games (the flag-on path).

Outcomes are NEVER read here — this script only moves probabilities. The
receipt's stored Platt transform is re-applied to both replay sides
(validating itself against every row's ``calibrated_probability``), so the
output lives on the same scale the audit reads.

Both probabilities ride the SAME protocol, so the paired delta the comparator
measures is a pure tilt effect. ``p_base_replay`` (tilt off) against the
receipt's own probability is the reproduction diagnostic: it shows how much
of the shipped model the replay reproduces, and it is NOT a verdict.

Needs the warehouse (``localdata/bullion.db`` with finals and boxes) and NO
ESPN network. Deterministic: same warehouse in, same JSONL out.

Usage::

    python3 scripts/box_counterfactual.py --league ncaa_m --markets spread \
        --db localdata/bullion.db \
        --out localdata/_backfill/box_counterfactual_ncaa_m.jsonl \
        --summary localdata/_backfill/box_counterfactual_ncaa_m_summary.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.models import BookQuote, League, LEAGUES  # noqa: E402
from bullion.runner import _basketball_box_tilt, _results  # noqa: E402
from bullion.store import Store  # noqa: E402

from discrimination_audit import keyed_rows  # noqa: E402


def _platt_offset(row: Dict[str, Any], selection: str) -> Tuple[float, float]:
    """The receipt's own Platt (a, offset) for one selection.

    Reproduces ``CalibrationReport.calibrate``: directional fits sign the
    intercept by selection, per-class fits look it up, two-way complementary
    markets stay exact. The caller validates the reconstruction against every
    row's ``calibrated_probability`` and counts mismatches rather than trusting
    it.
    """
    calibration = row.get("calibration") or {}
    platt = calibration.get("platt") or {}
    a = platt.get("a")
    b = platt.get("b")
    a = 1.0 if a is None else float(a)
    b = 0.0 if b is None else float(b)
    if platt.get("directional"):
        b_dir = platt.get("b_dir")
        signs = {"home": 1.0, "over": 1.0, "away": -1.0, "under": -1.0}
        b = 0.0 if b_dir is None else signs.get(selection, 0.0) * float(b_dir)
    elif platt.get("per_class"):
        b = float((platt.get("b_by_class") or {}).get(selection, 0.0))
    return a, b


def _apply_platt(probability: float, a: float, b: float) -> float:
    from bullion.calibration import logit, sigmoid

    return min(max(sigmoid(a * logit(probability) + b), 1e-12), 1.0 - 1e-12)


def _synthetic_quote(row: Dict[str, Any], market: str) -> Optional[BookQuote]:
    """The receipt's own pre-tip book snapshot as a quote for the engine."""
    book = row.get("book") or {}
    line = book.get("line")
    prices = book.get("side_prices") or {}
    if market == "spread" and line is None:
        return None
    return BookQuote(
        game_id=str(row.get("game_id")),
        book=str(book.get("book") or "receipt_replay"),
        market=market,
        observed_utc=str(book.get("observed_utc") or ""),
        side_prices={str(k): float(v) for k, v in prices.items()},
        line=None if line is None else float(line),
        provider=str(book.get("provider") or "espn"),
        pre_match=bool(book.get("pre_match", True)),
        main_line=True,
        provenance="receipt_replay",
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--league", required=True)
    parser.add_argument("--markets", default="spread",
                        help="comma list of markets to re-price (default: spread)")
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--out", required=True, help="JSONL side-B file")
    parser.add_argument("--summary", default=None, help="counts JSON (stdout if omitted)")
    args = parser.parse_args(argv)

    league: League = LEAGUES[args.league]
    markets = {m.strip() for m in args.markets.split(",") if m.strip()}
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path

    base_rows = keyed_rows(localdata / args.league)
    counts: Dict[str, Any] = {
        "rows_audited": 0,
        "rows_written": 0,
        "games_missing_from_warehouse": 0,
        "no_quote": 0,
        "no_matching_forecast": 0,
        "engine_error": 0,
        "platt_mismatches": 0,
        "tilt_applied": 0,
        "tilt_cold": 0,
    }
    movements: List[float] = []
    tilt_points: List[float] = []
    reproduction: List[float] = []
    prior_summary: List[Dict[str, Any]] = []

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Store(db_path) as store:
        with out_path.open("w", encoding="utf-8") as out:
            for key, stats, row in base_rows:
                market = stats[0]
                if market not in markets:
                    continue
                counts["rows_audited"] += 1
                selection = str(row.get("selection"))
                game_id = str(key[0])
                game = store.get_game(game_id)
                if game is None:
                    counts["games_missing_from_warehouse"] += 1
                    continue
                quote = _synthetic_quote(row, market)
                if quote is None:
                    counts["no_quote"] += 1
                    continue
                calibration = row.get("calibration") or {}
                segment_source = (calibration.get("segment") or {}).get("source")
                if segment_source != basketball_engine.EMPIRICAL_SOURCE:
                    # The tilt lives on the empirical surface only; a row the
                    # production pool priced from another surface would not
                    # have moved. Recorded so the comparator's population is
                    # explicit rather than assumed.
                    counts["non_empirical_source"] = counts.get("non_empirical_source", 0) + 1
                try:
                    results = _results(store, league, str(quote.observed_utc))
                    tilt = _basketball_box_tilt(store, league, game, str(quote.observed_utc))
                    reference_day = league.schedule_day(game.scheduled_utc)
                    kw = dict(
                        game=game,
                        quotes=[quote],
                        results=results,
                        reference_day=reference_day,
                        surface=basketball_engine.EMPIRICAL_SOURCE,
                    )
                    off_forecasts = basketball_engine.forecast(**kw)
                    on_forecasts = basketball_engine.forecast(**kw, box_features=tilt)
                except Exception as exc:  # noqa: BLE001 - one row's failure is not the run's
                    counts["engine_error"] += 1
                    counts.setdefault("engine_error_sample", []).append(
                        {"game_id": game_id, "error": f"{type(exc).__name__}: {exc}"}
                    )
                    continue

                def _pick(forecasts):
                    wanted_line = quote.line
                    for forecast in forecasts:
                        if forecast.market != market or forecast.selection != selection:
                            continue
                        if (forecast.line is None) != (wanted_line is None):
                            continue
                        if wanted_line is not None and abs(forecast.line - wanted_line) > 1e-9:
                            continue
                        return forecast
                    return None

                off_match = _pick(off_forecasts)
                on_match = _pick(on_forecasts)
                if off_match is None or on_match is None:
                    counts["no_matching_forecast"] += 1
                    continue

                a, b = _platt_offset(row, selection)
                raw_receipt = (row.get("alternative_probabilities") or {}).get(selection)
                platt_ok = None
                p_base_receipt = stats[1]
                if isinstance(raw_receipt, (int, float)) and not isinstance(raw_receipt, bool):
                    platt_ok = abs(_apply_platt(float(raw_receipt), a, b) - p_base_receipt) <= 1e-9
                    if not platt_ok:
                        counts["platt_mismatches"] += 1

                p_off = _apply_platt(off_match.raw_probability, a, b)
                p_on = _apply_platt(on_match.raw_probability, a, b)
                moved = abs(p_on - p_off)
                movements.append(moved)
                tilt_applied = tilt is not None and moved > 1e-12
                if tilt is None:
                    counts["tilt_cold"] += 1
                elif tilt_applied:
                    counts["tilt_applied"] += 1
                if tilt is not None:
                    tilt_points.append(
                        ((tilt["home_points_per_100_possessions"]
                          - tilt["away_points_per_100_possessions"]) / 100.0)
                        * ((tilt["home_possessions"] + tilt["away_possessions"]) / 2.0)
                    )
                    prior_summary.append({
                        "home_pp100": tilt["home_points_per_100_possessions"],
                        "away_pp100": tilt["away_points_per_100_possessions"],
                        "home_poss": tilt["home_possessions"],
                        "away_poss": tilt["away_possessions"],
                    })
                reproduction.append(abs(p_off - p_base_receipt))

                record = {
                    "game_id": game_id,
                    "market": market,
                    "line": key[2],
                    "selection": selection,
                    "observed_utc": str(quote.observed_utc),
                    "date": row.get("date"),
                    "forecast_id": row.get("forecast_id"),
                    "segment_source": segment_source,
                    "platt_a": a,
                    "platt_b": b,
                    "platt_validated": platt_ok,
                    "p_base_receipt": p_base_receipt,
                    "p_base_replay": round(p_off, 9),
                    "p_after": round(p_on, 9),
                    "p_move": round(p_on - p_off, 9),
                    "tilt_applied": tilt_applied,
                    "tilt_points": None if tilt is None else round(
                        ((tilt["home_points_per_100_possessions"]
                          - tilt["away_points_per_100_possessions"]) / 100.0)
                        * ((tilt["home_possessions"] + tilt["away_possessions"]) / 2.0), 6
                    ),
                }
                out.write(json.dumps(record, sort_keys=True) + "\n")
                counts["rows_written"] += 1

    def _dist(values: List[float]) -> Dict[str, Any]:
        if not values:
            return {"n": 0}
        return {
            "n": len(values),
            "mean": round(statistics.fmean(values), 6),
            "sd": round(statistics.pstdev(values), 6),
            "max": round(max(values), 6),
            "p50": round(statistics.median(values), 6),
            "p90": round(sorted(values)[int(0.9 * (len(values) - 1))], 6),
        }

    summary = {
        "schema_version": "bullion.box_counterfactual",
        "league": args.league,
        "markets": sorted(markets),
        "counts": counts,
        "p_move_dist": _dist(movements),
        "tilt_points_dist": _dist(tilt_points),
        "replay_vs_receipt_abs_delta_dist": _dist(reproduction),
        "prior_summary_head": prior_summary[:5],
    }
    rendered = json.dumps(summary, indent=2, sort_keys=True)
    if args.summary:
        summary_path = Path(args.summary)
        if not summary_path.is_absolute():
            summary_path = ROOT / summary_path
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
