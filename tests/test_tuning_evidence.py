"""What a later tuning pass needs has to be on file, and has to stay as written.

A rule change on 2026-12-14 rewrote five days of the Bullion card's record, and
closing odds were kept for lane tickets only: 1 of BANKER's 27 legs had one.
"""

from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

import bullion_autobet as autobet  # noqa: E402
import receipt_integrity as integrity  # noqa: E402
from bullion.clv import market_move, read_closing, write_closing  # noqa: E402
from bullion.models import BookQuote  # noqa: E402
from bullion.placed import append_log, card_totals, log_path, placed_tickets, read_log  # noqa: E402
from bullion.store import Store  # noqa: E402

DATA = ROOT / "localdata"


def _record():
    pool, _ = autobet.load_pool(DATA, autobet.Rule())
    return autobet.walk_forward(pool, autobet.Rule())


def test_the_log_holds_the_cards_as_they_were_published() -> None:
    """MODEL's 2026-12-13 card printed 39 tickets, 8 won, 31 lost, bank 85.257."""
    log = [row for row in read_log(DATA) if row["date"] <= "2026-12-13"]
    outcomes = {(d.date, str(f)): g for d in autobet.load_evidence(DATA) for f, g in d.outcomes_by_fid.items()}
    totals = card_totals(placed_tickets(log, outcomes), "model")
    assert (totals["tickets"], totals["won"], totals["lost"]) == (39, 8, 31)
    assert totals["units"] == pytest.approx(85.257 - 100.0, abs=0.01)


def test_a_rule_change_cannot_touch_a_freeze_on_file(tmp_path) -> None:
    record = _record()
    late = datetime(2027, 1, 1, tzinfo=timezone.utc)
    rows = autobet.placed_rows(record, autobet.Rule(), late)
    assert append_log(tmp_path, rows) == len(rows) > 0
    before = log_path(tmp_path).read_bytes()
    changed = copy.deepcopy(rows)
    for row in changed:
        row["cards"]["model"] = []
    assert append_log(tmp_path, changed) == 0
    assert log_path(tmp_path).read_bytes() == before


def test_a_freeze_is_logged_only_once_it_has_passed() -> None:
    record = _record()[-1:]
    date = datetime.fromisoformat(record[0]["date"]).replace(tzinfo=timezone.utc)
    rows = autobet.placed_rows(record, autobet.Rule(), date.replace(hour=15, minute=16))
    assert [row["freeze"] for row in rows] == ["midday", "afternoon"]


def test_every_logged_pick_carries_the_numbers_behind_it() -> None:
    rows = autobet.placed_rows(_record(), autobet.Rule(), datetime(2027, 1, 1, tzinfo=timezone.utc))
    legs = [leg for row in rows for tickets in row["cards"].values() for t in tickets for leg in t["legs"]]
    assert legs
    for leg in legs:
        assert None not in (leg["forecast_id"], leg["price"], leg["p"], leg["p_market"], leg["cutoff"], leg["tip"])
    assert any(leg["cell_observed_edge_pp"] is not None for leg in legs)
    assert rows[0]["rule"]["min_ev"] == autobet.Rule.min_ev
    json.dumps(rows)


def test_a_pushed_leg_drops_out_and_an_open_one_keeps_the_ticket_open() -> None:
    log = [{"date": "d", "freeze": "f", "cards": {"model": [
        {"stake": 2.0, "combined": 4.0, "legs": [{"forecast_id": "a", "price": 2.0}, {"forecast_id": b, "price": 2.0}]}
        for b in ("push", "open", "loss")
    ]}}]
    tickets = placed_tickets(log, {("d", "a"): "win", ("d", "push"): "push", ("d", "loss"): "loss"})
    assert [t["flat"] for t in tickets] == [1.0, None, -1.0]


def test_the_card_says_so_when_todays_rules_rebuild_a_different_past() -> None:
    record, spec = _record(), next(s for s in autobet.CARDS if s.key == "banker")
    same = [t for r in record for t in r["cards"]["banker"]["tickets"]]
    won = sum(t["profit"] is not None and t["profit"] > 0 for t in same)
    lost = sum(t["profit"] is not None and t["profit"] <= 0 for t in same)
    totals = {"tickets": len(same), "won": won, "lost": lost, "open": 0, "units": 1.0}
    assert autobet._as_placed_line(spec, record, {"banker": totals}) is None
    assert "AS PLACED" in autobet._as_placed_line(spec, record, {"banker": {**totals, "tickets": len(same) + 1}})


