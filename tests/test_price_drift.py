"""Price drift: the instrument that decides whether an earlier freeze is free.

The question is not "do prices move" — they do. It is "do they move by more than
the edge the model claims", because that share is what an earlier freeze would
spend on the wait. These tests pin the arithmetic, not the warehouse: the real
numbers can only come from CI, where the SQLite db lives.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from bullion.models import BookQuote, Game
from bullion.store import Store

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "price_drift.py"


@pytest.fixture()
def drift():
    spec = importlib.util.spec_from_file_location("price_drift", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _game(*, game_id="g1", league="nba", tip="2026-12-15T00:00:00Z"):
    return Game(
        game_id=game_id,
        league=league,
        season="2026",
        home_team_id="h",
        away_team_id="a",
        home_name="Home",
        away_name="Away",
        scheduled_utc=tip,
    )


def _quote(*, observed, home, away, game_id="g1", market="spread", line=-2.0, book="espn"):
    return BookQuote(
        game_id=game_id,
        book=book,
        market=market,
        observed_utc=observed,
        side_prices={"home": home, "away": away},
        line=line,
        pre_match=True,
    )


def _store(tmp_path, quotes, *, league="nba", games=("g1",)):
    store = Store(tmp_path / "bullion.db")
    for game_id in games:
        store.upsert_game(_game(game_id=game_id, league=league))
    store.record_quotes(quotes, league)
    return store


def test_a_price_held_seven_hours_costs_the_move_it_makes(drift, tmp_path):
    """Early 1.90, close 1.95: the wait cost 2.6% of the price, on that side."""
    store = _store(
        tmp_path,
        [
            _quote(observed="2026-12-14T17:00:00Z", home=1.90, away=1.95),
            _quote(observed="2026-12-14T23:45:00Z", home=1.95, away=1.90),
        ],
    )
    series = drift.snapshot_series(store, "nba", days=3650)
    rows = drift.drift_for_lead(series, 7.0)
    assert len(rows) == 1
    # both sides moved 0.05/1.90..1.95 -> the larger fractional move is the max
    assert rows[0]["drift"] == pytest.approx(0.05 / 1.90, rel=1e-3)
    assert rows[0]["hours_held"] == pytest.approx(6.75, abs=0.01)


def test_a_pinned_price_reads_as_zero_drift(drift, tmp_path):
    store = _store(
        tmp_path,
        [
            _quote(observed="2026-12-14T17:00:00Z", home=1.90, away=1.95),
            _quote(observed="2026-12-14T23:45:00Z", home=1.90, away=1.95),
        ],
    )
    rows = drift.drift_for_lead(drift.snapshot_series(store, "nba", days=3650), 7.0)
    assert rows[0]["drift"] == 0.0


def test_a_fixture_with_one_snapshot_is_not_a_measurement(drift, tmp_path):
    """Nothing moved because nothing was observed twice — not a zero-drift day."""
    store = _store(
        tmp_path, [_quote(observed="2026-12-14T23:45:00Z", home=1.90, away=1.95)]
    )
    assert drift.snapshot_series(store, "nba", days=3650) == []


def test_prices_after_the_tip_never_count(drift, tmp_path):
    """A post-tip snapshot is not a close, however late the freeze would be."""
    store = _store(
        tmp_path,
        [
            _quote(observed="2026-12-14T17:00:00Z", home=1.90, away=1.95),
            _quote(observed="2026-12-15T00:30:00Z", home=2.10, away=1.80),
        ],
    )
    series = drift.snapshot_series(store, "nba", days=3650)
    observed = [moment for item in series for moment, _ in item["snapshots"]]
    assert "2026-12-15T00:30:00Z" not in observed, "the post-tip row is filtered by SQL"
    assert drift.drift_for_lead(series, 7.0) == []


def test_the_summary_reports_the_share_that_eats_the_edge(drift):
    rows = [{"game_id": f"g{i}", "drift": value, "hours_held": 7.0, "lead_hours": 7.0}
            for i, value in enumerate([0.001, 0.005, 0.02, 0.05])]
    summary = drift.summarise(rows, edge=0.03)["7"]
    assert summary["observations"] == 4
    assert summary["share_over_edge"] == pytest.approx(0.25)
    assert summary["share_over_1pct"] == pytest.approx(0.5)
    assert summary["drift_median"] == pytest.approx(0.0125)


def test_an_absent_warehouse_says_so_instead_of_printing_zero(tmp_path, capsys):
    """The db lives in the CI cache. A laptop answer is 'absent', not '0.00%'."""
    spec = importlib.util.spec_from_file_location("price_drift_main", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    code = module.main(["--db", str(tmp_path / "missing.db"), "--json"])
    assert code == 0
    out = capsys.readouterr().out
    assert '"present": false' in out
    assert "Actions cache" in out
