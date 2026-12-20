"""The EDGE sweep has to be able to say "no evidence" out loud.

On 2026-12-20 the card had placed zero tickets in twelve dates, and the argument
for or against its bar was prose. The sweep exists so the answer is a table with
intervals in it — and, just as importantly, so that arms which prove nothing are
labelled as proving nothing.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _sweep():
    spec = importlib.util.spec_from_file_location(
        "bullion_edge_bar_sweep_test", ROOT / "scripts" / "edge_bar_sweep.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _day(date: str, profits):
    tickets = [{"freeze": "night", "legs": [], "combined": 2.0, "profit": p} for p in profits]
    return {"date": date, "cards": {"edge": {"tickets": tickets}}}


def test_an_arm_that_bets_nothing_is_called_no_evidence_not_null():
    m = _sweep()
    out = m.summarise([])
    assert out["verdict"] == "NO EVIDENCE"
    assert out["units"] == 0.0
    assert out["lo"] is None


def test_one_day_is_flagged_rather_than_given_an_interval():
    m = _sweep()
    out = m.summarise([3.894])
    assert out["verdict"] == "SINGLE DAY"
    assert out["lo"] is None and out["mde80"] is None


def test_an_interval_that_spans_zero_is_null_however_large_the_units():
    m = _sweep()
    # big wins and losses on different days: the sum says nothing
    values = [5.0, -4.0, 3.0, -2.0, 1.0, -1.0, 4.0, -3.0]
    out = m.summarise(values)
    assert out["lo"] < 0 < out["hi"]
    assert out["verdict"] == "NULL"
    assert out["mde80"] == m.MDE80_FACTOR * out["se"]


def test_an_interval_that_excludes_zero_is_a_candidate():
    m = _sweep()
    out = m.summarise([1.0 + 0.01 * i for i in range(12)])
    assert out["lo"] > 0
    assert out["verdict"] == "CANDIDATE"


def test_pending_tickets_are_not_profit():
    m = _sweep()
    record = [{"date": "2026-12-19",
               "cards": {"edge": {"tickets": [{"profit": None}, {"profit": 1.0}]}}}]
    assert m.daily_profits(record) == [1.0]


def test_the_report_says_there_is_no_paired_test():
    m = _sweep()
    text = m.render([{"min_ev": 0.02, "tickets": 0, "settled": 0, "legs": 0, "hit": None,
                      "days": 0, "units": 0.0, "mean": None, "se": None, "lo": None,
                      "hi": None, "mde80": None, "verdict": "NO EVIDENCE"}])
    assert "No paired test" in text
    assert "NO EVIDENCE" in text


def test_the_anchor_arm_reproduces_the_card_it_is_anchored_to():
    """min_ev = 0.02 is production; the sweep must agree with the card, not approximate it."""
    m = _sweep()
    autobet = m._autobet()
    rule = autobet.Rule()
    pool, _ = autobet.load_pool(ROOT / "localdata", rule)
    record = autobet.walk_forward(pool, rule)
    production = sum(len(day["cards"]["edge"]["tickets"]) for day in record)
    rows = m.sweep(ROOT / "localdata", arms=(0.02,))
    assert rows[0]["tickets"] == production
