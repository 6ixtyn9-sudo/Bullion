"""Calibration provenance gate: the population switch, both directions.

Round 2 shipped ``CALIBRATION_INCLUDES_SEEDED_ROWS = False`` after measuring a
material, unannounced gate leak. Round 3's pre-registered holdout trial
(``reports/lane_optimisation_round3_2026-12-14.md`` §3) returned INCONCLUSIVE
— 1 CI-excluded improvement lane of 6, 0 harms, positive control firing — and
the mechanical decision table fails closed to the status quo ``True``. These
tests assert the round-3 default AND that the round-2 exclusion still
functions when a future pre-registered experiment flips the constant, so the
machinery stays tested in both directions.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.models import ActualResult, Game, Status  # noqa: E402
from bullion import store as store_module  # noqa: E402
from bullion.store import Store  # noqa: E402

LANE = "nhl"
#: Fixed as_of after the (now inert) fade date: the result delay (3h) keeps
#: the final visible.
AS_OF_LATE = "2026-12-15T12:00:00Z"
#: Fixed as_of before the fade date: the historical behaviour.
AS_OF_EARLY = "2026-12-13T12:00:00Z"


def _final(game_id: str, day: str, hour: str = "02") -> Game:
    return Game(
        game_id=game_id,
        league=LANE,
        season="2026",
        home_team_id="10",
        away_team_id="20",
        home_name="Home",
        away_name="Away",
        scheduled_utc=f"{day}T{hour}:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=4, away_score=2),
    )


def _row(forecast_id: str, game_id: str, day: str, selection: str = "home") -> dict:
    return {
        "forecast_id": forecast_id,
        "game_id": game_id,
        "league": LANE,
        "market": "moneyline",
        "period": "full_game",
        "source": "nhl_poisson",
        "selection": selection,
        "line": None,
        "raw_probability": 0.6,
        "push_probability": 0.0,
        "observed_day": day,
        "created_utc": f"{day}T01:00:00Z",
    }


def _seeded_store(tmp_path: Path) -> Store:
    """One final, two calibration rows: one live, one walk_forward_seed."""
    store = Store(tmp_path / "warehouse.sqlite")
    store.upsert_game(_final("g1", "2026-12-12"))
    store.restore_forecasts([_row("live-row", "g1", "2026-12-12")], provenance="live")
    store.restore_forecasts(
        [_row("seeded-row", "g1", "2026-12-12")], provenance="walk_forward_seed"
    )
    return store


def test_default_constants_are_preregistered() -> None:
    """Round-3 verdict: True (fail closed); the fade date records history."""
    assert store_module.CALIBRATION_INCLUDES_SEEDED_ROWS is True
    assert store_module.CALIBRATION_SEEDED_ROWS_FADE_FROM == "2026-12-14"


def test_seeded_rows_in_calibration_is_the_default(tmp_path: Path) -> None:
    """Status-quo population: live and seeded rows calibrate together."""
    store = _seeded_store(tmp_path)
    rows = store.calibration_observations(LANE, AS_OF_LATE)
    ids = {row["forecast_id"] for row in rows}
    assert ids == {"live-row", "seeded-row"}, ids
    store.close()


def test_before_fade_date_both_rows_returned(tmp_path: Path) -> None:
    """Historical behaviour stands for pre-fade as_of days."""
    store = _seeded_store(tmp_path)
    rows = store.calibration_observations(LANE, AS_OF_EARLY)
    ids = {row["forecast_id"] for row in rows}
    assert ids == {"live-row", "seeded-row"}, ids
    store.close()


def test_flip_to_false_still_excludes_after_the_fade_date(tmp_path: Path) -> None:
    """The round-2 exclusion still functions for a future pre-registered flip."""
    store = _seeded_store(tmp_path)
    original = store_module.CALIBRATION_INCLUDES_SEEDED_ROWS
    try:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = False
        rows = store.calibration_observations(LANE, AS_OF_LATE)
        ids = {row["forecast_id"] for row in rows}
        assert ids == {"live-row"}, ids
    finally:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = original
    store.close()


def test_unseeded_warehouse_is_untouched_by_the_switch(tmp_path: Path) -> None:
    """Default-preserving proof: all-live rows, identical output either way."""
    store = Store(tmp_path / "warehouse.sqlite")
    store.upsert_game(_final("g1", "2026-12-12"))
    store.restore_forecasts([_row("live-row", "g1", "2026-12-12")], provenance="live")
    baseline = store.calibration_observations(LANE, AS_OF_LATE)
    original = store_module.CALIBRATION_INCLUDES_SEEDED_ROWS
    try:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = False
        flipped = store.calibration_observations(LANE, AS_OF_LATE)
    finally:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = original
    assert [row["forecast_id"] for row in baseline] == ["live-row"]
    assert [row["forecast_id"] for row in flipped] == ["live-row"]
    store.close()


def test_fade_date_mechanism_still_decides_under_a_false_flip(tmp_path: Path) -> None:
    """With the exclusion flipped on, the fade date gates it day by day.

    The date mechanism is what keeps committed receipts byte-stable during any
    future pre-registered experiment: post-fade as_of days exclude seeded rows,
    pre-fade as_of days keep the historical behaviour — regardless of the
    default constant's value.
    """
    store = _seeded_store(tmp_path)
    original = store_module.CALIBRATION_INCLUDES_SEEDED_ROWS
    try:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = False
        late = store.calibration_observations(LANE, AS_OF_LATE)
        early = store.calibration_observations(LANE, AS_OF_EARLY)
    finally:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = original
    assert {row["forecast_id"] for row in late} == {"live-row"}
    assert {row["forecast_id"] for row in early} == {"live-row", "seeded-row"}
    store.close()


def test_result_delay_still_applies(tmp_path: Path) -> None:
    """The 3h result-delay cutoff is untouched by the provenance filter."""
    store = Store(tmp_path / "warehouse.sqlite")
    store.upsert_game(_final("g-late", "2026-12-15", hour="11"))
    store.restore_forecasts([_row("live-late", "g-late", "2026-12-15")], provenance="live")
    rows = store.calibration_observations(LANE, AS_OF_LATE)
    # scheduled 2026-12-15T11:00Z; as_of 12:00Z minus 3h = 09:00Z — not visible.
    assert rows == []
    store.close()
