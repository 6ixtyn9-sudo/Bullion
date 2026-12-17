"""Frozen receipt shapes, including an unmodified historical receipt.

Fixture: c154242295ca4cd3de59789262b2201926bf9af7,
localdata/nfl/auto_tickets_2026-11-27_no_bet.json.
"""
import json
from pathlib import Path

import pytest

from bullion.models import BookQuote, Forecast, LEAGUES
from bullion.replay import load_evidence
from bullion.tickets import RECEIPT_SCHEMA_VERSION, freeze_receipt, pick_row

from .test_tickets_and_replay import _pool

# Never alter an existing entry: a changed pick shape requires a new version.
# The first entry is the frozen 2026-11-27 shape (and every receipt frozen
# before the D3/D6 disclosure bump); the second adds those keys
# (margin_orientation, model_fit).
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
    2: frozenset({
        "forecast_id", "pick_id", "date", "game_id", "league", "scheduled_utc",
        "home", "away", "market", "period", "selection", "line", "role", "model",
        "source", "raw_probability", "calibrated_probability", "push_probability",
        "alternative_probabilities", "expected_margin", "expected_total",
        "margin_orientation", "model_fit",
        "training_outcome_rows", "book", "prediction", "calibration",
        "calibration_version", "eligibility", "bucket", "prior_heavy", "price_evidence",
        "grade_status", "outcome", "paper_only",
    }),
    # The opening-line bump adds its verdict beside the closing one. EVIDENCE,
    # not a gate: ``beats_book`` still decides, so a lane cannot become
    # ticketable by beating an opening price the market has since moved off.
    3: frozenset({
        "forecast_id", "pick_id", "date", "game_id", "league", "scheduled_utc",
        "home", "away", "market", "period", "selection", "line", "role", "model",
        "source", "raw_probability", "calibrated_probability", "push_probability",
        "alternative_probabilities", "expected_margin", "expected_total",
        "margin_orientation", "model_fit",
        "training_outcome_rows", "book", "prediction", "calibration",
        "calibration_version", "eligibility", "bucket", "prior_heavy", "price_evidence",
        "grade_status", "outcome", "paper_only",
    }),
    # The cold-start bump adds provisional fields to eligibility; pick keys
    # unchanged.
    4: frozenset({
        "forecast_id", "pick_id", "date", "game_id", "league", "scheduled_utc",
        "home", "away", "market", "period", "selection", "line", "role", "model",
        "source", "raw_probability", "calibrated_probability", "push_probability",
        "alternative_probabilities", "expected_margin", "expected_total",
        "margin_orientation", "model_fit",
        "training_outcome_rows", "book", "prediction", "calibration",
        "calibration_version", "eligibility", "bucket", "prior_heavy", "price_evidence",
        "grade_status", "outcome", "paper_only",
    }),
}
# The staleness bump changed what lives INSIDE eligibility, not the pick row
# itself, so the top-level shape is the cold-start bump's, restated by reference
# rather than copied — the pin still fails if a key is added or dropped.
PICK_KEYS_BY_VERSION[5] = PICK_KEYS_BY_VERSION[4]
PICK_KEYS_BY_VERSION[6] = PICK_KEYS_BY_VERSION[4]
PICK_KEYS_BY_VERSION[7] = PICK_KEYS_BY_VERSION[4]
PICK_KEYS_BY_VERSION[8] = PICK_KEYS_BY_VERSION[4]
PICK_KEYS_BY_VERSION[9] = PICK_KEYS_BY_VERSION[4]


def test_pick_row_keys_are_pinned_to_receipt_version(tmp_path):
    _, rows = _pool(tmp_path, n=1)
    assert frozenset(rows[0]) == PICK_KEYS_BY_VERSION[RECEIPT_SCHEMA_VERSION]


