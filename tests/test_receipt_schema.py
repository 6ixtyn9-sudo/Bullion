"""Frozen receipt shapes, including an unmodified historical receipt.

Fixture: c154242295ca4cd3de59789262b2201926bf9af7,
localdata/cfb/auto_tickets_2026-11-27_decision.json.
"""
import json
from pathlib import Path

import pytest

from bullion.models import BookQuote, Forecast, LEAGUES
from bullion.replay import load_evidence
from bullion.tickets import RECEIPT_SCHEMA_VERSION, freeze_receipt, pick_row

from .test_tickets_and_replay import _pool

# Never alter an existing entry: a changed pick shape requires a new version.
PICK_KEYS_BY_VERSION = {
    1: frozenset({
        "forecast_id", "pick_id", "date", "game_id", "league", "scheduled_utc",
        "home", "away", "market", "period", "selection", "line", "role", "model",
        "source", "raw_probability", "calibrated_probability", "push_probability",
        "alternative_probabilities", "expected_margin", "expected_total",
        "training_outcome_rows", "book", "prediction", "calibration",
        "calibration_version", "eligibility", "bucket", "prior_heavy", "price_evidence",
        "grade_status", "outcome", "paper_only",
    }),
}


def test_pick_row_keys_are_pinned_to_receipt_version(tmp_path):
    _, rows = _pool(tmp_path, n=1)
    assert frozenset(rows[0]) == PICK_KEYS_BY_VERSION[RECEIPT_SCHEMA_VERSION]


def test_legacy_and_current_receipts_parse_preserving_shared_fields(tmp_path):
    fixture = Path(__file__).parent / "fixtures/legacy_cfb_2026-11-27_decision.json"
    legacy = json.loads(fixture.read_text())
    old = legacy["candidate_pool"][0]
    assert "freeze_age_hours" not in old
    assert {"training_games", "residual_games"} <= old.keys()

    legacy_dir = tmp_path / "legacy/cfb"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "auto_tickets_2026-11-27_decision.json").write_bytes(fixture.read_bytes())
    old_day = load_evidence(tmp_path / "legacy")[0]
    assert old_day.candidate_pool[0] == old

    # Recreate the same forecast through the current writer, not an alias.
    b = old["book"]
    quote = BookQuote(game_id=old["game_id"], book=b["book"], market=b["market"],
                      observed_utc=b["observed_utc"], side_prices=b["side_prices"],
                      line=b["line"], provider=b["provider"], pre_match=b["pre_match"],
                      main_line=b["main_line"])
    forecast = Forecast(
        game_id=old["game_id"], league=old["league"], scheduled_utc=old["scheduled_utc"],
        home_name=old["home"], away_name=old["away"], market=old["market"],
        selection=old["selection"], raw_probability=old["raw_probability"], source=old["source"],
        period=old["period"], line=old["line"], push_probability=old["push_probability"],
        expected_margin=old["expected_margin"], expected_total=old["expected_total"],
        alternative_probabilities=old["alternative_probabilities"], book=quote,
        calibrated_probability=old["calibrated_probability"], calibration=old["calibration"],
        eligibility=old["eligibility"], role=old["role"],
    )
    current = pick_row(forecast, old["date"])
    assert PICK_KEYS_BY_VERSION[RECEIPT_SCHEMA_VERSION] <= current.keys()
    freeze_receipt(tmp_path / "current", league=LEAGUES["cfb"], day="2026-11-27",
                   captured_utc=legacy["captured_at"], candidate_pool=[current], accas=[])
    new_day = load_evidence(tmp_path / "current")[0]
    new = new_day.candidate_pool[0]
    assert new_day.receipt["receipt_schema_version"] == RECEIPT_SCHEMA_VERSION
    assert {"training_outcome_rows"} <= new.keys()
    assert {key: old[key] for key in old.keys() & new.keys()} == {
        key: new[key] for key in old.keys() & new.keys()
    }


def test_unchanged_version_rejects_an_unannounced_rename(tmp_path):
    _, rows = _pool(tmp_path, n=1)
    altered = dict(rows[0])
    altered["renamed_probability"] = altered.pop("raw_probability")
    with pytest.raises(AssertionError):
        assert frozenset(altered) == PICK_KEYS_BY_VERSION[RECEIPT_SCHEMA_VERSION]


@pytest.mark.parametrize("with_ticket", [False, True])
def test_frozen_receipt_carries_version_and_pinned_candidate_shape(tmp_path, with_ticket):
    league, rows = _pool(tmp_path, n=1)
    tickets = [{
        "acca_id": "ticket", "legs": rows, "leg_count": 1,
        "combined_decimal_odds": 1.95, "estimated_joint_win_probability": 0.62,
    }] if with_ticket else []
    freeze_receipt(tmp_path, league=league, day="2026-11-28",
                   captured_utc="2026-11-28T15:00:00Z", candidate_pool=rows, accas=tickets)
    evidence = load_evidence(tmp_path)[0]
    assert evidence.receipt["receipt_schema_version"] == RECEIPT_SCHEMA_VERSION
    assert set(evidence.candidate_pool[0]) == PICK_KEYS_BY_VERSION[RECEIPT_SCHEMA_VERSION] | {
        "freeze_age_hours"
    }
