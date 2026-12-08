"""Per-lane isolation in the daily runner script."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from bullion.runner import LaneRun
from bullion.store import Store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def daily():
    spec = importlib.util.spec_from_file_location(
        "bullion_daily_script", ROOT / "scripts" / "daily.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_one_failing_lane_does_not_abort_the_other_lanes(daily, tmp_path, monkeypatch):
    def fake_run_lane(*, league, day, **kwargs):
        if league.key == "eng.1":
            raise RuntimeError("provider shape changed")
        return LaneRun(lane=league.key, day=day, status="pre_cutoff_scan")

    monkeypatch.setattr(daily, "run_lane", fake_run_lane)
    localdata = tmp_path / "localdata"
    code = daily.main(
        [
            "--league",
            "soccer",
            "--date",
            "2026-11-28",
            "--localdata",
            str(localdata),
            "--db",
            str(tmp_path / "db.sqlite"),
        ]
    )

    assert code == 1, "the run still fails, but only after every lane was attempted"
    summary = json.loads((localdata / "_runs" / "daily_2026-11-28.json").read_text())
    statuses = {run["lane"]: run["status"] for run in summary["runs"]}
    assert len(statuses) == 6, "all six soccer lanes ran"
    assert statuses["eng.1"] == "lane_error"
    failed = next(run for run in summary["runs"] if run["lane"] == "eng.1")
    assert "RuntimeError: provider shape changed" in failed["reason"]
    assert all(status == "pre_cutoff_scan" for lane, status in statuses.items() if lane != "eng.1")


def test_every_daily_run_rehydrates_a_warehouse_that_already_exists(daily, tmp_path, monkeypatch):
    """P1-N1: the workflow only backfills a *missing* database, so a restored-
    but-stale warehouse used to stay short of history forever. The run itself
    now heals it, and healing twice must not double anything."""
    monkeypatch.setattr(
        daily,
        "run_lane",
        lambda *, league, day, **kwargs: LaneRun(lane=league.key, day=day, status="pre_cutoff_scan"),
    )
    localdata = tmp_path / "localdata"
    lane = localdata / "nhl"
    lane.mkdir(parents=True)
    (lane / "auto_tickets_2026-11-28_decision.json").write_text(
        json.dumps(
            {
                "schema_version": "magolide.paper_ticket_receipt",
                "date": "2026-11-28",
                "league": "NHL",
                "frozen_at": "2026-11-28T15:00:00Z",
                "candidate_pool": [
                    {
                        "forecast_id": "fid-frozen",
                        "game_id": "401",
                        "league": "nhl",
                        "market": "moneyline",
                        "period": "full_game",
                        "source": "nhl_poisson",
                        "selection": "home",
                        "line": None,
                        "raw_probability": 0.62,
                        "push_probability": 0.0,
                    }
                ],
            }
        )
    )
    db = tmp_path / "warm.sqlite"
    with Store(db):
        pass  # the warehouse exists, so the workflow skips its backfill step
    argv = [
        "--league", "nhl",
        "--date", "2026-11-28",
        "--localdata", str(localdata),
        "--db", str(db),
    ]

    assert daily.main(argv) == 0
    summary = json.loads((localdata / "_runs" / "daily_2026-11-28.json").read_text())
    assert summary["rehydrated"]["restored"] == 1
    with Store(db) as store:
        assert store.counts()["forecast_snapshots"] == 1

    assert daily.main(argv) == 0
    summary = json.loads((localdata / "_runs" / "daily_2026-11-28.json").read_text())
    assert summary["rehydrated"]["restored"] == 0
    with Store(db) as store:
        assert store.counts()["forecast_snapshots"] == 1, "a second run adds nothing"


def test_daily_run_prints_the_store_census(daily, tmp_path, monkeypatch, capsys):
    """P0 instrumentation: the run must report what the quote store holds.

    A lane's paired-game count is reported against its whole settled segment,
    so it cannot distinguish "the store is young" from "the join drops rows".
    The census supplies the denominator; without it the ratio is unreadable.
    """
    from bullion.models import BookQuote, Game, Status

    monkeypatch.setattr(
        daily,
        "run_lane",
        lambda *, league, day, **kwargs: LaneRun(
            lane=league.key, day=day, status="pre_cutoff_scan"
        ),
    )
    db = tmp_path / "db.sqlite"
    with Store(db) as store:
        store.upsert_game(
            Game(
                game_id="g1",
                league="nhl",
                season="2026",
                home_team_id="H",
                away_team_id="A",
                home_name="Home",
                away_name="Away",
                scheduled_utc="2026-11-28T18:00:00Z",
                status=Status.SCHEDULED,
            )
        )
        store.record_quotes(
            [
                BookQuote(
                    game_id="g1",
                    book="DraftKings",
                    market="moneyline",
                    observed_utc="2026-11-28T12:00:00Z",
                    side_prices={"home": 1.91, "away": 1.99},
                    pre_match=True,
                )
            ],
            league="nhl",
        )

    code = daily.main(
        [
            "--league", "nhl",
            "--date", "2026-11-28",
            "--localdata", str(tmp_path / "localdata"),
            "--db", str(db),
        ]
    )
    err = capsys.readouterr().err
    assert code == 0
    assert "[census] league=nhl games_with_quotes=1 snapshots=1" in err
    assert "post_tip=0" in err
    assert "first_seen=2026-11-28T12:00:00Z" in err


def test_census_failure_cannot_fail_the_run(daily, tmp_path, monkeypatch, capsys):
    """Instrumentation is not allowed to cost a lane, let alone the run."""
    monkeypatch.setattr(
        daily,
        "run_lane",
        lambda *, league, day, **kwargs: LaneRun(
            lane=league.key, day=day, status="pre_cutoff_scan"
        ),
    )

    def explode(self, league=None):
        raise RuntimeError("no such table: book_snapshots")

    monkeypatch.setattr(Store, "book_snapshot_census", explode)
    code = daily.main(
        [
            "--league", "nhl",
            "--date", "2026-11-28",
            "--localdata", str(tmp_path / "localdata"),
            "--db", str(tmp_path / "db.sqlite"),
        ]
    )
    err = capsys.readouterr().err
    assert code == 0, "a census failure must never fail the run"
    assert "[census] unavailable: RuntimeError: no such table" in err


def test_the_run_summary_records_what_the_warehouse_holds(daily, tmp_path, monkeypatch):
    """Stocks, not just flows.

    `seeded_ml rows=0` is what a warm, already-seeded tick looks like — it says
    nothing about how much history the warehouse holds. Reading it as "no stored
    finals" is what sent a whole day of diagnosis down the wrong path, so the
    committed run summary carries the habitus itself: table counts plus each
    lane's settled-final count, straight from the database the tick just used.
    """

    def fake_run_lane(*, league, day, **kwargs):
        return LaneRun(lane=league.key, day=day, status="pre_cutoff_scan")

    monkeypatch.setattr(daily, "run_lane", fake_run_lane)
    localdata = tmp_path / "localdata"
    db = tmp_path / "db.sqlite"
    code = daily.main(
        [
            "--league", "soccer",
            "--date", "2026-11-28",
            "--localdata", str(localdata),
            "--db", str(db),
        ]
    )
    assert code == 0
    summary = json.loads((localdata / "_runs" / "daily_2026-11-28.json").read_text())
    warehouse = summary["warehouse"]
    assert set(warehouse["counts"]) >= {"games", "forecast_snapshots", "book_snapshots"}
    assert set(warehouse["lane_finals"]) == {
        "eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions"
    }, "one entry per requested lane, not per registered lane"
    assert all(count == 0 for count in warehouse["lane_finals"].values())


def test_run_file_carries_tick_telemetry(daily, tmp_path, monkeypatch):
    """Item 1: tick identity derives from scheduled_for, never from now, and
    each lane's timing lands in its runs[] entry."""
    monkeypatch.setattr(
        daily,
        "run_lane",
        lambda *, league, day, **kwargs: LaneRun(lane=league.key, day=day, status="pre_cutoff_scan"),
    )
    localdata = tmp_path / "localdata"
    code = daily.main(
        [
            "--league", "soccer", "--date", "2026-11-28",
            "--localdata", str(localdata), "--db", str(tmp_path / "db.sqlite"),
            "--scheduled-for", "2026-11-28T10:15:04Z",
        ]
    )
    assert code == 0
    summary = json.loads((localdata / "_runs" / "daily_2026-11-28.json").read_text())
    assert summary["tick_slot_utc"] == "10:15"
    assert summary["dispatched_utc"] == "2026-11-28T10:15:04Z"
    assert summary["job_started_utc"] >= "2026-11-28T10:15:04Z"
    assert summary["queue_delay_seconds"] is not None
    assert summary["queue_delay_seconds"] >= 0.0
    assert summary["telemetry_notes"] == []
    for run in summary["runs"]:
        assert {"started_utc", "finished_utc", "duration_seconds", "lane_wait_seconds"} <= set(run)
        assert run["duration_seconds"] >= 0.0
        assert run["lane_wait_seconds"] >= 0.0


def test_absent_scheduled_for_records_nulls_and_a_note(daily, tmp_path, monkeypatch):
    """A dispatch without scheduled_for is an absent measurement: null slot,
    null queue delay, and a note saying why — never a guessed slot."""
    monkeypatch.setattr(
        daily,
        "run_lane",
        lambda *, league, day, **kwargs: LaneRun(lane=league.key, day=day, status="pre_cutoff_scan"),
    )
    monkeypatch.delenv("SCHEDULED_FOR", raising=False)
    localdata = tmp_path / "localdata"
    code = daily.main(
        [
            "--league", "nhl", "--date", "2026-11-28",
            "--localdata", str(localdata), "--db", str(tmp_path / "db.sqlite"),
        ]
    )
    assert code == 0
    summary = json.loads((localdata / "_runs" / "daily_2026-11-28.json").read_text())
    assert summary["tick_slot_utc"] is None
    assert summary["dispatched_utc"] is None
    assert summary["queue_delay_seconds"] is None
    assert summary["telemetry_notes"] == [
        "dispatched_utc absent: the event carried no scheduled_for, so "
        "tick_slot_utc and queue_delay_seconds are null"
    ]
