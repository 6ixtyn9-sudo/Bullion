"""The chronological day split every adopted measurement was taken under.

``bullion.splits.split_days`` was lifted verbatim out of the retired round-1
audit script, and the two surviving instruments (``prior_strength_sweep``,
``seed_calibration_trial``) import it from here. These tests pin the convention
rather than the call site: distinct days ascending, ``floor(n * (1 - share))``
train days, and a day is never split across the boundary. If any of that moves,
every number quoted in an engine docstring silently stops meaning what it says.
"""

from __future__ import annotations

from bullion.splits import split_days


def _rows(days):
    """One settled row per (day, side) — two rows a day, as a real ledger has."""
    return [(day, 0.5, 1) for day in days] + [(day, 0.4, 0) for day in days]


def test_the_split_is_eighty_twenty_over_distinct_days():
    days = [f"2026-11-{day:02d}" for day in range(1, 11)]
    cutoff, first_holdout = split_days(_rows(days))

    assert cutoff == 8
    assert first_holdout == "2026-11-09"


def test_a_day_is_never_split_across_the_boundary():
    # Five rows on each of ten days: a row-count split would cut inside a day.
    days = [f"2026-11-{day:02d}" for day in range(1, 11)]
    rows = [(day, 0.5, 1) for day in days for _ in range(5)]

    cutoff, first_holdout = split_days(rows)

    assert cutoff == 8
    assert cutoff < len(days)
    assert first_holdout == days[cutoff]


def test_unsorted_and_duplicated_input_gives_the_same_split():
    days = [f"2026-11-{day:02d}" for day in range(1, 11)]
    shuffled = list(reversed(days)) + days[:3]

    assert split_days(_rows(shuffled)) == split_days(_rows(days))


def test_an_empty_population_returns_no_holdout_day():
    assert split_days([]) == (0, "")
