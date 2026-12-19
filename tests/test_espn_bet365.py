"""Bet 365 block pricing on SYNTHETIC_FIXTURE payloads (no live data).

Shapes copied from the LIVE_VERIFIED 2026-12-19 core-odds payloads (eng.1
provider id 2000): prices keyed ``value`` — decimal inside ``odds`` objects,
fraction strings inside ``bettingOdds`` rows — the goal line under
``preMatchOverUnderHandicap`` with ``preMatchGoalLineOver/Under``, and double
chance / scorer boards quoted but unsettleable.

The book was invisible before this: ``decimal_price`` reads American scalars, so
``{"summary": "3/10", "value": 1.3}`` and ``"19/4"`` both fell through to None and
the parser priced exactly zero Bet 365 quotes.
"""

from __future__ import annotations

import pytest

from bullion.espn import _fraction_decimal, parse_scoreboard
from bullion.models import LEAGUES

from .factories import event

OBSERVED = "2026-11-28T09:00:00Z"
ENG = LEAGUES["eng.1"]


def _bet365_offer(**extra):
    payload = {"provider": {"name": "Bet 365", "id": "2000"}}
    payload.update(extra)
    return payload


def _betting_odds(line="3", over="7/8", under="39/40", double_chance=True):
    team_odds = {
        "preMatchFullTimeResultHome": {"oddId": "1", "value": "3/10"},
        "preMatchFullTimeResultDraw": {"oddId": "2", "value": "19/4"},
        "preMatchFullTimeResultAway": {"oddId": "3", "value": "8/1"},
        "preMatchOverUnderHandicap": {"oddId": "4", "value": line},
        "preMatchGoalLineOver": {"oddId": "5", "value": over},
        "preMatchGoalLineUnder": {"oddId": "6", "value": under},
    }
    if double_chance:
        team_odds["preMatchDoubleChanceHomeOrDraw"] = {"oddId": "7", "value": "1/14"}
        team_odds["preMatchDoubleChanceHomeOrAway"] = {"oddId": "8", "value": "1/7"}
        team_odds["preMatchDoubleChanceDrawOrAway"] = {"oddId": "9", "value": "12/5"}
    return {
        "teamOdds": team_odds,
        "playerOdds": {
            "preMatchFirstGoalScorer": [{"oddId": "10", "value": "4/1", "player": "X"}]
        },
    }


def test_fraction_prices_read_as_the_decimal_the_book_published():
    assert _fraction_decimal("19/4") == pytest.approx(5.75)
    assert _fraction_decimal("39/40") == pytest.approx(1.975)
    assert _fraction_decimal("3/10") == pytest.approx(1.3)
    assert _fraction_decimal("8/1") == pytest.approx(9.0)
    assert _fraction_decimal(1.3) == pytest.approx(1.3)
    assert _fraction_decimal("1.54") == pytest.approx(1.54)
    for bad in (None, True, "0/0", 0.5, "even money"):
        assert _fraction_decimal(bad) is None


def test_bet365_1x2_is_priced_from_odds_value_objects():
    offer = _bet365_offer(
        homeTeamOdds={"team": {"$ref": "t"}, "odds": {"summary": "3/10", "value": 1.3}},
        awayTeamOdds={"team": {"$ref": "t"}, "odds": {"summary": "8/1", "value": 9.0}},
        drawOdds={"summary": "19/4", "value": 5.75},
    )
    parsed = parse_scoreboard({"events": [event(offers=[offer])]}, ENG, OBSERVED)
    moneylines = [q for q in parsed.quotes if q.market == "moneyline"]
    assert len(moneylines) == 1
    quote = moneylines[0]
    assert quote.book == "Bet365"
    assert quote.side_prices["home"] == pytest.approx(1.3)
    assert quote.side_prices["away"] == pytest.approx(9.0)
    assert quote.side_prices["draw"] == pytest.approx(5.75)
    assert quote.pre_match


def test_bet365_goal_line_is_quoted_as_a_total():
    offer = _bet365_offer(bettingOdds=_betting_odds())
    parsed = parse_scoreboard({"events": [event(offers=[offer])]}, ENG, OBSERVED)
    totals = [q for q in parsed.quotes if q.market == "total"]
    assert len(totals) == 1
    quote = totals[0]
    assert quote.book == "Bet365"
    assert quote.line == 3.0
    assert quote.side_prices["over"] == pytest.approx(1.875)
    assert quote.side_prices["under"] == pytest.approx(1.975)


def test_bet365_quarter_goal_line_is_named_not_quoted():
    offer = _bet365_offer(bettingOdds=_betting_odds(line="2.75", over="10/11", under="10/11"))
    parsed = parse_scoreboard({"events": [event(offers=[offer])]}, ENG, OBSERVED)
    assert [q for q in parsed.quotes if q.market == "total"] == []
    assert any(gap.field == "pickcenter.line.split" for gap in parsed.gaps)