def test_the_audit_allows_lines_added_to_the_log_and_nothing_else(monkeypatch) -> None:
    def audit(before: str, after: str, status: str = "M"):
        monkeypatch.setattr(integrity, "_changes", lambda *a: [(status, integrity.PLACED_LOG, None)])
        monkeypatch.setattr(integrity, "_content", lambda repo, ref, path: before if ref == "base" else after)
        monkeypatch.setattr(integrity, "purge_marker", lambda *a: (False, "none"))
        return integrity.audit(Path("."), "base", "head")[0]

    assert audit("a\n", "a\nb\n") == []
    assert audit("a\n", "c\nb\n")
    assert audit("a\n", "", "D")


# --- closing odds ---------------------------------------------------------------

TIP = "2026-12-20T20:00:00Z"


def _leg(selection: str, line, eligible: bool) -> dict:
    return {
        "forecast_id": f"{selection}{line}", "league": "nba", "game_id": "g1", "market": "total", "selection": selection,
        "line": line, "scheduled_utc": TIP, "calibrated_probability": 0.6, "eligibility": {"acca_eligible": eligible},
        "book": {"selected_decimal_price": 1.9}, "price_evidence": {"book": "DraftKings", "selected_decimal_price": 1.9},
    }


def _world(tmp_path):
    lane = tmp_path / "nba"
    lane.mkdir()
    pool = [_leg("over", 221.5, True), _leg("under", 221.5, False)]
    (lane / "auto_tickets_2026-12-20_no_bet.json").write_text(json.dumps({"date": "2026-12-20", "candidate_pool": pool}))
    store = Store(tmp_path / "bullion.db")
    store.record_quotes(
        [
            BookQuote("g1", "DraftKings", "total", seen, {"over": over, "under": 1.95}, line=line, pre_match=seen < TIP)
            for seen, line, over in (
                ("2026-12-20T10:00:00Z", 221.5, 1.95),
                ("2026-12-20T18:00:00Z", 221.5, 1.80),
                ("2026-12-20T19:30:00Z", 224.5, 1.90),
                ("2026-12-20T20:30:00Z", 230.5, 1.10),
            )
        ],
        "nba",
    )
    return store


def test_refused_legs_get_closing_odds_too_and_never_a_price_from_after_the_tip(tmp_path) -> None:
    store = _world(tmp_path)
    assert write_closing(store, tmp_path, "2026-12-21T12:16:00Z") == ["2026-12-20"]
    rows = read_closing(tmp_path)
    assert {key[4] for key in rows} == {"over", "under"}
    over = rows[("2026-12-20", "nba", "g1", "total", "over", 221.5)]
    assert (over["open"], over["close"], over["last_line"], over["last_price"]) == (1.95, 1.80, 224.5, 1.90)


def test_a_date_waits_until_it_is_over_and_is_written_once(tmp_path) -> None:
    store = _world(tmp_path)
    assert write_closing(store, tmp_path, "2026-12-20T21:16:00Z") == []  # evening lanes have not frozen yet
    assert write_closing(store, tmp_path, "2026-12-21T12:16:00Z") == ["2026-12-20"]
    assert write_closing(store, tmp_path, "2026-12-22T12:16:00Z") == []


def test_an_empty_warehouse_leaves_no_file(tmp_path) -> None:
    _world(tmp_path)
    assert write_closing(Store(tmp_path / "cold.db"), tmp_path, "2026-12-21T12:16:00Z") == []


@pytest.mark.parametrize(
    ("market", "side", "line", "last_line", "last_price", "move"),
    [
        ("total", "over", 221.5, 224.5, 1.9, "for"),
        ("total", "under", 221.5, 224.5, 1.9, "against"),
        ("spread", "home", -3.5, -5.5, 1.9, "for"),  # home-oriented: we hold the cheaper number
        ("spread", "away", -3.5, -5.5, 1.9, "against"),
        ("moneyline", "home", None, None, 1.8, "for"),
        ("moneyline", "home", None, None, 2.1, "against"),
        ("moneyline", "home", None, None, 1.9, "flat"),
    ],
)
def test_which_way_the_market_moved(market, side, line, last_line, last_price, move) -> None:
    got, clv = market_move(market, side, line, 1.9, {"last_line": last_line, "last_price": last_price})
    assert got == move
    assert (clv is None) == (line != last_line)
