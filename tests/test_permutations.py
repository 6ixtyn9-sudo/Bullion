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
    """The default gate is untouched: a refused leg is still refused."""
    days = load_evidence(ROOT / "localdata")
    base = replay(days, ReplaySpec(leagues=("esp.1",), stake_mode="daily_pct", stake_frac=0.25))
    admitted = replay(
        days,
        ReplaySpec(
            leagues=("esp.1",), stake_mode="daily_pct", stake_frac=0.25, admit_refused=True
        ),
    )
    assert base["final_bank"] == pytest.approx(260.026, abs=0.01)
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


def test_barbell_wins_only_on_the_pool_that_never_showed_it_the_bad_prices() -> None:
    """The finding: barbell's edge is an artefact of the gate's own selection."""
    report = card_permutation_report(ROOT / "localdata", permutations=0, grid=())
    production, wider, widest = report["arms"]
    assert production["best_ordering"] == "barbell"
    assert wider["best_ordering"] != "barbell"
    assert widest["best_ordering"] != "barbell"
    assert production["barbell"]["mean_log_growth_per_day"] > 0
    assert wider["barbell"]["mean_log_growth_per_day"] < 0


def test_lane_report_can_price_the_admitted_pool_too() -> None:
    days = load_evidence(ROOT / "localdata")
    totals = lane_barbell_report(days, include_admitted=True)["totals"]
    admitted = totals["admitted_pooled"]
    assert admitted is not None
    assert admitted["flat_roi"] is not None and admitted["barbell_flat_roi"] is not None
    assert admitted["barbell_flat_roi"] < admitted["flat_roi"]
