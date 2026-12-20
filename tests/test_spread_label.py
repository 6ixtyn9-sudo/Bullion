"""The number beside a spread pick must be the handicap that pick carries.

On 2026-12-19 the cross-league card printed::

    cfb  Miami Hurricanes vs Texas Tech Red Raiders  SPREAD -7.5 AWAY  @1.909  · ✅ WIN

Miami were the home favourites (moneyline 1.328 against 3.450, about 72% devigged),
so the stored line ``-7.5`` was Miami's and Texas Tech were **getting** 7.5. The
grade used ``+7.5`` and the ticket said WIN; the label said ``-7.5`` and reads as
"Texas Tech must win by eight", so checking the score gives a loss. The grade was
right and the label was wrong, which is the worst possible split: a reader cannot
tell a settled bet from a mislabelled one.
"""

from bullion.tickets import pick_line, resolve_outcome


def test_an_away_pick_prints_the_handicap_it_gets_not_the_home_one():
    # Miami -7.5 at home means Texas Tech +7.5 away.
    assert pick_line(-7.5, "spread", "away") == 7.5
    assert pick_line(-7.5, "spread", "home") == -7.5


def test_the_label_and_the_grade_agree_about_which_side_needs_the_eight():
    """A home win by seven is the boundary: the away side covers, the home does not."""
    line = -7.5  # home favourite
    home_won_by_7 = (31, 24)
    for selection, expectation in (("away", "win"), ("home", "loss")):
        grade = resolve_outcome("spread", selection, line, *home_won_by_7)
        assert grade == expectation, selection
        # the printed number is on the side the grade just rewarded
        printed = pick_line(line, "spread", selection)
        assert (printed > 0) is (expectation == "win"), selection

    home_won_by_8 = (32, 24)
    assert resolve_outcome("spread", "away", line, *home_won_by_8) == "loss"
    assert resolve_outcome("spread", "home", line, *home_won_by_8) == "win"


def test_the_two_sides_of_a_spread_are_mirror_images():
    for line in (-35.5, -7.5, -1.5, 0.5, 6.5, 10.5):
        home = pick_line(line, "spread", "home")
        away = pick_line(line, "spread", "away")
        assert home == -away, line


def test_a_level_line_is_zero_on_both_sides():
    # "-0" in a ticket reads as a negative handicap that does not exist
    assert pick_line(0, "spread", "away") == 0.0
    assert abs(pick_line(0, "spread", "away")) == 0.0


def test_totals_and_moneylines_are_untouched():
    assert pick_line(150.5, "total", "over") == 150.5
    assert pick_line(150.5, "total", "under") == 150.5
    assert pick_line(None, "moneyline", "home") is None
    assert pick_line(7.5, "moneyline", "home") is None


def test_an_asian_handicap_follows_the_same_convention():
    """``resolve_outcome`` grades it as ``home + line - away``, like a spread."""
    assert pick_line(0.5, "asian_handicap", "away") == -0.5
    assert pick_line(-0.5, "asian_handicap", "away") == 0.5
    assert pick_line(0.5, "asian_handicap", "home") == 0.5


def test_the_rendered_ticket_and_the_card_use_the_same_rule():
    from bullion.tickets import _selection_label

    label = _selection_label({"market": "spread", "selection": "away", "line": -7.5})
    assert label == "SPREAD +7.5 -> AWAY", label
    home = _selection_label({"market": "spread", "selection": "home", "line": -7.5})
    assert home == "SPREAD -7.5 -> HOME", home
    total = _selection_label({"market": "total", "selection": "over", "line": 150.5})
    assert total == "TOTAL +150.5 -> OVER", total
