"""Probe script smoke tests on SYNTHETIC_FIXTURE payloads (no network).

The probe is the only live-evidence path, so a runtime error inside it would
silently produce no report at all — the worst failure mode in this repo. These
tests drive ``probe_league``/``probe_backfill`` end to end against a fake fetch
and assert the report has the shape ``lane_permission`` requires.
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pytest

from bullion.espn import PROBE_MIN_SAMPLE, lane_permission
from bullion.models import LEAGUES, to_utc_z

from .factories import close, event, offer, summary

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def probe():
    spec = importlib.util.spec_from_file_location(
        "bullion_probe_espn", ROOT / "scripts" / "probe_espn.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pre_offers() -> list:
    return [
        offer(
            moneyline={"home": close(-140), "away": close(120)},
            spread={"home": close(-110, "-1.5"), "away": close(-110, "+1.5")},
            total={"over": close(-110, "o6.5"), "under": close(-110, "u6.5")},
        )
    ]


def _upcoming_day(days: int = 2) -> str:
    """A SAST day whose fixtures have not started yet.

    Hard-coding the day (it was ``2026-12-02``) rots the test rather than failing
    it honestly: once that day is past, every quote is stamped after tip-off, so
    ``pre_match`` is false everywhere, coverage reads 0.0 and the assertion stops
    measuring what it claims to measure. The fixture has to be in the future for
    a pre-tip test to have any subject.
    """
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")


def _live_scoreboard(day: str) -> dict:
    """SYNTHETIC_FIXTURE shaped like a real pre-match scoreboard day."""
    events = [
        event(
            event_id=f"pre{index}",
            home="h1",
            away="a1",
            date=f"{day}T{18 + index}:00:00Z",
            offers=_pre_offers(),
        )
        for index in range(4)
    ]
    events.append(
        event(
            event_id="done1",
            home="h1",
            away="a1",
            date=f"{day}T06:00:00Z",
            state="post",
            home_score="3",
            away_score="2",
            offers=[],
        )
    )
    return {"events": events}


def _predictor_payload() -> dict:
    """SYNTHETIC_FIXTURE: dual-sided predictor with team ids and win chances."""
    return {
        "homeTeam": {
            "team": {"id": "h1"},
            "statistics": [
                {"name": "gameProjection", "value": 62.0},
                {"name": "teamChanceLoss", "value": 38.0},
                {"name": "teamPredictedPointDifferential", "value": 2.4},
            ],
        },
        "awayTeam": {
            "team": {"id": "a1"},
            "statistics": [
                {"name": "gameProjection", "value": 38.0},
                {"name": "teamChanceLoss", "value": 62.0},
                {"name": "teamPredictedPointDifferential", "value": -2.4},
            ],
        },
    }


class FakeProbeClient:
    def __init__(self, day: Optional[str] = None) -> None:
        self.urls: list[str] = []
        self.day = day or _upcoming_day()

    def get(self, url: str) -> dict:
        self.urls.append(url)
        if "/events?dates=" in url:  # core season index
            return {
                "count": 12,
                "pageCount": 1,
                "pageIndex": 1,
                "pageSize": 1000,
                "items": [
                    {"$ref": "http://sports.core.api.espn.com/v2/sports/hockey/leagues/"
                             "nhl/events/401856879?lang=en&region=us"},
                ],
            }
        if "/predictor" in url:
            return _predictor_payload()
        if "/summary" in url:
            event_id = url.split("event=")[1].split("&")[0]
            if event_id == "done1":
                return summary(
                    event_id="done1", home="h1", away="a1", home_score="3", away_score="2"
                )
            payload = summary(event_id=event_id, home="h1", away="a1", state="pre")
            payload["pickcenter"] = [
                {
                    "provider": {"displayName": "DraftKings"},
                    "moneyline": {"home": close(-140), "away": close(120)},
                    "total": {
                        "over": close(-110, "o6.5"),
                        "under": close(-110, "u6.5"),
                    },
                }
            ]
            return payload
        return _live_scoreboard(self.day)


def test_probe_report_unlocks_a_lane_only_when_it_measured_pre_match_coverage(probe):
    client = FakeProbeClient()
    entry = probe.probe_league(
        client, LEAGUES["cfb"], [client.day], summary_samples=4, predictor_samples=2
    )
    report = {
        "schema_version": probe.PROBE_SCHEMA,
        "mode": "live",
        # Stamped now, not on the fixture day: ``lane_permission`` reads this as
        # the measurement time, so a frozen date would expire the permission
        # this test is about within a week of being written.
        "captured_utc": (
            to_utc_z(datetime.now(timezone.utc)) if entry["summary"]["field_presence"] else None
        ),
        "leagues": {"cfb": entry},
    }
    json.dumps(report)  # the probe output must always be serialisable

    assert entry["events"] == 5
    assert entry["pre_events"] == 4
    coverage = entry["coverage"]["named_book_pre_tip"]
    assert coverage["moneyline"]["status"] == "ok"
    assert coverage["moneyline"]["sample_size"] == 4 >= PROBE_MIN_SAMPLE
    assert coverage["moneyline"]["event_coverage"] == 1.0
    assert entry["coverage"]["named_book_pre_tip_scoreboard"]["moneyline"]["events"] == 4
    assert entry["summary"]["field_presence"], "summaries must be sampled"
    assert entry["predictor"]["attempts"] >= 1
    sample = entry["predictor"]["samples"][0]
    assert sample["sample_context"] == "pre"
    assert sample["prob_home"] == pytest.approx(0.62)
    assert "teamChanceLoss" in sample["sides"]["homeTeam"]["statistics"]
    assert sample["paths"], "the probe must record the predictor key paths"

    permission = lane_permission(report, LEAGUES["cfb"])
    assert not permission.research_only
    assert permission.allows("moneyline")
    assert permission.allows("total")


def test_probe_reports_an_empty_window_as_unmeasured_not_as_zero_coverage(probe):
    class EmptyClient(FakeProbeClient):
        def get(self, url: str) -> dict:
            if "/events?dates=" in url:
                return {"count": 0, "pageCount": 0, "items": []}
            if "/summary" in url or "/predictor" in url:
                raise AssertionError("no events to sample")
            return {"events": []}

    entry = probe.probe_league(EmptyClient(), LEAGUES["eng.1"], ["2026-12-02"])
    coverage = entry["coverage"]["named_book_pre_tip"]
    assert coverage["moneyline"]["status"] == "no_pre_match_events"
    assert coverage["moneyline"]["event_coverage"] is None
    report = {
        "schema_version": probe.PROBE_SCHEMA,
        "mode": "live",
        "captured_utc": "2026-12-02T12:00:00Z",
        "leagues": {"eng.1": entry},
    }
    permission = lane_permission(report, LEAGUES["eng.1"])
    assert permission.research_only
    assert permission.reason == "espn_probe_no_pre_match_events"


def test_backfill_probe_parses_real_style_refs(probe):
    report = probe.probe_backfill(FakeProbeClient(), LEAGUES["nhl"], 2026)
    assert report["count"] == 12
    assert report["refs_parse_ok"] is True
    assert report["ref_ids_parsed"] == ["401856879"]
    assert "lang=en" not in report["ref_ids_parsed"][0]


def test_probe_records_payload_shape_even_when_the_parser_rejects_it(probe):
    """A rejected predictor must still yield the evidence needed to fix it."""

    class OddPredictorClient(FakeProbeClient):
        def get(self, url: str) -> dict:
            if "/predictor" in url:
                return {
                    "homeTeam": {
                        "team": {"id": "h1"},
                        "statistics": [{"name": "winProbability", "value": 0.61}],
                    }
                }
            return super().get(url)

    entry = probe.probe_league(
        OddPredictorClient(), LEAGUES["cfb"], ["2026-12-02"], summary_samples=1,
        predictor_samples=1,
    )
    sample = entry["predictor"]["samples"][0]
    assert "parse_error" in sample
    assert sample["sides"]["homeTeam"]["statistics"] == ["winProbability"]
    assert sample["payload_keys"]
    assert entry["predictor"]["errors"][0]["sides"]["homeTeam"]["team_id"] == "h1"


def test_probe_window_defaults_to_the_sast_calendar_day():
    from bullion.espn import et_days_for_sast_day

    assert et_days_for_sast_day("2026-12-02") == ["20261201", "20261202"]


def test_probe_does_not_request_a_predictor_for_lanes_that_have_none(probe):
    """LIVE_VERIFIED 2026-11-26: NHL and every soccer lane return HTTP 400."""
    for key in ("nhl", "eng.1"):
        client = FakeProbeClient()
        entry = probe.probe_league(client, LEAGUES[key], ["2026-12-02"], summary_samples=1)
        assert entry["predictor"]["skipped"] is True
        assert entry["predictor"]["attempts"] == 0
        assert "HTTP 400" in entry["predictor"]["note"]
        assert not any("/predictor" in url for url in client.urls), key


# ---------------------------------------------------------------------------
# --refresh-if-stale: the daily run asks for fresh evidence instead of
# assuming the GitHub cron landed (this repo distrusts that cron everywhere
# else, and the 2026-12-03 Thursday run did not land at all).
# ---------------------------------------------------------------------------


def _report(captured: Optional[str]) -> str:
    return json.dumps(
        {
            "schema_version": "bullion.espn_probe",
            "mode": "live",
            "captured_utc": captured,
            "leagues": {},
        }
    )


def test_refresh_if_stale_leaves_a_fresh_report_untouched(probe, tmp_path, monkeypatch):
    out = tmp_path / "probe.json"
    out.write_text(_report(to_utc_z(datetime.now(timezone.utc))), encoding="utf-8")
    before = out.read_text(encoding="utf-8")

    def never(*args, **kwargs):
        raise AssertionError("a report inside the window must not hit the network")

    monkeypatch.setattr(probe, "EspnClient", never)
    assert probe.main(["--out", str(out), "--refresh-if-stale", "30"]) == 0
    assert out.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("captured", ["2020-01-01T00:00:00Z", None])
def test_refresh_if_stale_recaptures_a_stale_or_untimestamped_report(
    probe, tmp_path, monkeypatch, captured
):
    out = tmp_path / "probe.json"
    out.write_text(_report(captured), encoding="utf-8")
    monkeypatch.setattr(probe, "EspnClient", lambda *a, **k: FakeProbeClient())
    monkeypatch.setattr(probe, "probe_backfill", lambda *a, **k: {})
    assert probe.main(["--out", str(out), "--leagues", "cfb", "--refresh-if-stale", "30"]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["captured_utc"] != captured
    assert "cfb" in report["leagues"]
    assert report["probed_lanes"] == ["cfb"]


def test_refresh_if_stale_treats_an_unreadable_report_as_needing_capture(probe, tmp_path):
    out = tmp_path / "probe.json"
    out.write_text("{not json", encoding="utf-8")
    assert probe.report_age_hours(out) is None
    assert probe.report_age_hours(tmp_path / "absent.json") is None


def test_report_age_hours_measures_the_commit_stamp(probe, tmp_path):
    out = tmp_path / "probe.json"
    stamp = to_utc_z(datetime.now(timezone.utc) - timedelta(hours=50))
    out.write_text(_report(stamp), encoding="utf-8")
    age = probe.report_age_hours(out)
    assert age is not None and 49.5 < age < 50.5


# ---------------------------------------------------------------------------
# Freshness by DAY, not only by age (2026-12-14)
# ---------------------------------------------------------------------------


def test_a_report_from_yesterday_is_not_fresh_however_young(tmp_path, probe):
    """23.4 hours old, and useless, because it describes yesterday's fixtures.

    The committed report at 19:15Z on 2026-12-14 was captured at 19:50Z on
    12-13, inside the 30h window the workflow asked for. It had sampled one
    Premier League fixture and two LaLiga fixtures — the tail of Saturday —
    and the sample floor then left both leagues at ``research_only`` for the
    day with six and five priced fixtures in hand.
    """
    report = tmp_path / "probe.json"
    report.write_text(
        json.dumps({"captured_utc": "2026-12-13T19:51:03Z", "sast_day": "2026-12-13"})
    )
    now = datetime(2026, 12, 14, 19, 15, tzinfo=timezone.utc)
    needed, detail = probe.refresh_needed(report, 30.0, now=now)
    assert needed is True
    assert "2026-12-13" in detail and "2026-12-14" in detail


def test_a_report_from_today_is_fresh_within_the_window(tmp_path, probe):
    report = tmp_path / "probe.json"
    report.write_text(
        json.dumps({"captured_utc": "2026-12-14T05:00:00Z", "sast_day": "2026-12-14"})
    )
    now = datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc)
    assert probe.refresh_needed(report, 30.0, now=now)[0] is False
    # ... and stale once the window closes, even on the same day.
    late = datetime(2026, 12, 15, 12, 30, tzinfo=timezone.utc)
    assert probe.refresh_needed(report, 30.0, now=late)[0] is True


def test_a_report_with_no_day_falls_back_to_its_utc_stamp(tmp_path, probe):
    """SAST, not UTC: a 22:30Z capture already belongs to the next SAST day."""
    report = tmp_path / "probe.json"
    report.write_text(json.dumps({"captured_utc": "2026-12-13T22:30:00Z"}))
    assert probe.report_captured_day(report) == "2026-12-14"
    assert probe.refresh_needed(report, 30.0, now=datetime(2026, 12, 14, 0, 30, tzinfo=timezone.utc))[0] is False


def test_an_absent_report_always_needs_a_capture(tmp_path, probe):
    needed, detail = probe.refresh_needed(tmp_path / "absent.json", 30.0)
    assert needed is True
    assert "absent" in detail


def test_the_script_exits_without_the_network_when_today_is_already_captured(
    tmp_path, probe, capsys
):
    """The daily workflow's own command, exercised end to end and offline."""
    report = tmp_path / "probe.json"
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo("Africa/Johannesburg"))
    report.write_text(
        json.dumps({"captured_utc": to_utc_z(datetime.now(timezone.utc)), "sast_day": now.strftime("%Y-%m-%d")})
    )
    assert probe.main(["--out", str(report), "--refresh-if-stale", "30"]) == 0
    assert "nothing to refresh" in capsys.readouterr().out


