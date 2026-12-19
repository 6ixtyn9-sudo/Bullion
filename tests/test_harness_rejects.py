"""The card's blind spot: legs it never saw.

Every other instrument in this file measures the pool. The pool is what the
lane gate let through, so a refused leg was invisible — the card could not be
asked about it and neither could the harness. ``load_pool`` now takes
``audit=`` (one record per dropped leg) and ``admit=`` (a stratum to let back
in), both defaulting to the old behaviour, so the harness can census the legs
the card never sees and price a rejected stratum by replaying with it allowed.

These tests pin the three properties that make the census trustworthy: it
balances, it is the same code path the card runs, and admitting actually
admits.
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
    card_opportunity_cost,
    card_rejection_ledger,
)


@pytest.fixture(scope="module")
def autobet():
    return _autobet_module()


def test_audit_is_opt_in_and_does_not_move_the_pool(autobet) -> None:
    """Production pool first: the census must not be paid for with a changed book."""
    plain, _ = autobet.load_pool(ROOT / "localdata", autobet.Rule())
    audit: list = []
    audited, _ = autobet.load_pool(ROOT / "localdata", autobet.Rule(), audit=audit)
    assert sum(len(legs) for legs in plain.values()) == sum(len(legs) for legs in audited.values())
    assert [leg["forecast_id"] for legs in plain.values() for leg in legs] == [
        leg["forecast_id"] for legs in audited.values() for leg in legs
    ]
    assert audit  # and it saw everything the pool dropped


def test_every_audit_reason_is_a_named_gate(autobet) -> None:
    audit: list = []
    autobet.load_pool(ROOT / "localdata", autobet.Rule(), audit=audit)
    reasons = {entry["reason"] for entry in audit}
    assert reasons <= set(autobet.REJECT_REASONS)
    assert "refused_by_lane" in reasons
    assert set(autobet.ADMISSIBLE_REASONS) <= set(autobet.REJECT_REASONS)


def test_admitting_a_stratum_grows_the_pool_and_nothing_else_changes(autobet) -> None:
    plain, _ = autobet.load_pool(ROOT / "localdata", autobet.Rule())
    admitted, _ = autobet.load_pool(
        ROOT / "localdata", autobet.Rule(), admit={"refused_by_lane"}
    )
    assert sum(len(legs) for legs in admitted.values()) > sum(
        len(legs) for legs in plain.values()
    )
    # an unknown reason is not a licence to admit anything
    same, _ = autobet.load_pool(ROOT / "localdata", autobet.Rule(), admit={"not_a_reason"})
    assert sum(len(legs) for legs in same.values()) == sum(len(legs) for legs in plain.values())


def test_below_odds_floor_really_is_below_the_floor(autobet) -> None:
    audit: list = []
    rule = autobet.Rule()
    autobet.load_pool(ROOT / "localdata", rule, audit=audit)
    priced = [entry for entry in audit if entry["reason"] == "below_odds_floor"]
    assert priced
    assert all(entry["price"] is not None and entry["price"] < rule.min_leg_odds for entry in priced)


def test_ledger_balances_over_every_leg_in_the_evidence() -> None:
    ledger = card_rejection_ledger(ROOT / "localdata", iterations=200)
    cover = ledger["coverage"]
    assert cover["balanced"] is True
    assert cover["accounted"] == cover["unique_legs"] == sum(
        cell["legs"] for cell in ledger["census"]
    )
    # the gates are disjoint by construction: a leg stops at the first it fails
    ids = [cell["gate"] for cell in ledger["census"]]
    assert len(ids) == len(set(ids))


def test_refused_stratum_is_graded_so_it_can_be_priced() -> None:
    """A rejected stratum with no outcomes is a rumour, not a measurement."""
    ledger = card_rejection_ledger(ROOT / "localdata", iterations=200)
    by_gate = {cell["gate"]: cell for cell in ledger["census"]}
    refused = by_gate["refused_by_lane"]
    assert refused["legs"] > 1000
    assert refused["graded"] > 0.5 * refused["legs"]
    assert refused["admissible"] is True
    assert refused["could_tune"]  # every stratum names what could tune it


def test_ledger_agrees_with_the_opportunity_cost_leg_ledger() -> None:
    """One card, two instruments: what it staked is the same 139 legs both ways."""
    ledger = card_rejection_ledger(ROOT / "localdata", iterations=200)
    cost = card_opportunity_cost(ROOT / "localdata", iterations=200)
    ticketed = {cell["gate"]: cell for cell in ledger["census"]}["ticketed"]
    # the opportunity cost ledger prices settled legs only, so compare graded
    assert ticketed["graded"] == cost["legs"]["staked"]["legs"]
    assert ticketed["legs"] >= ticketed["graded"]
    assert ticketed["flat_roi"] == pytest.approx(cost["legs"]["staked"]["flat_roi"], abs=1e-4)


def test_admission_replay_is_paired_and_labelled() -> None:
    ledger = card_rejection_ledger(ROOT / "localdata", iterations=300)
    assert ledger["admissions"]
    for row in ledger["admissions"]:
        assert row["stratum"] in {"refused_by_lane", "below_odds_floor", "implausible_claim"}
        assert row["paired_days"] >= 0
        if row["ci95"]:
            assert row["ci95"][0] <= row["ci95"][1]
        assert row["verdict"] in {
            "no settled day in common",
            "no-op: admitting it changes nothing",
            "not distinguishable from zero at this n",
            "admitting it would have helped",
            "admitting it would have hurt — the gate earns its keep",
        }
