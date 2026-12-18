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


def test_the_measurable_block_compares_against_the_deployed_row():
    """70 was quoted once and retracted; 125 is what the dispatcher runs."""
    _, below = _split()
    assert "recorded observations, not capacity" in below
    assert "**58**" in below and "125" in below
    assert "That was the wrong row" in below
    assert "67 legs" in below


def test_the_block_says_the_scheduling_lever_is_already_pulled():
    _, below = _split()
    assert "twin lever is already pulled" in below
    assert "capture path, not the selection" in below
    assert "clv.py:263" in below, "names where the bound actually is"
    assert "0 of 86" in below, "whole-game capture, not one market"


def test_no_superseded_capacity_row_is_left_standing():
    """The retracted figure must not survive in its own block."""
    _, below = _split()
    assert below.count("### 2026-12-18") == 3, "three blocks: sigma_m, record line, measurable"


def test_the_gate_answer_survives_every_correction():
    _, below = _split()
    assert "ncaa_w 12" in below and "threshold of 30" in below