def test_the_script_captures_when_the_report_belongs_to_another_day(
    tmp_path, probe, monkeypatch, capsys
):
    """Same command, a report from yesterday: it must go and capture.

    The network is stubbed at the client so the assertion costs nothing and
    proves the path: a previous day is never "fresh enough".
    """
    report = tmp_path / "probe.json"
    report.write_text(
        json.dumps({"captured_utc": "2026-12-13T19:51:03Z", "sast_day": "2026-12-13"})
    )

    calls = {"n": 0}

    class NoNetwork:
        def __init__(self, *args, **kwargs):
            calls["n"] += 1
            raise SystemExit("network")

    monkeypatch.setattr(probe, "EspnClient", NoNetwork)
    with pytest.raises(SystemExit):
        probe.main(["--out", str(report), "--refresh-if-stale", "30"])
    assert calls["n"] == 1, "a report from another day must trigger a capture"


# ---------------------------------------------------------------------------
# A short census is re-asked, not held against the lane all day (2026-12-14)
# ---------------------------------------------------------------------------


def _report_with_coverage(
    tmp_path,
    markets,
    *,
    lane="esp.1",
    sast_day="2026-12-14",
    captured="2026-12-14T05:00:00Z",
):
    report = tmp_path / "probe.json"
    report.write_text(
        json.dumps(
            {
                "schema_version": "bullion.espn_probe",
                "mode": "live",
                "captured_utc": captured,
                "sast_day": sast_day,
                "probed_lanes": [lane],
                "leagues": {lane: {"coverage": {"named_book_pre_tip": markets}}},
            }
        )
    )
    return report