# The top-level pin says nothing about what lives inside the payloads, and
# ``calibration`` is exactly where ``n`` and ``n_games`` were confused for
# weeks: the row said "training_games" while the number counted outcome rows.
# Pin depth two as well, so a nested key cannot be added or renamed silently.
NESTED_KEYS_BY_VERSION = {
    1: {
        "calibration": frozenset({
            "base_rate_brier", "beats_book", "book_benchmark_implausible",
            "book_benchmark_se", "book_benchmark_threshold", "book_brier",
            "brier_cap", "brier_delta_vs_book", "brier_score", "calibration_inputs",
            "calibration_version", "minimum_samples", "n", "n_book_games", "n_games",
            "oos_brier", "paired_model_brier", "platt", "reasons", "segment",
            "skill_vs_base_rate", "status", "sufficient_for_accas",
        }),
        "eligibility": frozenset({
            "acca_eligible", "beats_book", "brier_cap", "brier_delta_vs_book",
            "claimed_edge", "cold_start_admitted", "edge_implausible", "evidence_state",
            "model_brier", "prior_roi_cold_start_provisional", "reasons",
        }),
        "price_evidence": frozenset({
            "book", "observed_utc", "selected_decimal_price",
        }),
        "book": frozenset({
            "book", "frozen", "game_id", "line", "main_line", "market",
            "observed_utc", "operational_validation", "period", "pre_match",
            "price_provenance", "provider", "selected_decimal_price", "side_prices",
            "source_modified_utc", "source_permission",
        }),
        "prediction": frozenset({
            "frozen", "model", "observed_utc", "provider",
        }),
    },
    2: {
        "calibration": frozenset({
            "base_rate_brier", "beats_book", "book_benchmark_implausible",
            "book_benchmark_se", "book_benchmark_threshold", "book_brier",
            "brier_cap", "brier_delta_vs_book", "brier_score", "calibration_inputs",
            "calibration_version", "minimum_samples", "n", "n_book_games", "n_games",
            "oos_brier", "paired_model_brier", "platt", "reasons", "segment",
            "skill_vs_base_rate", "status", "sufficient_for_accas",
            # D4 population labels: the three Brier-family numbers in one block
            # are not comparable; every receipt says what each one is and which
            # one is the verdict.
            "brier_population", "paired_population", "verdict_authority",
        }),
        "eligibility": frozenset({
            "acca_eligible", "beats_book", "brier_cap", "brier_delta_vs_book",
            "claimed_edge", "cold_start_admitted", "edge_implausible", "evidence_state",
            "model_brier", "prior_roi_cold_start_provisional", "reasons",
        }),
        "price_evidence": frozenset({
            "book", "observed_utc", "selected_decimal_price",
        }),
        "book": frozenset({
            "book", "frozen", "game_id", "line", "main_line", "market",
            "observed_utc", "operational_validation", "period", "pre_match",
            "price_provenance", "provider", "selected_decimal_price", "side_prices",
            "source_modified_utc", "source_permission",
        }),
        "prediction": frozenset({
            "frozen", "model", "observed_utc", "provider",
        }),
        # The pin test runs on engine-less hand-built rows, whose model_fit is
        # empty; the DEEP shape every engine must stamp (one uniform key set
        # across all four engines) is pinned in test_engines.py
        # (test_model_fit_shape_is_uniform_across_engines).
        "model_fit": frozenset(),
    },
    3: {
        "calibration": frozenset({
            "base_rate_brier", "beats_book", "book_benchmark_implausible",
            "book_benchmark_se", "book_benchmark_threshold", "book_brier",
            "brier_cap", "brier_delta_vs_book", "brier_score", "calibration_inputs",
            "calibration_version", "minimum_samples", "n", "n_book_games", "n_games",
            "oos_brier", "paired_model_brier", "platt", "reasons", "segment",
            "skill_vs_base_rate", "status", "sufficient_for_accas",
            "brier_population", "paired_population", "verdict_authority",
            # The opening-line benchmark, published beside the close.
            "opening_book_brier", "paired_model_brier_vs_open",
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
        }),
        "eligibility": frozenset({
            "acca_eligible", "beats_book", "brier_cap", "brier_delta_vs_book",
            "claimed_edge", "cold_start_admitted", "edge_implausible", "evidence_state",
            "model_brier", "prior_roi_cold_start_provisional", "reasons",
            # Mirror of the three decision-adjacent opening fields. The
            # GATE still reads only ``beats_book``.
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
        }),
        "price_evidence": frozenset({
            "book", "observed_utc", "selected_decimal_price",
        }),
        "book": frozenset({
            "book", "frozen", "game_id", "line", "main_line", "market",
            "observed_utc", "operational_validation", "period", "pre_match",
            "price_provenance", "provider", "selected_decimal_price", "side_prices",
            "source_modified_utc", "source_permission",
        }),
        "prediction": frozenset({
            "frozen", "model", "observed_utc", "provider",
        }),
        "model_fit": frozenset(),
    },
    4: {
        "calibration": frozenset({
            "base_rate_brier", "beats_book", "book_benchmark_implausible",
            "book_benchmark_se", "book_benchmark_threshold", "book_brier",
            "brier_cap", "brier_delta_vs_book", "brier_score", "calibration_inputs",
            "calibration_version", "minimum_samples", "n", "n_book_games", "n_games",
            "oos_brier", "paired_model_brier", "platt", "reasons", "segment",
            "skill_vs_base_rate", "status", "sufficient_for_accas",
            "brier_population", "paired_population", "verdict_authority",
            "opening_book_brier", "paired_model_brier_vs_open",
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
        }),
        "eligibility": frozenset({
            "acca_eligible", "beats_book", "brier_cap", "brier_delta_vs_book",
            "claimed_edge", "cold_start_admitted", "edge_implausible", "evidence_state",
            "model_brier", "prior_roi_cold_start_provisional", "reasons",
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
            # Cold-start provisional audit: sample-size gates may be bypassed
            # with a flag instead of refusing the leg, so the card is explicit
            # that it priced from empty.
            "hard_reasons", "provisional_reasons", "provisional_sample_gate_bypassed",
            "allow_provisional",
        }),
        "price_evidence": frozenset({
            "book", "observed_utc", "selected_decimal_price",
        }),
        "book": frozenset({
            "book", "frozen", "game_id", "line", "main_line", "market",
            "observed_utc", "operational_validation", "period", "pre_match",
            "price_provenance", "provider", "selected_decimal_price", "side_prices",
            "source_modified_utc", "source_permission",
        }),
        "prediction": frozenset({
            "frozen", "model", "observed_utc", "provider",
        }),
        "model_fit": frozenset(),
    },
    # The staleness bump adds its probe to eligibility; pick keys unchanged.
    5: {
        "calibration": frozenset({
            "base_rate_brier", "beats_book", "book_benchmark_implausible",
            "book_benchmark_se", "book_benchmark_threshold", "book_brier",
            "brier_cap", "brier_delta_vs_book", "brier_score", "calibration_inputs",
            "calibration_version", "minimum_samples", "n", "n_book_games", "n_games",
            "oos_brier", "paired_model_brier", "platt", "reasons", "segment",
            "skill_vs_base_rate", "status", "sufficient_for_accas",
            "brier_population", "paired_population", "verdict_authority",
            "opening_book_brier", "paired_model_brier_vs_open",
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
        }),
        "eligibility": frozenset({
            "acca_eligible", "beats_book", "brier_cap", "brier_delta_vs_book",
            "claimed_edge", "cold_start_admitted", "edge_implausible", "evidence_state",
            "model_brier", "prior_roi_cold_start_provisional", "reasons",
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
            # Cold-start provisional audit: sample-size gates may be bypassed
            # with a flag instead of refusing the leg, so the card is explicit
            # that it priced from empty.
            "hard_reasons", "provisional_reasons", "provisional_sample_gate_bypassed",
            "allow_provisional",
            # Staleness probe: a band that stopped receiving settled picks
            # degrades from a hard refusal to a flagged probe, so a lane can
            # earn its way back. The flag and the band's age travel on the row.
            "prior_roi_stale_probe", "prior_roi_age_days",
        }),
        "price_evidence": frozenset({
            "book", "observed_utc", "selected_decimal_price",
        }),
        "book": frozenset({
            "book", "frozen", "game_id", "line", "main_line", "market",
            "observed_utc", "operational_validation", "period", "pre_match",
            "price_provenance", "provider", "selected_decimal_price", "side_prices",
            "source_modified_utc", "source_permission",
        }),
        "prediction": frozenset({
            "frozen", "model", "observed_utc", "provider",
        }),
        "model_fit": frozenset(),
    },
    # The shadow-record bump replaces the elapsed-time probe: a refused
    # lane is opened by the picks it wanted and the gate refused winning,
    # not by how long it has been shut.
    6: {
        "calibration": frozenset({
            "base_rate_brier", "beats_book", "book_benchmark_implausible",
            "book_benchmark_se", "book_benchmark_threshold", "book_brier",
            "brier_cap", "brier_delta_vs_book", "brier_score", "calibration_inputs",
            "calibration_version", "minimum_samples", "n", "n_book_games", "n_games",
            "oos_brier", "paired_model_brier", "platt", "reasons", "segment",
            "skill_vs_base_rate", "status", "sufficient_for_accas",
            "brier_population", "paired_population", "verdict_authority",
            "opening_book_brier", "paired_model_brier_vs_open",
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
        }),
        "eligibility": frozenset({
            "acca_eligible", "beats_book", "brier_cap", "brier_delta_vs_book",
            "claimed_edge", "cold_start_admitted", "edge_implausible", "evidence_state",
            "model_brier", "prior_roi_cold_start_provisional", "reasons",
            "brier_delta_vs_open", "n_book_games_open", "n_book_games_moved",
            # Cold-start provisional audit: sample-size gates may be bypassed
            # with a flag instead of refusing the leg, so the card is explicit
            # that it priced from empty.
            "hard_reasons", "provisional_reasons", "provisional_sample_gate_bypassed",
            "allow_provisional",
            # Shadow channel: the refused picks' record is what opens a band
            # the lane's own stakes could not. The count and the shrunk return
            # of that record travel with the flag.
            "prior_roi_shadow_unlock", "prior_roi_shadow_n", "prior_roi_shadow_roi",
        }),
        "price_evidence": frozenset({
            "book", "observed_utc", "selected_decimal_price",
        }),
        "book": frozenset({
            "book", "frozen", "game_id", "line", "main_line", "market",
            "observed_utc", "operational_validation", "period", "pre_match",
            "price_provenance", "provider", "selected_decimal_price", "side_prices",
            "source_modified_utc", "source_permission",
        }),
        "prediction": frozenset({
            "frozen", "model", "observed_utc", "provider",
        }),
        "model_fit": frozenset(),
    },
}

