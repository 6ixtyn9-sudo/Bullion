"""The anchor-weight counterfactual: override round-trip and one end-to-end
replay on a synthetic receipt + warehouse (offline, no network)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.models import ActualResult, Game, Status  # noqa: E402
from bullion.store import Store  # noqa: E402

from scripts.anchor_weight_counterfactual import (  # noqa: E402
    _WeightOverride,
    produce,
)

LINE = 4.5
OBSERVED = "2026-12-04T15:00:00Z"


def _final(game_id: str, day: str, home: float, away: float) -> Game:
    return Game(
        game_id=game_id,
        league="ncaa_m",
        season="2026",
        home_team_id="10",
        away_team_id="20",
        home_name="Home",
        away_name="Away",
        scheduled_utc=f"{day}T23:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home, away_score=away),
    )


def _warehouse(tmp_path: Path) -> Path:
    db_path = tmp_path / "warehouse.sqlite"
    with Store(db_path) as store:
        for day_index in range(3):
            day = f"2026-12-0{day_index + 1}"
            for index in range(6):
                home = 80 + (index % 3) * 4
                away = 70 + (index % 2) * 3
                store.upsert_game(_final(f"p{day_index}{index}", day, home, away))
        store.upsert_game(_final("priced", "2026-12-04", 78, 71))
    return db_path


def _lane(tmp_path: Path) -> Path:
    lane = tmp_path / "ncaa_m"
    lane.mkdir(parents=True)
    pool = [
        {
            "forecast_id": "f0",
            "game_id": "priced",
            "league": "ncaa_m",
            "market": "spread",
            "selection": "home",
            "line": LINE,
            "raw_probability": 0.55,
            "calibrated_probability": 0.55,
            "alternative_probabilities": {"home": 0.55, "away": 0.45},
            "calibration": {"platt": {"a": 1.0, "b": 0.0}},
            "book": {
                "book": "DraftKings",
                "line": LINE,
                "market": "spread",
                "main_line": True,
                "pre_match": True,
                "provider": "espn",
                "observed_utc": OBSERVED,
                "side_prices": {"home": 1.91, "away": 1.95},
            },
            "date": "2026-12-04",
        }
    ]
    (lane / "auto_tickets_2026-12-04_no_bet.json").write_text(
        json.dumps({"candidate_pool": pool}), encoding="utf-8"
    )
    (lane / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [
            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}}
        ]}),
        encoding="utf-8",
    )
    return tmp_path


def test_weight_override_round_trips_the_lane_entry():
    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
    original = weights["ncaa_m"]
    with _WeightOverride("ncaa_m", 0.5):
        assert weights["ncaa_m"] == 0.5
    assert weights["ncaa_m"] == original


def test_weight_override_restores_removed_entry_to_none():
    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
    weights.pop("wnba", None)
    try:
        with _WeightOverride("wnba", 0.3):
            assert weights["wnba"] == 0.3
        assert weights.get("wnba") is None
    finally:
        weights["wnba"] = None


def test_produce_replays_base_and_variant_on_the_same_row(tmp_path):
    db_path = _warehouse(tmp_path)
    lane_root = _lane(tmp_path)
    records, summary = produce(
        "ncaa_m", {"spread"}, db_path, weight=0.0, localdata_root=lane_root
    )
    assert summary["counts"]["rows_written"] == 1
    assert summary["counts"]["platt_mismatches"] == 0
    record = records[0]
    assert record["game_id"] == "priced"
    assert record["base_weight"] == pytest.approx(0.20)
    assert record["variant_weight"] == pytest.approx(0.0)
    assert record["platt_validated"] is True
    # w = 0 is the pure market anchor: the mean IS the line, so the home spread
    # probability collapses to the conditional 0.5 the ladder prices a main
    # line at (non-integer line, zero push mass).
    assert record["p_after"] == pytest.approx(0.5, abs=1e-9)
    assert record["p_base_replay"] != pytest.approx(0.5, abs=1e-9)
    assert record["p_move"] == pytest.approx(record["p_after"] - record["p_base_replay"], abs=1e-9)


def test_produce_counts_a_missing_game_instead_of_dropping_it(tmp_path):
    db_path = _warehouse(tmp_path)
    lane_root = _lane(tmp_path)
    # A second receipt row whose game the warehouse does not hold.
    (lane_root / "ncaa_m" / "auto_tickets_2026-12-05_no_bet.json").write_text(
        json.dumps({"candidate_pool": [
            {
                "forecast_id": "f1", "game_id": "ghost", "league": "ncaa_m",
                "market": "spread", "selection": "home", "line": LINE,
                "raw_probability": 0.6, "calibrated_probability": 0.6,
                "alternative_probabilities": {"home": 0.6, "away": 0.4},
                "calibration": {"platt": {"a": 1.0, "b": 0.0}},
                "book": {"book": "DraftKings", "line": LINE, "market": "spread",
                         "main_line": True, "pre_match": True, "provider": "espn",
                         "observed_utc": OBSERVED,
                         "side_prices": {"home": 1.9, "away": 1.95}},
                "date": "2026-12-05",
            }
        ]}),
        encoding="utf-8",
    )
    (lane_root / "ncaa_m" / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [
            {"date": "2026-12-04", "candidate_pool_outcomes": {"f0": "win"}},
            {"date": "2026-12-05", "candidate_pool_outcomes": {"f1": "loss"}},
        ]}),
        encoding="utf-8",
    )
    _records, summary = produce(
        "ncaa_m", {"spread"}, db_path, weight=0.5, localdata_root=lane_root
    )
    assert summary["counts"]["rows_audited"] == 2
    assert summary["counts"]["games_missing_from_warehouse"] == 1
    assert summary["counts"]["rows_written"] == 1


def test_produce_requires_a_production_base_weight(tmp_path):
    weights = basketball_engine.POSTED_LINE_MODEL_WEIGHTS
    original = weights.get("ncaa_m")
    weights.pop("ncaa_m", None)
    try:
        with pytest.raises(ValueError):
            produce("ncaa_m", {"spread"}, _warehouse(tmp_path), weight=0.5,
                    localdata_root=_lane(tmp_path))
    finally:
        weights["ncaa_m"] = original