NOW = datetime(2026, 12, 14, 11, 15, tzinfo=timezone.utc)
AS_OF = "2026-12-14T11:15:00Z"
NOW_2026_12_20 = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
AS_OF_2026_12_20 = "2026-12-20T06:00:00Z"


def test_a_census_that_was_never_taken_is_asked_again(tmp_path, probe):
    """Sample too small to measure, so the refusal is provisional by construction.

    On 2026-12-14 that verdict was held all day: esp.1 and eng.1 stayed
    ``research_only`` from 11:15Z until 19:51Z, over a census read before the
    prices existed.
    """
    report = _report_with_coverage(
        tmp_path,
        {"moneyline": {"status": "insufficient_sample", "sample_size": 1}},
    )
    needed, detail = probe.refresh_needed(report, 30.0, now=NOW)
    assert needed is True
    assert "coverage short" in detail and "esp.1" in detail


def test_a_board_measured_below_the_bar_is_asked_again(tmp_path, probe):
    """Books post late; a 40% board at 11:15Z is often a full one by kickoff."""
    report = _report_with_coverage(
        tmp_path,
        {"total": {"status": "ok", "event_coverage": 0.4, "sample_size": 6}},
    )
    payload = json.loads(report.read_text())
    assert lane_permission(payload, LEAGUES["esp.1"], as_of_utc=AS_OF).reason == (
        "named_book_coverage_below_50pct"
    )
    assert probe.refresh_needed(report, 30.0, now=NOW)[0] is True


