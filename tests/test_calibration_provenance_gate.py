"""Phase-B gate-leak fix: seeded rows leave live calibration, forward-only.

Round-2 charter §5 requires a test that seeds two rows — one ``live`` and one
``walk_forward_seed`` — and asserts exactly which ones
``Store.calibration_observations()`` returns under each setting, plus the
default-preserving proof on an all-live warehouse.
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
#: Fixed as_of after the fade date: the result delay (3h) keeps the final
#: visible, the fade gate applies.
AS_OF_LATE = "2026-12-15T12:00:00Z"
#: Fixed as_of before the fade date: the historical behaviour (rows included).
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
    assert store_module.CALIBRATION_INCLUDES_SEEDED_ROWS is False
    assert store_module.CALIBRATION_SEEDED_ROWS_FADE_FROM == "2026-12-14"


def test_seeded_row_excluded_after_fade_date(tmp_path: Path) -> None:
    store = _seeded_store(tmp_path)
    rows = store.calibration_observations(LANE, AS_OF_LATE)
    ids = {row["forecast_id"] for row in rows}
    assert ids == {"live-row"}, ids
    store.close()


def test_before_fade_date_both_rows_returned(tmp_path: Path) -> None:
    store = _seeded_store(tmp_path)
    rows = store.calibration_observations(LANE, AS_OF_EARLY)
    ids = {row["forecast_id"] for row in rows}
    assert ids == {"live-row", "seeded-row"}, ids
    store.close()


def test_flip_to_include_is_explicit_and_complete(tmp_path: Path) -> None:
    """Changing the constant returns both rows even after the fade date."""
    store = _seeded_store(tmp_path)
    original = store_module.CALIBRATION_INCLUDES_SEEDED_ROWS
    try:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = True
        rows = store.calibration_observations(LANE, AS_OF_LATE)
        ids = {row["forecast_id"] for row in rows}
        assert ids == {"live-row", "seeded-row"}, ids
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
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = True
        flipped = store.calibration_observations(LANE, AS_OF_LATE)
    finally:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = original
    assert [row["forecast_id"] for row in baseline] == ["live-row"]
    assert [row["forecast_id"] for row in flipped] == ["live-row"]
    store.close()


def test_before_fade_matches_after_fade_when_constant_flipped(tmp_path: Path) -> None:
    """The fade date, not the row set, decides: old date == old behaviour."""
    store = _seeded_store(tmp_path)
    original = store_module.CALIBRATION_INCLUDES_SEEDED_ROWS
    try:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = True
        late = store.calibration_observations(LANE, AS_OF_LATE)
    finally:
        store_module.CALIBRATION_INCLUDES_SEEDED_ROWS = original
    early = store.calibration_observations(LANE, AS_OF_EARLY)
    assert {row["forecast_id"] for row in late} == {row["forecast_id"] for row in early}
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
