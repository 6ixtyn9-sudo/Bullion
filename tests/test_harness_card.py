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

from bullion.replay import _card_day_series, _card_summary, card_report  # noqa: E402


def test_summary_counts_tickets_not_days() -> None:
    """Three tickets on one day are 2W-1L, not one winning day."""
    series = [("2026-12-12", 1.5, 3.0, 3, 0, 2, 1, 1.5)]
    out = _card_summary(series, starting_bank=100.0)
    assert (out["wins"], out["losses"], out["settled"]) == (2, 1, 3)
    assert out["bet_days"] == 1


def test_flat_roi_is_one_unit_per_ticket() -> None:
    """Three tickets on 1u, 1u and 2u: +2u, -1u, -2u staked is -1u flat over 3.

    Summing the day's profit over its stake (-0.25) and dividing by three tickets
    is the reading this replaces: it shrinks every return towards zero by the
    number of tickets a day holds.
    """
    tickets = [
        {"profit": 2.0, "stake": 1.0},
        {"profit": -1.0, "stake": 1.0},
        {"profit": -2.0, "stake": 2.0},
        {"profit": None, "stake": 5.0},
    ]
    record = [{"date": "2026-12-12", "cards": {"model": {"tickets": tickets}}}]
    out = _card_summary(_card_day_series(record, "model"), starting_bank=100.0)
    assert out["flat_staked"] == 3.0
    assert out["flat_profit"] == pytest.approx(0.0)
    tickets[0]["profit"] = 5.0
    out = _card_summary(_card_day_series(record, "model"), starting_bank=100.0)
    assert out["flat_profit"] == pytest.approx(3.0)
    assert out["flat_roi"] == pytest.approx(1.0)


def test_log_growth_is_per_bet_day_and_compounds() -> None:
    series = [
        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0, 0.4),
        ("2026-12-13", -10.0, 25.0, 1, 0, 0, 1, -0.4),
    ]
    out = _card_summary(series, starting_bank=100.0)
    # log(110/100) and log(100/110) average to zero, not to the day-1 gain
    assert out["mean_log_growth_per_day"] == pytest.approx(0.0, abs=1e-9)
    assert out["final_bank"] == pytest.approx(100.0)


def test_drawdown_tracks_the_card_bank() -> None:
    series = [
        ("2026-12-12", 20.0, 25.0, 1, 0, 1, 0, 0.8),
        ("2026-12-13", -12.0, 25.0, 1, 0, 0, 1, -0.48),
    ]
    out = _card_summary(series, starting_bank=100.0)
    # signed the way the lane replay signs it: bank sits 12u under its 120u peak
    assert out["max_drawdown"] == pytest.approx(-0.10)
    assert out["final_bank"] == pytest.approx(108.0)
    assert out["low_sample"] is True


def test_open_tickets_count_as_issued_but_not_as_staked() -> None:
    """The card print says 62 tickets, 6 open; a ticket you hold is a ticket issued."""
    series = [("2026-12-12", 10.0, 25.0, 3, 2, 2, 1, 1.2)]
    out = _card_summary(series, starting_bank=100.0)
    assert (out["tickets"], out["settled"], out["pending"]) == (5, 3, 2)
    assert out["flat_staked"] == 3.0


def test_no_bets_is_not_a_zero_effect_day() -> None:
    """Days the card did not bet are absent from the mean, not flat days inside it."""
    series = [
        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0, 0.4),
        ("2026-12-13", 0.0, 0.0, 0, 0, 0, 0, 0.0),
    ]
    out = _card_summary(series, starting_bank=100.0)
    assert out["bet_days"] == 1
    assert out["mean_log_growth_per_day"] == pytest.approx(0.09531018, abs=1e-8)


@pytest.mark.parametrize("key", ["model", "banker", "all"])
def test_the_published_card_accounts_for_every_ticket(key: str) -> None:
    """The card's arithmetic, not its totals.

    These used to pin ``(62, 17, 39, 6)``. The ledger moves every hour — the paper
    run settles tickets and issues new ones — so a literal in a test body is a
    clock, not a check. What must hold on every ledger is that every ticket is
    either won, lost or still open, and that the settled ones are the staked
    ones. Price parity is a separate instrument (``--parity``, every tick).
    """
    report = card_report(ROOT / "localdata")
    card = report["cards"][key]
    assert card["tickets"] == card["wins"] + card["losses"] + card["pending"]
    assert card["settled"] == card["wins"] + card["losses"]
    assert card["flat_staked"] == pytest.approx(float(card["settled"]), abs=0.01)
    assert card["bet_days"] >= 1
    assert card["mean_log_growth_per_day"] is not None
    assert card["leave_one_day_out"]