def test_an_empty_board_is_not_short_and_is_not_reprobed(tmp_path, probe):
    """An empty board is an answer, not a missing measurement."""
    report = _report_with_coverage(
        tmp_path,
        {
            "moneyline": {"status": "no_pre_match_events", "sample_size": 0},
            "total": {"status": "no_pre_match_events", "sample_size": 0},
        },
    )
    payload = json.loads(report.read_text())
    assert lane_permission(payload, LEAGUES["esp.1"], as_of_utc=AS_OF).reason == (
        "espn_probe_no_pre_match_events"
    )
    assert probe.refresh_needed(report, 30.0, now=NOW)[0] is False


def test_one_usable_market_is_enough_to_stop_reprobing(tmp_path, probe):
    report = _report_with_coverage(
        tmp_path,
        {
            "moneyline": {"status": "insufficient_sample", "sample_size": 1},
            "total": {"status": "ok", "event_coverage": 0.83, "sample_size": 6},
        },
    )
    assert probe.refresh_needed(report, 30.0, now=NOW)[0] is False


def test_the_reask_trigger_is_the_permission_gate_not_a_second_copy_of_it(tmp_path, probe):
    """The lanes named here are exactly the lanes ``lane_permission`` refuses.

    Two implementations of "is this lane priced" can disagree, and the one that
    decides whether to re-probe must not lose that argument to the one that
    decides whether to bet.
    """
    short = _report_with_coverage(
        tmp_path,
        {"total": {"status": "ok", "event_coverage": 0.2, "sample_size": 5}},
    )
    payload = json.loads(short.read_text())
    permission = lane_permission(payload, LEAGUES["esp.1"], as_of_utc=AS_OF)
    assert permission.research_only
    assert probe.lanes_awaiting_coverage(payload, as_of_utc=AS_OF) == ["esp.1"]

    empty = _report_with_coverage(
        tmp_path,
        {
            "moneyline": {"status": "no_pre_match_events", "sample_size": 0},
            "total": {"status": "no_pre_match_events", "sample_size": 0},
        },
        lane="eng.1",
    )
    payload = json.loads(empty.read_text())
    assert lane_permission(payload, LEAGUES["eng.1"], as_of_utc=AS_OF).reason == (
        "espn_probe_no_pre_match_events"
    )
    assert probe.lanes_awaiting_coverage(payload, as_of_utc=AS_OF) == []


