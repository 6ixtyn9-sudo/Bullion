"""Box-score parsing, possessions, and the warehouse wiring.

Every test here is built from SYNTHETIC fixtures. No captured ESPN box payload
exists in this repository yet — the sandbox that wrote this parser cannot reach
ESPN — so the shape is declared in one place (:data:`BOX_PAYLOAD`) and the
parser is required to fail closed on anything that does not match it. That is
the same contract the pickcenter parser runs under: a shape claim without a
captured payload is a gap, never a guess.

What must NOT happen, and is tested for: a box parsed from one team, a pace
number computed from a truncated statistic set, and a missing box being stored
as a zero so it looks like a played game with no statistics.
"""

from __future__ import annotations

import pytest

from bullion.engines.basketball import SIGMA_PRIORS, PRIOR_WEIGHTS
from bullion.espn import (
    BOX_SCORE_REQUIRED,
    TeamBox,
    parse_box_score,
    possessions_from_box,
)
from bullion.models import ActualResult, Game, LEAGUES, Status
from bullion.store import Store


def _stat(name: str, value: float) -> dict:
    return {"name": name, "abbreviation": name, "value": value, "displayValue": str(value)}


def box_payload(
    *,
    home_id: str = "h",
    away_id: str = "a",
    home_stats: dict | None = None,
    away_stats: dict | None = None,
    home_away_marker: bool = True,
) -> dict:
    """SYNTHETIC_FIXTURE: a summary shaped like the documented box contract."""
    # One block serves every sport: a statistic a given lane does not require
    # is simply ignored by that lane's `BOX_SCORE_REQUIRED` check.
    default = {
        "fieldGoalsMade": 27,
        "fieldGoalsAttempted": 60,
        "freeThrowsAttempted": 20,
        "offensiveRebounds": 10,
        "turnovers": 12,
        "totalYards": 380,
        "shotsOnGoal": 31,
        "possessionPct": 52,
    }
    home = dict(default if home_stats is None else home_stats)
    away = dict(default if away_stats is None else away_stats)
    home_block = {
        "team": {"id": home_id, "displayName": "Home"},
        "statistics": [_stat(k, v) for k, v in home.items()],
    }
    away_block = {
        "team": {"id": away_id, "displayName": "Away"},
        "statistics": [_stat(k, v) for k, v in away.items()],
    }
    if home_away_marker:
        home_block["homeAway"] = "home"
        away_block["homeAway"] = "away"
    return {"boxscore": {"players": [home_block, away_block]}}


def _final(game_id: str = "g1", league: str = "nba", home: float = 108, away: float = 101) -> Game:
    return Game(
        game_id=game_id,
        league=league,
        season="2027",
        home_team_id="h",
        away_team_id="a",
        home_name="Home",
        away_name="Away",
        scheduled_utc="2026-11-28T00:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home, away_score=away, periods=((27, 25),) * 4),
    )


# -- the parser -------------------------------------------------------------


def test_both_teams_are_parsed_from_their_markers():
    league = LEAGUES["nba"]
    box, gaps = parse_box_score(box_payload(), _final(), league)
    assert box is not None
    assert box.home.side == "home" and box.away.side == "away"
    assert box.home.stat("field_goals_attempted") == 60
    assert box.away.stat("field_goals_attempted") == 60
    assert gaps == []


def test_orientation_follows_team_id_when_no_marker_is_present():
    """Array order is not an orientation. This is the pickcenter rule, reused."""
    league = LEAGUES["nba"]
    payload = box_payload(home_away_marker=False)
    # Swap the array so the away team is FIRST; ids must still decide.
    payload["boxscore"]["players"].reverse()
    box, _ = parse_box_score(payload, _final(), league)
    assert box is not None
    assert box.home.team_id == "h"
    assert box.away.team_id == "a"


def test_a_half_parsed_box_is_refused_outright():
    """One team's box is not half the truth, it is a different quantity."""
    league = LEAGUES["nba"]
    payload = box_payload()
    payload["boxscore"]["players"] = payload["boxscore"]["players"][:1]
    box, gaps = parse_box_score(payload, _final(), league)
    assert box is None
    assert [gap.field for gap in gaps] == ["boxscore.teams"]


def test_a_summary_with_no_box_yields_none_and_a_gap():
    box, gaps = parse_box_score({}, _final(), LEAGUES["nba"])
    assert box is None
    assert [gap.field for gap in gaps] == ["boxscore.absent"]


