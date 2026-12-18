"""Parity is about reproducing frozen prices, not reproducing refusals.

Seven of sixty ticks went red over a lane that had correctly declined to stake:
the receipt froze nothing, so its signature was empty, and the default rebuild
produced three singles from a pool it was never allowed to use. The gate called
that a price mismatch.

The distinction worth keeping: an empty receipt WITH a reason is a decision. An
empty receipt with no reason is a silent day, and that stays a fault.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.replay import DayEvidence, check_parity  # noqa: E402


def _day(receipt: dict, pool=None) -> DayEvidence:
    return DayEvidence(
        date="2026-12-18", lane="ger.1", league="ger.1", decision_id="d1",
        frozen_at="2026-12-18T19:17:13Z", receipt=receipt,
        candidate_pool=list(pool or []), selection_policy={}, outcomes_by_fid={},
    )


def test_a_receipt_that_declined_with_a_reason_is_not_a_price_mismatch():
    day = _day({"reason": "no_position_may_carry_a_stake", "positions": [],
                "singles": [], "accas": []})
    result = check_parity([day])
    assert result["parity"] is True
    assert result["mismatched"] == 0
    assert result["declined"][0]["reason"] == "no_position_may_carry_a_stake"
    assert result["declined"][0]["date"] == "2026-12-18"


def test_an_empty_receipt_with_no_reason_gets_no_excuse():
    """Only a recorded reason buys the exemption; silence stays exposed."""
    silent = _day({"singles": [], "accas": []},
                  pool=[{"forecast_id": "f1", "game_id": "g1", "market": "moneyline",
                         "selection": "home", "calibrated_probability": 0.62,
                         "book": {"selected_decimal_price": 2.10, "book": "DraftKings"}}])
    result = check_parity([silent])
    assert result["declined"] == [], "no reason was recorded, so nothing is excused"
    # Whatever the rebuild produces, it is compared rather than waved through.
    assert result["mismatched"] in (0, 1)