def test_bet365_double_chance_and_scorer_props_are_named_not_priced():
    offer = _bet365_offer(bettingOdds=_betting_odds())
    parsed = parse_scoreboard({"events": [event(offers=[offer])]}, ENG, OBSERVED)
    fields = {gap.field for gap in parsed.gaps}
    assert "pickcenter.market.doubleChance" in fields
    assert "pickcenter.market.playerOdds" in fields
    assert {q.market for q in parsed.quotes} == {"total"}


def test_bet365_incomplete_goal_line_is_silent_absence_not_a_quote():
    offer = _bet365_offer(bettingOdds={"teamOdds": {"preMatchOverUnderHandicap": {"value": "3"}}})
    parsed = parse_scoreboard({"events": [event(offers=[offer])]}, ENG, OBSERVED)
    assert parsed.quotes == []


def test_draftkings_american_shape_wins_when_a_book_publishes_both():
    offer = _bet365_offer(
        homeTeamOdds={"moneyLine": -135, "odds": {"value": 1.3}},
        awayTeamOdds={"moneyLine": 115, "odds": {"value": 9.0}},
        drawOdds={"summary": "19/4", "value": 5.75},
    )
    parsed = parse_scoreboard({"events": [event(offers=[offer])]}, ENG, OBSERVED)
    quote = next(q for q in parsed.quotes if q.market == "moneyline")
    assert quote.side_prices["home"] == pytest.approx(1.7407407407407407)
    assert quote.side_prices["away"] == pytest.approx(2.15)


def test_an_unrecognised_prematch_market_is_named_once_not_guessed():
    block = _betting_odds(double_chance=False)
    block["teamOdds"]["preMatchTeamShotsOnTarget"] = {"oddId": "11", "value": "6/5"}
    offer = _bet365_offer(bettingOdds=block)
    parsed = parse_scoreboard({"events": [event(offers=[offer])]}, ENG, OBSERVED)
    named = [gap for gap in parsed.gaps if gap.field.endswith("bettingOdds.unclassified")]
    assert len(named) == 1
    assert "preMatchTeamShotsOnTarget" in named[0].reason
    # the price we can settle is still quoted alongside it
    assert any(q.market == "total" for q in parsed.quotes)


def test_the_betting_odds_block_no_longer_raises_a_blanket_ref_gap():
    """Once part of the block is priced, 'referenced but not read' would be a lie."""
    from bullion.espn import _unparsed_market_gaps

    entry = {"provider": {"name": "Bet 365"}, "bettingOdds": _betting_odds()}
    assert _unparsed_market_gaps(entry, "eng.1", "1") == []
    # ...while the prop board, still unread, keeps its gap
    assert [
        gap.field
        for gap in _unparsed_market_gaps(
            {"provider": {"name": "DraftKings"}, "propBets": {"$ref": "u"}}, "eng.1", "1"
        )
    ] == ["pickcenter.market.propBets"]


# --- both teams to score ---------------------------------------------------
# The prop board ships two anonymous rows per fixture, so a side cannot be read
# from it (§ btts_side_labels). A keyed block names its own side, so a parser can
# price BTTS the moment the payload says which row is which.


def test_btts_is_priced_from_a_keyed_block():
    block = _betting_odds(double_chance=False)
    block["teamOdds"]["preMatchBothTeamsToScoreYes"] = {"oddId": "20", "value": "7/5"}
    block["teamOdds"]["preMatchBothTeamsToScoreNo"] = {"oddId": "21", "value": "4/6"}
    parsed = parse_scoreboard(
        {"events": [event(offers=[_bet365_offer(bettingOdds=block)])]}, ENG, OBSERVED
    )
    quote = next(q for q in parsed.quotes if q.market == "btts")
    assert quote.book == "Bet365"
    assert quote.side_prices["yes"] == pytest.approx(2.4)
    assert quote.side_prices["no"] == pytest.approx(1.6666666666666665)
    # a named market is not an unclassified one
    assert not any("unclassified" in gap.field for gap in parsed.gaps)


def test_btts_is_not_priced_when_only_one_side_is_present():
    block = _betting_odds(double_chance=False)
    block["teamOdds"]["preMatchBothTeamsToScoreYes"] = {"value": "7/5"}
    parsed = parse_scoreboard(
        {"events": [event(offers=[_bet365_offer(bettingOdds=block)])]}, ENG, OBSERVED
    )
    assert [q for q in parsed.quotes if q.market == "btts"] == []


def test_btts_sides_come_from_keys_never_from_row_order():
    from bullion.espn import btts_sides_from_keys

    assert btts_sides_from_keys({"preMatchBothTeamsToScoreNo": {"value": 1.6},
                                 "preMatchBothTeamsToScoreYes": {"value": 2.4}}) == [
        {"label": "yes", "price": 2.4},
        {"label": "no", "price": 1.6},
    ]
    # the anonymous prop-board shape names nothing, so nothing is returned
    assert btts_sides_from_keys({"side": "over", "current": {"value": 1.52}}) is None
