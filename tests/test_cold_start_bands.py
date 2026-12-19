"""The cold-start door must be measured on the band the leg gate reads.

2026-12-19 refused every eng.1 (35/35) and ita.1 (21/21) row on
``prior_roi_insufficient_sample`` while ``allow_provisional`` was off, because
the door asked the lane's POOLED band for ``positive`` and got it. The pooled
band can read positive while no per-market band has the samples the deciding
gate requires, and the only picks that would supply them are the picks the gate
refuses — a lane locked out by the gate that needs those legs to lift it.

``_thin_market_bands`` names the bands that cannot carry a verdict. The safety
property pinned here is the other direction: ``non_positive`` is a record, not
an absence, and must never open the door.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from bullion.runner import _thin_market_bands  # noqa: E402


def test_no_bands_is_not_thin() -> None:
    assert _thin_market_bands({}) == []
    assert _thin_market_bands(None) == []  # type: ignore[arg-type]


def test_insufficient_and_cold_bands_open_the_door() -> None:
    bands = {
        "moneyline": {"status": "insufficient_sample", "n": 1},
        "spread": {"status": "cold_start", "n": 0},
        "total": {"status": "positive", "n": 40},
    }
    assert _thin_market_bands(bands) == ["moneyline", "spread"]


def test_a_positive_pooled_lane_still_reports_thin_markets() -> None:
    """The exact 12-19 shape: one warm market, two that cannot decide."""
    bands = {
        "moneyline": {"status": "positive", "n": 39},
        "spread": {"status": "insufficient_sample", "n": 1},
        "total": {"status": "insufficient_sample", "n": 3},
    }
    assert _thin_market_bands(bands) == ["spread", "total"]


def test_non_positive_is_a_verdict_and_stays_hard() -> None:
    """A losing band must never be relabelled 'just thin'."""
    bands = {
        "moneyline": {"status": "non_positive", "n": 44},
        "total": {"status": "non_positive", "n": 31},
    }
    assert _thin_market_bands(bands) == []


def test_partial_band_payload_does_not_raise() -> None:
    bands = {"moneyline": {}, "total": None}
    assert _thin_market_bands(bands) == []  # type: ignore[dict-item]