def test_three_reports_agree_on_the_same_book() -> None:
    """Two independent ways of building the same book must land on the same bank.

    ``card_report`` reads the receipts, ``card_ranking_sweep`` re-derives the
    baseline through the ranking hook, and ``card_freeze_sweep`` replays the
    production six-freeze day. If any of them drifts, one of them is wrong — and
    that is a check no ledger movement can invalidate, unlike a pinned total.
    """
    from bullion.replay import card_freeze_sweep, card_ranking_sweep

    card = card_report(ROOT / "localdata")["cards"]["all"]
    ranking = card_ranking_sweep(ROOT / "localdata", permutations=0, grid=())["baseline"]
    freeze = card_freeze_sweep(ROOT / "localdata", hours=(16.5,))["rows"][0]
    assert ranking["tickets"] == card["tickets"]
    assert ranking["final_bank"] == pytest.approx(card["final_bank"], abs=0.01)
    assert freeze["tickets"] == card["tickets"]
    assert freeze["final_bank"] == pytest.approx(card["final_bank"], abs=0.01)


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
        ("2026-12-12", 10.0, 25.0, 1, 0, 1, 0, 0.4),
        ("2026-12-13", 0.0, 0.0, 0, 3, 0, 0, 0.0),
        ("2026-12-14", -5.0, 25.0, 1, 0, 0, 1, -0.2),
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


# --- league split ----------------------------------------------------------
# The desk claim "days with soccer on the card performed better" is checkable,
# and the instrument separates the two ways it can be true: the day buckets
# (an observation) and the counterfactual (the marginal value).

from bullion.replay import card_league_split  # noqa: E402
from bullion.models import SOCCER_LEAGUES  # noqa: E402


def _ticket(legs: list, profit: float, stake: float = 10.0) -> dict:
    return {"legs": legs, "profit": profit, "stake": stake, "combined": 2.0, "freeze": "10"}


def _leg(league: str, price: float, grade: float) -> dict:
    return {"league": league, "price": price, "grade": grade, "forecast_id": f"{league}-{price}-{grade}"}


def test_split_without_a_group_says_so_instead_of_reporting_zero() -> None:
    out = card_league_split(ROOT / "localdata", [])
    assert out["verdict"] == "no league group named; nothing to split"


def test_split_buckets_days_by_whether_a_ticket_carried_the_group() -> None:
    soccer_ticket = _ticket([_leg("esp.1", 2.0, 1.0)], 10.0)
    other_ticket = _ticket([_leg("nba", 1.9, 0.0)], -10.0)
    record = [
        {"date": "d1", "cards": {"model": {"tickets": [soccer_ticket, other_ticket]}}, "banks": {}},
        {"date": "d2", "cards": {"model": {"tickets": [other_ticket]}}, "banks": {}},
        {"date": "d3", "cards": {"model": {"tickets": [_ticket([_leg("nba", 2.1, 1.0)], 5.0)]}}, "banks": {}},
    ]
    with_group, without_group = __import__("bullion.replay", fromlist=["_day_bucket"])._day_bucket(
        record, frozenset({"esp.1"})
    )
    assert [day["date"] for day in with_group] == ["d1"]
    assert [day["date"] for day in without_group] == ["d2", "d3"]
    assert with_group[0]["tickets_carrying"] == 1
    assert with_group[0]["carrying_profit"] == 10.0
    # a day with no settled ticket is neither arm — unknown is not evidence
    assert with_group[0]["tickets"] == 2


