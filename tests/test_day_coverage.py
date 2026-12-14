"""A card must be able to pay for itself.

The day's 25% is divided across the card, so one winner covers the others only if
``odds - 1 >= n - 1``: a three-position day needs 3.0 each, a two-position day 2.0
each. These are the actual soccer cards from 2026-12-09..14, plus the shapes that
showed an earlier version of the rule destroying cards it did not need to.
"""

from bullion.runner import _enforce_day_coverage

LIMIT = 3


def _acca(odds, legs=2):
    return {"leg_count": legs, "combined_decimal_odds": odds, "legs": [{}] * legs}


def _single(odds):
    return _acca(odds, legs=1)


def _prices(rows):
    return [row["combined_decimal_odds"] for row in rows]


def test_three_one_leg_singles_are_refused():
    """esp.1 2026-12-14: 1.50 / 1.77 / 2.05. A winner pays 0.50-1.05; two rivals cost 2.0."""
    tickets, singles, dropped = _enforce_day_coverage(
        [], [_single(1.50), _single(1.77), _single(2.05)], limit=LIMIT
    )
    assert tickets == [] and singles == []
    assert len(dropped) == 3


def test_a_lone_single_must_still_cover_a_full_card():
    """A single stands in for an acca, so it has to cover the card it replaces."""
    _, singles, dropped = _enforce_day_coverage([], [_single(1.50)], limit=LIMIT)
    assert singles == [] and len(dropped) == 1
    # At 3.0 it could cover two siblings, which is what the card is built for.
    _, singles, dropped = _enforce_day_coverage([], [_single(3.20)], limit=LIMIT)
    assert _prices(singles) == [3.20] and dropped == []


def test_two_leg_accas_at_three_plus_are_kept():
    """eng.1 2026-12-12: 3.13 and 4.61 — each covers the other with room."""
    tickets, singles, dropped = _enforce_day_coverage(
        [_acca(3.13), _acca(4.61)], [], limit=LIMIT
    )
    assert _prices(tickets) == [3.13, 4.61] and singles == [] and dropped == []


def test_a_lone_acca_is_kept_whatever_it_pays():
    """esp.1 2026-12-13: one 3.10 acca on the card, nothing beside it to cover."""
    tickets, _, dropped = _enforce_day_coverage([_acca(3.10)], [], limit=LIMIT)
    assert _prices(tickets) == [3.10] and dropped == []


def test_only_the_position_that_fails_is_dropped():
    """uefa 2026-12-09: 2.53 / 3.46 / 4.03. Two cover each other; 2.53 never could."""
    tickets, _, dropped = _enforce_day_coverage(
        [_acca(2.53), _acca(3.46), _acca(4.03)], [], limit=LIMIT
    )
    assert _prices(tickets) == [3.46, 4.03]
    assert _prices(dropped) == [2.53]


def test_a_card_shrinks_by_exactly_as_much_as_the_rule_requires():
    """2.9 / 2.95 / 4.2 is a good two-position day, and must not collapse to one.

    The first version of this rule dropped every failing position in a pass, so
    this card became a single 4.2: two legitimate positions deleted to fix one.
    """
    tickets, _, dropped = _enforce_day_coverage(
        [_acca(2.9), _acca(2.95), _acca(4.2)], [], limit=LIMIT
    )
    assert _prices(tickets) == [2.95, 4.2]
    assert _prices(dropped) == [2.9]


def test_two_low_odds_singles_cannot_cover_each_other():
    """ger.1 2026-12-11: 1.67 / 1.69. One winner pays 0.67 against a 1.0 loss."""
    _, singles, dropped = _enforce_day_coverage(
        [], [_single(1.67), _single(1.69)], limit=LIMIT
    )
    assert singles == [] and len(dropped) == 2


def test_a_cheap_single_beside_an_acca_is_dropped():
    tickets, singles, dropped = _enforce_day_coverage(
        [_acca(3.10)], [_single(1.71)], limit=LIMIT
    )
    assert _prices(tickets) == [3.10] and singles == [] and len(dropped) == 1


def test_a_full_card_of_three_at_three_keeps_everything():
    tickets, _, dropped = _enforce_day_coverage(
        [_acca(3.0), _acca(3.0), _acca(3.0)], [], limit=LIMIT
    )
    assert len(tickets) == 3 and dropped == []
