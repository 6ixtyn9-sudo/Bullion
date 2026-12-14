"""The ledger breakdown instrument: bands, sides, and the LOW SAMPLE flag."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.lane_ledger_breakdown import breakdown, line_band, price_band  # noqa: E402


def _write_lane(tmp_path: Path) -> Path:
    lane = tmp_path / "nhl"
    lane.mkdir(parents=True)
    pool = []
    outcomes = {}
    # 31 moneyline home legs at 1.80 (band 1.50-2.50, |line|<=5 is spread-only):
    # 10 wins; plus 31 spread legs at line -7.5: 20 wins.
    for index in range(31):
        forecast_id = f"ml{index}"
        pool.append({
            "forecast_id": forecast_id, "game_id": f"gm{index}",
            "market": "moneyline", "selection": "home", "line": None,
            "calibrated_probability": 0.55,
            "book": {"selected_decimal_price": 1.80, "line": None},
        })
        outcomes[forecast_id] = "win" if index < 10 else "loss"
    for index in range(31):
        forecast_id = f"sp{index}"
        pool.append({
            "forecast_id": forecast_id, "game_id": f"gs{index}",
            "market": "spread", "selection": "home", "line": -7.5,
            "calibrated_probability": 0.52,
            "book": {"selected_decimal_price": 1.95, "line": -7.5},
        })
        outcomes[forecast_id] = "win" if index < 20 else "loss"
    # One longshot total leg without a price, to pin the no_price bucket.
    pool.append({
        "forecast_id": "tot0", "game_id": "gt0", "market": "total",
        "selection": "over", "line": 5.5, "calibrated_probability": 0.5,
        "book": {"line": 5.5},
    })
    outcomes["tot0"] = "loss"
    (lane / "auto_tickets_2026-12-06_no_bet.json").write_text(
        json.dumps({"candidate_pool": pool}), encoding="utf-8"
    )
    (lane / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [
            {"date": "2026-12-06", "candidate_pool_outcomes": outcomes}
        ]}),
        encoding="utf-8",
    )
    return lane


def test_line_and_price_bands_are_fixed_display_bins():
    assert line_band(None) == "no_line"
    assert line_band(-5.0) == "|line|<=5"
    assert line_band(5.5) == "5<|line|<=10"
    assert line_band(-10.5) == "|line|>10"
    assert price_band(None) == "no_price"
    assert price_band(1.49) == "<1.50"
    assert price_band(1.5) == "1.50-2.50"
    assert price_band(3.99) == "2.50-4.00"
    assert price_band(4.0) == ">=4.00"


def test_breakdown_separates_sides_and_flags_small_cells(tmp_path):
    lane = _write_lane(tmp_path)
    data = breakdown(lane)
    by_side = data["by_side"]
    assert by_side["moneyline|home"]["n"] == 31
    assert by_side["moneyline|home"]["win"] == 10
    assert by_side["moneyline|home"]["low_sample"] is False
    assert by_side["spread|home"]["n"] == 31
    assert by_side["spread|home"]["win_rate"] == 0.6452 or abs(
        by_side["spread|home"]["win_rate"] - 20 / 31
    ) < 1e-3
    bands = data["by_line_band"]
    assert bands["spread|5<|line|<=10"]["n"] == 31
    prices = data["by_price_band"]
    assert prices["moneyline|1.50-2.50"]["n"] == 31
    assert prices["total|no_price"]["n"] == 1
    assert prices["total|no_price"]["low_sample"] is True
    assert json.dumps(data)
