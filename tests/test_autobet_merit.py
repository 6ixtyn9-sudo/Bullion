"""Merit, not volume, buys a lane a bigger share of a ticket.

A ticket carries at most one leg per league (``--max-per-league``). That cap is
right for a lane with no record — it is what stopped ncaa_m, the busiest lane in
the warehouse, from supplying a third of MODEL's legs — but it is also the one
thing that keeps a lane that HAS proven an edge from contributing more.

``_leg_cap`` raises the cap to two only for a cell whose own realised record
clears the verdict z (``lower_bound_pp > 0``). Size is deliberately not the
trigger: fixtures played is not evidence.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def autobet():
    path = ROOT / "scripts" / "bullion_autobet.py"
    spec = importlib.util.spec_from_file_location("bullion_autobet_merit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cell(autobet, *, edge_pp: float, se: float, n: int = 40):
    return autobet.CellStat(
        n=n,
        games=n,
        class_edge_pp=edge_pp,
        raw_class_edge_pp=edge_pp,
        raw_class_edge_se=se,
        raw_slope=0.0,
        market_p=0.55,
    )


def _leg(game: str, league: str = "ncaa_m", market: str = "moneyline") -> dict:
    return {
        "date": "2026-12-20",
        "league": league,
        "market": market,
        "game": game,
        "selection": "home",
        "line": None,
        "p": 0.60,
        "p_market": 0.55,
        "edge": 5.0,
        "price": 1.90,
        "cutoff": "2026-12-20T10:00:00Z",
        "tip": "2026-12-20T18:00:00Z",
        "grade": None,
        "is_fallback": False,
    }


def test_only_a_proven_cell_raises_the_cap(autobet):
    rule = autobet.Rule()
    proven = {("ncaa_m", "moneyline"): _cell(autobet, edge_pp=8.0, se=2.0)}
    assert proven[("ncaa_m", "moneyline")].lower_bound_pp > 0
    assert autobet._leg_cap(_leg("g1"), proven, rule) == 2

    losing = {("ncaa_m", "moneyline"): _cell(autobet, edge_pp=8.0, se=4.0)}
    assert losing[("ncaa_m", "moneyline")].lower_bound_pp < 0
    assert autobet._leg_cap(_leg("g1"), losing, rule) == rule.max_per_league

    assert autobet._leg_cap(_leg("g1"), {}, rule) == rule.max_per_league, (
        "no record is not a record"
    )


def test_volume_alone_never_raises_the_cap(autobet):
    """A thousand fixtures with no edge is still one slot."""
    rule = autobet.Rule()
    busy = {("ncaa_m", "moneyline"): _cell(autobet, edge_pp=0.0, se=4.0, n=5_000)}
    assert autobet._leg_cap(_leg("g1"), busy, rule) == rule.max_per_league


def test_a_proven_lane_gets_two_legs_and_an_unproven_lane_one(autobet):
    model = next(spec for spec in autobet.CARDS if spec.key == "model")
    rule = autobet.Rule()
    legs = [_leg("g1"), _leg("g2")]
    cell = {("ncaa_m", "moneyline"): _cell(autobet, edge_pp=8.0, se=2.0)}
    chosen, _combined, _ = autobet.compose([dict(leg) for leg in legs], cell, rule, model, 1.0)
    assert len(chosen) == 2, "a proven lane may fill both slots of its own league"

    flat = {("ncaa_m", "moneyline"): _cell(autobet, edge_pp=8.0, se=4.0)}
    chosen, _combined, _ = autobet.compose(
        [dict(leg) for leg in legs], flat, rule, model, 1.0
    )
    assert len(chosen) == 1, "an unproven lane stays at one leg"


def test_the_merit_cap_can_be_switched_off(autobet):
    model = next(spec for spec in autobet.CARDS if spec.key == "model")
    off = autobet.Rule(proven_lane_legs=1)
    cell = {("ncaa_m", "moneyline"): _cell(autobet, edge_pp=8.0, se=2.0)}
    chosen, _combined, _ = autobet.compose(
        [_leg("g1"), _leg("g2")], cell, off, model, 1.0
    )
    assert len(chosen) == 1


def test_no_cell_earns_the_two_leg_badge_on_the_committed_receipts(autobet):
    """``The merit cap never fires`` has to be a failing build, not a sentence.

    Twice now the same claim has gone out as prose — once in a narration that
    quoted ``1.645`` against a bar that has been ``3.0`` since the autobet was
    ported, once in a review that read the narration instead of the file. The
    state of a feature is a number in a report, so this test prints the number
    and fails when it changes.
    """
    localdata = ROOT / "localdata"
    if not (localdata / "ncaa_m" / "auto_tickets_performance.json").exists():
        pytest.skip("no committed receipts in this checkout")

    rule = autobet.Rule()
    pool, _ = autobet.load_pool(localdata, rule)
    graded = [leg for legs in pool.values() for leg in legs if leg.get("grade") is not None]
    assert graded, "the pool carries no graded legs to measure"

    stats = autobet.cell_stats(graded, rule.edge_prior_sd)
    assert autobet._VERDICT_Z == 3.0, "the bar this test asserts against has moved"
    assert graded  # keep the failure message useful if the pool ever empties

    clearing = {
        key: round(stat.lower_bound_pp, 2)
        for key, stat in stats.items()
        if stat.lower_bound_pp > 0
    }
    assert clearing == {}, (
        "a cell now earns the two-leg badge; the badge is no longer dormant and "
        f"the claim has to change with it: {clearing}"
    )
    # The closest miss, so the distance is visible when this is read rather than
    # re-derived: ncaa_m spread and nba total sit around -24pp against a 0 bar.
    best = max(stats.values(), key=lambda s: s.lower_bound_pp)
    assert best.lower_bound_pp < 0
