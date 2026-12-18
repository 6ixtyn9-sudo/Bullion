"""The sigma row names no population, so the populations are printed side by side.

The defect this covers: "sigma from the accruing series" is satisfied by at least
two different sets of legs, and they differ by a factor of two. A reader who takes
the file as stored counts 86 non-observations as observed zeros. The fix is not a
better sentence, it is a field that lets anyone reconstruct the split.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.clv import LegCLV  # noqa: E402

_spec = importlib.util.spec_from_file_location("clv_report", ROOT / "scripts" / "clv_report.py")
clv_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(clv_report)


def _leg(clv, frozen_utc=None, close_utc=None):
    return {"clv": clv, "frozen_utc": frozen_utc, "observable": None
            if frozen_utc is None else str(close_utc) > str(frozen_utc)}


def test_observable_is_true_only_when_a_quote_lands_after_the_freeze():
    later = LegCLV(league="nba", game_id="1", market="total", selection="over", line=1.0,
                   book="b", tip_utc="2026-12-17T23:00:00Z", frozen=2.0, close_price=2.1,
                   close_utc="2026-12-17T22:30:00Z", frozen_utc="2026-12-17T21:15:00Z")
    freeze_row = LegCLV(league="nba", game_id="2", market="total", selection="over", line=1.0,
                        book="b", tip_utc="2026-12-17T23:00:00Z", frozen=2.0, close_price=2.0,
                        close_utc="2026-12-17T21:15:00Z", frozen_utc="2026-12-17T21:15:00Z")
    unknown = LegCLV(league="nba", game_id="3", market="total", selection="over", line=1.0,
                     book="b", tip_utc="2026-12-17T23:00:00Z", frozen=2.0, close_price=2.0,
                     close_utc="2026-12-17T21:15:00Z")
    assert later.observable is True
    assert freeze_row.observable is False, "close equal to the freeze row is not an observation"
    assert unknown.observable is None, "a row without a freeze time cannot be classified"


def test_to_dict_carries_the_field_a_reader_needs():
    row = LegCLV(league="nba", game_id="1", market="total", selection="over", line=1.0,
                 book="b", tip_utc="2026-12-17T23:00:00Z", frozen=2.0, close_price=2.1,
                 close_utc="2026-12-17T22:30:00Z", frozen_utc="2026-12-17T21:15:00Z")
    payload = row.to_dict()
    assert payload["frozen_utc"] == "2026-12-17T21:15:00Z"
    assert payload["observable"] is True


def test_rows_captured_before_the_field_say_unmeasured():
    legs = [_leg(0.0), _leg(0.05), _leg(0.0)]
    rows = {r["population"]: r for r in clv_report.population_rows(legs)}
    assert rows["all entries as stored"]["n"] == 3
    assert rows["movers only"]["n"] == 1
    assert rows["observable (quote after freeze)"]["sigma"] == "UNMEASURED"
    assert "frozen_utc" in rows["observable (quote after freeze)"]["why"]


def test_with_the_field_the_four_populations_disagree():
    legs = [
        _leg(0.0, "2026-12-17T21:00:00Z", "2026-12-17T21:00:00Z"),   # no observation after freeze
        _leg(0.0, "2026-12-17T21:00:00Z", "2026-12-17T22:00:00Z"),   # observed, quiet
        _leg(0.10, "2026-12-17T21:00:00Z", "2026-12-17T22:00:00Z"),  # observed, moved
    ]
    rows = {r["population"]: r for r in clv_report.population_rows(legs)}
    assert rows["all entries as stored"]["n"] == 3
    assert rows["movers only"]["n"] == 1
    assert rows["observable (quote after freeze)"]["n"] == 2
    assert rows["not observable (close is the freeze row)"]["n"] == 1
    # the file-as-stored sigma is diluted by the leg that could not be observed
    assert float(rows["all entries as stored"]["sigma"]) < float(rows["observable (quote after freeze)"]["sigma"])
