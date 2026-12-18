"""CLV reader: the join is the thing, so the join is what is tested.

The reader's failure mode is not a crash — it is a healthy-looking zero. A
version of this was proposed that read the side off a field receipts do not
populate, so every leg looked up ``("total", "?")``, matched nothing, and
reported "no closes" forever while its zero-state test passed for the wrong
reason. These tests plant a price history against a receipt leg shaped exactly
like the committed ones and assert the close is found and the arithmetic is
right; the zero-state test asserts the *reasons* are counted, so silence can
never again pass for coverage.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from bullion.clv import CLOSE_GATE_N, analyse, leg_clv, normalise_market
from bullion.models import now_utc, sast_day
from bullion.models import BookQuote, Game, Status
from bullion.store import Store

ROOT = Path(__file__).resolve().parents[1]

TIP = "2026-12-11T00:30:00Z"
GAME = "401937110"


def _store(tmp_path) -> Store:
    return Store(tmp_path / "bullion.db")


def _game(store: Store, game_id: str = GAME, league: str = "nba") -> None:
    store.upsert_game(
        Game(
            game_id=game_id,
            league=league,
            season="2026",
            home_team_id="h",
            away_team_id="a",
            home_name="Home",
            away_name="Away",
            scheduled_utc=TIP,
            status=Status.SCHEDULED,
        )
    )


def _quote(
    observed: str,
    *,
    home: float = 2.10,
    away: float = 1.80,
    market: str = "total",
    line: float | None = 221.5,
    book: str = "DraftKings",
    game_id: str = GAME,
    pre_match: bool = True,
) -> BookQuote:
    return BookQuote(
        game_id=game_id,
        book=book,
        market=market,
        observed_utc=observed,
        side_prices={"over": home, "under": away},
        line=line,
        pre_match=pre_match,
    )


def _receipts(tmp_path, *, frozen: float | None = 1.8695652173913042) -> None:
    """One settled two-leg ticket, legs shaped like the committed receipts."""
    leg = {
        "game_id": GAME,
        "league": "nba",
        "market": "total",
        "selection": "over",
        "line": 221.5,
        "scheduled_utc": TIP,
        "grade_status": "win",
        "book": "DraftKings",
        "price_evidence": {
            "book": "DraftKings",
            "observed_utc": "2026-12-10T23:15:36Z",
            "selected_decimal_price": frozen,
        },
    }
    payload = {
        "history": [
            {
                "day": "2026-12-10",
                "positions": [
                    {"grade_status": "win", "legs": [leg]},
                    {"grade_status": "pending", "legs": [dict(leg)]},
                ],
            }
        ]
    }
    lane_dir = tmp_path / "localdata" / "nba"
    lane_dir.mkdir(parents=True, exist_ok=True)
    (lane_dir / "auto_tickets_performance.json").write_text(json.dumps(payload))


def test_planted_history_yields_the_close_and_the_clv(tmp_path):
    store = _store(tmp_path)
    _game(store)
    store.record_quotes(
        [
            _quote("2026-12-10T23:00:00Z", home=1.95, away=1.87),  # open
            _quote("2026-12-11T00:15:00Z", home=1.80, away=2.05),  # close
        ],
        league="nba",
    )
    _receipts(tmp_path, frozen=1.8695652173913042)

    report = analyse(store, tmp_path / "localdata", ["nba"])

    lane = report["lanes"]["nba"]
    assert report["legs_total"] == 1, "only settled positions are read"
    assert lane["with_close"] == 1
    assert lane["with_open"] == 1
    assert lane["no_game"] == 0 and lane["no_close_price"] == 0
    # frozen 1.8696 against a close of 1.80: we beat the market by 3.9%.
    assert lane["median_clv"] == pytest.approx(0.03865, abs=1e-4)
    assert lane["beat_close"] == 1
    # frozen against the 1.95 open: we took a worse number than it opened at.
    assert lane["median_late"] == pytest.approx(1.8695652 / 1.95 - 1, abs=1e-5)
    assert lane["median_close_minutes_before_tip"] == pytest.approx(15.0)
    # One leg is not thirty: the gate is reported, not waived.
    assert lane["gate_met"] is False
    assert CLOSE_GATE_N == 30


def test_post_tip_snapshot_is_never_the_close(tmp_path):
    store = _store(tmp_path)
    _game(store)
    store.record_quotes(
        [
            _quote("2026-12-11T00:15:00Z", home=1.80, away=2.05),
            _quote("2026-12-11T01:45:00Z", home=1.50, away=2.50),  # in play
        ],
        league="nba",
    )
    _receipts(tmp_path)

    lane = analyse(store, tmp_path / "localdata", ["nba"])["lanes"]["nba"]
    assert lane["with_close"] == 1
    assert lane["median_clv"] == pytest.approx(1.8695652 / 1.80 - 1, abs=1e-5)


def test_our_own_book_is_preferred_to_a_better_number_elsewhere(tmp_path):
    store = _store(tmp_path)
    _game(store)
    store.record_quotes(
        [
            _quote("2026-12-11T00:15:00Z", home=1.80, book="DraftKings"),
            _quote("2026-12-11T00:10:00Z", home=1.60, book="Bet365"),
        ],
        league="nba",
    )
    _receipts(tmp_path)

    lane = analyse(store, tmp_path / "localdata", ["nba"], detail=True)
    row = lane["legs"][0]
    assert row["close_price"] == pytest.approx(1.80), "same book, not best price"
    assert row["book_matched"] is True


def test_flipped_line_orientation_is_reported_not_hidden(tmp_path):
    """If the two halves of the warehouse disagree about sign, say so."""
    store = _store(tmp_path)
    _game(store)
    store.record_quotes(
        [_quote("2026-12-11T00:15:00Z", home=1.80, market="spread", line=-4.5)],
        league="nba",
    )
    leg = {
        "league": "nba",
        "game_id": GAME,
        "market": "spread",
        "selection": "over",
        "line": 4.5,
        "book": "DraftKings",
        "frozen": 1.9,
        "tip_utc": TIP,
    }
    row = leg_clv(leg, store.quotes_for_game(GAME))
    assert row.line_verdict == "flipped"
    assert row.status == "with_close"


def test_zero_state_counts_the_reason_instead_of_staying_silent(tmp_path):
    store = _store(tmp_path)  # no quotes at all: the cold-start case
    _game(store)
    _receipts(tmp_path)

    report = analyse(store, tmp_path / "localdata", ["nba"])
    lane = report["lanes"]["nba"]
    assert lane["with_close"] == 0
    assert lane["no_game"] == 1, "the reason is counted, not swallowed"
    assert lane["median_clv"] is None
    assert lane["gate_met"] is False


def test_line_mismatch_is_its_own_reason(tmp_path):
    store = _store(tmp_path)
    _game(store)
    store.record_quotes([_quote("2026-12-11T00:15:00Z", line=218.5)], league="nba")
    _receipts(tmp_path)

    lane = analyse(store, tmp_path / "localdata", ["nba"])["lanes"]["nba"]
    assert lane["with_close"] == 0
    assert lane["no_line"] == 1


def test_missing_frozen_price_is_its_own_reason(tmp_path):
    store = _store(tmp_path)
    _game(store)
    store.record_quotes([_quote("2026-12-11T00:15:00Z")], league="nba")
    _receipts(tmp_path, frozen=None)

    lane = analyse(store, tmp_path / "localdata", ["nba"])["lanes"]["nba"]
    assert lane["with_close"] == 0
    assert lane["no_frozen"] == 1


def test_market_vocabulary_is_one_vocabulary():
    assert normalise_market("pointSpread") == "spread"
    assert normalise_market("total") == "total"
    assert normalise_market(None) == ""



def _script():
    spec = importlib.util.spec_from_file_location(
        "bullion_clv_report_test", ROOT / "scripts" / "clv_report.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_evidence_lands_on_the_tree_not_only_in_a_log(tmp_path, capsys):
    """A CI log expires and, on some networks, cannot be fetched at all.

    The reader therefore leaves one JSON per SAST day behind, carrying the
    per-leg rows the table summarises — committed by the step that already runs
    after it, so no workflow change is involved.
    """
    db = tmp_path / "bullion.db"
    store = Store(db)
    _game(store)
    store.record_quotes(
        [_quote("2026-12-11T00:15:00Z", home=1.80, away=2.05)], league="nba"
    )
    store.close()
    _receipts(tmp_path)

    _script().main(
        [
            "--db", str(db),
            "--localdata", str(tmp_path / "localdata"),
            "--lanes", "nba",
        ]
    )
    capsys.readouterr()

    out = tmp_path / "localdata" / "_backfill" / f"clv_{sast_day(now_utc())}.json"
    assert out.exists(), "the run left no evidence on the tree"
    payload = json.loads(out.read_text())
    assert payload["legs"][0]["status"] == "with_close"
    assert payload["legs"][0]["clv"] == pytest.approx(0.03865, abs=1e-4)
    assert payload["lanes"]["nba"]["with_close"] == 1


def test_no_out_leaves_nothing_behind(tmp_path, capsys):
    db = tmp_path / "bullion.db"
    store = Store(db)
    _game(store)
    store.record_quotes(
        [_quote("2026-12-11T00:15:00Z", home=1.80, away=2.05)], league="nba"
    )
    store.close()
    _receipts(tmp_path)

    _script().main(
        [
            "--db", str(db),
            "--localdata", str(tmp_path / "localdata"),
            "--lanes", "nba",
            "--no-out",
        ]
    )
    capsys.readouterr()
    assert not (tmp_path / "localdata" / "_backfill").exists()


def test_the_freeze_instant_reaches_the_row_not_just_the_dataclass(tmp_path):
    """leg_clv must carry it too: a field on the dataclass is not evidence."""
    store = _store(tmp_path)
    _game(store)
    store.record_quotes([_quote("2026-12-11T00:15:00Z", home=1.80,
                                market="moneyline", line=None)], league="nba")
    leg = {
        "league": "nba", "game_id": GAME, "market": "moneyline", "selection": "home",
        "line": None, "book": "DraftKings", "frozen": 1.90, "tip_utc": TIP,
        "frozen_utc": "2026-12-11T00:00:00Z",
    }
    row = leg_clv(leg, store.quotes_for_game(GAME))
    assert row.frozen_utc == "2026-12-11T00:00:00Z", "dropped between dict and row"
    assert row.to_dict()["frozen_utc"] == "2026-12-11T00:00:00Z"
    # Whether this particular row has a close is the harness's business; what this
    # test pins is that the field survives the dict -> row hop at all.
    assert "observable" in row.to_dict()


def test_a_row_without_the_field_reports_null_rather_than_guessing(tmp_path):
    store = _store(tmp_path)
    _game(store)
    store.record_quotes([_quote("2026-12-11T00:15:00Z", home=1.80,
                                market="moneyline", line=None)], league="nba")
    leg = {
        "league": "nba", "game_id": GAME, "market": "moneyline", "selection": "home",
        "line": None, "book": "DraftKings", "frozen": 1.90, "tip_utc": TIP,
    }
    row = leg_clv(leg, store.quotes_for_game(GAME))
    assert row.to_dict()["frozen_utc"] is None
    assert row.to_dict()["observable"] is None
