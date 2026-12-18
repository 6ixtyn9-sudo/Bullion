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
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "clv_capture_2026-12-17.md"
MARKER = "## Dated clarifications"
DATA = ROOT / "localdata" / "_backfill" / "clv_2026-12-17.json"

FIGURE = re.compile(r"\d+(?:\.\d+)?")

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
    assert "capture path" in below
    assert "latest_quotes" in below


def test_no_superseded_capacity_row_is_left_standing():
    """The retracted figure must not survive in its own block."""
    _, below = _split()
    assert below.count("### 2026-12-18") == 3, "three blocks: sigma_m, record line, measurable"


def test_the_gate_answer_survives_every_correction():
    _, below = _split()
    assert "ncaa_w 12" in below and "threshold of 30" in below


# ---------------------------------------------------------------------------
# The claims ledger.
#
# PR #140's first commit quoted 70 against 58 -- a capacity row that is not
# deployed -- because nothing in the suite checked whether a figure in the
# clarifications had provenance. The prose rule ("each names the command or the
# receipt that reproduces it") was only as strong as the discipline of whoever
# wrote the block. These tests make it mechanical: every numeric token below
# the marker must be accounted for, in one of exactly four ways.
#
#   1. printed by the command the block names (the tool, run here for real);
#   2. rebuilt by this test from committed bytes (receipts, evidence file);
#   3. quoted from the pre-registered prefix (checked against the prefix);
#   4. marked on its own lines as a projection, so the caveat travels with
#      the number instead of living in another paragraph.
#
# A figure that arrives without an account fails here, at authoring time --
# not on the 22nd, when the gate reads it.
# ---------------------------------------------------------------------------

# Tokens that are not claims: fragments of the report's own dates (the block
# headings 2026-12-18 and the receipts' 2026-12-14) and one PR reference.
IDENTIFIERS = {"18", "14", "130"}

#: below-token -> the prefix string it claims to quote. Each is checked.
PREFIX_QUOTED = {
    "16": "t16",            # the criticals the bands are built on
    "100": "n=100",         # the band threshold
    "50": "n ≥ 50",         # the sigma row's denominator
    "30": "n_lane ≥ 30",    # the lane gate
    "10": "10 slots",       # the grid row the note quotes
    "46": "16,46",          # the deployed dispatcher's minutes
    "22": "22nd",           # the pre-registered read date
}

#: the projected deployed capacity the block carries. Only its arithmetic is
#: checked here; the projection marker beside every mention is checked above.
PROJECTED_CAPACITY = 125

#: figures that are projections; the marker must sit within two lines.
PROJECTED = {str(PROJECTED_CAPACITY), "70"}
PROJECTION_MARKERS = ("projection", "uncommitted", "not deployed", "wrong row", "superset")

_TOOL_OUTPUT: list[str] = []


