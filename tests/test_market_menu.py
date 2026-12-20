"""The market menu is a reading of the capture, not a recollection of it.

Bullion's shortcoming is not that it bets three markets; it is that nobody could
say, per lane, how much of the book had been read and what stopped the rest.
``--menu`` answers that in four columns, and these tests pin the columns — plus
the two classifier tokens that were quietly wrong underneath them.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _harness():
    path = ROOT / "scripts" / "replay_harness.py"
    spec = importlib.util.spec_from_file_location("replay_harness_menu_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _gate(parsed=False, graded=False, priced=False, needs=""):
    return {"parsed": parsed, "graded": graded, "priced": priced, "needs": needs}


def _surface(families, pages=(3, 44)):
    return {
        "mode": "market_surface",
        "families": families,
        "totals": {"families": len(families), "ready": 0, "blocked": len(families)},
    }


def _probe(tmp_path, leagues):
    payload = {"captured_utc": "2026-12-20T05:16:19Z", "leagues": leagues}
    path = tmp_path / "probe.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_a_lane_that_bets_nothing_reports_zero_rather_than_vanishing(tmp_path):
    probe = _probe(tmp_path, {"cfb": {"summary": {"field_presence": [{"core_odds": {
        "prop_board": [], "surface": _surface([])}}]}}})
    report = _harness().menu_report(probe)
    assert [row["lane"] for row in report["lanes"]] == ["cfb"]
    assert report["lanes"][0]["boards"] == 1
    assert report["lanes"][0]["families"] == {}


def test_the_read_column_counts_pages_and_flags_a_board_left_unfinished(tmp_path):
    board = {
        "prop_board": [{"pages_fetched": 3, "pages_total": 75,
                        "types": {"Total Passing Yards (incl. overtime)": 8}}],
        "surface": _surface([{"family": "player_prop", "count": 1,
                              "gate": _gate(), "labels": ["Total Passing Yards"]}]),
    }
    probe = _probe(tmp_path, {"nfl": {"summary": {"field_presence": [{"core_odds": board}]}}})
    row = _harness().menu_report(probe)["lanes"][0]
    assert row["pages"] == [3, 75]
    assert row["short"] == 1          # read 3 of 75 and says so
    assert row["named"] == {"Total Passing Yards (incl. overtime)": 8}


def test_a_name_the_classifier_cannot_place_is_listed_as_the_first_shortcoming(tmp_path):
    board = {
        "prop_board": [{"pages_fetched": 3, "pages_total": 22,
                        "types": {"1st Period Moneyline": 5, "2nd Period Total Goals": 2}}],
        "surface": _surface([{"family": "unclassified", "count": 1, "gate": _gate(),
                              "labels": ["1st Period Moneyline"]}]),
    }
    probe = _probe(tmp_path, {"nhl": {"summary": {"field_presence": [{"core_odds": board}]}}})
    report = _harness().menu_report(probe)
    assert report["unmapped"]["nhl"] == {
        "1st Period Moneyline": 5, "2nd Period Total Goals": 2}


def test_the_family_table_says_how_many_families_are_payable_today(tmp_path, capsys):
    board = {
        "prop_board": [{"pages_fetched": 3, "pages_total": 8, "types": {}}],
        "surface": _surface([
            {"family": "btts", "count": 4, "gate": _gate(True, True, True), "labels": ["Both Teams To Score"]},
            {"family": "team_total", "count": 26, "gate": _gate(False, True, True), "labels": ["Team Total Goals"]},
        ]),
    }
    probe = _probe(tmp_path, {"esp.1": {"summary": {"field_presence": [{"core_odds": board}]}}})
    _harness()._print_menu(_harness().menu_report(probe))
    out = capsys.readouterr().out
    assert "read → named → classified → payable" in out
    assert "1 of 2 quoted families are payable today (btts)" in out


def test_a_first_half_btts_is_not_a_full_game_btts():
    """"Both Teams to Score - 1st Half" parsed as ``btts`` would grade a half against
    a full game. The token order is the whole fix, so the order is what is pinned."""
    from bullion.espn import classify_market_family

    assert classify_market_family("Both Teams to Score - 1st Half") == "btts_1h"
    assert classify_market_family("Both Teams to Score - 2nd Half") == "btts_2h"
    assert classify_market_family("Both Teams to Score") == "btts"


def test_half_time_or_full_time_reaches_the_gate_that_was_waiting_for_it():
    from bullion.espn import MARKET_GATES, classify_market_family

    assert classify_market_family("Half Time or Full Time") == "ht_ft"
    assert "ht_ft" in MARKET_GATES
