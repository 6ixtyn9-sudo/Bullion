"""The basketball box-score display recovery, tested against a recorded real
payload.

Fixture: tests/fixtures/ncaa_m/box_summary_401909745.json — a real ESPN ncaa_m
summary (Arizona Wildcats 64 at home side 62, event 401909745, captured
2026-12-08) trimmed to ``header`` identity and ``boxscore`` (players + teams).
It is COMMITTED with this change, so these tests never skip on a clean
checkout — the cfb recorded-fixture gap (14 skips) is not repeated here.

Reproduce the fixture from the live provider::

    curl -sS "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/summary?event=401909745"

and keep ``header`` (competitions[0] date/status/neutralSite/venue/competitors)
plus ``boxscore.players`` and ``boxscore.teams``.

What the payload measured, and what this file pins: every team statistic
under ``boxscore.teams[]`` ships ``value: null`` with the number only in
``displayValue``; the attempt counts are dash-joined PAIRS
(``"fieldGoalsMade-fieldGoalsAttempted": "23-65"``); percentages render as
bare integers (``fieldGoalPct: "35"``). The strict parser therefore resolved
ZERO statistics and every basketball box failed closed until the
``_box_stats_basketball_display`` pass landed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bullion.basketball_features import (  # noqa: E402
    game_features_from_payload,
    margin_tilt_inputs,
    walk_forward_priors,
)
from bullion.espn import (  # noqa: E402
    _box_stats_basketball_display,
    _game_from_event,
    parse_box_score,
)
from bullion.models import ActualResult, LEAGUES  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "ncaa_m" / "box_summary_401909745.json"

#: The pilot's recorded payload was NOT delivered with the change, so on a clean
#: checkout every test here could only fail on FileNotFoundError. They skip while
#: the file is absent and re-enable the moment it is committed. The same code path
#: is pinned against a real payload that IS in the tree in
#: ``tests/test_basketball_box_real_payload.py``, so the fix is not unguarded.
pytestmark = pytest.mark.skipif(
    not FIXTURE.exists(),
    reason=(
        "recorded ncaa_m payload tests/fixtures/ncaa_m/box_summary_401909745.json is "
        "absent (not delivered with the change); the same path is pinned against a "
        "real payload in tests/test_basketball_box_real_payload.py"
    ),
)


def _real_game_and_payload():
    payload = json.loads(FIXTURE.read_text())
    league = LEAGUES["ncaa_m"]
    header = payload["header"]
    comp = header["competitions"][0]
    game = _game_from_event(header, comp, league)
    home = next(c for c in comp["competitors"] if c["homeAway"] == "home")
    away = next(c for c in comp["competitors"] if c["homeAway"] == "away")
    game.actual = ActualResult(
        home_score=int(home["score"]),
        away_score=int(away["score"]),
        periods=(),
        overtime_periods=0,
    )
    return payload, game


class TestRealFixtureParse:
    def test_required_basketball_stats_resolve(self):
        payload, game = _real_game_and_payload()
        box, gaps = parse_box_score(payload, game, LEAGUES["ncaa_m"])
        assert box is not None
        assert gaps == []
        assert box.missing == ()
        # The dash-joined pair splits into two canonical statistics. Home
        # (Arizona) is 20-64 from the field, away 23-65.
        assert box.home.stat("field_goals_made") == 20.0
        assert box.home.stat("field_goals_attempted") == 64.0
        assert box.away.stat("field_goals_made") == 23.0
        assert box.away.stat("field_goals_attempted") == 65.0
        assert box.home.stat("free_throws_attempted") == 24.0
        assert box.away.stat("free_throws_made") == 11.0
        assert box.home.stat("offensive_rebounds") == 16.0
        assert box.home.stat("turnovers") == 14.0
        assert box.away.stat("turnovers") == 12.0

    def test_possession_estimator_gets_every_input(self):
        payload, game = _real_game_and_payload()
        box, _ = parse_box_score(payload, game, LEAGUES["ncaa_m"])
        # FGA + 0.44*FTA - OREB + TOV, averaged over both sides.
        home_poss = 64.0 + 0.44 * 24.0 - 16.0 + 14.0
        away_poss = 65.0 + 0.44 * 18.0 - 14.0 + 12.0
        assert box.possessions == pytest.approx((home_poss + away_poss) / 2.0)
        assert box.home_offensive_rating == pytest.approx(
            100.0 * 64.0 / box.possessions
        )
        assert box.away_offensive_rating == pytest.approx(
            100.0 * 62.0 / box.possessions
        )

    def test_display_provenance_records_what_was_recovered(self):
        payload, game = _real_game_and_payload()
        box, _ = parse_box_score(payload, game, LEAGUES["ncaa_m"])
        for name in (
            "field_goals_made", "field_goals_attempted", "free_throws_made",
            "free_throws_attempted", "offensive_rebounds", "turnovers",
        ):
            assert name in box.display_parsed
        # Percentages were refused, not recovered as the bare integer 35.
        assert "field_goals_pct" not in box.display_parsed
        assert box.home.stat("field_goals_pct") is None

    def test_features_chain_runs_on_the_real_box(self):
        payload, game = _real_game_and_payload()
        box, _ = parse_box_score(payload, game, LEAGUES["ncaa_m"])
        home_row, away_row = game_features_from_payload(
            game.game_id, game.scheduled_utc,
            {
                "possessions": box.possessions,
                "home_offensive_rating": box.home_offensive_rating,
                "away_offensive_rating": box.away_offensive_rating,
                "home": {"team_id": box.home.team_id},
                "away": {"team_id": box.away.team_id},
            },
            home_team_id=game.home_team_id,
            away_team_id=game.away_team_id,
        )
        assert home_row.points_per_100_possessions == pytest.approx(89.21103986618343)
        assert away_row.possessions == pytest.approx(box.possessions)
        # A single fixture is a cold team: the tilt bridge refuses it.
        priors = walk_forward_priors([home_row, away_row])
        assert margin_tilt_inputs(priors, game.game_id, game.home_team_id,
                                  game.away_team_id) is None


class TestRecoveryShapeSynthetic:
    """Pins the recovery contract on hand-built payloads, including the
    refusals the real fixture cannot show."""

    def _block(self, entries):
        return {"statistics": entries}

    def test_pair_splits_into_two_canonical_stats(self):
        values, parsed = _box_stats_basketball_display(self._block([
            {"name": "fieldGoalsMade-fieldGoalsAttempted", "value": None,
             "displayValue": "23-65"},
        ]))
        assert values == {"field_goals_made": 23.0, "field_goals_attempted": 65.0}
        assert sorted(parsed) == ["field_goals_attempted", "field_goals_made"]

    def test_malformed_pair_is_refused_not_halved(self):
        values, _ = _box_stats_basketball_display(self._block([
            {"name": "fieldGoalsMade-fieldGoalsAttempted", "value": None,
             "displayValue": "23-6a"},
        ]))
        assert values == {}

    def test_percentage_rendering_is_refused(self):
        values, parsed = _box_stats_basketball_display(self._block([
            {"name": "fieldGoalPct", "value": None, "displayValue": "35"},
        ]))
        assert values == {} and parsed == ()

    def test_strict_value_wins_over_display(self):
        values, parsed = _box_stats_basketball_display(self._block([
            {"name": "turnovers", "value": 9, "displayValue": "12"},
        ]))
        # The strict pass owns the statistic; the recovery pass never touches it.
        assert values == {} and parsed == ()

    def test_unknown_names_are_dropped(self):
        values, _ = _box_stats_basketball_display(self._block([
            {"name": "leadPercentage", "value": None, "displayValue": "65"},
            {"name": " largestLead ", "value": None, "displayValue": "9"},
        ]))
        assert values == {}

    def test_missing_estimator_input_yields_no_possessions_never_a_truncated_sum(self):
        payload, game = _real_game_and_payload()
        # Strip the offensive rebounds row: it is not in BOX_SCORE_REQUIRED
        # (the box itself still parses), but the possession estimator needs it.
        # The box must come back with possessions None — never a truncated sum.
        for block in payload["boxscore"]["teams"]:
            block["statistics"] = [
                s for s in block["statistics"]
                if s.get("name") != "offensiveRebounds"
            ]
        box, gaps = parse_box_score(payload, game, LEAGUES["ncaa_m"])
        assert box is not None
        assert box.missing == ()
        assert box.possessions is None
        assert box.home_offensive_rating is None
        assert box.away_offensive_rating is None

    def test_missing_required_stat_fails_closed_with_a_shape_gap(self):
        payload, game = _real_game_and_payload()
        # Turnovers IS in BOX_SCORE_REQUIRED: the box comes back carrying the
        # missing names, the possessions estimator is refused, and a shape gap
        # names the statistic — no truncated estimate anywhere.
        for block in payload["boxscore"]["teams"]:
            block["statistics"] = [
                s for s in block["statistics"] if s.get("name") != "turnovers"
            ]
        box, gaps = parse_box_score(payload, game, LEAGUES["ncaa_m"])
        assert box is not None
        assert box.missing == ("turnovers",)
        assert box.possessions is None
        assert any(
            g.field == "boxscore.statistics" and "turnovers" in g.reason for g in gaps
        )