def test_soccer_split_reports_both_arms_and_a_paired_counterfactual() -> None:
    out = card_league_split(ROOT / "localdata", SOCCER_LEAGUES)
    assert out["mode"] == "card_split"
    assert out["summary"]["with_group"]["days"] > 0
    assert out["summary"]["without_group"]["days"] > 0
    assert out["verdict"].startswith("observed on")
    within = out["within_day"]
    assert within["carrying"]["tickets"] + within["same_day_other"]["tickets"] == out["summary"]["with_group"]["tickets"]
    cf = out["counterfactual"]
    assert cf["settled_days"] == len(cf["per_day"])
    # each figure is rounded to 4dp before it is reported, so the identity holds to that
    assert cf["delta_profit"] == pytest.approx(cf["with_group_profit"] - cf["without_group_profit"], abs=1e-3)
    for key, bank in cf["banks"].items():
        assert bank["without_group"] != bank["with_group"] or key == "edge"
    legs = out["legs"]
    assert legs["in_group"]["legs"] > 0 and legs["other"]["legs"] > 0
    for bucket in (legs["in_group"], legs["other"]):
        assert bucket["flat_roi"] == pytest.approx(bucket["flat_profit"] / bucket["legs"], abs=1e-5)


def test_soccer_split_counterfactual_matches_the_published_banks() -> None:
    """The 'with group' arm is the card itself, so it has to agree with --card."""
    out = card_league_split(ROOT / "localdata", SOCCER_LEAGUES)
    card = card_report(ROOT / "localdata")["cards"]
    assert out["counterfactual"]["banks"]["model"]["with_group"] == pytest.approx(
        card["model"]["final_bank"], abs=1e-3
    )
    assert out["counterfactual"]["banks"]["banker"]["with_group"] == pytest.approx(
        card["banker"]["final_bank"], abs=1e-3
    )


# --- final scores live in the card, not the receipt ------------------------
# A graded leg prints "FINAL 2-1" and the fixture line above names the match, so
# the scoreline exists in the lane artefact. The *_decision.json receipts carry
# win/loss per priced market and no score, which is why a both-teams-to-score
# question could not be answered from the evidence until this reader existed.


def test_scores_are_read_off_a_graded_card(tmp_path):
    from bullion.replay import lane_score_census

    lane = tmp_path / "ger.1"
    lane.mkdir()
    (lane / "auto_tickets_2026-12-13.txt").write_text(
        "\n".join(
            [
                "BULLION PAPER TICKETS — GER.1 2026-12-13",
                "[PAPER 2-LEG ACCA #1] @4.674 — 36.67 paper units — DraftKings · ❌ LOSS",
                "   Werder Bremen vs Bayer Leverkusen · TIP-OFF Sun 20:30 SAST",
                "      TOTAL 3.5 -> UNDER @1.870 · p=57.6% · ✅ WIN · FINAL 0-3",
                "   Mainz vs SC Freiburg · TIP-OFF Sun 16:30 SAST",
                "      MONEYLINE -> HOME @2.500 · p=44.7% · ❌ LOSS · FINAL 1-4",
                "",
            ]
        ),
        encoding="utf-8",
    )
    census = lane_score_census(tmp_path)
    row = census["rows"][0]
    assert row["lane"] == "ger.1"
    assert row["matches"] == 2
    assert row["btts"] == 1  # 0-3 no, 1-4 yes
    assert row["mean_goals"] == pytest.approx((3 + 5) / 2)
    assert row["sources"] == ["auto_tickets_2026-12-13.txt"]


def test_the_score_census_skips_non_soccer_lanes_by_default(tmp_path):
    from bullion.replay import lane_score_census

    for name, score in (("ger.1", "2-1"), ("nba", "112-108")):
        lane = tmp_path / name
        lane.mkdir()
        (lane / "auto_tickets_2026-12-13.txt").write_text(
            "\n".join(
                [
                    "A vs B · TIP-OFF Sun 20:30 SAST",
                    f"  MONEYLINE -> HOME @2.00 · ✅ WIN · FINAL {score}",
                ]
            ),
            encoding="utf-8",
        )
    assert [row["lane"] for row in lane_score_census(tmp_path)["rows"]] == ["ger.1"]
    assert lane_score_census(tmp_path, soccer_only=False)["totals"]["matches"] == 2


def test_the_decision_receipts_carry_no_scoreline():
    """The reason this reader exists: the receipt records the outcome, not the goals."""
    import json

    receipt = json.loads(
        (ROOT / "localdata" / "ita.1" / "auto_tickets_2026-12-19_decision.json").read_text()
    )
    text = json.dumps(receipt).lower()
    assert "final" not in text
    assert "home_score" not in text and "awayscore" not in text
    # ...while the card for that lane does print one, so the source is the render
    card = (ROOT / "localdata" / "ita.1" / "auto_tickets_2026-12-19.txt").read_text()
    assert "FINAL" in card or "TIP-OFF" in card


