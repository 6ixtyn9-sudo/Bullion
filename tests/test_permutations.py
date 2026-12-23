"""Every ordering, on every pool — including the legs the gate refused.

The first ordering sweep measured one pool, and that pool is itself a selection:
2,640 legs were refused into it. An ordering that wins there may be winning
because the bad prices were never on the board. These tests pin that the harness
can hand the card a wider pool, and that barbell's win does not survive it.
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
    ReplaySpec,
    card_permutation_report,
    card_ranking_sweep,
    lane_barbell_report,
    load_evidence,
    replay,
)
from bullion.tickets import GatePolicy, eligible_rows  # noqa: E402


def _row(eligible: bool, price: float = 2.0, probability: float = 0.5, game: str = "g1") -> dict:
    return {
        "forecast_id": f"{game}-{price}-{eligible}",
        "game_id": game,
        "league": "test.1",
        "market": "moneyline",
        "selection": "home",
        "calibrated_probability": probability,
        "eligibility": {"acca_eligible": eligible},
        "book": {"selected_decimal_price": price},
    }


def test_gate_ignores_refused_rows_unless_asked() -> None:
    rows = [_row(True, 2.0, 0.5, "g1"), _row(False, 2.0, 0.5, "g2")]
    assert len(eligible_rows(rows)) == 1
    assert len(eligible_rows(rows, policy=GatePolicy(admit_refused=True))) == 2


def test_production_lane_bank_still_replays() -> None:
    """The default gate is untouched: a refused leg is still refused.

    Asserted as a difference between the two pools, plus the identity between the
    production replay and the bank the lane report quotes for it — both survive a
    ledger that settles in the background, unlike a pinned bank.
    """
    from bullion.replay import lane_barbell_report

    days = load_evidence(ROOT / "localdata")
    base = replay(days, ReplaySpec(leagues=("esp.1",), stake_mode="daily_pct", stake_frac=0.25))
    admitted = replay(
        days,
        ReplaySpec(
            leagues=("esp.1",), stake_mode="daily_pct", stake_frac=0.25, admit_refused=True
        ),
    )
    row = next(row for row in lane_barbell_report(days)["lanes"] if row["lane"] == "esp.1")
    assert base["final_bank"] == pytest.approx(row["base_bank"], abs=0.01)
    assert admitted["final_bank"] != pytest.approx(base["final_bank"], abs=0.01)


def test_sweep_can_be_given_the_wider_pool() -> None:
    tight = card_ranking_sweep(ROOT / "localdata", permutations=0, grid=())
    wide = card_ranking_sweep(
        ROOT / "localdata", permutations=0, grid=(), admit=("refused_by_lane",)
    )
    assert tight["admit"] == []
    assert wide["admit"] == ["refused_by_lane"]
    assert wide["baseline"]["tickets"] > tight["baseline"]["tickets"]


def test_permutation_report_covers_every_arm_and_pairs_by_ordering() -> None:
    report = card_permutation_report(ROOT / "localdata", permutations=2, grid=())
    assert report["mode"] == "card_permutations"
    assert len(report["arms"]) == 3
    assert [arm["admit"] for arm in report["arms"]][0] == []
    for arm in report["arms"]:
        assert arm["orderings"]
        assert arm["best_ordering"] in {row["label"] for row in arm["orderings"]}
        assert arm["permutations"]["variants"] == 2
    assert report["comparison"]
    for cell in report["comparison"]:
        assert cell["delta_log_growth"] == pytest.approx(
            (cell["arm_log_growth"] or 0.0) - cell["production_log_growth"], abs=1e-8
        )


def test_each_arm_names_its_own_best_ordering() -> None:
    """``best_ordering`` is the arm's own maximum, whatever the vault says today.

    This used to pin the finding itself: barbell best on production's pool only.
    That was true of twelve dates and stopped being true as the vault grew, so it
    failed on data and not on code. The finding is dated in the reports; the test
    checks the arithmetic that produced it.
    """
    report = card_permutation_report(ROOT / "localdata", permutations=0, grid=())
    for arm in report["arms"]:
        growth = {row["label"]: row["mean_log_growth_per_day"] for row in arm["orderings"]}
        assert growth[arm["best_ordering"]] == max(g for g in growth.values() if g is not None)


def test_lane_report_can_price_the_admitted_pool_too() -> None:
    days = load_evidence(ROOT / "localdata")
    totals = lane_barbell_report(days, include_admitted=True)["totals"]
    admitted = totals["admitted_pooled"]
    assert admitted is not None
    assert admitted["flat_roi"] is not None and admitted["barbell_flat_roi"] is not None
    assert admitted["barbell_flat_roi"] < admitted["flat_roi"]


# --- the schedule gap ------------------------------------------------------
# On 2026-12-19 a Serie A total was observed at 15:55 for a 17:00 kickoff:
# after the 15:00 freeze, gone by the 18:00 one. A seventh slot makes it
# reachable; whether that pays is a schedule question, measured not assumed.

from bullion.replay import card_freeze_sweep  # noqa: E402


def test_freezes_are_six_by_default_and_seven_when_the_slot_is_opened() -> None:
    from bullion.replay import _autobet_module

    mod = _autobet_module()
    assert [name for name, _ in mod.freezes_for(mod.Rule())] == [
        "midday", "afternoon", "prime", "evening", "night", "late",
    ]
    seven = mod.freezes_for(mod.Rule(pre_evening_freeze_hour=16.5))
    assert seven[2][0] == "pre_evening"
    assert len(seven) == 7
    assert mod.Rule(pre_evening_freeze_hour=16.5).freeze_at("pre_evening", "2026-12-19").hour == 16


def test_default_schedule_is_untouched() -> None:
    """The six-freeze day is the production day, byte for byte.

    "Byte for byte" is checked against the card report, which builds the same
    book from the receipts by a different route. The totals it lands on move as
    the ledger settles; that the two routes agree does not.
    """
    from bullion.replay import card_report

    sweep = card_freeze_sweep(ROOT / "localdata", hours=(16.5,))
    baseline = sweep["rows"][0]
    card = card_report(ROOT / "localdata")["cards"]["all"]
    assert baseline["pre_evening_hour"] is None
    assert baseline["freezes"] == 6
    assert baseline["tickets"] == card["tickets"]
    assert baseline["final_bank"] == pytest.approx(card["final_bank"], abs=0.01)


def test_extra_slot_is_measured_as_a_whole_schedule() -> None:
    sweep = card_freeze_sweep(ROOT / "localdata", hours=(16.5,))
    extra = sweep["rows"][1]
    assert extra["freezes"] == 7
    # a seventh slot divides the same daily budget, so every stake shrinks
    assert extra["budget_per_freeze"] == pytest.approx(0.25 / 7, abs=1e-6)
    assert extra["budget_per_freeze"] < sweep["rows"][0]["budget_per_freeze"]
    assert extra["tickets_at_new_slot"] > 0
    assert "ita.1" in extra["leagues_at_new_slot"]
    assert extra["delta_bank"] == pytest.approx(extra["final_bank"] - sweep["rows"][0]["final_bank"], abs=0.01)
