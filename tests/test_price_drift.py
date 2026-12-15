"""Price drift, read from the two endpoints the store already defines.

The instrument answers "what would an earlier freeze cost" without measuring any
prices itself: the opening and closing readers already exist, already carry the
same tip bound, and are already what the calibration book scores the model
against. These tests pin the reuse, and the bound it rests on.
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


def _quote(*, observed, home, away, line=-2.0, book="espn", game_id="g1"):
    return BookQuote(
        game_id=game_id,
        book=book,
        market="spread",
        observed_utc=observed,
        side_prices={"home": home, "away": away},
        line=line,
        pre_match=True,
    )


def _store(tmp_path, quotes, *, league="nba"):
    store = Store(tmp_path / "bullion.db")
    games = {quote.game_id for quote in quotes} or {"g1"}
    for game_id in games:
        store.upsert_game(
            Game(
                game_id=game_id,
                league=league,
                season="2026",
                home_team_id="h",
                away_team_id="a",
                home_name="Home",
                away_name="Away",
                scheduled_utc="2026-12-15T00:00:00Z",
            )
        )
    store.record_quotes(quotes, league)
    return store


def test_drift_is_read_from_the_open_and_the_close(drift, tmp_path):
    """Open 1.90/1.95, close 1.95/1.90: the line travelled 2.6% on its longest side."""
    store = _store(
        tmp_path,
        [
            _quote(observed="2026-12-14T09:15:00Z", home=1.90, away=1.95),
            _quote(observed="2026-12-14T17:15:00Z", home=1.92, away=1.93),
            _quote(observed="2026-12-14T23:45:00Z", home=1.95, away=1.90),
        ],
    )
    rows = drift.drift_rows(store, "nba")
    assert len(rows) == 1
    assert rows[0]["drift"] == pytest.approx(0.05 / 1.90, rel=1e-3)
    assert rows[0]["opening"]["home"] == pytest.approx(1.90)
    assert rows[0]["closing"]["home"] == pytest.approx(1.95)


def test_a_line_that_never_moved_reads_zero(drift, tmp_path):
    store = _store(
        tmp_path,
        [
            _quote(observed="2026-12-14T09:15:00Z", home=1.90, away=1.95),
            _quote(observed="2026-12-14T23:45:00Z", home=1.90, away=1.95),
        ],
    )
    assert drift.drift_rows(store, "nba")[0]["drift"] == 0.0


def test_a_single_snapshot_is_no_movement_not_missing_evidence(drift, tmp_path):
    """The opening reader's own contract: open == close, and the drift is zero."""
    store = _store(tmp_path, [_quote(observed="2026-12-14T23:45:00Z", home=1.90, away=1.95)])
    rows = drift.drift_rows(store, "nba")
    assert len(rows) == 1
    assert rows[0]["drift"] == 0.0


def test_a_post_tip_snapshot_cannot_become_a_close(drift, tmp_path):
    store = _store(
        tmp_path,
        [
            _quote(observed="2026-12-14T09:15:00Z", home=1.90, away=1.95),
            _quote(observed="2026-12-15T00:30:00Z", home=2.10, away=1.80),
        ],
    )
    rows = drift.drift_rows(store, "nba")
    assert rows[0]["drift"] == 0.0, "the post-tip row is excluded by the store's own bound"


def test_the_share_over_the_edge_is_what_the_wait_would_spend(drift):
    rows = [
        {"game_id": f"g{i}", "market": "spread", "drift": value}
        for i, value in enumerate([0.001, 0.005, 0.02, 0.05])
    ]
    summary = drift.summarise(rows, edge=0.03)
    assert summary["observations"] == 4
    assert summary["share_over_edge"] == pytest.approx(0.25)
    assert summary["share_over_1pct"] == pytest.approx(0.5)
    assert summary["drift_median"] == pytest.approx(0.0125)


def test_an_absent_warehouse_says_so_instead_of_printing_zero(tmp_path, capsys):
    code = SCRIPT.exists() and importlib.util.spec_from_file_location(
        "price_drift_main", SCRIPT
    )
    module = importlib.util.module_from_spec(code)
    assert code and code.loader
    code.loader.exec_module(module)
    assert module.main(["--db", str(tmp_path / "missing.db"), "--json"]) == 0
    out = capsys.readouterr().out
    assert '"present": false' in out
    assert "Actions cache" in out
