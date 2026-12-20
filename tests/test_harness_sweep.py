"""Does the card's book survive being built differently?

The builder ranks legs and then takes them in order, so the book is a function
of the ordering as much as of the legs. ``card_ranking_sweep`` enumerates what
can be enumerated — named orderings, a floor/ceiling ladder, and N seeded
permutations — and reports a distribution rather than a claimed optimum.

These tests hold the two things that make that honest: the production path is
untouched by the hook, and a candidate that builds the same book says so
instead of counting as a second result.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.replay import (  # noqa: E402
    _autobet_module,
    card_ranking_sweep,
    card_report,
)

SMALL_GRID = (
    ("min_leg_odds", (1.00, 1.30)),
    ("max_per_league", (1, 2)),
    ("min_ev", (0.00, 0.02)),
)


@pytest.fixture(scope="module")
def autobet():
    return _autobet_module()


def test_unknown_ranking_is_refused_not_ignored(autobet) -> None:
    """A typo must not silently become the production ordering."""
    with pytest.raises(ValueError):
        autobet._ranking_key("rankin")


def test_ranking_hook_leaves_production_alone() -> None:
    """ranking=None is the production path, so the sweep has to rebuild that book.

    Compared against the card report rather than a pinned total: the ledger
    settles tickets hourly, so the only stable statement is that the two paths
    agree with each other.
    """
    card = card_report(ROOT / "localdata")["cards"]["all"]
    baseline = card_ranking_sweep(ROOT / "localdata", permutations=0, grid=())["baseline"]
    assert baseline["tickets"] == card["tickets"]
    assert baseline["final_bank"] == pytest.approx(card["final_bank"], abs=0.01)


def test_ranking_changes_the_book_it_builds() -> None:
    """The hook has to actually reach compose, or the sweep measures nothing."""
    sweep = card_ranking_sweep(ROOT / "localdata", permutations=0, grid=())
    distinct = [row for row in sweep["rankings"] if not row["identical_to_baseline"]]
    assert distinct, "no named ordering changed a single ticket"
    barbell = next(row for row in sweep["rankings"] if row["label"] == "barbell")
    assert barbell["identical_to_baseline"] is False
    assert barbell["tickets"] != sweep["baseline"]["tickets"]


def test_pool_time_knob_is_given_a_pool_built_with_it() -> None:
    """min_leg_odds is read while the pool is built; sweeping it must reload."""
    sweep = card_ranking_sweep(
        ROOT / "localdata", permutations=0, grid=(("min_leg_odds", (1.00, 1.30)),)
    )
    knob = sweep["grid"]["knobs"][0]
    cells = {cell["setting"]: cell for cell in knob["cells"]}
    assert cells[1.3]["identical_to_baseline"] is True
    assert cells[1.0]["identical_to_baseline"] is False
    assert cells[1.0]["tickets"] > cells[1.3]["tickets"]


def test_a_knob_that_never_binds_is_reported_as_such() -> None:
    sweep = card_ranking_sweep(ROOT / "localdata", permutations=0, grid=(("min_ev", (0.00, 0.05)),))
    knob = sweep["grid"]["knobs"][0]
    assert knob["binding"] is False
    assert knob["n_distinct_books"] == 1
    assert knob["production_rank"] == 1


def test_totals_add_up_and_identical_books_are_not_counted_twice() -> None:
    sweep = card_ranking_sweep(ROOT / "localdata", permutations=3, grid=SMALL_GRID)
    totals = sweep["totals"]
    assert totals["variants_run"] == totals["distinct_books"] + totals["identical_to_baseline"]
    assert totals["baseline_rank"] == totals["baseline_beaten_by"] + 1
    assert totals["sign_positive"] <= totals["distinct_books"]
    perms = sweep["permutations"]
    assert perms["variants"] == 3
    assert perms["flat_roi"]["n"] == perms["distinct_books"]


def test_leaders_are_put_through_drop_one_day() -> None:
    """Best-of-N at n=10 days is what noise looks like, so the leaders get the LOO."""
    sweep = card_ranking_sweep(ROOT / "localdata", permutations=3, grid=SMALL_GRID)
    assert sweep["leaders"]
    for leader in sweep["leaders"]:
        assert leader["worst_drop"] is not None
        assert isinstance(leader["survives_loo"], bool)
    assert sweep["leaders"][0]["mean_log_growth_per_day"] >= (
        sweep["baseline"]["mean_log_growth_per_day"]
    )
