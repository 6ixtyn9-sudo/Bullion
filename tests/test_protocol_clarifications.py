"""Pre-registered text is appended to, never edited.

A clarification written after the data arrives is only honest if the thing it
clarifies is still visible in its original form. So the guard here is a hash of
everything above the clarification marker: if any pre-registered line changes,
this fails. Fixing a typo above the line is possible — it just has to be a
deliberate act that updates the hash in the same commit, which is exactly the
friction the rule is asking for.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "clv_capture_2026-12-17.md"
MARKER = "## Dated clarifications"

#: sha256 of every byte above the clarification marker, as of 2026-12-18.
#: Covers the pre-registered table, the bands and the carried-forward section.
PRE_REGISTERED_PREFIX_SHA256 = (
    "29187f4a59d8f2d6029635860b788b6422f62a4b7aedbd18f83a61b991802887"
)


def _split() -> tuple[str, str]:
    text = REPORT.read_text(encoding="utf-8")
    assert MARKER in text, "the clarifications are appended under their own heading"
    above, below = text.split(MARKER, 1)
    return above, below


def test_nothing_above_the_clarifications_was_edited():
    above, _ = _split()
    digest = hashlib.sha256(above.encode()).hexdigest()
    assert digest == PRE_REGISTERED_PREFIX_SHA256, (
        "pre-registered text changed. A correction is appended below the marker; "
        "if this was deliberate, update PRE_REGISTERED_PREFIX_SHA256 in the same commit."
    )


def test_the_sigma_row_still_reads_as_it_was_decided():
    above, _ = _split()
    row = "| σ_m | from the accruing series at n ≥ 50, never assumed |"
    assert above.count(row) == 1, "the σ_m row is amended below, not rewritten in place"


def test_the_sigma_clarification_names_the_population_and_the_command():
    _, below = _split()
    assert "measurable population" in below
    assert "0.027356" in below
    assert "clv_report.py --populations" in below
    assert "structural zeros" in below


def test_the_record_correction_states_both_denominators():
    _, below = _split()
    assert "78 positions, 35W / 43L" in below
    assert "1W/2L" in below
    for lane, figure in (("esp.1", "PAPER SINGLE #2"), ("nhl", "PAPER 2-LEG ACCA #1")):
        assert lane in below and figure in below
    assert "78 staked" in below


def test_the_correction_cites_receipts_not_subtraction():
    _, below = _split()
    assert "read off the receipts' result field" in below
    assert "not inferred" in below


def test_the_measurable_column_is_recorded_not_projected():
    _, below = _split()
    assert "capacity" in below and "recorded" in below
    assert "Twelve legs had a" in below, "the gap between 70 and 58 is stated"
    assert "**58**" in below
    assert "nba 14 → **8**" in below


def test_the_lane_gate_is_reported_as_unmet_under_both_readings():
    _, below = _split()
    assert "no lane qualifies" in below
    assert "ncaa_w 12" in below and "nba 14" in below


def test_the_exactly_zero_bucket_is_the_evidence_for_the_join():
    _, below = _split()
    assert "0.000000" in below
    assert "mis-keyed" in below
    assert "signature of a close taken from the freeze row" in below


def test_the_capacity_correction_names_the_deployed_row():
    """70 was the wrong row; the dispatcher runs a superset of the 125 row."""
    _, below = _split()
    assert "wrong capacity row" in below
    assert "125 / 144 (87 %)" in below
    assert "67 legs" in below
    assert "not deployed" in below


def test_the_correction_says_the_scheduling_lever_is_spent():
    _, below = _split()
    assert "five-twin lever is spent" in below
    assert "capture path, not the schedule" in below
    assert "latest_quotes" in below


def test_the_gate_answer_survives_the_correction():
    _, below = _split()
    assert "ncaa_w 12" in below and "threshold of 30" in below