# The calibration-authority bump: a leg accepted because the model's probabilities
# beat the closing line, against a lane whose cash record did not. The verdict,
# its sample and its delta travel with the row, and so does the name of the
# authority that admitted it — an admission that cannot be attributed is an
# admission nobody can audit.
NESTED_KEYS_BY_VERSION[7] = {
    field: frozenset(keys) if field != "eligibility" else frozenset(
        set(keys) | {
            "admission_authority",
            "prior_calibration_verdict",
            "prior_calibration_n",
            "prior_calibration_delta",
        }
    )
    for field, keys in NESTED_KEYS_BY_VERSION[6].items()
}

# The stake-dial bump: how much of the bank this leg is worth, and the three
# inputs that produced it. The number travels with the row so an admission can
# be audited as arithmetic rather than as policy.
NESTED_KEYS_BY_VERSION[8] = {
    field: frozenset(keys) if field != "eligibility" else frozenset(
        set(keys) | {
            "admission_stake",
            "admission_stake_reason",
            "admission_confidence",
            "admission_posterior_edge",
            "admission_claimed_edge",
            "admission_roi_shrink",
        }
    )
    for field, keys in NESTED_KEYS_BY_VERSION[7].items()
}


# The stake-veto bump: which provisional override bought a leg a place on the card
# without buying it a stake. A zero that cannot say why it is zero is the failure
# this whole round was about, so the reason travels with the number.
NESTED_KEYS_BY_VERSION[9] = {
    field: frozenset(keys) if field != "eligibility" else frozenset(
        set(keys) | {"admission_stake_vetoed_by"}
    )
    for field, keys in NESTED_KEYS_BY_VERSION[8].items()
}


