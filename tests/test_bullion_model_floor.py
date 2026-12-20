"""MODEL's EV floor is off until someone turns it on, and every facet is counted.

MODEL used to have no floor at all: it ordered legs and never refused one, so a
late freeze whose board held nothing but negative-EV games still produced a
ticket. On 2026-12-19 the night card took a cfb spread the model rated -28%, the
last of twelve games, because ``max_per_league = 1`` left it the only other one.

These tests pin three things: the default changes nothing (every receipt in the
vault was built without a floor), the floor refuses exactly the legs it names,
and the census counts the facets a reader would otherwise have to trust.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path


def _autobet():
    path = Path(__file__).resolve().parents[1] / "scripts" / "bullion_autobet.py"
    spec = importlib.util.spec_from_file_location("bullion_autobet_floor_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _leg(date: str, *, game: str, p: float, p_market: float, price: float = 1.90,
         league: str = "ncaa_m") -> dict:
    return {
        "date": date,
        "league": league,
        "market": "moneyline",
        "game": game,
        "selection": "home",
        "line": None,
        "p": p,
        "p_market": p_market,
        "edge": (p - p_market) * 100.0,
        "price": price,
        "book": "DraftKings",
        "cutoff": f"{date}T10:00:00Z",
        "tip": f"{date}T18:00:00Z",
        "grade": None,
        "is_fallback": False,
        "badge": None,
        "close": None,
        "forecast_id": f"{date}-{game}",
    }


def _rule(m, **overrides):
    base = {name: getattr(m.Rule(), name) for name in m._rule_fields()}
    base.update(overrides)
    return m.Rule(**base)


def test_the_floor_is_off_by_default_so_the_vault_still_reproduces():
    m = _autobet()
    assert m.Rule.model_min_ev == 0.0
    assert m.Rule().model_min_ev == 0.0


def test_with_no_floor_a_negative_leg_still_reaches_the_card():
    """The behaviour this whole change exists to make visible, and to keep off."""
    m = _autobet()
    rule = _rule(m, max_per_league=1, model_min_ev=0.0)
    legs = [
        _leg("2026-12-19", game="a", p=0.52, p_market=0.50),
        _leg("2026-12-19", game="b", p=0.30, p_market=0.50, league="cfb"),
    ]
    chosen, _, _ = m.compose(list(legs), {}, rule, m.CARDS[1])
    assert [leg["game"] for leg in chosen] == ["a", "b"]
    assert min(leg["model_ev"] for leg in chosen) < 0.0


def test_with_a_floor_that_leg_is_refused_and_a_thin_freeze_becomes_no_bet():
    m = _autobet()
    rule = _rule(m, max_per_league=1, model_min_ev=0.02)
    legs = [
        _leg("2026-12-19", game="a", p=0.52, p_market=0.50),
        _leg("2026-12-19", game="b", p=0.30, p_market=0.50, league="cfb"),
    ]
    chosen, _, _ = m.compose(list(legs), {}, rule, m.CARDS[1])
    # one qualifying leg is not a ticket: MODEL needs two, so the freeze is a no bet
    assert len(chosen) < m.CARDS[1].min_legs


def test_the_floor_is_on_the_number_model_ranks_on_not_on_vig():
    """Flooring on ``ev`` would refuse everything: it is negative on every leg."""
    m = _autobet()
    rule = _rule(m, max_per_league=1, model_min_ev=0.02)
    legs = [
        _leg("2026-12-19", game="a", p=0.60, p_market=0.50),
        _leg("2026-12-19", game="b", p=0.58, p_market=0.50, league="cfb"),
    ]
    chosen, _, _ = m.compose(list(legs), {}, rule, m.CARDS[1])
    assert len(chosen) == 2, "a card whose legs beat the market must survive its own floor"
    for leg in chosen:
        assert leg["ev"] < 0.0 < leg["model_ev"]


def test_before_the_fade_date_the_floor_follows_the_ranking_into_points():
    """Pre-2026-12-14 legs have no ``model_ev``; the ranking is claimed edge."""
    m = _autobet()
    rule = _rule(m, max_per_league=1, model_min_ev=0.02)
    legs = [
        _leg("2026-12-10", game="a", p=0.55, p_market=0.50),  # +5.0 pp
        _leg("2026-12-10", game="b", p=0.44, p_market=0.50),  # -6.0 pp
    ]
    chosen, _, _ = m.compose(list(legs), {}, rule, m.CARDS[1])
    assert [leg["game"] for leg in chosen] == ["a"]


def test_the_census_counts_the_facets_instead_of_describing_them():
    m = _autobet()
    rule = _rule(m, max_per_league=1, model_min_ev=0.0)
    legs = [
        _leg("2026-12-19", game="a", p=0.55, p_market=0.50),   # model EV +
        _leg("2026-12-19", game="b", p=0.30, p_market=0.50, league="cfb"),  # model EV -
    ]
    chosen, combined, _ = m.compose(list(legs), {}, rule, m.CARDS[1])
    for leg in chosen:
        leg["grade"] = 1.0
    record = [{
        "date": "2026-12-19",
        "pool": 2,
        "cards": {
            "edge": {"tickets": []},
            "model": {"tickets": [{"freeze": "night", "legs": chosen, "combined": combined,
                                   "profit": combined - 1.0}]},
            "banker": {"tickets": []},
        },
        "freezes": {},
    }]
    record[0]["cards"]["model"]["tickets"][0]["profit"] = 0.5
    text = m.facets(record, {"2026-12-19": legs}, rule)
    assert "chosen with model EV < 0: 1 (50%)" in text
    assert "tickets built only from those: 0" in text
    assert "WITH MODEL floor" in text
    # the shadow run is reported per card, under its own name
    assert "banker" in text.split("WITH MODEL floor", 1)[1]


def test_a_rule_can_be_copied_from_its_own_fields():
    m = _autobet()
    fields = m._rule_fields()
    assert "model_min_ev" in fields
    rule = m.Rule(**{name: getattr(m.Rule(), name) for name in fields})
    assert rule.model_min_ev == m.Rule.model_min_ev


def test_a_tick_writes_the_card_and_nothing_else(tmp_path):
    """The census is on demand (``--facets``); the commit stream carries the card."""
    m = _autobet()
    written = m.write_card(tmp_path, [{"date": "2026-12-19"}], "CARD\n")
    assert written.name == "auto_ticket_2026-12-19.txt"
    assert sorted(path.name for path in (tmp_path / "bullion").iterdir()) == [
        "auto_ticket_2026-12-19.txt"
    ]
    assert not hasattr(m, "write_artifacts"), "the census file is gone, not merely unused"


def test_the_census_does_not_mutate_the_record_it_describes(tmp_path):
    """The shadow run writes on the legs it composes; it must not write on ours."""
    m = _autobet()
    rule = _rule(m, max_per_league=1)
    legs = [
        _leg("2026-12-19", game="a", p=0.55, p_market=0.50),
        _leg("2026-12-19", game="b", p=0.30, p_market=0.50, league="cfb"),
    ]
    chosen, combined, _ = m.compose(list(legs), {}, rule, m.CARDS[1])
    for leg in chosen:
        leg["grade"] = 1.0
    record = [{"date": "2026-12-19", "pool": 2,
               "cards": {"edge": {"tickets": []},
                         "model": {"tickets": [{"freeze": "night", "legs": chosen,
                                                "combined": combined, "profit": 0.5}]},
                         "banker": {"tickets": []}},
               "freezes": {}}]
    snapshot = [(leg.get("model_ev"), leg.get("field_games"), leg.get("field_rank")) for leg in legs]
    m.facets(record, {"2026-12-19": legs}, rule)
    assert [(leg.get("model_ev"), leg.get("field_games"), leg.get("field_rank")) for leg in legs] == snapshot