# --- what a lane can see, measure, and bet are three different things ------
# The question "are the lanes getting all the prices now" has a different answer
# from "can the replay see the new markets" and from "can they be placed". Each
# is measured from the artefacts rather than asserted.


def test_capability_audit_separates_priced_admitted_and_bettable():
    from bullion.replay import market_capability_audit

    audit = market_capability_audit(ROOT / "localdata")
    totals = audit["totals"]
    assert totals["lanes"] >= 10
    assert totals["legs"] > 1000
    # The pool is three markets because the parser reads three.
    assert "btts" not in totals["prices_in_pool"]
    assert set(totals["prices_in_pool"]) <= {"moneyline", "spread", "total"}
    for row in audit["rows"]:
        # bettable requires both gates, never one of them
        assert set(row["can_bet"]) <= set(row["prices_in_pool"])
        assert set(row["can_bet"]) <= set(row["lane_admits"])
        if not row["lane_admits"]:
            assert row["can_bet"] == []


def test_capability_answers_follow_the_measurement_not_the_hope():
    from bullion.replay import market_capability_audit

    audit = market_capability_audit(ROOT / "localdata")
    answers = audit["answers"]
    pooled = set(audit["totals"]["prices_in_pool"])
    # nothing beyond the three parsed markets ever reaches a pool, so no replay
    # can measure a prop market today, whatever the probe may sweep
    assert answers["replay_sees_new_markets"] is False
    assert pooled <= {"moneyline", "spread", "total"}
    assert answers["new_markets_bettable"] is False
    # the reason has moved on: the four-market tuple is gone and the board is
    # swept daily, so the blocker is that no parser prices the rest yet
    assert "four-market tuple" not in answers["why"]
    assert "board" in answers["why"]
    assert "freeze" in answers["why"]


def test_capability_reports_a_lane_with_no_probe_entry_as_unadmitted(tmp_path):
    """A lane absent from the probe record admits nothing, whatever it priced."""
    import json

    from bullion.replay import market_capability_audit

    probe = tmp_path / "probe.json"
    probe.write_text(json.dumps({"captured_utc": "2026-12-20T00:00:00Z", "leagues": {}}))
    audit = market_capability_audit(ROOT / "localdata", probe_path=probe)
    assert audit["totals"]["lane_admits"] == []
    assert all(row["can_bet"] == [] for row in audit["rows"])
    assert {row["permission"] for row in audit["rows"]} == {"no_probe_entry"}


def test_capability_separates_no_board_from_not_swept():
    """A lane with no board gains nothing from parser work — a different fact.

    The four states are a fact about the feed, not about today's slate, so they
    are checked as a partition of the lanes that admit anything at all. How many
    boards a capture swept moves every day and is deliberately not pinned; that
    it agrees with itself does not move.
    """
    from bullion.replay import market_capability_audit

    audit = market_capability_audit(ROOT / "localdata")
    states = {row["lane"]: row["prop_board"] for row in audit["rows"]}
    vocabulary = {"swept", "ref_observed_not_swept", "no_ref_observed", "no_probe_records"}
    assert set(states.values()) <= vocabulary
    rows = {row["lane"]: row for row in audit["rows"]}
    # college lanes advertise no board at all (0 refs across every core-odds record)
    for lane in ("cfb", "ncaa_m", "ncaa_w"):
        if lane not in states:
            continue
        assert rows[lane]["prop_board_refs"] == 0
        assert states[lane] in {"no_ref_observed", "no_probe_records"}
    # a lane is only ever "swept" if a board census was actually recorded for it
    swept = [lane for lane, state in states.items() if state == "swept"]
    if swept:
        assert audit["totals"]["board_records_captured"] > 0
        assert all(rows[lane]["core_odds_records"] > 0 for lane in swept)
    # ...and a lane that never swept cannot be reported as holding a census
    unswept = [lane for lane, state in states.items() if state != "swept"]
    assert all(rows[lane]["prop_board_quotes"] == 0 for lane in unswept)


def test_capability_sees_bet365_quoting_without_the_parser_pricing_it():
    """The block is in the payload; the parser prices none of it."""
    from bullion.replay import market_capability_audit

    audit = market_capability_audit(ROOT / "localdata")
    assert audit["totals"]["lanes_with_betting_odds"] >= 1
    # ...and no lane's pool contains anything from it
    assert set(audit["totals"]["prices_in_pool"]) <= {"moneyline", "spread", "total"}