def _documented_command() -> str:
    """Run the exact command the clarifications name, return its stdout."""
    if not _TOOL_OUTPUT:
        proc = subprocess.run(
            [sys.executable, "scripts/clv_report.py",
             "--populations", "localdata/_backfill/clv_2026-12-17.json",
             "--receipts", "localdata"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        _TOOL_OUTPUT.append(proc.stdout)
    return _TOOL_OUTPUT[0]


def _recomputed_figures() -> set[str]:
    """Figures rebuilt from committed bytes, string-for-string as written."""
    out: set[str] = set()

    # The tool's own table: the n's and sigmas the block quotes, plus the
    # ratios the block derives from them.
    table = dict(
        (name, (int(n), float(sigma)))
        for name, n, sigma in re.findall(
            r"^(all entries as stored|movers only|observable \(quote after freeze\)"
            r"|not observable \(close is the freeze row\))\s+(\d+)\s+(\d+\.\d{6})",
            _documented_command(), re.M,
        )
    )
    assert len(table) == 4, "the populations table the block quotes must print"
    n_stored, s_stored = table["all entries as stored"]
    n_movers, s_movers = table["movers only"]
    n_obs, s_obs = table["observable (quote after freeze)"]
    n_unobs, _ = table["not observable (close is the freeze row)"]

    legs = json.loads(DATA.read_text(encoding="utf-8"))["legs"]
    assert len(legs) == n_stored, "the tool's n is the committed file's legs"

    out.add(str(n_obs - n_movers))                      # 27 observed and unchanged
    out.add(str(n_stored - n_obs))                      # 86, cross-checked
    out.add(str(PROJECTED_CAPACITY - n_obs))            # 67 -- arithmetic on the projection
    out.add(f"{s_stored / s_obs:.2f}")                  # 0.63x
    out.add(str(round((1 - s_stored / s_obs) * 100)))   # understates by 37 %
    out.add(f"{s_movers / s_obs:.2f}")                  # 1.37x
    out.add(str(round((s_movers / s_obs - 1) * 100)))   # overstates by 37 %
    out.add(f"{s_movers / s_stored:.1f}")               # 2.2x
    out.add(str(round(s_stored / s_obs * 100)))         # shrinks to 63 %

    median = statistics.median(leg["snapshots"] for leg in legs)
    assert median == int(median)
    out.add(str(int(median)))                           # median of 11 snapshots

    # The record line: summed off the twelve lane RECORD files, with the three
    # graded-with-no-stake positions read off their receipts, not inferred.
    won = lost = lanes = paper = 0
    for path in sorted(ROOT.glob("localdata/*/auto_tickets_performance.txt")):
        text = path.read_text(encoding="utf-8")
        m = re.search(r"RECORD\s+\u2705\s*WIN (\d+)W\s*/\s*\u274c\s*LOSS (\d+)L", text)
        if m:
            lanes += 1
            won += int(m.group(1))
            lost += int(m.group(2))
        paper += len(re.findall(r"^PAPER\s+\d+ position", text, re.M))
    graded = []
    for needle, path, verdict in (
        ("PAPER SINGLE #2", "localdata/esp.1/auto_tickets_2026-12-14.txt", "WIN"),
        ("PAPER SINGLE #3", "localdata/esp.1/auto_tickets_2026-12-14.txt", "LOSS"),
        ("PAPER 2-LEG ACCA #1", "localdata/nhl/auto_tickets_2026-12-14.txt", "LOSS"),
    ):
        line = next(row for row in (ROOT / path).read_text(encoding="utf-8").splitlines()
                    if needle in row)
        assert verdict in line, needle
        graded.append(verdict)
        out.add(re.search(r"@(\d+\.\d{3})", line).group(1))    # the odds as written
    assert graded == ["WIN", "LOSS", "LOSS"], "the 1W / 2L the block states"

    out |= {str(lanes), str(won), str(lost), str(won + lost),               # 12, 35, 43, 78
            str(graded.count("WIN")), str(graded.count("LOSS")),            # 1, 2
            str(won + graded.count("WIN")), str(lost + graded.count("LOSS")),
            str(won + lost + len(graded))}                                  # 36, 45, 81
    out.add(str(paper))                                                     # 3
    return out


def test_quoted_constants_actually_sit_in_the_prefix():
    above, _ = _split()
    for token, needle in PREFIX_QUOTED.items():
        assert needle in above, f"'{token}' claims to quote the prefix; {needle!r} is not there"


def test_a_projected_figure_never_travels_without_its_marker():
    """125 and 70 are projections; the caveat must sit beside every mention."""
    _, below = _split()
    lines = below.splitlines()
    for i, line in enumerate(lines):
        for token in FIGURE.findall(line):
            if token in PROJECTED:
                window = " ".join(lines[max(0, i - 2):i + 3])
                assert any(word in window for word in PROJECTION_MARKERS), (
                    f"{token} appears without its projection marker nearby: {line!r}"
                )


def test_every_figure_below_the_marker_is_accounted_for():
    """The ledger itself: a number with no account fails at authoring time."""
    _, below = _split()
    accounted = (
        set(FIGURE.findall(_documented_command()))
        | _recomputed_figures()
        | set(PREFIX_QUOTED)
        | PROJECTED
        | IDENTIFIERS
    )
    tokens = set(FIGURE.findall(below))
    unaccounted = tokens - accounted
    assert not unaccounted, (
        f"figures without provenance: {sorted(unaccounted)} -- name the command, "
        "rebuild them in _recomputed_figures, or mark them as projections"
    )
