"""The capability table has to match the code, or the audit lies.

``MARKET_GATES`` is what the surface census reports as "what still needs to be
built". It drifted twice: BTTS gained a keyed parser while the table still said
"no parser", and every half-time, corner, card, timeline and player-stat family
still said the data was not kept while the summary payload had started being
stored. A stale blocker list is worse than none — it hides work that is done and
misattributes work that is not.
"""

from __future__ import annotations

from bullion.espn import (
    MARKET_GATES,
    TRACKED_MARKETS,
    btts_side_labels,
    btts_sides_from_keys,
)

GATE_KEYS = {"parsed", "graded", "priced", "needs"}


def test_every_gate_is_fully_specified():
    for name, gate in MARKET_GATES.items():
        assert set(gate) == GATE_KEYS, name
        for key in ("parsed", "graded", "priced"):
            assert isinstance(gate[key], bool), (name, key)
        assert isinstance(gate["needs"], str), name


def test_a_family_that_cannot_be_traded_says_what_is_missing():
    for name, gate in MARKET_GATES.items():
        complete = gate["parsed"] and gate["graded"] and gate["priced"]
        if not complete:
            assert gate["needs"].strip(), f"{name} is blocked but names no blocker"


def test_nothing_tracked_is_missing_from_the_table():
    assert [m for m in TRACKED_MARKETS if m not in MARKET_GATES] == []


def test_the_core_four_are_tradable_and_say_nothing_missing():
    for name in ("moneyline", "spread", "total"):
        gate = MARKET_GATES[name]
        assert gate["parsed"] and gate["graded"] and gate["priced"]
        assert gate["needs"] == ""


def test_btts_is_parsed_only_where_the_payload_names_its_sides():
    gate = MARKET_GATES["btts"]
    assert gate["parsed"] and gate["graded"] and gate["priced"]
    # the capability is real for a keyed block ...
    assert btts_sides_from_keys(
        {"preMatchBothTeamsToScoreYes": {"value": "7/5"}, "preMatchBothTeamsToScoreNo": {"value": "4/6"}}
    ) is not None
    # ... and still refuses the anonymous prop-board shape, which is why the
    # gate carries a residual note instead of claiming the family is finished.
    assert gate["needs"].strip()
    assert btts_side_labels([{"side": "over", "current": {"value": 1.52}}, {"side": "under", "current": {"value": 2.6}}])["labelled"] is False


def test_stored_evidence_is_not_reported_as_missing_evidence():
    # These families were blocked on "we keep none of this". We keep it now; the
    # blocker moved to the parser, and the table must say so rather than keep
    # claiming the data does not exist.
    for name in ("corners_total", "cards", "first_half_total", "win_from_behind", "goalscorer"):
        needs = MARKET_GATES[name]["needs"]
        assert "game_details" in needs, (name, needs)
        assert "we keep none" not in needs
