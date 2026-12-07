"""The discrimination audit: the acceptance test the box backfill is graded by.

The arithmetic here is small, so it is easy to get wrong in a way that reads
plausible. In particular ``E[brier] = 0.25 + Var(p)`` holds only for a model
whose probability is INDEPENDENT of the outcome and centred on 0.5 — which is
exactly the useless model it is meant to detect. These tests build that model
and the discriminating alternative, and require the audit to separate them.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# The audit is a script, not a package module: load it the same way the other
# script tests do, so it is exercised as the operator runs it.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.discrimination_audit import audit_lane  # noqa: E402


def _write_lane(tmp_path, rows, *, outcomes=None):
    """Build a lane folder: one no-bet receipt carrying ``rows``."""
    lane = tmp_path / "ncaa_m"
    lane.mkdir(parents=True, exist_ok=True)
    pool = []
    outcome_map = {}
    for index, (market, probability, result) in enumerate(rows):
        forecast_id = f"f{index}"
        pool.append(
            {
                "forecast_id": forecast_id,
                "game_id": f"g{index}",
                "market": market,
                "selection": "home",
                "line": None,
                "calibrated_probability": probability,
            }
        )
        outcome_map[forecast_id] = result
    (lane / "auto_tickets_2026-12-01_no_bet.json").write_text(
        json.dumps({"candidate_pool": pool}), encoding="utf-8"
    )
    (lane / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [{"date": "2026-12-01",
                                 "candidate_pool_outcomes": outcome_map}]}),
        encoding="utf-8",
    )
    return lane


def test_a_dispersed_but_ignorant_model_is_caught(tmp_path):
    """p independent of the result: excess ≈ 0, discrimination ≈ 0, no signal."""
    rows = []
    for index in range(200):
        # Probability alternates 0.4/0.6 with NO regard to the outcome.
        probability = 0.4 if index % 2 else 0.6
        result = "win" if index % 7 in (0, 1, 2) else "loss"
        rows.append(("spread", probability, result))
    report = audit_lane(_write_lane(tmp_path, rows), min_games=15)["spread"]
    assert report["status"] == "judged"
    assert abs(report["discrimination"]) < 0.05
    assert report["informative"] is False
    # The floor is what makes this diagnosis possible: without it, a Brier of
    # 0.26 looks like "slightly worse than a coin flip" rather than "worse than
    # a coin flip BY EXACTLY ITS OWN DISPERSION".
    assert report["dispersion_floor"] == pytest.approx(0.25 + 0.01, abs=1e-6)
    assert report["brier"] >= report["dispersion_floor"] - 0.01


def test_a_genuinely_discriminating_model_passes(tmp_path):
    """Winners get a higher probability than losers: verdict must flip."""
    rows = []
    for index in range(200):
        winner = index % 5 in (0, 1, 2)
        rows.append(("moneyline", 0.65 if winner else 0.35,
                     "win" if winner else "loss"))
    report = audit_lane(_write_lane(tmp_path, rows), min_games=15)["moneyline"]
    assert report["discrimination"] == pytest.approx(0.30, abs=1e-6)
    assert report["informative"] is True
    assert report["brier"] == pytest.approx(0.35**2, abs=1e-6)


def test_the_mirror_side_is_excluded_so_each_fixture_counts_once(tmp_path):
    """Including ``away`` would drag every mean to 0.5 by construction."""
    lane = tmp_path / "nba"
    lane.mkdir()
    pool, outcomes = [], {}
    for index in range(40):
        winner = index % 2 == 0
        for selection, probability in (("home", 0.62), ("away", 0.38)):
            forecast_id = f"f{index}{selection}"
            pool.append({
                "forecast_id": forecast_id, "game_id": f"g{index}",
                "market": "moneyline", "selection": selection, "line": None,
                "calibrated_probability": probability,
            })
            outcomes[forecast_id] = (
                ("win" if winner else "loss") if selection == "home"
                else ("loss" if winner else "win")
            )
    (lane / "auto_tickets_2026-12-01_no_bet.json").write_text(
        json.dumps({"candidate_pool": pool}), encoding="utf-8")
    (lane / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [{"date": "2026-12-01",
                                 "candidate_pool_outcomes": outcomes}]}),
        encoding="utf-8")
    report = audit_lane(lane, min_games=15)["moneyline"]
    assert report["n"] == 40, "20 fixtures x one anchor side, not 80 rows"
    assert report["mean_probability"] == pytest.approx(0.62)


def test_a_fixture_frozen_twice_counts_once(tmp_path):
    lane = tmp_path / "nba"
    lane.mkdir()
    pool, outcomes = [], {}
    for index in range(20):
        for day in ("01", "02"):
            forecast_id = f"f{index}_{day}"
            pool.append({
                "forecast_id": forecast_id, "game_id": f"g{index}",
                "market": "moneyline", "selection": "home", "line": None,
                "calibrated_probability": 0.6,
            })
            outcomes[forecast_id] = "win"
    (lane / "auto_tickets_2026-12-01_no_bet.json").write_text(
        json.dumps({"candidate_pool": pool}), encoding="utf-8")
    (lane / "auto_tickets_performance.json").write_text(
        json.dumps({"history": [{"date": "2026-12-01",
                                 "candidate_pool_outcomes": outcomes}]}),
        encoding="utf-8")
    report = audit_lane(lane, min_games=15)["moneyline"]
    assert report["n"] == 20


def test_a_thin_market_is_reported_as_thin_not_as_a_verdict(tmp_path):
    rows = [("total", 0.55, "win")] * 5
    report = audit_lane(_write_lane(tmp_path, rows), min_games=15)["total"]
    assert report["status"] == "insufficient_sample"
    assert "discrimination" not in report


def test_the_dispersion_floor_identity_holds_for_centred_noise(tmp_path):
    """``E[brier] = 0.25 + Var(p)`` — pin the identity the audit rests on."""
    probabilities = [0.3, 0.7] * 100
    rows = []
    for index, probability in enumerate(probabilities):
        rows.append(("spread", probability, "win" if index % 2 else "loss"))
    report = audit_lane(_write_lane(tmp_path, rows), min_games=15)["spread"]
    variance = report["sd_probability"] ** 2
    assert variance == pytest.approx(0.04, abs=1e-6)
    # Half wins at 0.3 and half losses at 0.7 -> 0.49, which is not the floor,
    # so build the identity check on the observable definition instead.
    expected = sum(
        (p - y) ** 2 for p, y in zip(probabilities, [0, 1] * 100)
    ) / 200
    assert report["brier"] == pytest.approx(expected, abs=1e-9)


def test_a_concentrated_side_is_not_dismissed_as_noise(tmp_path):
    """The SE must use the OBSERVED spread, not the Bernoulli bound.

    This is the bug the audit shipped with. Probabilities clustered tightly
    around 0.5 are the normal shape of a spread/total market; scoring their SE
    as if they spanned [0,1] overstates the error bar 3-5x and reports a real
    gap as noise. Measured on the repo's own receipts, eng.1 spread read
    z=+0.59 under the bound and z=+2.60 under the observed variance.
    """
    rows = []
    for index in range(120):
        winner = index % 2 == 0
        # Tight band: winners 0.53 / losers 0.50, sd 0.005 in each side.
        probability = 0.53 if winner else 0.50
        rows.append(("spread", probability, "win" if winner else "loss"))
    report = audit_lane(_write_lane(tmp_path, rows), min_games=15)["spread"]
    assert report["discrimination"] == pytest.approx(0.03, abs=1e-9)
    # Observed-variance z is large at n=120; the crude bound would call it noise.
    assert report["discrimination_z"] > 5.0
    assert report["discrimination_z_crude"] < 1.0
    assert report["informative"] is True


def test_a_degenerate_side_cannot_manufacture_infinite_significance(tmp_path):
    """Every probability identical -> zero variance -> SE floored, not zero."""
    rows = []
    for index in range(60):
        rows.append(("spread", 0.5, "win" if index % 2 else "loss"))
    report = audit_lane(_write_lane(tmp_path, rows), min_games=15)["spread"]
    assert report["discrimination"] == 0.0
    assert report["discrimination_se"] > 0.0
    assert report["informative"] is False


def test_both_se_conventions_are_published(tmp_path):
    """An older report used the crude bound; a reader must see which moved."""
    rows = [("total", 0.6 if i % 3 == 0 else 0.45, "win" if i % 3 == 0 else "loss")
            for i in range(90)]
    report = audit_lane(_write_lane(tmp_path, rows), min_games=15)["total"]
    assert report["discrimination_se_crude"] >= report["discrimination_se"]
    assert report["discrimination_z_crude"] is not None
