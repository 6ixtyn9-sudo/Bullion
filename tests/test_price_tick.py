"""Price-only tick: records quotes, freezes nothing.

The point of the script is its omissions, so the tests check those: a snapshot
lands in the warehouse, no receipt directory is touched, and one lane's feed
failure does not cost the others their capture.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from bullion.espn import Scoreboard
from bullion.models import BookQuote, Game, Status
from bullion.store import Store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location(
        "bullion_price_tick", ROOT / "scripts" / "price_tick.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _game(game_id: str, league: str = "nba") -> Game:
    return Game(
        game_id=game_id,
        league=league,
        season="2026",
        home_team_id="h",
        away_team_id="a",
        home_name="Home",
        away_name="Away",
        scheduled_utc="2026-12-11T00:30:00Z",
        status=Status.SCHEDULED,
    )


def _quote(game_id: str) -> BookQuote:
    return BookQuote(
        game_id=game_id,
        book="DraftKings",
        market="total",
        observed_utc="2026-12-11T00:15:00Z",
        side_prices={"over": 1.80, "under": 2.05},
        line=221.5,
        pre_match=True,
    )


def test_records_quotes_and_writes_nothing_else(script, tmp_path, monkeypatch):
    def fake_discover(client, league, day, observed_utc):
        return Scoreboard(games=[_game("g1", league.key)], quotes=[_quote("g1")])

    monkeypatch.setattr(script, "discover", fake_discover)
    store = Store(tmp_path / "bullion.db")
    census = script.run(store, object(), ["nba"], "2026-12-10", "2026-12-11T00:15:00Z")

    assert census["lanes"]["nba"]["recorded"] == 1
    assert len(store.quotes_for_game("g1")) == 1
    assert not (tmp_path / "nba").exists(), "no receipt directory, no card"
    assert list(tmp_path.glob("*.json")) == [], "no card, no performance file"


def test_a_dead_lane_does_not_cost_the_others_their_snapshot(script, tmp_path, monkeypatch):
    def fake_discover(client, league, day, observed_utc):
        if league.key == "nba":
            raise RuntimeError("feed down")
        return Scoreboard(games=[_game("g2", league.key)], quotes=[_quote("g2")])

    monkeypatch.setattr(script, "discover", fake_discover)
    store = Store(tmp_path / "bullion.db")
    census = script.run(store, object(), ["nba", "nhl"], "2026-12-10", "2026-12-11T00:15:00Z")

    assert "feed down" in census["lanes"]["nba"]["error"]
    assert census["lanes"]["nhl"]["recorded"] == 1
    assert len(store.quotes_for_game("g2")) == 1


def test_unknown_lane_is_reported_not_raised(script, tmp_path, monkeypatch):
    monkeypatch.setattr(script, "discover", lambda *a, **k: Scoreboard())
    store = Store(tmp_path / "bullion.db")
    census = script.run(store, object(), ["not_a_lane"], "2026-12-10", "2026-12-11T00:15:00Z")
    assert census["lanes"]["not_a_lane"] == {"error": "unknown lane"}