# --- both teams to score: the board the probe never read -------------------
# The live board (2026-12-19 census) answers a $ref off each core-odds item:
# .../odds/100/propBets?pageIndex=N, 46-63 pages on one top-flight fixture, with
# BTTS as type 152. A short sweep can therefore MISS a market that exists, which
# is exactly the distinction the earlier "ESPN does not quote it" verdict lost.


def test_fractional_prices_parse_or_return_none():
    from bullion.espn import fractional_price

    assert fractional_price("2/5") == pytest.approx(1.40)
    assert fractional_price("16/1") == pytest.approx(17.0)
    assert fractional_price("13/10") == pytest.approx(2.30)
    assert fractional_price("EVS") == pytest.approx(2.0)
    for bad in (None, "", "off", "2/0", "-"):
        assert fractional_price(bad) is None


def test_a_btf_page_census_counts_yes_and_no_without_inventing_a_side():
    from bullion.espn import prop_page_census

    page = {
        "pageCount": 63,
        "pageIndex": 0,
        "items": [
            {
                "type": {"id": "152", "name": "Both Teams To Score"},
                "side": "over",
                "current": {"value": 1.86, "displayValue": "43/50"},
                "open": {"value": 1.74, "displayValue": "37/50"},
            },
            {
                "type": {"id": "152", "name": "Both Teams To Score"},
                "side": "over",
                "current": {"value": 1.90, "displayValue": "9/10"},
                "open": {"value": 1.95, "displayValue": "19/20"},
            },
            {
                "type": {"id": "37", "name": "First Goalscorer"},
                "side": "over",
                "current": {"value": 56.0, "displayValue": "55/1"},
            },
        ],
    }
    census = prop_page_census(page)
    assert census["entries"] == 3
    assert census["page_count"] == 63
    assert census["btts_present"] is True
    assert census["btts_count"] == 2
    # Both sides arrive labelled "over": Yes and No are positional, not labelled.
    assert census["btts_sides"] == ["over"]
    assert census["side_labelled"] is False
    assert census["btts_entries"][0]["prices"][0]["decimal"] == pytest.approx(1.86)
    assert census["btts_entries"][0]["prices"][1]["from_fraction"] == pytest.approx(1.74)


