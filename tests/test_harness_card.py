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
