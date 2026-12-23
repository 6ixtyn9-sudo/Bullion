"""EDGE bets on a cell's observed edge, forward-only.

Its bar used to be held against the shrunk edge, which no cell could reach, so the
card never placed a ticket. The bar is unchanged; what it reads is not.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _autobet():
    path = Path(__file__).resolve().parents[1] / "scripts" / "bullion_autobet.py"
    spec = importlib.util.spec_from_file_location("bullion_autobet_edge_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BEFORE, FROM = "2026-12-23", "2026-12-24"


def _leg(date=FROM, league="nba", game="a", **extra):
    return {
        "date": date, "league": league, "market": "moneyline", "game": game,
        "home": "H", "away": "A", "selection": "home", "line": None, "book": "DraftKings",
        "p": 0.55, "p_market": 0.50, "edge": 5.0, "price": 1.909,
        "cutoff": f"{date}T10:00:00Z", "tip": f"{date}T18:00:00Z",
        "grade": None, "is_fallback": False, **extra,
    }


def _stat(m, raw, shrunk=0.5, n=40):
    """A cell that is flat overall and ``raw`` ahead on the side the model prefers."""
    def cell(raw_pp, shrunk_pp):
        return m.CellStat(n=n, games=n, class_edge_pp=shrunk_pp, raw_class_edge_pp=raw_pp,
                          raw_class_edge_se=8.0, raw_slope=0.0, market_p=0.5)

    stat = cell(0.0, 0.0)
    stat.preferred = cell(raw, shrunk)
    return stat


def _edge(m, legs, stats):
    spec = next(s for s in m.CARDS if s.key == "edge")
    return [leg["game"] for leg in m.compose(legs, stats, m.Rule(), spec)[0]]


def test_a_leading_cell_is_bet_from_the_effective_date_and_not_before():
    m = _autobet()
    stats = {("nba", "moneyline"): _stat(m, raw=6.0)}
    assert m.EDGE_OBSERVED_FROM == FROM
    assert _edge(m, [_leg(BEFORE)], stats) == []
    assert _edge(m, [_leg(FROM)], stats) == ["a"]


@pytest.mark.parametrize("raw, bets", [(3.0, False), (4.0, True), (-6.0, False)])
def test_the_bar_is_still_two_per_cent_after_the_vig(raw, bets):
    """At 1.909 on a 50% market, 3 pp is +1.2% and 4 pp is +3.1%."""
    m = _autobet()
    assert bool(_edge(m, [_leg()], {("nba", "moneyline"): _stat(m, raw=raw)})) is bets


def test_a_cell_without_enough_legs_has_no_lead_to_follow():
    m = _autobet()
    assert _edge(m, [_leg()], {}) == []
    for n, bets in ((9, []), (10, ["a"])):
        assert _edge(m, [_leg()], {("nba", "moneyline"): _stat(m, raw=30.0, shrunk=0.0, n=n)}) == bets


def test_better_evidence_outranks_a_bigger_noisy_lead():
    m = _autobet()
    stats = {
        ("nba", "moneyline"): _stat(m, raw=6.0, shrunk=1.4, n=72),
        ("eng.1", "moneyline"): _stat(m, raw=9.5, shrunk=0.4, n=10),
    }
    legs = [_leg(league="eng.1", game="noisy"), _leg(league="nba", game="evidenced")]
    assert _edge(m, legs, stats) == ["evidenced", "noisy"]


def test_a_single_sided_price_is_still_refused():
    m = _autobet()
    stats = {("nba", "moneyline"): _stat(m, raw=6.0)}
    assert _edge(m, [_leg(is_fallback=True)], stats) == []


def test_the_header_describes_the_rule_the_date_ran_under():
    m = _autobet()
    spec = next(s for s in m.CARDS if s.key == "edge")
    for date, proven in ((BEFORE, True), (FROM, False)):
        record = m.walk_forward({date: [_leg(date)]}, m.Rule())
        text = "\n".join(m._card_block(record, m.Rule(), spec))
        assert ("proven an edge over the market" in text) is proven
        assert ("nothing proven yet" in text) is proven


def test_the_side_the_model_rates_below_the_market_is_never_bet():
    m = _autobet()
    stats = {("nba", "moneyline"): _stat(m, raw=6.0)}
    against = _leg(p=0.45, selection="away", price=2.4)
    assert _edge(m, [against], stats) == []
    spec = next(s for s in m.CARDS if s.key == "edge")
    chosen, _, _ = m.compose([against, _leg()], stats, m.Rule(), spec)
    assert [leg["selection"] for leg in chosen] == ["home"]


def test_a_lead_made_by_the_other_side_does_not_qualify_the_cell():
    """ger.1 spreads: ahead overall, behind on the side the model picked."""
    m = _autobet()
    stat = _stat(m, raw=-23.0)
    stat.raw_class_edge_pp = 6.0
    assert _edge(m, [_leg()], {("nba", "moneyline"): stat}) == []


def test_both_sides_of_a_game_cancel_in_the_cell_but_not_in_its_preferred_record():
    m = _autobet()
    legs = []
    for i in range(12):
        legs.append(_leg(BEFORE, game=str(i), grade=1.0))
        legs.append(_leg(BEFORE, game=str(i), grade=0.0, p=0.45, selection="away"))
    stat = m.cell_stats(legs, 4.0)[("nba", "moneyline")]
    assert stat.raw_class_edge_pp == pytest.approx(0.0)
    assert (stat.preferred.n, stat.preferred.raw_class_edge_pp) == (12, pytest.approx(50.0))
