"""What a prop sweep captures has to reach the artefact, or the sweep is theatre.

The probe filters each board census down to a fixed set of keys before writing it
into the report, and then aggregates ``types`` back out of those same dicts to
build the surface census. ``types`` was not in the key set, so a successful sweep
reported page counts and **zero families** — the one thing the sweep exists to
buy. On the 22nd that would have read as "the board carries nothing".
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def probe():
    spec = importlib.util.spec_from_file_location("probe_espn_evidence", ROOT / "scripts" / "probe_espn.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class _Page(dict):
    pass


def _board_page():
    return {
        "pageCount": 36,
        "items": [
            {"type": {"id": "152", "name": "Both Teams To Score"},
             "current": {"value": 1.52}, "side": "over"},
            {"type": {"id": "152", "name": "Both Teams To Score"},
             "current": {"value": 2.60}, "side": "over"},
            {"type": {"id": "171", "name": "Total Corners"},
             "current": {"value": 1.71}, "side": "over", "target": 9.5},
        ],
    }


class _Client:
    def __init__(self):
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        if "propBets" in url:
            return _board_page()
        return {"items": ITEMS}


class _Game:
    game_id = "401879203"
    scheduled_utc = "2026-12-20T15:00:00Z"


def _league():
    from bullion.models import LEAGUES

    return LEAGUES["eng.1"]


ITEMS = [
    {
        "provider": {"name": "Bet 365", "id": "2000"},
        "propBets": {"$ref": "http://x/sports.core.api/v2/odds/1/propBets?page=0"},
        "moneyline": {"home": {"current": {"odds": "+120"}}},
    }
]


def test_a_swept_board_lands_in_the_report_with_its_type_inventory(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    boards = record["prop_board"]
    assert len(boards) == 1
    board = boards[0]
    assert board["pages_fetched"] == 3
    assert board["pages_total"] == 36
    # the page is only 3/36 read, and says so rather than implying "not present"
    assert board["coverage"] == pytest.approx(3 / 36, rel=1e-3)
    assert board["types"]["Both Teams To Score"] == 6  # 2 rows × 3 pages
    assert board["types"]["Total Corners"] == 3
    assert board["type_ids"]["Both Teams To Score"] == "152"
    # and the anonymous rows are recorded as anonymous
    assert board["btts_present"] is True
    assert board["side_labelled"] is False


def test_the_type_inventory_reaches_the_surface_census(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    families = {row["family"]: row for row in record["surface"]["families"]}
    # a swept board must name families, not report an empty menu
    assert "btts" in families
    assert "prop_board" in families["btts"]["sources"]


def test_the_sweep_keeps_the_prices_not_only_the_counts(probe):
    # Counts alone cannot answer "what did the board quote" once the response is
    # gone. Two rows per type is the shape of a Yes/No pair.
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    samples = record["prop_board"][0]["type_samples"]
    btts = samples["Both Teams To Score"]
    assert [row["prices"][0]["decimal"] for row in btts] == [1.52, 2.60]
    assert all(row["side"] == "over" for row in btts)  # still unlabelled
    corners = samples["Total Corners"]
    assert corners[0]["target"] == 9.5
    assert corners[0]["prices"][0]["decimal"] == 1.71


def test_an_id_only_board_still_classifies(probe):
    # The live page sometimes names the type and sometimes only stamps its id.
    from bullion.espn import market_surface_census

    census = market_surface_census([], prop_types={"type:152": 4})
    families = {row["family"]: row for row in census["families"]}
    assert "btts" in families
    assert families["btts"]["count"] == 4


def test_no_sweep_means_no_board_key_and_no_families_claimed(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=0)
    assert "prop_board" not in record
    families = {row["family"]: row for row in record["surface"]["families"]}
    assert "btts" not in families
