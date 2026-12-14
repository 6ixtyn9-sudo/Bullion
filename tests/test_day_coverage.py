"""A position must be able to pay for the siblings it shares the day with.

The day's 25% is divided across the card, so one winner only covers the others if
``odds - 1 >= n - 1``. Two-leg accas clear that; one-leg tickets at 1.5-2.3 cannot.
These cases are the actual soccer cards from 2026-12-09..14, replayed as data.
"""

from bullion.runner import _enforce_day_coverage


def _acca(odds, legs=2):
    return {"leg_count": legs, "combined_decimal_odds": odds, "legs": [{}] * legs}


def _single(odds):
    return _acca(odds, legs=1)


def test_three_one_leg_singles_are_refused():
    """esp.1 2026-12-14: 1.50 / 1.77 / 2.05. A winner pays 0.50-1.05; two rivals cost 2.0."""
    tickets, singles, dropped = _enforce_day_coverage(
        [], [_single(1.50), _single(1.77), _single(2.05)]
    )
    assert tickets == [] and singles == []
    assert len(dropped) == 3


def test_two_leg_accas_at_three_plus_are_kept():
    """eng.1 2026-12-12: 3.13 and 4.61 — each covers the other with room."""
    tickets, singles, dropped = _enforce_day_coverage(
        [_acca(3.13), _acca(4.61)], []
    )
    assert len(tickets) == 2 and singles == [] and dropped == []


def test_the_cheapest_leg_is_dropped_rather_than_the_whole_card():
    """uefa 2026-12-09: 2.53 / 3.46 / 4.03. Two cover each other; 2.53 never could."""
    tickets, _, dropped = _enforce_day_coverage(
        [_acca(2.53), _acca(3.46), _acca(4.03)], []
    )
    assert [t["combined_decimal_odds"] for t in tickets] == [3.46, 4.03]
    assert [t["combined_decimal_odds"] for t in dropped] == [2.53]


def test_a_lone_single_has_no_siblings_to_cover_and_passes():
    tickets, singles, dropped = _enforce_day_coverage([], [_single(1.50)])
    assert tickets == [] and len(singles) == 1 and dropped == []


def test_two_low_odds_singles_cannot_cover_each_other():
    """ger.1 2026-12-11: 1.67 / 1.69. One winner pays 0.67 against a 1.0 loss."""
    _, singles, dropped = _enforce_day_coverage([], [_single(1.67), _single(1.69)])
    assert singles == [] and len(dropped) == 2


def test_a_two_leg_acca_and_a_single_on_the_same_card():
    """The single is the position that goes: at n=2 it needs 2.0 and has 1.71."""
    tickets, singles, dropped = _enforce_day_coverage([_acca(3.10)], [_single(1.71)])
    assert len(tickets) == 1 and singles == [] and len(dropped) == 1
