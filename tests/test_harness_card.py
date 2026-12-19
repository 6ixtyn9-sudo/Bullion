"""The Bullion card is a betting surface, so the harness has to measure it.

``--parity`` and ``--dial`` replay lane receipts. Nothing read the composed
card, so its record could be quoted on the card and never checked anywhere
else: 62 tickets, 17W-39L, bank 104.652 was an assertion with no instrument
behind it. ``card_report`` composes the card with the autobet's own code path
(``load_pool`` + ``walk_forward``) and applies the lane metrics to it.

The integration test pins the parity statement: replaying the frozen pools
must reproduce the published card exactly. If it stops matching, either the
pools or the recipe moved, and both are worth knowing about.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from bullion.replay import _card_summary, card_report  # noqa: E402


def test_summary_counts_tickets_not_days() -> None:
    """Three tickets on one day are 2W-1L, not one winning day."""
    series = [("2026-12-12", 1.5, 3.0, 3, 0, 2, 1)]
    out = _card_summary(series, starting_bank=100.0)
    assert (out["wins"], out["losses"], out["settled"]) == (2, 1, 3)
    assert out["bet_days"] == 1


def test_flat_roi_is_one_unit_per_ticket() -> None:
    """Profit is in staked units; flat divides by stake, so stake size cannot flatter it."""
    series = [("2026-12-12", 27.5, 25.0, 3, 0, 2, 1)]
    out = _card_summary(series, starting_bank=100.0)
    assert out["flat_staked"] == 3.0
    assert out["flat_profit"] == pytest.approx(1.1)
    assert out["flat_roi"] == pytest.approx(1.1 / 3.0)


def test_log_growth_is_per_bet_day_and_compounds() -> None:
    series = [
        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0),
        ("2026-12-13", -10.0, 25.0, 1, 0, 0, 1),
    ]
    out = _card_summary(series, starting_bank=100.0)
    # log(110/100) and log(100/110) average to zero, not to the day-1 gain
    assert out["mean_log_growth_per_day"] == pytest.approx(0.0, abs=1e-9)
    assert out["final_bank"] == pytest.approx(100.0)


def test_drawdown_tracks_the_card_bank() -> None:
    series = [
        ("2026-12-12", 20.0, 25.0, 1, 0, 1, 0),
        ("2026-12-13", -12.0, 25.0, 1, 0, 0, 1),
    ]
    out = _card_summary(series, starting_bank=100.0)
    # signed the way the lane replay signs it: bank sits 12u under its 120u peak
    assert out["max_drawdown"] == pytest.approx(-0.10)
    assert out["final_bank"] == pytest.approx(108.0)
    assert out["low_sample"] is True


def test_open_tickets_count_as_issued_but_not_as_staked() -> None:
    """The card print says 62 tickets, 6 open; a ticket you hold is a ticket issued."""
    series = [("2026-12-12", 10.0, 25.0, 3, 2, 2, 1)]
    out = _card_summary(series, starting_bank=100.0)
    assert (out["tickets"], out["settled"], out["pending"]) == (5, 3, 2)
    assert out["flat_staked"] == 3.0


def test_no_bets_is_not_a_zero_effect_day() -> None:
    """Days the card did not bet are absent from the mean, not flat days inside it."""
    series = [
        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0),
        ("2026-12-13", 0.0, 0.0, 0, 0, 0, 0),
    ]
    out = _card_summary(series, starting_bank=100.0)
    assert out["bet_days"] == 1
    assert out["mean_log_growth_per_day"] == pytest.approx(0.09531018, abs=1e-8)


@pytest.mark.parametrize("key", ["model", "banker"])
def test_replay_reproduces_the_published_card(key: str) -> None:
    """Parity for the card: 2026-12-19 card says MODEL 62/17-39/6 open, bank 104.652."""
    report = card_report(ROOT / "localdata")
    card = report["cards"][key]
    if key == "model":
        assert (card["tickets"], card["wins"], card["losses"], card["pending"]) == (62, 17, 39, 6)
        assert card["final_bank"] == pytest.approx(104.652, abs=0.001)
    else:
        assert (card["tickets"], card["wins"], card["losses"]) == (10, 5, 5)
        assert card["final_bank"] == pytest.approx(104.010, abs=0.001)
    assert card["bet_days"] >= 5
    assert card["mean_log_growth_per_day"] is not None
    assert card["leave_one_day_out"]


def test_card_ranks_below_its_best_lane() -> None:
    """The claim under test: the card should be the best surface. It is not.

    Pinned as a fact about the current book, not a wish: the card's own growth
    sits under the best lane's growth, so diversification is capacity it has
    not spent, not a result it has banked.
    """
    report = card_report(ROOT / "localdata")
    all_card = report["cards"]["all"]
    from bullion.replay import ReplaySpec, load_evidence, replay

    days = load_evidence(ROOT / "localdata")
    best_lane, best = None, None
    for lane in sorted({day.lane for day in days}):
        res = replay(days, ReplaySpec(leagues=(lane,), stake_mode="daily_pct", stake_frac=0.25))
        growth = res.get("mean_log_growth_per_day")
        if growth is None:
            continue
        if best is None or growth > best:
            best_lane, best = lane, growth
    assert best_lane is not None
    assert all_card["mean_log_growth_per_day"] < best


# --- opportunity cost ------------------------------------------------------
# "Opportunity cost" is the kind of number that is easy to assert and hard to
# check, so the instrument states its definition and these tests pin each part
# of it: the pairing, the no-op refusal, the capacity counters, the leg ledger.

from bullion.replay import (  # noqa: E402
    _bootstrap_mean,
    _card_daily_growth,
    card_opportunity_cost,
)


def test_daily_growth_treats_open_tickets_as_unknown_not_flat() -> None:
    series = [
        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0),
        ("2026-12-13", 0.0, 0.0, 0, 3, 0, 0),
        ("2026-12-14", -5.0, 25.0, 1, 0, 0, 1),
    ]
    growth = _card_daily_growth(series, starting_bank=100.0)
    assert growth["2026-12-12"] == pytest.approx(0.09531018, abs=1e-8)
    assert growth["2026-12-13"] is None
    # the pending day does not move the bank: 110 -> 105, not 100 -> 95
    assert growth["2026-12-14"] == pytest.approx(-0.04652002, abs=1e-8)


def test_bootstrap_reports_nothing_for_identical_arms() -> None:
    out = _bootstrap_mean([0.0, 0.0, 0.0], iterations=200, seed=1)
    assert out["mean"] == 0.0
    assert out["p_positive"] == 0.0  # callers must decide this is a no-op
    assert out["ci95"] == [0.0, 0.0]
    assert _bootstrap_mean([], iterations=10, seed=1)["n"] == 0


def test_bootstrap_ci_brackets_the_observed_mean() -> None:
    diffs = [0.01, 0.02, -0.01, 0.03, 0.0, 0.02, 0.01, -0.02]
    out = _bootstrap_mean(diffs, iterations=2000, seed=7)
    lo, hi = out["ci95"]
    assert lo < out["mean"] < hi
    assert out["n"] == len(diffs)


def test_opportunity_cost_pairs_every_variant_and_names_no_ops() -> None:
    report = card_opportunity_cost(ROOT / "localdata", iterations=300)
    assert report["mode"] == "card_oppcost"
    variants = report["rule_variants"]
    assert {row["rule_change"] for row in variants} >= {"league cap off (max_per_league 1->5)"}
    verdicts = {
        "no settled day in common",
        "no-op: the relaxed rule keeps the same book",
        "not distinguishable from zero at this n",
        "costs growth",
        "protects growth",
    }
    for row in variants:
        assert row["verdict"] in verdicts
        assert row["paired_days"] >= 0
        if row["verdict"] == "no-op: the relaxed rule keeps the same book":
            assert row["mean_daily_log_growth_diff"] == 0.0
            assert row["p_variant_better"] is None  # no p on an arm that is the same arm
        elif row["verdict"] != "no settled day in common":
            assert row["ci95"] and len(row["ci95"]) == 2
            assert row["ci95"][0] <= row["ci95"][1]


def test_opportunity_cost_capacity_and_leg_ledger() -> None:
    report = card_opportunity_cost(ROOT / "localdata", iterations=200)
    dep = report["deployment"]
    assert dep["tickets"] == report["baseline"]["tickets"]
    assert 0.0 < dep["slot_fill"] <= 1.0
    assert 0.0 < dep["budget_used"] <= 1.0
    assert dep["budget_staked"] <= dep["budget_offered"]
    legs = report["legs"]
    staked, passed = legs["staked"], legs["passed"]
    assert staked["legs"] > 0 and passed["legs"] > 0
    for bucket in (staked, passed):
        assert bucket["flat_staked"] == bucket["legs"]
        assert -1.0 <= bucket["flat_roi"] <= 10.0
        assert 0.0 <= bucket["hit_rate"] <= 1.0
    # staked and passed are disjoint by construction: one leg lands in one bucket
    assert staked["wins"] + passed["wins"] <= staked["legs"] + passed["legs"]


def test_opportunity_cost_baseline_matches_card_report() -> None:
    """One card, two instruments, one answer: opportunity cost is measured off --card."""
    report = card_opportunity_cost(ROOT / "localdata", iterations=200)
    card = card_report(ROOT / "localdata")["cards"]["all"]
    assert report["baseline"]["tickets"] == card["tickets"]
    assert report["baseline"]["final_bank"] == pytest.approx(card["final_bank"], abs=1e-6)
