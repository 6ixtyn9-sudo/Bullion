"""The basketball box recovery, pinned against a REAL ESPN payload.

Why this file exists: the pilot's own recorded payload
(``tests/fixtures/ncaa_m/box_summary_401909745.json``, 47 KB) was excluded from the
transport report, so the six tests in ``test_basketball_box_recovery.py`` skip on a
clean checkout. Rather than leave the fix unguarded, this file pins the same code
path against a payload that IS in the tree: a real ESPN summary for
``401906084`` (Texas Longhorns 64, Louisville Cardinals at home), trimmed to
``header`` + ``boxscore`` and nothing else.

Provenance: the payload was supplied by the user in this workspace, not fetched by
the pilot. It is an NCAAW fixture, and it is parsed through the same basketball
branch of ``parse_box_score`` the ``ncaa_m`` pilot uses, because that branch
dispatches on sport, not on league key.

What the shape proves, measured on this file: every team statistic arrives as a
dash-joined ``name`` (``"fieldGoalsMade-fieldGoalsAttempted"``) with
``displayValue`` carrying the measurement and NO raw ``value`` — the exact shape
that made the pre-pilot parser return ``None`` with the gap
``boxscore.teams: box score carries [] not both sides``.

What it does not prove: that ESPN still ships this shape today. Only a fresh fetch
can say that.
"""

from __future__ import annotations

import json
from pathlib import Path

from bullion.espn import parse_box_score
from bullion.models import LEAGUES, Game, Status

FIXTURE = Path(__file__).parent / "fixtures" / "ncaa_w" / "box_summary_401906084.json"


def _game(payload: dict) -> Game:
    competitors = payload["header"]["competitions"][0]["competitors"]
    by_side = {
        str(c["homeAway"]): (c.get("team") or {}) for c in competitors
    }
    return Game(
        game_id="401906084",
        league="ncaa_w",
        season="2026",
        home_team_id=str(by_side["home"].get("id")),
        away_team_id=str(by_side["away"].get("id")),
        home_name=str(by_side["home"].get("displayName")),
        away_name=str(by_side["away"].get("displayName")),
        scheduled_utc="2026-12-04T00:00:00Z",
        status=Status.FINAL,
    )


def _box():
    payload = json.loads(FIXTURE.read_text())
    return parse_box_score(payload, _game(payload), LEAGUES["ncaa_w"])


class TestRealBasketballPayload:
    def test_the_box_resolves_with_no_gaps(self):
        box, gaps = _box()
        assert gaps == []
        assert box is not None
        assert box.missing == ()

    def test_dash_joined_pairs_become_two_statistics_each(self):
        box, _ = _box()
        assert box.home.stat("field_goals_made") == 30.0
        assert box.home.stat("field_goals_attempted") == 55.0
        assert box.away.stat("field_goals_made") == 23.0
        assert box.away.stat("field_goals_attempted") == 46.0
        assert box.home.stat("three_point_made") == 6.0
        assert box.home.stat("three_point_attempted") == 13.0

    def test_single_dash_values_are_recovered_too(self):
        box, _ = _box()
        assert box.home.stat("turnovers") == 6.0
        assert box.away.stat("turnovers") == 22.0
        assert box.home.stat("offensive_rebounds") == 4.0
        assert box.away.stat("offensive_rebounds") == 10.0

    def test_possessions_are_derived_once_every_input_exists(self):
        """FGA + 0.44*FTA - OREB + TOV, averaged over both sides."""
        box, _ = _box()
        home = 55 + 0.44 * 21 - 4 + 6
        away = 46 + 0.44 * 24 - 10 + 22
        assert box.possessions is not None
        assert abs(box.possessions - (home + away) / 2.0) < 1e-6

    def test_every_recovered_statistic_is_attributed_to_displayvalue(self):
        box, _ = _box()
        for name in (
            "field_goals_made",
            "field_goals_attempted",
            "three_point_made",
            "three_point_attempted",
            "turnovers",
            "offensive_rebounds",
            "free_throws_attempted",
        ):
            assert name in box.display_parsed, name

    def test_offensive_rating_needs_a_final_score_and_this_fixture_has_none(self):
        """parse_box_score cannot rate a game whose result it was not given."""
        box, _ = _box()
        assert box.home_offensive_rating is None
        assert box.away_offensive_rating is None