def test_a_capped_sweep_reports_coverage_instead_of_absence():
    from bullion.espn import prop_board_sweep

    calls: list[str] = []

    def fetch(url: str) -> dict:
        calls.append(url)
        return {"pageCount": 63, "pageIndex": 0, "items": [{"type": {"id": "37", "name": "First Goalscorer"}}]}

    sweep = prop_board_sweep(fetch, "https://x/propBets?pageSize=25&pageIndex=0", max_pages=3)
    assert sweep["pages_fetched"] == 3
    assert sweep["pages_total"] == 63
    assert sweep["coverage"] == pytest.approx(3 / 63, abs=1e-4)
    assert sweep["btts_present"] is False
    # the ref's own paging key is preserved, not rewritten
    assert "pageIndex=0" in calls[0] and "pageIndex=2" in calls[-1]


def test_the_live_paging_key_is_used_when_the_ref_has_none():
    """The live board answers ``page=N`` (25/page fixed); ``pageIndex`` is internal."""
    from bullion.espn import prop_board_sweep

    calls: list[str] = []

    def fetch(url: str) -> dict:
        calls.append(url)
        return {"pageCount": 63, "items": [{"type": {"id": "37", "name": "First Goalscorer"}}]}

    prop_board_sweep(fetch, "https://x/propBets?limit=25", max_pages=2)
    assert calls == [
        "https://x/propBets?limit=25&page=0",
        "https://x/propBets?limit=25&page=1",
    ]


def test_btts_is_found_on_a_later_page():
    from bullion.espn import prop_board_sweep

    def fetch(url: str) -> dict:
        page = int(re.search(r"page(?:Index)?=(\d+)", url).group(1))
        items = [{"type": {"id": "37", "name": "First Goalscorer"}}]
        if page == 1:
            items = [
                {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "over",
                 "current": {"value": 1.68, "displayValue": "17/25"}},
                {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "over",
                 "current": {"value": 2.15, "displayValue": "23/20"}},
            ]
        return {"pageCount": 2, "pageIndex": page, "items": items}

    sweep = prop_board_sweep(fetch, "https://x/propBets?page=0", max_pages=4)
    assert sweep["btts_present"] is True
    assert sweep["btts_count"] == 2
    assert sweep["pages_fetched"] == 2 and sweep["pages_total"] == 2


