"""The walk-forward counterfactual: overrides round-trip, determinism, wiring.

Offline: synthetic warehouse only. The override tests prove the monkeypatch
touches the REAL engine constants (restored after), and the replay tests prove
base/variant passes pair cleanly on the same fixtures.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.engines import nhl as nhl_engine  # noqa: E402
from bullion.models import ActualResult, Game, Status  # noqa: E402
from bullion.store import Store  # noqa: E402

from scripts.walk_forward_counterfactual import (  # noqa: E402
    _Overrides,
    evaluate,
    replay,
)


def _game(game_id: str, day: str, home: float, away: float, index: int) -> Game:
    return Game(
        game_id=game_id,
        league="nhl",
        season="2026",
        home_team_id=str(10 + index % 3),
        away_team_id=str(30 + index % 4),
        home_name="Home",
        away_name="Away",
        scheduled_utc=f"{day}T23:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home, away_score=away),
    )


def _warehouse(tmp_path: Path) -> Path:
    """4 ET days x 8 NHL finals: 24 priors before the scored day."""
    db_path = tmp_path / "warehouse.sqlite"
    with Store(db_path) as store:
        for day_index in range(4):
            day = f"2026-12-0{day_index + 1}"
            for index in range(8):
                game_id = f"g{day_index}{index}"
                home = 4 if index % 2 == 0 else 2
                away = 2 if index % 3 == 0 else 3
                store.upsert_game(_game(game_id, day, home, away, index))
    return db_path


def test_prior_weight_override_round_trips_the_dict_entry():
    weights = basketball_engine.PRIOR_WEIGHTS
    original = weights["ncaa_m"]
    with _Overrides("ncaa_m", "prior_weight=9.0") as override:
        assert weights["ncaa_m"] == 9.0
        assert override.describe() == "prior_weight=9.0"
    assert weights["ncaa_m"] == original


def test_prior_weight_override_round_trips_the_nhl_scalar():
    original = nhl_engine.PRIOR_WEIGHT
    with _Overrides("nhl", "prior_weight=8.0"):
        assert nhl_engine.PRIOR_WEIGHT == 8.0
    assert nhl_engine.PRIOR_WEIGHT == original


def test_max_home_margin_edge_none_round_trips():
    original = basketball_engine.MAX_HOME_MARGIN_EDGE
    with _Overrides("ncaa_m", "max_home_margin_edge=none"):
        assert basketball_engine.MAX_HOME_MARGIN_EDGE is None
    assert basketball_engine.MAX_HOME_MARGIN_EDGE == original


def test_unknown_key_is_rejected():
    with pytest.raises(ValueError):
        _Overrides("nhl", "magic_number=1.0")


def test_override_that_names_no_engine_constant_fails_loudly():
    # basketball has no OT_HOME_WIN_SHARE: the mapping guard must refuse the
    # override instead of setting a dead attribute nothing reads.
    with pytest.raises(ValueError):
        _Overrides("ncaa_m", "ot_home_win_share=0.9")


def test_base_replay_is_deterministic(tmp_path):
    db_path = _warehouse(tmp_path)
    first, stats_first = replay("nhl", db_path)
    second, stats_second = replay("nhl", db_path)
    assert stats_first == stats_second
    assert first == second
    # Days 3 and 4 clear MIN_SEED_HISTORY (16 and 24 priors); one tie per day
    # is excluded and counted.
    assert len(first) == 14
    assert stats_first["tied_excluded"] == 2


def test_ot_share_override_moves_home_probability_up(tmp_path):
    db_path = _warehouse(tmp_path)
    base, _stats = replay("nhl", db_path)
    with _Overrides("nhl", "ot_home_win_share=0.95"):
        variant, _vstats = replay("nhl", db_path)
    base_by_id = {row["game_id"]: row["p"] for row in base}
    moved = 0
    for row in variant:
        assert row["p"] >= base_by_id[row["game_id"]] - 1e-12
        moved += 1 if row["p"] > base_by_id[row["game_id"]] + 1e-12 else 0
    assert moved == len(variant), "a higher OT home share must lift every ML"


def test_evaluate_pairs_on_shared_fixtures_and_reports_power(tmp_path):
    db_path = _warehouse(tmp_path)
    base, _stats = replay("nhl", db_path)
    with _Overrides("nhl", "ot_home_win_share=0.51"):
        variant, _vstats = replay("nhl", db_path)
    base_by_id = {row["game_id"]: row for row in base}
    rows = [
        {
            "game_id": row["game_id"],
            "day": row["day"],
            "p_base": base_by_id[row["game_id"]]["p"],
            "p_variant": row["p"],
            "y": row["y"],
        }
        for row in variant
        if row["game_id"] in base_by_id
    ]
    result = evaluate(rows, draws=200, seed=20261214)
    assert result["n"] == 14
    assert result["holdout_n"] >= 0
    assert result["mde80_brier"] >= 0.0
    assert result["d_brier_ci"][0] <= result["d_brier_ci"][1]
