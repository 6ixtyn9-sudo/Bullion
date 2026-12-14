"""The card stakes only what the lanes themselves decided to stake.

``load_pool`` used to re-derive admission from a short list of "hard" reasons,
so a leg the lane's own gate had refused still reached the card. On 2026-12-14
all 22 legs in the pool came from a lane whose receipt said no bet, and over
the six days 2026-12-09..14 ncaa_m — no bet on five of them — supplied 26 of
MODEL's 85 legs. The lane's verdict is now the only admission that counts.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def autobet():
    path = ROOT / "scripts" / "bullion_autobet.py"
    spec = importlib.util.spec_from_file_location("bullion_autobet_admission", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(
    forecast_id: str,
    *,
    acca: bool | None,
    suff: bool = False,
    game: str = "g1",
    league: str = "ncaa_m",
) -> dict:
    row = {
        "forecast_id": forecast_id,
        "league": league,
        "market": "moneyline",
        "game_id": game,
        "selection": "home",
        "line": None,
        "home": "Home",
        "away": "Away",
        "scheduled_utc": "2026-12-14T18:00:00Z",
        "raw_probability": 0.55,
        "calibrated_probability": 0.55,
        "book": {
            "book": "pinnacle",
            "selected_decimal_price": 1.90,
            "side_prices": {"home": 1.90, "away": 1.90},
            "observed_utc": "2026-12-14T10:00:00Z",
        },
        "calibration": {"sufficient_for_accas": suff},
    }
    if acca is not None:
        row["eligibility"] = {
            "acca_eligible": acca,
            "reasons": [] if acca else ["prior_roi_not_positive"],
        }
    return row


def _write_receipt(
    localdata: Path,
    rows: list[dict],
    *,
    lane: str = "ncaa_m",
    date: str = "2026-12-14",
    no_bet: bool = False,
) -> None:
    lane_dir = localdata / lane
    lane_dir.mkdir(parents=True, exist_ok=True)
    suffix = "_no_bet" if no_bet else "_decision"
    payload = {
        "schema_version": (
            "magolide.no_bet_decision" if no_bet else "magolide.paper_ticket_receipt"
        ),
        "status": "frozen_no_bet" if no_bet else "frozen",
        "decision_id": "d1",
        "date": date,
        "league": lane.upper(),
        "frozen_at": f"{date}T10:00:00Z",
        "receipt_schema_version": 4,
        "paper_only": True,
        "candidate_pool": rows,
    }
    (lane_dir / f"auto_tickets_{date}{suffix}.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def test_a_refused_leg_never_reaches_the_card(autobet, tmp_path):
    """Eligibility is the lane's verdict, and ``sufficient_for_accas`` is not it.

    A lane can report a segment calibrated enough for accas while the ticket
    gate refused the leg on the ROI band or on Brier against the book. That is
    the state ncaa_m spent 2026-12-10..14 in: 22 pool rows, none eligible.
    """
    _write_receipt(
        tmp_path,
        [
            _row("eligible", acca=True),
            _row("refused", acca=False, suff=True, game="g2"),
            _row("refused-hard", acca=False, game="g3"),
        ],
    )
    pool, _ = autobet.load_pool(tmp_path, autobet.Rule())
    fids = {leg["forecast_id"] for legs in pool.values() for leg in legs}
    assert fids == {"eligible"}, "only the leg the lane itself admitted may be staked"


def test_a_no_bet_lane_yields_no_tickets(autobet, tmp_path):
    """The exact 2026-12-14 shape: a whole pool from a lane that said no bet."""
    _write_receipt(
        tmp_path,
        [_row("a", acca=False, game="g1"), _row("b", acca=False, game="g2")],
        no_bet=True,
    )
    pool, _ = autobet.load_pool(tmp_path, autobet.Rule())
    assert pool == {}
    record = autobet.walk_forward(pool, autobet.Rule())
    assert record == [], "no pool means nothing to replay, not an empty ticket list"
    assert not any(
        r["cards"][card]["tickets"] for r in record for card in ("edge", "model", "banker")
    )


def test_an_eligible_leg_still_reaches_the_card(autobet, tmp_path):
    """The fix must not be satisfied by refusing everything.

    Two leagues, because a ticket carries at most one leg per league
    (``--max-per-league`` 1) and MODEL needs two legs.
    """
    _write_receipt(tmp_path, [_row("a", acca=True), _row("b", acca=True, game="g2")])
    _write_receipt(
        tmp_path,
        [_row("c", acca=True, game="g3", league="nhl")],
        lane="nhl",
    )
    pool, _ = autobet.load_pool(tmp_path, autobet.Rule())
    assert {leg["forecast_id"] for legs in pool.values() for leg in legs} == {"a", "b", "c"}
    record = autobet.walk_forward(pool, autobet.Rule())
    tickets = [t for r in record for t in r["cards"]["model"]["tickets"]]
    assert tickets, "admitted legs from two leagues are a MODEL ticket"


def test_legacy_rows_without_an_eligibility_block_still_flow(autobet, tmp_path):
    """Receipts frozen before the gate existed must keep reproducing."""
    _write_receipt(tmp_path, [_row("legacy", acca=None)])
    pool, _ = autobet.load_pool(tmp_path, autobet.Rule())
    assert {leg["forecast_id"] for legs in pool.values() for leg in legs} == {"legacy"}
