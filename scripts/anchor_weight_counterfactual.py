#!/usr/bin/env python3
"""PRE-REGISTERED re-pricing of the settled receipt rows under a different
posted-line model weight (``POSTED_LINE_MODEL_WEIGHTS``, college lanes).

The college spread/total ladders price against ``w * model + (1 - w) * market``
with ``w = 0.20`` hand-set (src/bullion/engines/basketball.py:151). Historical
prices do not exist, so the only population where the anchored mean can be
scored at all is the lanes' own pre-tip receipt rows — each settled spread row
carries the exact main line and side prices the pool priced it on. This script
re-prices every settled ``(game_id, market, line)`` row under ONE fixed
protocol, twice: base (the production weight, replayed) and variant (the
``--weight`` given on the command line). Outcomes are never read here; the
receipt's own Platt transform is re-applied to both sides and validated against
every row's ``calibrated_probability``.

PRE-REGISTERED, before any variant run (2026-12-14, written here first):

* Population: the settled spread rows the discrimination audit reads for the
  lane (``keyed_rows``), one per fixture, each with its own pre-tip named-book
  main line. The total market is measured separately and is measurement-only.
* Comparison runs through ``scripts/discrimination_delta.py --side-b THIS_JSONL
  --base-column replay_off``: base = ``p_base_replay`` (the production weight
  replayed under this exact protocol), variant = ``p_after``. Both sides share
  every input except the weight, so the delta is a pure weight effect.
* Variants (fixed before any run): ``w = 0.0`` (pure market anchor — the
  efficient-market null) and ``w = 0.5`` (the model carries half the mean).
  Two variants, counted as two hypotheses; nothing else will be tried, and
  neither value was chosen after seeing any result.
* Decision rule (locked): adopt a variant only if BOTH the paired
  discrimination delta and the paired Brier delta (``d_brier``, the paired
  change in ``brier_delta_vs_book``'s model side) have 95% CIs excluding zero
  in the improvement direction AND the holdout — last 20% of the lane's
  distinct receipt dates by the ``walk_forward_ml_audit.split_days``
  convention — agrees in sign. Otherwise the production weight stays. A CI
  spanning zero is a NULL, never "promising".

Needs the warehouse (finals for the lane), NO ESPN network, writes only the
JSONL/summary paths given.

Usage::

    python3 scripts/anchor_weight_counterfactual.py --league ncaa_m \
        --weight 0.5 --out localdata/_backfill/anchor_weight_ncaa_m_050.jsonl
    python3 scripts/discrimination_delta.py --league ncaa_m --market spread \
        --side-b localdata/_backfill/anchor_weight_ncaa_m_050.jsonl \
        --base-column replay_off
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
from bullion.models import LEAGUES  # noqa: E402
from bullion.runner import _results  # noqa: E402
from bullion.store import Store  # noqa: E402

from box_counterfactual import (  # noqa: E402  (the fixed replay protocol)
    _apply_platt,
    _platt_offset,
    _synthetic_quote,
)
from discrimination_audit import keyed_rows  # noqa: E402


class _WeightOverride:
    """Set ``POSTED_LINE_MODEL_WEIGHTS[lane]`` for one pass, restore after."""

    def __init__(self, lane: str, weight: float):
        self.lane = lane
        self.weight = float(weight)
        self._original: Optional[float] = None

    def __enter__(self) -> "_WeightOverride":
        weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
        self._original = weights.get(self.lane)
        weights[self.lane] = self.weight
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._original is None:
            basketball_engine.POSTED_LINE_MODEL_WEIGHTS.pop(self.lane, None)
        else:
            basketball_engine.POSTED_LINE_MODEL_WEIGHTS[self.lane] = self._original


def produce(
    lane: str,
    markets: set,
    db_path: Path,
    weight: float,
    base_weight: Optional[float] = None,
    localdata_root: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Re-price every settled receipt row under base and variant weights."""
    if base_weight is None:
        base_weight = basketball_engine.POSTED_LINE_MODEL_WEIGHTS.get(lane)
        if base_weight is None:
            raise ValueError(f"lane {lane!r} has no production posted-line weight")
    league = LEAGUES[lane]
    base_rows = keyed_rows((localdata_root or ROOT / "localdata") / lane)
    counts: Dict[str, Any] = {
        "rows_audited": 0,
        "rows_written": 0,
        "games_missing_from_warehouse": 0,
        "no_quote": 0,
        "no_matching_forecast": 0,
        "engine_error": 0,
        "platt_mismatches": 0,
        "non_spread_or_total": 0,
    }
    movements: List[float] = []
    reproduction: List[float] = []
    records: List[Dict[str, Any]] = []
    with Store(db_path) as store:
        for key, stats, row in base_rows:
            market = stats[0]
            if market not in markets:
                continue
            counts["rows_audited"] += 1
            if market not in {"spread", "total"}:
                counts["non_spread_or_total"] += 1
                continue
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
            try:
                results = _results(store, league, str(quote.observed_utc))
                reference_day = league.schedule_day(game.scheduled_utc)
                kw = dict(
                    game=game,
                    quotes=[quote],
                    results=results,
                    reference_day=reference_day,
                    surface=basketball_engine.EMPIRICAL_SOURCE,
                )
                with _WeightOverride(lane, base_weight):
                    base_forecasts = basketball_engine.forecast(**kw)
                with _WeightOverride(lane, weight):
                    variant_forecasts = basketball_engine.forecast(**kw)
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

            base_match = _pick(base_forecasts)
            variant_match = _pick(variant_forecasts)
            if base_match is None or variant_match is None:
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
            p_base = _apply_platt(base_match.raw_probability, a, b)
            p_variant = _apply_platt(variant_match.raw_probability, a, b)
            movements.append(abs(p_variant - p_base))
            reproduction.append(abs(p_base - p_base_receipt))
            records.append(
                {
                    "game_id": game_id,
                    "market": market,
                    "line": key[2],
                    "selection": selection,
                    "observed_utc": str(quote.observed_utc),
                    "date": row.get("date"),
                    "forecast_id": row.get("forecast_id"),
                    "base_weight": base_weight,
                    "variant_weight": weight,
                    "platt_a": a,
                    "platt_b": b,
                    "platt_validated": platt_ok,
                    "p_base_receipt": p_base_receipt,
                    "p_base_replay": round(p_base, 9),
                    "p_after": round(p_variant, 9),
                    "p_move": round(p_variant - p_base, 9),
                }
            )
            counts["rows_written"] += 1
    summary = {
        "schema_version": "bullion.anchor_weight_counterfactual",
        "league": lane,
        "markets": sorted(markets),
        "base_weight": base_weight,
        "variant_weight": weight,
        "counts": counts,
        "p_move_dist": {
            "n": len(movements),
            "mean": round(statistics.fmean(movements), 6) if movements else None,
            "max": round(max(movements), 6) if movements else None,
            "moved": sum(1 for value in movements if value > 1e-12),
        },
        "replay_vs_receipt_abs_delta_dist": {
            "n": len(reproduction),
            "mean": round(statistics.fmean(reproduction), 6) if reproduction else None,
            "p50": round(statistics.median(reproduction), 6) if reproduction else None,
            "p90": (
                round(sorted(reproduction)[int(0.9 * (len(reproduction) - 1))], 6)
                if reproduction
                else None
            ),
        },
    }
    return records, summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--league", required=True)
    parser.add_argument("--markets", default="spread")
    parser.add_argument("--weight", required=True, type=float, help="variant w")
    parser.add_argument("--base-weight", type=float, default=None,
                        help="default: the engine's production weight for the lane")
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--out", required=True, help="JSONL side-B file")
    parser.add_argument("--summary", default=None, help="counts JSON (stdout if omitted)")
    args = parser.parse_args(argv)
    markets = {m.strip() for m in args.markets.split(",") if m.strip()}
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    records, summary = produce(
        args.league, markets, db_path, args.weight, base_weight=args.base_weight
    )
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    rendered = json.dumps(summary, indent=2, sort_keys=True)
    if args.summary:
        summary_path = Path(args.summary)
        if not summary_path.is_absolute():
            summary_path = ROOT / args.summary
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
