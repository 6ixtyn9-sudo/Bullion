"""The harness's lane money has to be the lanes' real money.

It replayed 114 settled lane tickets where 102 were staked, and spread a day's
stake over whatever was on the card. ``--parity`` passed throughout, because it
compares tickets and prices, not stakes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.replay import (  # noqa: E402
    DayEvidence,
    ReplaySpec,
    bank_check,
    lane_knob_sweep,
    load_evidence,
    replay,
    staked_tickets,
)
from bullion.tickets import _allocate_live_stakes, _dial_weights  # noqa: E402
import bullion.replay as replay_module  # noqa: E402

DAILY = ReplaySpec(stake_mode="daily_pct", stake_frac=0.25)


def _ticket(name: str, odds: float, dial, legs: int = 2) -> dict:
    eligibility = {} if dial is None else {"admission_stake": dial}
    leg = {"forecast_id": name, "eligibility": eligibility, "book": {"selected_decimal_price": odds ** (1 / legs)}}
    return {"ticket_id": name, "leg_count": legs, "legs": [dict(leg) for _ in range(legs)], "combined_decimal_odds": odds}


def _day(monkeypatch, tickets, *, schema: int = 9, date: str = "2026-12-20", outcomes=None) -> DayEvidence:
    monkeypatch.setattr(replay_module, "select_tickets", lambda day, spec=ReplaySpec(): list(tickets))
    return DayEvidence(
        date=date, lane="nba", league="nba", decision_id="d", frozen_at=f"{date}T00:00:00Z",
        receipt={"receipt_schema_version": schema}, candidate_pool=[{}], selection_policy={"limit": 3},
        outcomes_by_fid=outcomes or {t["ticket_id"]: "win" for t in tickets},
    )


def test_every_lane_reproduces_its_published_record_and_bank() -> None:
    check = bank_check(ROOT / "localdata", load_evidence(ROOT / "localdata"))
    assert [row["lane"] for row in check["lanes"] if not row["settle_ok"]] == []
    assert [row["rule_mismatches"] for row in check["lanes"] if row["rule_mismatches"]] == []
    assert sum(row["rule_checked"] for row in check["lanes"]) >= 21
    for row in check["lanes"]:
        assert row["today_settled"] == row["real_settled"], row["lane"]


def test_a_ticket_sized_at_zero_is_not_a_bet_and_its_share_is_not_spent(monkeypatch) -> None:
    tickets = [_ticket("a", 4.0, 0.01), _ticket("b", 4.0, 0.0), _ticket("c", 4.0, 0.02)]
    result = replay([_day(monkeypatch, tickets)], DAILY)
    assert (result["tickets_settled"], result["wins"], result["flat_profit"]) == (2, 2, pytest.approx(6.0))
    live = _allocate_live_stakes(tickets, 100.0, "daily_pct", 0.25, 0.25, _dial_weights(tickets), 0.0, slots=3)
    assert result["final_bank"] == pytest.approx(100.0 + sum(live) * 3.0)


def test_cards_from_before_the_dial_keep_every_ticket(monkeypatch) -> None:
    tickets = [_ticket("a", 4.0, None), _ticket("b", 1.5, None, legs=1)]
    assert len(staked_tickets(_day(monkeypatch, tickets, schema=4), ReplaySpec())) == 2


def test_the_sibling_rule_applies_from_its_own_receipts_unless_told_otherwise(monkeypatch) -> None:
    """eng.1 2026-12-21: singles at 1.57 and 2.40, neither able to cover a card of three."""
    tickets = [_ticket("a", 1.57, 0.04, legs=1), _ticket("b", 2.40, 0.01, legs=1)]
    new, old = _day(monkeypatch, tickets), _day(monkeypatch, tickets, schema=8)
    assert staked_tickets(new, ReplaySpec()) == []
    assert len(staked_tickets(new, ReplaySpec(sibling_cover=False))) == 2
    assert len(staked_tickets(old, ReplaySpec())) == 2
    assert staked_tickets(old, ReplaySpec(sibling_cover=True)) == []


def test_the_forward_choice_uses_earlier_days_only(monkeypatch) -> None:
    """The setting that wins only on the last day must not be picked for that day."""
    book = {
        ("live", "2026-12-20"): ("w", "w"), ("late", "2026-12-20"): ("w", "l"),
        ("live", "2026-12-21"): ("l",), ("late", "2026-12-21"): ("w",),
    }

    def tickets(day, spec=ReplaySpec()):
        arm = "late" if spec.limit == 1 else "live"
        return [_ticket(f"{kind}{i}", 3.0, 0.01) for i, kind in enumerate(book[(arm, day.date)])]

    outcomes = {f"{kind}{i}": {"w": "win", "l": "loss"}[kind] for kind in "wl" for i in range(2)}
    days = [_day(monkeypatch, [], date=date, outcomes=outcomes) for date in ("2026-12-20", "2026-12-21")]
    monkeypatch.setattr(replay_module, "select_tickets", tickets)
    sweep = lane_knob_sweep(days, knobs=(("late", {"limit": 1}),), min_tickets=2)
    assert sweep["production_same_days"]["settled"] == 1
    assert sweep["chosen_on_earlier_days"]["flat_profit"] == pytest.approx(-1.0)
    assert sweep["lanes"][0]["settings"][0]["settled"] == 3