def test_the_probe_records_the_board_it_swept(probe):
    class BoardClient(FakeProbeClient):
        def get(self, url: str) -> dict:
            if "/propBets" in url:
                found = re.search(r"page(?:Index)?=(\d+)", url)
                page = int(found.group(1)) if found else 0
                return {
                    "pageCount": 63,
                    "pageIndex": page,
                    "items": (
                        [
                            {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "over",
                             "current": {"value": 1.86, "displayValue": "43/50"}},
                        ]
                        if page == 0
                        else []
                    ),
                }
            if "/competitions/" in url and "/odds" in url:
                return {
                    "count": 1,
                    "items": [
                        {
                            "provider": {"name": "DraftKings", "id": "100"},
                            "moneyline": {"home": {"close": {"odds": "-140"}}, "away": {"close": {"odds": "120"}}},
                            "propBets": {"$ref": "http://sports.core.api.espn.com/v2/propBets?limit=25"},
                        }
                    ],
                }
            return super().get(url)

    client = BoardClient()
    entry = probe.probe_league(
        client, LEAGUES["nhl"], [client.day], summary_samples=2, predictor_samples=1, prop_pages=2
    )
    json.dumps(entry)  # stays serialisable
    records = [
        row["core_odds"]
        for row in entry["summary"]["field_presence"]
        if "prop_board" in (row.get("core_odds") or {})
    ]
    assert records, "the sweep must be recorded on the core-odds record"
    board = records[0]["prop_board"][0]
    assert board["pages_total"] == 63
    assert board["pages_fetched"] <= 2
    assert board["btts_count"] == 1
    assert board["coverage"] is not None and board["coverage"] < 1.0


# --- a lane whose feed publishes no odds is an answer, not a delay ---------

def _lane_report(tmp_path, lane, *, pre_events, offers, coverage):
    report = tmp_path / "probe.json"
    report.write_text(
        json.dumps(
            {
                "schema_version": "bullion.espn_probe",
                "mode": "live",
                "captured_utc": "2026-12-20T05:16:19Z",
                "sast_day": "2026-12-20",
                "probed_lanes": [lane],
                "leagues": {
                    lane: {
                        "pre_events": pre_events,
                        "events_with_offers": offers,
                        "coverage": {"named_book_pre_tip": coverage},
                    }
                },
            }
        )
    )
    return report


def test_a_lane_that_publishes_no_odds_does_not_re_trigger_the_probe(tmp_path, probe):
    """ncaa_w shipped 178 pre-match fixtures and 0 with an odds array.

    ``named_book_coverage_below_50pct`` means "the books have not posted yet" for
    a lane that carries prices. For a lane whose every fixture came back without
    an odds array there is nothing to wait for — and re-probing it made the probe
    report new on every dispatch, so the boards were swept on all ~13 ticks a day
    instead of once.
    """
    report = _lane_report(
        tmp_path, "ncaa_w", pre_events=178, offers=0,
        coverage={"moneyline": {"status": "ok", "event_coverage": 0.0, "sample_size": 8}},
    )
    payload = json.loads(report.read_text())
    assert probe.lanes_awaiting_coverage(payload, as_of_utc=AS_OF_2026_12_20) == []
    needed, detail = probe.refresh_needed(report, 30.0, now=NOW_2026_12_20)
    assert needed is False, detail


def test_a_lane_whose_books_have_not_posted_yet_still_re_triggers(tmp_path, probe):
    """The 2026-12-14 case has to survive: offers present, no named-book price."""
    report = _lane_report(
        tmp_path, "esp.1", pre_events=6, offers=6,
        coverage={"total": {"status": "ok", "event_coverage": 0.0, "sample_size": 6}},
    )
    payload = json.loads(report.read_text())
    assert probe.lanes_awaiting_coverage(payload, as_of_utc=AS_OF_2026_12_20) == ["esp.1"]


def test_a_lane_with_no_fixtures_at_all_is_not_asked_again(tmp_path, probe):
    from bullion.espn import TRACKED_MARKETS

    # every market has to say "no fixtures" for the lane to read as empty; a
    # report missing market entries looks like a skipped measurement instead
    report = _lane_report(
        tmp_path, "fra.1", pre_events=0, offers=0,
        coverage={m: {"status": "no_pre_match_events", "sample_size": 0}
                  for m in TRACKED_MARKETS},
    )
    payload = json.loads(report.read_text())
    assert probe.lanes_awaiting_coverage(payload, as_of_utc=AS_OF_2026_12_20) == []
