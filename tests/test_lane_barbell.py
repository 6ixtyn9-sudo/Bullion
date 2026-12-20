"""Barbell at the lane level: the same idea, the opposite result.

At the card level a barbell ordering (build tickets from both ends of the price
board) looked like the best of eight orderings and died on drop-one-day. A lane
does not order legs, it scores whole combinations, so a barbell there replaces
the quality score with a price shape — a much bigger change, and these tests
pin what it actually does to the banks.

The default path is guarded too: production is untouched, and a receipt that
froze under the blend still replays to the same bank.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.replay import ReplaySpec, lane_barbell_report, load_evidence, replay  # noqa: E402
from bullion.tickets import (  # noqa: E402
    RANKING_METRIC_BARBELL,
    VALID_RANKING_METRICS,
    _price_dispersion,
    build_accas,
)


def _row(price: float, probability: float, game: str, fid: str) -> dict:
    return {
        "forecast_id": fid,
        "game_id": game,
        "league": "test.1",
        "market": "moneyline",
        "selection": "home",
        "calibrated_probability": probability,
        "book": {"selected_decimal_price": price},
    }


def test_barbell_is_a_registered_metric() -> None:
    assert RANKING_METRIC_BARBELL in VALID_RANKING_METRICS
    assert ReplaySpec(ranking_metric=RANKING_METRIC_BARBELL).ranking_metric == RANKING_METRIC_BARBELL
    with pytest.raises(ValueError):
        ReplaySpec(ranking_metric="not_a_metric")


def test_dispersion_is_zero_for_one_leg_and_grows_with_span() -> None:
    assert _price_dispersion([2.0]) == 0.0
    assert _price_dispersion([2.0, 2.0]) == pytest.approx(0.0)
    assert _price_dispersion([1.5, 6.0]) > _price_dispersion([1.5, 2.0]) > 0.0


def test_barbell_prefers_the_wider_price_span() -> None:
    """Same two fixtures, two ways to pair them: the barbell takes the wider one."""
    rows = [
        _row(1.60, 0.62, "g1", "a"),   # short
        _row(2.10, 0.50, "g2", "b"),   # middle, highest blend quality
        _row(6.00, 0.20, "g3", "c"),   # long
    ]
    blend = build_accas(rows, legs=2, limit=1, ranking_metric="probability_price_blend")
    barbell = build_accas(rows, legs=2, limit=1, ranking_metric=RANKING_METRIC_BARBELL)
    assert blend and barbell
    blend_prices = sorted(float(leg["book"]["selected_decimal_price"]) for leg in blend[0]["legs"])
    barbell_prices = sorted(float(leg["book"]["selected_decimal_price"]) for leg in barbell[0]["legs"])
    assert _price_dispersion(blend_prices) <= _price_dispersion(barbell_prices)
    assert barbell_prices[0] <= blend_prices[0]
    assert barbell_prices[-1] >= blend_prices[-1]


def test_production_lane_bank_is_the_bank_the_report_quotes() -> None:
    """The lane report's base has to be the lane's own replay, not a sibling of it.

    The bank itself moves as receipts settle, so it is compared across the two
    paths that compute it rather than to a number written down in December.
    """
    days = load_evidence(ROOT / "localdata")
    spec = ReplaySpec(leagues=("esp.1",), stake_mode="daily_pct", stake_frac=0.25)
    res = replay(days, spec)
    row = next(row for row in lane_barbell_report(days)["lanes"] if row["lane"] == "esp.1")
    assert row["base_bank"] == pytest.approx(res["final_bank"], abs=0.01)
    assert row["settled_days"] == res["settled_days"]
    assert res["settled_days"] > 0


def test_lane_report_pairs_each_lane_and_totals_add_up() -> None:
    days = load_evidence(ROOT / "localdata")
    report = lane_barbell_report(days)
    assert report["mode"] == "lane_barbell"
    assert report["lanes"]
    for row in report["lanes"]:
        assert row["delta_bank"] == pytest.approx(row["barbell_bank"] - row["base_bank"], abs=0.01)
    totals = report["totals"]
    assert totals["lanes_helped"] + totals["lanes_hurt"] + totals["lanes_identical"] <= totals["lanes"]
    assert totals["delta_bank_total"] == pytest.approx(
        totals["barbell_bank_total"] - totals["base_bank_total"], abs=0.01
    )


def test_barbell_loses_at_the_lane_level() -> None:
    """The finding, pinned: a price shape is not an edge, and the lanes say so."""
    days = load_evidence(ROOT / "localdata")
    totals = lane_barbell_report(days)["totals"]
    pooled = totals["pooled"]
    assert pooled["barbell_flat_roi"] < pooled["base_flat_roi"]
    assert pooled["barbell_mean_log_growth"] < pooled["base_mean_log_growth"]
    assert totals["lanes_hurt"] > totals["lanes_helped"]
