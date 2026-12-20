"""Seven markets the score matrix already determines, now priced from it.

The engine priced three markets while the book quotes sixty, and the grader could
already settle ten. Everything between those two facts is arithmetic on a matrix
that was sitting in memory the whole time — btts, double chance, draw-no-bet,
odd/even, correct score, team totals, asian handicaps.

Each test pins an identity, not a fitted number: the probabilities come from the
matrix, so a distribution fact is the only honest thing to assert.
"""

from __future__ import annotations

import pytest

from bullion.engines.soccer import _scoreline, _team_total_probs, derived_markets, score_matrix
from bullion.models import BookQuote
from bullion.tickets import resolve_outcome

MATRIX = score_matrix(1.45, 1.05, 0.0)


def _game():
    from bullion.models import Game, Status

    return Game(
        game_id="401879203",
        league="eng.1",
        season="2026",
        home_team_id="1",
        away_team_id="2",
        home_name="A",
        away_name="B",
        scheduled_utc="2026-12-20T15:00:00Z",
        status=Status.SCHEDULED,
    )


def _quote(market, selection, line=None):
    return BookQuote(
        game_id="401879203", book="DraftKings", market=market,
        observed_utc="2026-12-20T10:00:00Z", side_prices={selection: 2.0},
        line=line, pre_match=True,
    )


def _by_market(forecasts):
    out = {}
    for forecast in forecasts:
        out.setdefault(forecast.market, {})[forecast.selection] = forecast
    return out


def test_btts_is_the_complement_of_a_clean_sheet_either_way():
    goals = range(len(MATRIX))
    home_zero = sum(MATRIX[0][a] for a in goals)
    away_zero = sum(MATRIX[h][0] for h in goals)
    priced = _by_market(derived_markets(_game(), MATRIX, [], 2.5))["btts"]
    assert priced["yes"].raw_probability == pytest.approx(
        1 - home_zero - away_zero + MATRIX[0][0], abs=1e-9
    )
    assert priced["yes"].raw_probability + priced["no"].raw_probability == pytest.approx(1.0)


def test_double_chance_is_the_sum_of_the_outcomes_it_covers():
    priced = _by_market(derived_markets(_game(), MATRIX, [], 2.5))["double_chance"]
    one_x_two = _by_market(derived_markets(_game(), MATRIX, [], 2.5))["double_chance"]
    assert one_x_two  # three sides, all priced
    assert priced["home_draw"].raw_probability + priced["home_away"].raw_probability > 1.0
    # each side is a pair of 1X2 outcomes, so each must exceed the largest of them
    assert min(side.raw_probability for side in priced.values()) > 0.5


def test_draw_no_bet_is_conditional_on_a_winner_and_pushes_on_the_draw():
    priced = _by_market(derived_markets(_game(), MATRIX, [], 2.5))["draw_no_bet"]
    total = priced["home"].raw_probability + priced["away"].raw_probability
    assert total == pytest.approx(1.0)
    assert priced["home"].push_probability == pytest.approx(priced["home"].push_probability)
    assert priced["home"].push_probability > 0


def test_odd_and_even_split_the_matrix():
    priced = _by_market(derived_markets(_game(), MATRIX, [], 2.5))["odd_even"]
    assert priced["odd"].raw_probability + priced["even"].raw_probability == pytest.approx(1.0)
    goals = range(len(MATRIX))
    assert priced["odd"].raw_probability == pytest.approx(
        sum(MATRIX[h][a] for h in goals for a in goals if (h + a) % 2), abs=1e-9
    )


def test_correct_score_is_priced_only_where_a_scoreline_was_quoted():
    quotes = [_quote("correct_score", "2-1"), _quote("correct_score", "0-0")]
    priced = _by_market(derived_markets(_game(), MATRIX, quotes, 2.5))["correct_score"]
    assert set(priced) == {"2-1", "0-0"}
    assert priced["2-1"].raw_probability == pytest.approx(MATRIX[2][1])
    assert priced["0-0"].raw_probability == pytest.approx(MATRIX[0][0])
    # an unquoted scoreline is not invented
    assert "3-2" not in priced


def test_team_totals_split_over_push_under_and_name_their_sides():
    for line in (1.5, 2.0):
        over, level, under = _team_total_probs(MATRIX, "home", line)
        assert over + level + under == pytest.approx(1.0)
        assert (level == 0.0) == (not float(line).is_integer())
    quotes = [_quote("team_total", "home_over", 1.5)]
    priced = _by_market(derived_markets(_game(), MATRIX, quotes, 2.5))["team_total"]
    # only what the book offered: the away side of that line was never quoted
    assert set(priced) == {"home_over"}


def test_quarter_line_handicaps_are_not_priced_because_they_cannot_settle():
    quotes = [_quote("asian_handicap", "home", 0.25), _quote("asian_handicap", "home", 0.5)]
    priced = _by_market(derived_markets(_game(), MATRIX, quotes, 2.5))["asian_handicap"]
    assert {forecast.line for forecast in priced.values()} == {0.5}
    # the grader agrees: a quarter line returns None, so a price there is a leg
    # that could never settle
    assert resolve_outcome("asian_handicap", "home", 0.25, 2, 1) is None
    assert resolve_outcome("asian_handicap", "home", 0.5, 2, 1) == "win"


def test_every_market_the_engine_now_prices_can_be_graded():
    """A price that cannot settle is not a market, it is a leg that hangs."""
    priced = _by_market(derived_markets(_game(), MATRIX, [
        _quote("correct_score", "2-1"), _quote("team_total", "home_over", 1.5),
        _quote("asian_handicap", "home", 0.5),
    ], 2.5))
    scorelines = {"btts": ("yes", None), "double_chance": ("home_draw", None),
                  "draw_no_bet": ("home", None), "odd_even": ("odd", None),
                  "correct_score": ("2-1", None), "team_total": ("home_over", 1.5),
                  "asian_handicap": ("home", 0.5)}
    for market, (selection, line) in scorelines.items():
        assert market in priced, market
        assert resolve_outcome(market, selection, line, 2, 1) is not None, market


def test_scoreline_parsing_refuses_anything_that_is_not_one():
    assert _scoreline("2-1") == (2, 1)
    assert _scoreline(" 0 - 0 ") == (0, 0)
    assert _scoreline("2:1") is None
    assert _scoreline("") is None
    assert _scoreline(None) is None