def test_foreign_team_ids_are_not_pressed_into_a_side():
    league = LEAGUES["nba"]
    payload = box_payload(home_away_marker=False, home_id="zzz", away_id="yyy")
    box, gaps = parse_box_score(payload, _final(), league)
    assert box is None
    assert gaps[0].field == "boxscore.teams"


# -- possessions ------------------------------------------------------------


def test_possessions_use_the_standard_estimator():
    home = TeamBox("h", "home", {
        "field_goals_attempted": 80, "free_throws_attempted": 20,
        "offensive_rebounds": 10, "turnovers": 14,
    })
    away = TeamBox("a", "away", {
        "field_goals_attempted": 84, "free_throws_attempted": 16,
        "offensive_rebounds": 12, "turnovers": 10,
    })
    # home: 80 + 8.8 - 10 + 14 = 92.8 ; away: 84 + 7.04 - 12 + 10 = 89.04
    assert possessions_from_box("nba", home, away) == pytest.approx((92.8 + 89.04) / 2)


def test_a_missing_free_throw_count_returns_none_not_a_truncated_sum():
    """The bias from a dropped term has a KNOWN sign; a guess would not."""
    home = TeamBox("h", "home", {
        "field_goals_attempted": 80, "offensive_rebounds": 10, "turnovers": 14,
    })
    away = TeamBox("a", "away", {
        "field_goals_attempted": 84, "offensive_rebounds": 12, "turnovers": 10,
    })
    assert possessions_from_box("nba", home, away) is None


def test_non_basketball_lanes_get_no_invented_possession_number():
    home = TeamBox("h", "home", {"field_goals_attempted": 80,
                                 "free_throws_attempted": 20,
                                 "offensive_rebounds": 10, "turnovers": 14})
    for league in ("nhl", "nfl", "eng.1", "cfb"):
        assert possessions_from_box(league, home, home) is None


def test_offensive_rating_is_points_per_100_possessions():
    league = LEAGUES["nba"]
    box, _ = parse_box_score(box_payload(), _final(home=108, away=101), league)
    assert box is not None
    possessions = box.possessions
    assert possessions is not None
    assert box.home_offensive_rating == pytest.approx(100 * 108 / possessions)
    assert box.away_offensive_rating == pytest.approx(100 * 101 / possessions)


def test_missing_required_statistics_are_named_not_zeroed():
    league = LEAGUES["nba"]
    payload = box_payload(home_stats={"fieldGoalsAttempted": 60, "turnovers": 12})
    box, gaps = parse_box_score(payload, _final(), league)
    assert box is not None
    assert "field_goals_made" in box.missing
    assert box.possessions is None, "no pace number without the estimator's terms"
    assert any(gap.field == "boxscore.statistics" for gap in gaps)


def test_soccer_and_hockey_demand_their_own_required_statistics():
    assert BOX_SCORE_REQUIRED["hockey"] == ("shots_on_goal",)
    assert "possession_pct" in BOX_SCORE_REQUIRED["soccer"]
    nhl = LEAGUES["nhl"]
    payload = box_payload(home_stats={"shotsOnGoal": 31}, away_stats={"shotsOnGoal": 28})
    box, gaps = parse_box_score(payload, _final(league="nhl"), nhl)
    assert box is not None and box.missing == ()


# -- warehouse wiring -------------------------------------------------------


def test_a_box_round_trips_through_the_store(tmp_path):
    store = Store(tmp_path / "b.db")
    game = _final()
    box, _ = parse_box_score(box_payload(), game, LEAGUES["nba"])
    store.upsert_game(game, box=box)
    stored = store.box_for_game("g1")
    assert stored is not None
    assert stored["possessions"] == pytest.approx(box.possessions)
    assert stored["home"]["stats"]["field_goals_attempted"] == 60
    assert stored["missing"] == []
    store.close()


def test_a_later_sweep_cannot_erase_a_captured_box(tmp_path):
    """The daily scoreboard knows nothing about boxes; it still must not wipe one."""
    store = Store(tmp_path / "b.db")
    game = _final()
    box, _ = parse_box_score(box_payload(), game, LEAGUES["nba"])
    store.upsert_game(game, box=box)
    store.upsert_game(game)  # no box argument, as the seeder calls it
    assert store.box_for_game("g1") is not None
    store.close()


