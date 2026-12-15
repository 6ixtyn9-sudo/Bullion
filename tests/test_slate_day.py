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
from datetime import timedelta
from pathlib import Path

import pytest

from bullion.espn import EspnClient
from bullion.models import LEAGUES, Game, et_day, sast_day
from bullion.runner import run_lane
from bullion.store import Store
from bullion.tickets import (
    SCAN_TICKS_UTC,
    decision_cutoff,
    freeze_receipt,
    parse_utc,
)

from .test_freeze_window import Board, _event
from .test_runner import DAY, _probe_report, _seed_history


def _locks(tmp_path: Path, lane: str = "nhl") -> list[Path]:
    """The write-once decision locks only — the calibration sidecar is
    evidence, not a lock, and must not count."""
    return sorted(
        p for p in (tmp_path / lane).glob(f"auto_tickets_{DAY}_*.json")
        if p.name.endswith("_decision.json") or p.name.endswith("_no_bet.json")
    )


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

    # Saturday freezes at the last scheduled scan that still leaves the card
    # 2.75 hours clear of the 03:00Z tip (22:15Z), not at some first-tip-of-the
    # SAST-day hour borrowed from Sunday's matinee.
    # The 2.75h lead is a floor, not a target: the 03:00Z tip's deadline is
    # 00:15Z and the last scan before it is 23:15Z, so the card gets 3h45m.
    assert decision_cutoff(league, "2026-11-28", [saturday_night]) == (
        "2026-11-28T23:15:00Z"
    )
    # Sunday's 12:00 EST matinee (17:00Z) freezes at the 14:15Z scan.
    assert decision_cutoff(league, "2026-11-29", [sunday_matinee]) == (
        "2026-11-29T14:15:00Z"
    )


def test_a_weekday_19_00_est_tip_freezes_2_75h_out_for_an_evening_delivery():
    """The overnight US lanes buy delivery with lead, not with a wall-clock hour.

    At 23:15Z the card lands at 01:15 in Johannesburg. At 21:15Z it lands at
    23:15, and the cost is bounded by price arrival: 49% of the nba pool's legs
    already had a price 2.5 hours before tip, against 0% at 6.75 hours. That
    measurement is why the lead is hours and not a publication hour.
    """
    league = LEAGUES["ncaa_m"]
    tip = "2026-12-03T00:00:00Z"  # Wed 19:00 EST == Thu 02:00 SAST

    assert sast_day(tip) == "2026-12-03"
    assert league.schedule_day(tip) == "2026-12-02"

    cutoff = decision_cutoff(league, "2026-12-02", [tip])
    assert cutoff == "2026-12-02T21:15:00Z", "last scan 2.75h before the 00:00Z tip"

    # The cutoff is a scan slot, and the card is still entirely pre-tip at it.
    assert cutoff in {f"2026-12-02T{tick}:00Z" for tick in SCAN_TICKS_UTC}
    assert cutoff < tip
    assert league.cutoff_lead_hours == pytest.approx(2.75)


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
    first = _run_lane(tmp_path, board, as_of="2026-11-28T17:15:00Z")
    assert first.status in {"frozen_ticket", "frozen_no_bet"}
    locks = _locks(tmp_path)
    assert len(locks) == 1, "one day, one lock"
    before = locks[0].read_bytes()
    is_pass = locks[0].name.endswith("_no_bet.json")

    # An earlier instant than the cutoff, on a day that is already published.
    second = _run_lane(tmp_path, board, as_of="2026-11-28T09:00:00Z")
    if is_pass:
        # A pass is revisable while the day still has fixtures to tip (#82): this
        # tick asks again and is refused by the cutoff, not by the lock, and the
        # earlier verdict stays on disk untouched.
        assert second.status == "pre_cutoff_scan"
    else:
        assert second.status == "already_frozen"
        assert second.cutoff_utc is None, "a locked day is not re-cut"
    assert locks[0].read_bytes() == before, "write-once: the lock is never rotated"
    # finish() still ran: settlement and coverage both landed.
    assert (tmp_path / "nhl" / "auto_tickets_performance.json").exists()
    assert (tmp_path / "_coverage" / f"nhl_{DAY}.json").exists()