def test_nested_payload_keys_are_pinned_to_receipt_version(tmp_path):
    _, rows = _pool(tmp_path, n=1)
    pinned = NESTED_KEYS_BY_VERSION[RECEIPT_SCHEMA_VERSION]
    for field, expected in pinned.items():
        assert field in rows[0], f"pick row lost nested payload {field!r}"
        assert frozenset(rows[0][field]) == expected, field


def test_legacy_and_current_receipts_parse_preserving_shared_fields(tmp_path):
    fixture = Path(__file__).parent / "fixtures/nfl/auto_tickets_2026-11-27_no_bet.json"
    legacy = json.loads(fixture.read_text())
    old = legacy["candidate_pool"][0]
    assert "freeze_age_hours" not in old
    assert {"training_games", "residual_games"} <= old.keys()

    legacy_dir = tmp_path / "legacy/nfl"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "auto_tickets_2026-11-27_no_bet.json").write_bytes(fixture.read_bytes())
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
    freeze_receipt(tmp_path / "current", league=LEAGUES["nfl"], day="2026-11-27",
                   captured_utc=legacy["captured_at"], candidate_pool=[current], accas=[])
    new_day = load_evidence(tmp_path / "current")[0]
    new = new_day.candidate_pool[0]
    assert new_day.receipt["receipt_schema_version"] == RECEIPT_SCHEMA_VERSION
    assert {"training_outcome_rows"} <= new.keys()
    assert {key: old[key] for key in old.keys() & new.keys()} == {
        key: new[key] for key in old.keys() & new.keys()
    }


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
