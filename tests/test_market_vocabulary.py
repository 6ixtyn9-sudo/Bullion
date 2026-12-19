"""One vocabulary for the markets the pipeline tracks.

Four separate literals used to decide which markets exist: the probe's fetch
list, lane admission, coverage accounting, and receipts. They drifted, and the
symptom was a surface stuck at three markets while the book quoted 101 types.
``TRACKED_MARKETS`` is now the single source, and these tests fail if a copy is
reintroduced.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from bullion.clv import RECEIPT_MARKETS
from bullion.espn import PROBE_SCHEMA, TRACKED_MARKETS, lane_permission
from bullion.models import LEAGUES

ROOT = Path(__file__).resolve().parents[1]


def _probe_module():
    spec = importlib.util.spec_from_file_location("probe_espn", ROOT / "scripts" / "probe_espn.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_probe_fetches_the_tracked_vocabulary():
    assert tuple(_probe_module().MARKETS) == tuple(TRACKED_MARKETS)


def test_receipts_are_a_subset_of_the_tracked_vocabulary():
    assert set(RECEIPT_MARKETS) <= set(TRACKED_MARKETS)
    # moneyline_draw is a measurement of the draw price, not a market a receipt
    # can carry, so it is deliberately absent from receipts.
    assert "moneyline_draw" not in RECEIPT_MARKETS


def _report(coverage: dict) -> dict:
    return {
        "schema_version": PROBE_SCHEMA,
        "mode": "live",
        "leagues": {
            "nba": {
                "captured_utc": "2026-12-01T00:00:00Z",
                "coverage": {"named_book_pre_tip": coverage},
            }
        },
    }


def test_a_widened_vocabulary_does_not_admit_anything_by_itself():
    # Only what the probe measured above the bar is admitted. The other markets
    # sit in the vocabulary with no evidence and stay closed.
    report = _report(
        {"moneyline": {"status": "ok", "event_coverage": 1.0, "sample_size": 40}}
    )
    permitted = lane_permission(report, LEAGUES["nba"], as_of_utc=None)
    assert permitted.ticket_markets == frozenset({"moneyline"})
    for market in TRACKED_MARKETS:
        if market != "moneyline":
            assert not permitted.allows(market)


def test_no_probe_evidence_admits_nothing():
    permitted = lane_permission(None, LEAGUES["nba"], as_of_utc=None)
    assert permitted.ticket_markets == frozenset()
    assert permitted.reason == "espn_probe_evidence_missing"


def test_the_four_literals_are_gone():
    espn_src = (ROOT / "src" / "bullion" / "espn.py").read_text()
    clv_src = (ROOT / "src" / "bullion" / "clv.py").read_text()
    probe_src = (ROOT / "scripts" / "probe_espn.py").read_text()
    for src in (espn_src, clv_src, probe_src):
        assert '"moneyline", "spread", "total"' not in src
        assert "'moneyline', 'spread', 'total'" not in src
