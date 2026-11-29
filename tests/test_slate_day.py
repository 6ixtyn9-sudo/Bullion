"""Slate-day bucketing: US sports ride the ET game day, soccer keeps SAST.

A 02:00 SAST tip is the *previous* evening in the US. Bucketing the US lanes by
SAST date split every US card into "last night's leftovers" plus "tonight", and
then froze the whole thing at the first tip of the SAST day — up to twenty hours
before the games the card was really for. These tests pin the ET calendar, the
20:00 SAST basketball cutoff it produces, and the write-once lock that a later
tick must never re-derive.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bullion.espn import EspnClient
from bullion.models import LEAGUES, Game, et_day, sast_day
from bullion.runner import run_lane
from bullion.store import Store
from bullion.tickets import decision_cutoff, freeze_receipt

from .test_freeze_window import Board, _event
from .test_runner import DAY, _probe_report, _seed_history


def _locks(tmp_path: Path, lane: str = "nhl") -> list[Path]:
    return sorted((tmp_path / lane).glob(f"auto_tickets_{DAY}_*.json"))


# ---------------------------------------------------------------------------
# 1. A Saturday night tip and a Sunday matinee are different cards
# ---------------------------------------------------------------------------


def test_a_saturday_night_tip_and_a_sunday_matinee_land_on_different_et_days():
    league = LEAGUES["ncaa_m"]
    saturday_night = "2026-11-29T03:00:00Z"  # Sat 22:00 EST -> Sun 05:00 SAST
    sunday_matinee = "2026-11-29T17:00:00Z"  # Sun 12:00 EST -> Sun 19:00 SAST

    # Both fall on the *same* SAST date — that is exactly the straddle.
    assert sast_day(saturday_night) == "2026-11-29"
    assert sast_day(sunday_matinee) == "2026-11-29"

    # On the ET calendar they are two clean cards.
    assert league.schedule_day(saturday_night) == "2026-11-28"
    assert league.schedule_day(sunday_matinee) == "2026-11-29"

    # Saturday freezes at its 20:00 SAST publication hour (18:00Z), not at some
    # first-tip-of-the-SAST-day hour borrowed from Sunday's matinee.
    assert decision_cutoff(league, "2026-11-28", [saturday_night]) == (
        "2026-11-28T18:00:00Z"
    )
    # Sunday's 12:00 EST matinee pulls Sunday's cutoff to 17:00 SAST (15:00Z).
    assert decision_cutoff(league, "2026-11-29", [sunday_matinee]) == (
        "2026-11-29T15:00:00Z"
    )


def test_a_weekday_19_00_est_tip_freezes_at_20_00_sast_on_its_own_et_day():
    league = LEAGUES["ncaa_m"]
    tip = "2026-12-03T00:00:00Z"  # Wed 19:00 EST == Thu 02:00 SAST

    assert sast_day(tip) == "2026-12-03"
    assert league.schedule_day(tip) == "2026-12-02"

    cutoff = decision_cutoff(league, "2026-12-02", [tip])
    assert cutoff == "2026-12-02T18:00:00Z", "20:00 SAST on ET day D, not D+1"

    # The 21:15 SAST tick (19:15Z) is after the cutoff: the card freezes then.
    assert "2026-12-02T19:15:00Z" > cutoff
    # The 19:15 SAST tick (17:15Z) is still before it: scan only.
    assert "2026-12-02T17:15:00Z" < cutoff


def test_soccer_keeps_the_sast_calendar():
    league = LEAGUES["eng.1"]
    overnight = "2026-11-29T03:00:00Z"  # 05:00 SAST Sunday
    assert league.schedule_day(overnight) == sast_day(overnight) == "2026-11-29"
    assert et_day(overnight) == "2026-11-28"


# ---------------------------------------------------------------------------
# 2. The warehouse reads each lane's own slate day
# ---------------------------------------------------------------------------


def _game(game_id: str, league: str, kickoff: str) -> Game:
    return Game(
        game_id=game_id,
        league=league,
        season="2026",
        home_team_id="h",
        away_team_id="a",
        home_name="Home",
        away_name="Away",
        scheduled_utc=kickoff,
    )


def test_games_for_league_buckets_by_its_own_slate_day(tmp_path):
    overnight = _game("g-overnight", "nba", "2026-11-28T00:00:00Z")  # ET 11-27
    matinee = _game("g-matinee", "nba", "2026-11-28T17:00:00Z")  # ET 11-28
    soccer = _game("g-soccer", "eng.1", "2026-11-28T00:00:00Z")  # SAST 11-28
    with Store(tmp_path / "db.sqlite") as store:
        for game in (overnight, matinee, soccer):
            store.upsert_game(game)

        # The 02:00 SAST tip is yesterday's card in the US...
        assert [g.game_id for g in store.games_for_league("nba", "2026-11-27")] == [
            "g-overnight"
        ]
        assert [g.game_id for g in store.games_for_league("nba", "2026-11-28")] == [
            "g-matinee"
        ]
        # ...while soccer stays on the SAST date.
        assert [g.game_id for g in store.games_for_league("eng.1", "2026-11-28")] == [
            "g-soccer"
        ]
        # An unknown league keeps the SAST calendar rather than losing its slate.
        assert store.games_for_league("xx.1", "2026-11-28") == []


# ---------------------------------------------------------------------------
# 3. An overnight tick runs US lanes on yesterday and soccer on today
# ---------------------------------------------------------------------------


def test_an_overnight_tick_resolves_each_lane_to_its_own_slate_day(tmp_path, monkeypatch):
    import importlib.util

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "bullion_daily_script_slate", root / "scripts" / "daily.py"
    )
    daily = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(daily)

    from bullion.runner import LaneRun

    seen: dict[str, str] = {}

    def fake_run_lane(*, league, day, **kwargs):
        seen[league.key] = day
        return LaneRun(lane=league.key, day=day, status="pre_cutoff_scan")

    monkeypatch.setattr(daily, "run_lane", fake_run_lane)
    localdata = tmp_path / "localdata"
    code = daily.main(
        [
            "--league",
            "all",
            # 00:15 SAST on 2026-11-30 == 22:15Z on 2026-11-29 == 17:15 EST 11-29.
            "--as-of",
            "2026-11-29T22:15:00Z",
            "--localdata",
            str(localdata),
            "--db",
            str(tmp_path / "db.sqlite"),
        ]
    )
    assert code == 0
    assert len(seen) == len(LEAGUES)

    us_lanes = ("nhl", "nfl", "cfb", "nba", "ncaa_m", "ncaa_w", "wnba")
    for lane in us_lanes:
        assert seen[lane] == "2026-11-29", f"{lane} must ride the ET game day"
    for lane in ("eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions"):
        assert seen[lane] == "2026-11-30", f"{lane} must ride the SAST calendar"

    # The run summary is one tick, so it stays keyed by the SAST date.
    summary = json.loads((localdata / "_runs" / "daily_2026-11-30.json").read_text())
    assert summary["sast_day"] == "2026-11-30"
    recorded = {run["lane"]: run["day"] for run in summary["runs"]}
    assert recorded["nba"] == "2026-11-29"
    assert recorded["eng.1"] == "2026-11-30"


def test_an_explicit_date_still_pins_every_lane(tmp_path, monkeypatch):
    import importlib.util

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "bullion_daily_script_pinned", root / "scripts" / "daily.py"
    )
    daily = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(daily)

    from bullion.runner import LaneRun

    seen: dict[str, str] = {}
    monkeypatch.setattr(
        daily,
        "run_lane",
        lambda *, league, day, **kwargs: (
            seen.__setitem__(league.key, day)
            or LaneRun(lane=league.key, day=day, status="pre_cutoff_scan")
        ),
    )
    localdata = tmp_path / "localdata"
    daily.main(
        [
            "--league",
            "nba,ncaa_m,eng.1",
            "--date",
            "2026-11-28",
            "--as-of",
            "2026-11-29T22:15:00Z",
            "--localdata",
            str(localdata),
            "--db",
            str(tmp_path / "db.sqlite"),
        ]
    )
    assert seen == {"nba": "2026-11-28", "ncaa_m": "2026-11-28", "eng.1": "2026-11-28"}


# ---------------------------------------------------------------------------
# 4. Write-once: an existing lock beats the pre-cutoff scan, and still settles
# ---------------------------------------------------------------------------


def test_a_published_card_beats_a_later_pre_cutoff_scan(tmp_path):
    board = Board([_event("e0", "2026-11-28T19:00:00Z")])
    first = _run_lane(tmp_path, board, as_of="2026-11-28T15:00:00Z")
    assert first.status in {"frozen_ticket", "frozen_no_bet"}
    locks = _locks(tmp_path)
    assert len(locks) == 1, "one day, one lock"
    before = locks[0].read_bytes()
    expected = (
        "already_frozen_no_bet" if locks[0].name.endswith("_no_bet.json") else "already_frozen"
    )

    # An earlier instant than the cutoff, on a day that is already published.
    second = _run_lane(tmp_path, board, as_of="2026-11-28T09:00:00Z")
    assert second.status == expected
    assert second.cutoff_utc is None, "a locked day is not re-cut"
    assert locks[0].read_bytes() == before, "write-once: the lock is never rotated"
    # finish() still ran: settlement and coverage both landed.
    assert (tmp_path / "nhl" / "auto_tickets_performance.json").exists()
    assert (tmp_path / "_coverage" / f"nhl_{DAY}.json").exists()


def test_a_terminal_no_bet_lock_also_beats_a_pre_cutoff_scan(tmp_path):
    freeze_receipt(
        tmp_path,
        league=LEAGUES["nhl"],
        day=DAY,
        captured_utc="2026-11-28T08:00:00Z",
        candidate_pool=[],
        accas=[],
        decision_state={"status": "frozen_no_bet", "captured_utc": "2026-11-28T08:00:00Z"},
        reason="no_qualifying_pre_tip_ticket_at_decision_cutoff",
    )
    lock = tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json"
    assert lock.exists()
    before = lock.read_bytes()

    board = Board([_event("e0", "2026-11-28T19:00:00Z")])
    run = _run_lane(tmp_path, board, as_of="2026-11-28T09:00:00Z")
    assert run.status == "already_frozen_no_bet"
    assert run.cutoff_utc is None
    assert lock.read_bytes() == before
    assert not (tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json").exists()


def test_a_missed_window_on_the_et_card_day_still_freezes_a_terminal_lock(tmp_path):
    """The F3 path survives the calendar change: ET day D, already tipped, no lock."""
    board = Board([_event("e0", "2026-11-28T05:30:00Z")])  # 00:30 EST on ET 11-28
    run = _run_lane(tmp_path, board, as_of="2026-11-28T06:15:00Z")
    assert run.status == "frozen_no_bet"
    assert run.reason == "missed_freeze_window"
    assert any(gap.field == "slate.missed_freeze_window" for gap in run.gaps)
    assert (tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json").exists()


def _run_lane(tmp_path, board: Board, *, as_of: str):
    with Store(tmp_path / "db.sqlite") as store:
        _seed_history(store)
        return run_lane(
            league=LEAGUES["nhl"],
            day=DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=board),
            as_of_utc=as_of,
            probe_report=_probe_report(),
        )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
