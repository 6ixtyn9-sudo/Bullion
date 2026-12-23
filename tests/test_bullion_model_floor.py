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


def _edge_record(profits):
    """One EDGE ticket per value, one per date, settled."""
    record = []
    for i, profit in enumerate(profits):
        date = f"d{i:03d}"
        legs = [{"league": "nba", "market": "total", "grade": 1.0 if profit > 0 else 0.0,
                 "price": 1.909, "p_market": 0.5, "edge": 0.0, "game": f"g{i}", "model_ev": 0.01}]
        record.append({
            "date": date,
            "pool": 1,
            "cards": {"edge": {"tickets": [{"freeze": "night", "legs": legs, "combined": 1.909,
                                            "profit": profit}]},
                      "model": {"tickets": []},
                      "banker": {"tickets": []}},
            "freezes": {},
        })
    return record


def test_the_bar_sweep_anchors_on_the_card_and_calls_an_empty_arm_no_evidence():
    """The anchor is the record itself, so it cannot drift from the card it sweeps."""
    m = _autobet()
    rule = _rule(m, min_ev=0.02)
    record = _edge_record([1.0, 1.2, 0.8, 1.1, 0.9])
    text = m.bar_sweep(record, {"2026-12-09": []}, rule, arms=(0.02, 0.0))
    anchor_line, wider_line = text.splitlines()[3:5]
    assert anchor_line.endswith("LOW SAMPLE")       # five good days are not a candidate
    assert anchor_line.split()[1] == "5"            # the record's own five tickets
    assert wider_line.endswith("NO EVIDENCE")       # the wider arm bet nothing here
    assert "No paired test" in text


def test_the_bar_sweep_verdict_needs_thirty_days_and_the_right_sign():
    m = _autobet()
    rule = _rule(m, min_ev=0.02)

    def verdict(profits):
        return m.bar_sweep(_edge_record(profits), {}, rule, arms=(0.02,)).splitlines()[3]

    assert verdict([1.0, 1.2] * 14).endswith("LOW SAMPLE")
    assert verdict([1.0, 1.2] * 15).endswith("CANDIDATE")
    assert verdict([-1.0, -0.8] * 15).endswith("LOSING")


def test_sweep_units_are_per_one_unit_not_per_card_stake():
    m = _autobet()
    record = _edge_record([1.0])
    record[0]["cards"]["edge"]["tickets"][0].update(profit=4.0, stake=2.0)
    assert m._daily_units(record, "edge") == [2.0]


def test_a_one_day_arm_is_refused_an_interval_rather_than_given_a_wide_one():
    m = _autobet()
    rule = _rule(m, min_ev=0.02)
    text = m.bar_sweep(_edge_record([3.894]), {"2026-12-09": []}, rule, arms=(0.02,))
    row = text.splitlines()[3]
    assert row.endswith("SINGLE DAY")
    assert "n/a" in row


def test_pending_tickets_are_not_counted_as_profit():
    m = _autobet()
    record = _edge_record([1.0])
    record[0]["cards"]["edge"]["tickets"].append(
        {"freeze": "night", "legs": [], "combined": 2.0, "profit": None})
    assert m._daily_units(record, "edge") == [1.0]


def test_the_sweep_grid_starts_at_production_and_reaches_negative_ev():
    """The grid is pre-registered: 0.02 is production, and the negative arms find
    where the card starts firing instead of assuming it never will."""
    m = _autobet()
    assert m.BAR_ARMS[0] == 0.02
    assert min(m.BAR_ARMS) < 0.0
    assert list(m.BAR_ARMS) == sorted(m.BAR_ARMS, reverse=True)


def test_the_census_says_what_was_on_the_slate_and_which_of_it_was_soccer():
    """"We've never seen so many soccer picks" is answerable: count the slate, then
    count the picks, and the share says whether the card chose soccer or was handed it."""
    m = _autobet()
    rule = _rule(m, max_per_league=1, model_min_ev=0.0)
    legs = [
        _leg("2026-12-20", game="a", p=0.55, p_market=0.50, league="esp.1"),
        _leg("2026-12-20", game="b", p=0.55, p_market=0.50, league="nhl"),
    ]
    chosen, combined, _ = m.compose(list(legs), {}, rule, m.CARDS[1])
    for leg in chosen:
        leg["grade"] = 1.0
    record = [{"date": "2026-12-20", "pool": 2,
               "cards": {"edge": {"tickets": []},
                         "model": {"tickets": [{"freeze": "afternoon", "legs": chosen,
                                                "combined": combined, "profit": 0.5}]},
                         "banker": {"tickets": []}},
               "freezes": {}}]
    f = m._card_facets(record, "model")
    assert f["leagues"] == {"nhl": 1, "esp.1": 1} or sum(f["leagues"].values()) == len(chosen)
    assert f["soccer_legs"] == 1
    assert f["soccer_share"] == 1 / len(chosen)
    text = m.facets(record, {"2026-12-20": legs}, rule)
    assert text.splitlines()[1].startswith("SLATE")
    assert "soccer 1 (50%)" in text.splitlines()[1]
    assert "soccer 1 of 2 (50%)" in text


def test_a_pool_with_no_soccer_does_not_divide_by_zero():
    m = _autobet()
    rule = _rule(m)
    text = m.facets([], {}, rule)
    assert "soccer 0 (0%)" in text.splitlines()[1]
    assert "0 of 0 dates" in text.splitlines()[1]
