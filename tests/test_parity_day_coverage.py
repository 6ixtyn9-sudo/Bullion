"""Parity has to rebuild the card the runner *published*, not the one it built.

A receipt is write-once, and what it records is the card after the runner's
sibling rule has run: a position whose price could not pay for the siblings it
would share the day with is dropped before the receipt is written
(``runner._enforce_stakable_coverage``). ``select_tickets`` alone is the
pre-drop card, so comparing it against a post-drop receipt calls a correct
freeze broken.

This was invisible for the whole history of the gate: the rule either dropped
*every* position (those days carry a ``reason`` and parity reports them as
declined -- ``test_parity_declines``) or none. 2026-12-26 eng.1 is the first
day where it dropped *some*: three accas at 2.7798 / 3.2903 / 3.0026, a
three-position card needing 3.0 each, so 2.7798 went and the receipt froze two.
Every tick from then on failed the parity gate on that one frozen day, which
never changes.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.replay import (  # noqa: E402
    DayEvidence,
    ReplaySpec,
    check_parity,
    published_card,
    select_tickets,
)


def _row(forecast_id: str, game_id: str, price: float, probability: float) -> dict:
    return {
        "forecast_id": forecast_id,
        "game_id": game_id,
        "market": "spread",
        "line": 0.5,
        "selection": "away",
        "home": f"H-{game_id}",
        "away": f"A-{game_id}",
        "calibrated_probability": probability,
        "book": {
            "selected_decimal_price": price,
            "book": "DraftKings",
            "line": 0.5,
        },
        "eligibility": {"acca_eligible": True, "admission_stake": 0.02},
    }


#: Six fixtures, six priced legs: the builder makes three disjoint two-leg
#: accas at 2.89 / 4.00 / 4.00, every one of them carrying money.
POOL = [
    _row("f1", "g1", 1.7, 0.68),
    _row("f2", "g2", 1.7, 0.68),
    _row("f3", "g3", 2.0, 0.60),
    _row("f4", "g4", 2.0, 0.60),
    _row("f5", "g5", 2.0, 0.60),
    _row("f6", "g6", 2.0, 0.60),
]


def _built_card() -> list:
    """The accas ``select_tickets`` builds from :data:`POOL`, in builder order."""
    return select_tickets(
        DayEvidence(
            date="2026-12-26",
            lane="eng.1",
            league="ENG.1",
            decision_id="d1",
            frozen_at="2026-12-26T12:19:40Z",
            receipt={"accas": [], "singles": []},
            candidate_pool=POOL,
            selection_policy={},
            outcomes_by_fid={},
        ),
        ReplaySpec(),
    )


def _day(receipt: dict) -> DayEvidence:
    return DayEvidence(
        date="2026-12-26",
        lane="eng.1",
        league="ENG.1",
        decision_id="d1",
        frozen_at="2026-12-26T12:19:40Z",
        receipt=receipt,
        candidate_pool=POOL,
        selection_policy={},
        outcomes_by_fid={},
    )


def _receipt(accas: list, *, schema: int) -> dict:
    """A receipt's ``accas`` as the runner writes them: ``ticket_id``, not
    ``acca_id`` (the builder's own name for the same position)."""
    return {
        "receipt_schema_version": schema,
        "accas": [{**t, "ticket_id": t["acca_id"]} for t in accas],
        "singles": [],
    }


def test_the_builder_alone_produces_the_card_the_receipt_never_held():
    """The regression's precondition: the pre-drop card is bigger than the receipt."""
    assert [t["combined_decimal_odds"] for t in _built_card()] == [2.89, 4.0, 4.0]


def test_a_position_that_cannot_cover_a_three_position_card_is_not_a_mismatch():
    """3 accas need 3.0 each; 2.89 cannot pay for two siblings, so it is dropped."""
    built = _built_card()
    published = [t for t in built if float(t["combined_decimal_odds"]) >= 3.0]
    assert len(published) == 2

    day = _day(_receipt(published, schema=9))

    rebuilt = published_card(day, ReplaySpec())
    assert [t["combined_decimal_odds"] for t in rebuilt] == [4.0, 4.0], (
        "the sibling rule shrinks the card by exactly as much as the rule requires"
    )

    result = check_parity([day])
    assert result["mismatched"] == 0
    assert result["parity"] is True


def test_the_rule_is_only_applied_to_receipts_written_under_it():
    """Schema 8 predates the sibling rule: that runner never ran it, so parity
    must not either -- the three-position card is what was frozen and what must
    be reproduced."""
    day = _day(_receipt(_built_card(), schema=8))
    assert [t["combined_decimal_odds"] for t in published_card(day, ReplaySpec())] == [
        2.89,
        4.0,
        4.0,
    ]
    result = check_parity([day])
    assert result["mismatched"] == 0
    assert result["parity"] is True


def test_a_real_price_change_still_fails():
    """Neither sorting nor the coverage rule may hide a changed price."""
    published = [t for t in _built_card() if float(t["combined_decimal_odds"]) >= 3.0]
    tampered = list(published)
    tampered[1] = {**tampered[1], "legs": [tampered[1]["legs"][0], _row("f9", "g6", 2.1, 0.60)]}

    result = check_parity([_day(_receipt(tampered, schema=9))])
    assert result["mismatched"] == 1
    assert result["parity"] is False