def test_an_uncaptured_box_stays_null_rather_than_becoming_zero(tmp_path):
    store = Store(tmp_path / "b.db")
    store.upsert_game(_final())
    assert store.box_for_game("g1") is None
    coverage = store.box_coverage("nba")
    assert coverage == {"finals": 1, "boxed": 0, "unboxed": 1}
    store.close()


def test_box_coverage_counts_both_sides_of_the_denominator(tmp_path):
    store = Store(tmp_path / "b.db")
    boxed, _ = parse_box_score(box_payload(), _final("g1"), LEAGUES["nba"])
    store.upsert_game(_final("g1"), box=boxed)
    store.upsert_game(_final("g2"))
    assert store.box_coverage("nba") == {"finals": 2, "boxed": 1, "unboxed": 1}
    store.close()


def test_a_cached_database_gains_the_box_column_in_place(tmp_path):
    """The workflow restores a warehouse written before boxes existed."""
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE games (
            game_id TEXT PRIMARY KEY, league TEXT NOT NULL, season TEXT NOT NULL DEFAULT '',
            home_team_id TEXT NOT NULL, away_team_id TEXT NOT NULL,
            home_name TEXT NOT NULL, away_name TEXT NOT NULL,
            scheduled_utc TEXT NOT NULL, status TEXT NOT NULL,
            neutral_site INTEGER NOT NULL DEFAULT 0, venue TEXT NOT NULL DEFAULT '',
            home_score REAL, away_score REAL,
            overtime_periods INTEGER NOT NULL DEFAULT 0,
            periods_json TEXT NOT NULL DEFAULT '[]', updated_utc TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO games VALUES ('old','nba','2027','h','a','H','A',"
        "'2026-11-01T00:00:00Z','final',0,'',100,99,0,'[]','2026-11-01T00:00:00Z')"
    )
    conn.commit()
    conn.close()

    store = Store(path)
    assert store.box_for_game("old") is None
    assert store.box_coverage("nba") == {"finals": 1, "boxed": 0, "unboxed": 1}
    # And the row is still readable as a Game after the migration.
    assert store.get_game("old") is not None
    store.close()


# -- the fit must not be silently influenced -------------------------------


def test_box_capture_changes_no_model_constant():
    """Possessions are CAPTURED, not yet consumed. Pin that honestly.

    If a later change starts feeding pace into the rating fit, this test is the
    tripwire that says "the constants moved because the model changed", not a
    failure to be worked around.
    """
    assert PRIOR_WEIGHTS["nba"] == 4.0
    assert SIGMA_PRIORS["nba"] == (11.5, 17.0)


# -- alias robustness -------------------------------------------------------


def test_abbreviations_resolve_to_the_same_canonical_statistic():
    """The box route is only partly verified, so accept the spellings.

    A parser that only understood one spelling would return an empty box on a
    real payload and report it as "ESPN had no statistics" — a coverage gap
    where the truth is "this repo could not read it".
    """
    from bullion.espn import _box_stats

    for spelling in ("fieldGoalsAttempted", "FGA", "fga", "FG Attempted", "fieldGoalAttempts"):
        stats = _box_stats({"statistics": [
            {"name": spelling, "value": 60, "displayValue": "60"}
        ]})
        assert stats.get("field_goals_attempted") == 60, spelling


def test_display_value_is_never_parsed_as_a_number():
    from bullion.espn import _box_stats

    stats = _box_stats({"statistics": [
        {"name": "FG%", "value": 0.472, "displayValue": "47.2%"},
        {"name": "FTA", "displayValue": "20"},
    ]})
    assert stats["field_goals_pct"] == pytest.approx(0.472)
    assert "free_throws_attempted" not in stats, "no value means no measurement"


def test_unresolved_statistics_are_named_for_the_next_probe():
    from bullion.espn import unknown_box_statistics

    unknown = unknown_box_statistics({"statistics": [
        {"name": "someNewMetric", "value": 3},
        {"name": "FTA", "value": 20},
    ]})
    assert unknown == ("someNewMetric",)


def test_an_unreadable_box_is_reported_as_shape_not_as_empty():
    """A box whose spellings are all unknown must not look like a zero-fill."""
    league = LEAGUES["nba"]
    payload = {"boxscore": {"players": [
        {"homeAway": "home", "team": {"id": "h"},
         "statistics": [{"name": "mysteryOne", "value": 1}]},
        {"homeAway": "away", "team": {"id": "a"},
         "statistics": [{"name": "mysteryTwo", "value": 2}]},
    ]}}
    box, gaps = parse_box_score(payload, _final(), league)
    assert box is None, "no recognised statistics is no box"
    assert gaps[0].field == "boxscore.teams"


# -- the --boxes-only backfill path ----------------------------------------


def test_boxes_only_selects_only_unboxed_finals_and_is_resumable(tmp_path):
    """The step must not re-fetch a fixture that already has a box.

    Proven by running it twice against a fake client that records every id it
    is asked for: the second run must ask for nothing.
    """
    import scripts.backfill as backfill

    db = tmp_path / "bullion.db"
    store = Store(db)
    for index in range(3):
        store.upsert_game(_final(f"g{index}"))
    boxed, _ = parse_box_score(box_payload(), _final("g0"), LEAGUES["nba"])
    store.upsert_game(_final("g0"), box=boxed)
    store.close()

    asked = []

    # Stub the fetch BOUNDARY, not the payload: this test is about which
    # fixtures the step selects and whether a re-run is a no-op. Payload
    # parsing has its own tests above.
    def fake_fetch(client, league, event_id):
        asked.append(event_id)
        game = _final(event_id)
        box, _ = parse_box_score(box_payload(), game, LEAGUES["nba"])
        return event_id, (game, box), None

    original_fetch, original_live = backfill._fetch_box, backfill.EspnClient.live
    backfill._fetch_box = fake_fetch
    backfill.EspnClient.live = classmethod(lambda cls, **kwargs: object())
    try:
        out = tmp_path / "box.json"
        code = backfill._boxes_only(
            db_path=db, selector="nba", workers=1, delay_seconds=0.0,
            max_seconds=60.0, limits={}, out=out,
        )
    finally:
        backfill._fetch_box = original_fetch
        backfill.EspnClient.live = original_live

    assert code == 0
    assert sorted(asked) == ["g1", "g2"], "g0 already had a box"
    import json

    report = json.loads(out.read_text())
    assert report["lanes"]["nba"]["stored"] == 2
    assert report["lanes"]["nba"]["coverage_after"]["boxed"] == 3
    assert report["lanes"]["nba"]["coverage_after"]["unboxed"] == 0

    # Second run: nothing left to do, so nothing is fetched.
    asked.clear()
    backfill._fetch_box = fake_fetch
    backfill.EspnClient.live = classmethod(lambda cls, **kwargs: object())
    try:
        backfill._boxes_only(
            db_path=db, selector="nba", workers=1, delay_seconds=0.0,
            max_seconds=60.0, limits={}, out=out,
        )
    finally:
        backfill._fetch_box = original_fetch
        backfill.EspnClient.live = original_live
    assert asked == []


def test_boxes_only_respects_a_per_lane_cap(tmp_path):
    import scripts.backfill as backfill

    db = tmp_path / "bullion.db"
    store = Store(db)
    for index in range(10):
        store.upsert_game(_final(f"g{index}"))
    store.close()
    asked = []

    def fake_fetch(client, league, event_id):
        asked.append(event_id)
        game = _final(event_id)
        box, _ = parse_box_score(box_payload(), game, LEAGUES["nba"])
        return event_id, (game, box), None

    original_fetch, original_live = backfill._fetch_box, backfill.EspnClient.live
    backfill._fetch_box = fake_fetch
    backfill.EspnClient.live = classmethod(lambda cls, **kwargs: object())
    try:
        backfill._boxes_only(
            db_path=db, selector="nba", workers=1, delay_seconds=0.0,
            max_seconds=60.0, limits={"nba": 4}, out=tmp_path / "b.json",
        )
    finally:
        backfill._fetch_box = original_fetch
        backfill.EspnClient.live = original_live
    assert len(asked) == 4


def test_box_limits_reject_a_malformed_cap():
    import scripts.backfill as backfill

    assert backfill._parse_box_limits("ncaa_m=600,nba=200") == {"ncaa_m": 600, "nba": 200}
    assert backfill._parse_box_limits("") == {}
    with pytest.raises(SystemExit):
        backfill._parse_box_limits("ncaa_m")
    with pytest.raises(SystemExit):
        backfill._parse_box_limits("ncaa_m=lots")