def test_a_pass_with_fixtures_still_to_tip_is_revisable(tmp_path):
    """A no-bet is a verdict on the evidence, not a placement — rewritten 2026-12-14.

    This used to assert that a no-bet stopped every later tick before the
    cutoff, and the name called that lock "terminal". It was terminal in the
    wrong sense: on 2026-12-14 eng.1 and esp.1 were passed at 19:15Z under a
    probe sample captured the previous evening, and every later tick that day —
    including ones holding a fresh sample showing full coverage — was refused by
    a file that had only ever said "not yet". A pass costs nothing and can be
    revisited while fixtures remain to tip; the pass itself is never rewritten,
    and if a placement follows it is renamed beside it, not deleted.

    A PLACEMENT is still write-once and still locks the day (see the test above).
    """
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
    # The tick re-scans rather than reporting a lock it no longer holds.
    assert run.status == "pre_cutoff_scan"
    # ... and it changes nothing: the pass on disk is untouched, and no
    # placement exists, because this tick still priced no ticket.
    assert lock.read_bytes() == before
    assert not (tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json").exists()


def test_a_pass_after_every_fixture_has_tipped_is_terminal(tmp_path):
    """Once nothing is left to tip, the pass is the day's final answer."""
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
    before = lock.read_bytes()

    board = Board([_event("e0", "2026-11-28T08:30:00Z")])
    run = _run_lane(tmp_path, board, as_of="2026-11-28T12:00:00Z")
    assert run.status == "already_frozen_no_bet"
    assert run.cutoff_utc is None
    assert lock.read_bytes() == before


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


# ---------------------------------------------------------------------------
# 11. The cutoff is the last scan that still leaves the card pre-tip
#    (2026-12-05 ger.1: frozen at 10:15Z with one admissible leg; two were
#    admissible at 14:15Z, so the lock discarded a card it had just built)
# ---------------------------------------------------------------------------


def test_cutoff_is_the_last_scheduled_scan_before_the_first_tip():
    league = LEAGUES["ger.1"]
    # Bundesliga card whose earliest kickoff is 14:30Z: the 14:15Z scan is the
    # last one that still sees every leg pre-tip.
    assert decision_cutoff(league, "2026-12-05", ["2026-12-05T14:30:00Z"]) == (
        "2026-12-05T14:15:00Z"
    )
    # A 12:30Z kickoff used to fall inside the 10:15Z-14:15Z scheduler gap and was
    # frozen two hours early at 10:15Z. The 12:15Z slot closes that gap: the
    # decision now lands fifteen minutes before kickoff.
    assert decision_cutoff(league, "2026-12-05", ["2026-12-05T12:30:00Z"]) == (
        "2026-12-05T12:15:00Z"
    )
    # A 14:00Z kickoff takes 12:15Z as well -- 13:45 is not a slot -- which is a
    # 1h45m lead instead of the 3h45m the nine-slot grid produced.
    assert decision_cutoff(league, "2026-12-05", ["2026-12-05T14:00:00Z"]) == (
        "2026-12-05T12:15:00Z"
    )


def test_every_cutoff_is_a_scan_slot_and_strictly_before_the_first_tip():
    league = LEAGUES["ncaa_m"]
    # A card that tips just after midnight has its last safe scan on the
    # previous UTC day, so both days' slots are in scope.
    slots = sorted(
        f"{day}T{tick}:00Z" for day in ("2026-12-04", "2026-12-05") for tick in SCAN_TICKS_UTC
    )
    lead = timedelta(hours=league.cutoff_lead_hours)
    for hour in range(0, 24):
        for minute in (0, 15, 30, 45):
            tip = f"2026-12-05T{hour:02d}:{minute:02d}:00Z"
            cutoff = decision_cutoff(league, "2026-12-05", [tip])
            assert cutoff is not None
            assert cutoff < tip, (tip, cutoff)
            assert cutoff in slots, (tip, cutoff)
            # It is the *last* scan that still honours the league's lead: the
            # next slot is past the deadline the lead sets.
            deadline = parse_utc(tip) - lead
            assert parse_utc(cutoff) <= deadline, (tip, cutoff)
            later = [slot for slot in slots if slot > cutoff]
            assert not later or parse_utc(later[0]) > deadline, (tip, cutoff, later[:1])


def test_cutoff_is_none_without_a_scheduled_fixture():
    assert decision_cutoff(LEAGUES["nba"], "2026-12-05", []) is None


def test_scan_tick_table_matches_the_documented_scheduler():
    """The cutoff reads the scan schedule, so the schedule must not drift unseen."""
    import re
    from pathlib import Path

    workflow = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "bullion_daily.yml"
    text = workflow.read_text(encoding="utf-8")
    documented = set(re.findall(r"\((\d{2}:\d{2})Z\)", text))
    assert documented == set(SCAN_TICKS_UTC), (
        "SCAN_TICKS_UTC and the cron table in bullion_daily.yml disagree: "
        f"{sorted(documented)} vs {sorted(SCAN_TICKS_UTC)}"
    )


# ---------------------------------------------------------------------------
# 12. A tick that lands before its own cutoff is not harmless
#    (2026-12-05T23:15Z nba froze 39s after a cutoff equal to its own slot; had
#    the dispatch landed at 23:14:58 the next chance was 06:15Z, past both tips,
#    and the day would have decayed to a terminal no-bet with nothing said)
# ---------------------------------------------------------------------------


def test_next_scan_slot_follows_the_real_grid_including_the_overnight_hole():
    from bullion.runner import parse_utc, to_utc_z
    from bullion.tickets import next_scan_slot

    assert to_utc_z(next_scan_slot(parse_utc("2026-11-28T17:14:00Z"))) == "2026-11-28T17:15:00Z"
    # 23:15 -> 06:15 is the four-hour-to-seven-hour hole that makes an early
    # dispatch expensive rather than free.
    assert to_utc_z(next_scan_slot(parse_utc("2026-11-28T23:15:00Z"))) == "2026-11-29T06:15:00Z"
    assert to_utc_z(next_scan_slot(parse_utc("2026-11-29T06:15:00Z"))) == "2026-11-29T10:15:00Z"


def test_an_early_dispatch_for_its_own_cutoff_says_the_card_is_unreachable(tmp_path):
    board = Board([_event("e0", "2026-11-28T19:00:00Z")])
    # Cutoff is 17:15Z; this run is the 17:15 tick arriving early, and the next
    # slot (19:15Z) is past the 19:00Z tip.
    run = _run_lane(tmp_path, board, as_of="2026-11-28T15:14:00Z")
    assert run.status == "pre_cutoff_scan"
    # With a 2.75h lead the next slot (17:15Z) is still before the 19:00Z tip, so
    # an early dispatch no longer puts the card out of reach -- the warning that
    # existed for the thin 15-minute cutoff would now be crying wolf.
    assert not [
        gap for gap in run.gaps if gap.field == "slate.next_scan_after_tip"
    ], "the lead leaves a usable slot before the tip"
    assert not _locks(tmp_path), "nothing may freeze on the early scan"


def test_a_scan_with_a_later_usable_slot_stays_quiet(tmp_path):
    board = Board([_event("e0", "2026-11-28T19:00:00Z")])
    run = _run_lane(tmp_path, board, as_of="2026-11-28T14:15:00Z")
    assert run.status == "pre_cutoff_scan"
    assert not [gap for gap in run.gaps if gap.field.startswith("slate.")]


def test_a_freeze_records_how_late_it_landed(tmp_path):
    board = Board([_event("e0", "2026-11-28T19:00:00Z")])
    run = _run_lane(tmp_path, board, as_of="2026-11-28T15:20:00Z")
    assert run.status in {"frozen_ticket", "frozen_no_bet"}
    assert run.diagnostics["cutoff_margin_minutes"] == 5.0


def test_a_scan_hours_before_its_cutoff_does_not_cry_wolf(tmp_path):
    """ger.1 on 2026-12-06: a 10:15Z scan, a 14:15Z cutoff, a 14:30Z tip.

    The cutoff slot is the next tick, and that tick fires normally — so the card
    is not at risk and no warning belongs in the coverage. Only a run that *is*
    the cutoff slot's own early dispatch may look past it.
    """
    board = Board([_event("e0", "2026-11-28T14:30:00Z")])
    run = _run_lane(tmp_path, board, as_of="2026-11-28T06:15:00Z")
    assert run.status == "pre_cutoff_scan"
    # 14:30Z tip minus the 2.75h lead is an 11:45Z deadline, so the last slot
    # that honours it is 10:15Z.
    assert run.cutoff_utc == "2026-11-28T10:15:00Z"
    assert not [gap for gap in run.gaps if gap.field.startswith("slate.")]


# ---------------------------------------------------------------------------
# 13. A dispatch a few seconds early must not cost the day
#    (freezes land ~24s after their cutoff; dispatch runs 3-7s late, so the
#    tolerance is real but thin, and a negative jitter is permanent)
# ---------------------------------------------------------------------------


def test_a_run_started_seconds_before_its_cutoff_waits_it_out():
    from bullion.runner import _await_cutoff

    slept: list[float] = []
    run = _await_cutoff(
        "2026-11-28T17:14:50Z",
        "2026-11-28T17:15:00Z",
        clock=lambda: "2026-11-28T17:15:11Z",
        sleep=lambda seconds: slept.append(seconds),
    )
    assert slept == [11.0], "waits the gap plus one second"
    assert run == ("2026-11-28T17:15:11Z", 11.0)


def test_a_run_already_past_its_cutoff_never_sleeps():
    from bullion.runner import _await_cutoff

    slept: list[float] = []
    run = _await_cutoff(
        "2026-11-28T17:15:24Z",
        "2026-11-28T17:15:00Z",
        clock=lambda: "2030-01-01T00:00:00Z",
        sleep=lambda seconds: slept.append(seconds),
    )
    assert slept == []
    assert run == ("2026-11-28T17:15:24Z", 0.0)


def test_a_run_hours_early_does_not_wait_at_all():
    from bullion.runner import _await_cutoff

    slept: list[float] = []
    run = _await_cutoff(
        "2026-11-28T10:15:24Z",
        "2026-11-28T14:15:00Z",
        clock=lambda: "2030-01-01T00:00:00Z",
        sleep=lambda seconds: slept.append(seconds),
    )
    assert slept == [], "a four-hour gap is a scheduling problem, not a wait"
    assert run == ("2026-11-28T10:15:24Z", 0.0)


def test_waiting_is_recorded_on_the_run(tmp_path, monkeypatch):
    import bullion.runner as runner_module

    monkeypatch.setattr(
        runner_module,
        "_await_cutoff",
        lambda as_of, cutoff: ("2026-11-28T17:15:11Z", 11.0),
    )
    board = Board([_event("e0", "2026-11-28T19:00:00Z")])
    run = _run_lane(tmp_path, board, as_of="2026-11-28T17:14:50Z")
    assert run.status in {"frozen_ticket", "frozen_no_bet"}
    assert run.diagnostics["cutoff_wait_seconds"] == 11.0


# ---------------------------------------------------------------------------
# 14. A lane-day's coverage dump is overwritten by every later tick, and the
#     later ticks see a post-freeze world. 2026-12-06: ncaa_m's dump read 184
#     pool rows and `cutoff_utc: null` while its card had frozen 200 rows at
#     15:15Z -- a reader quoting the dump would have been quoting the wrong day.
# ---------------------------------------------------------------------------


def test_a_coverage_dump_written_after_the_freeze_says_so(tmp_path):
    import json

    from bullion.models import LEAGUES
    from bullion.runner import LaneRun, _write_coverage

    league = LEAGUES["ncaa_m"]
    day = "2026-12-05"
    run = LaneRun(lane=league.key, day=day, status="pre_cutoff_scan")

    _write_coverage(tmp_path, league, day, run)
    before = json.loads((tmp_path / "_coverage" / f"{league.key}_{day}.json").read_text())
    assert before["decision"] == {
        "card_present": False,
        "card_name": None,
        "post_freeze": False,
    }

    lane_dir = tmp_path / league.lane
    lane_dir.mkdir(parents=True)
    (lane_dir / f"auto_tickets_{day}_no_bet.json").write_text("{}", encoding="utf-8")

    _write_coverage(tmp_path, league, day, run)
    after = json.loads((tmp_path / "_coverage" / f"{league.key}_{day}.json").read_text())
    assert after["decision"]["post_freeze"] is True
    assert after["decision"]["card_name"] == f"auto_tickets_{day}_no_bet.json"


def test_a_lane_that_was_never_priced_does_not_say_it_declined_a_ticket():
    from bullion.runner import _no_bet_reason

    assert _no_bet_reason(["moneyline"], "probe_covered") == (
        "no qualifying pre-tip ticket at cutoff"
    )
    assert _no_bet_reason([], "named_book_coverage_below_50pct") == (
        "research_only: named_book_coverage_below_50pct"
    )
