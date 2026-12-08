"""Synthetic-shape pins for the two cfb box failures measured on 2026-12-08.

The recorded payload those failures were found on
(``tests/fixtures/cfb/box_score_401869535.json``, ~470 KB) is not in the tree, so
``tests/test_football_features.py`` skips while it is absent. These pins carry the
SHAPE that payload exposed — team statistics under ``boxscore.teams[]`` rather
than ``players[]``, and a dash placeholder in the raw ``value`` field for
statistics ESPN renders only in ``displayValue`` — with invented numbers.

What they prove: the parser reads that shape correctly, and refuses the renderings
it must never treat as measurements. What they cannot prove: that ESPN still ships
this shape today. Only the recorded payload can say that, which is why this file
is a regression guard rather than a substitute for it.
"""

from __future__ import annotations

from bullion.espn import parse_box_score, parse_drives
from bullion.models import LEAGUES, Game, Status

HOME = "401869535-home"
AWAY = "401869535-away"


def _game(league: str = "cfb") -> Game:
    return Game(
        game_id="401869535",
        league=league,
        season="2026",
        home_team_id=HOME,
        away_team_id=AWAY,
        home_name="Liberty",
        away_name="Jacksonville State",
        scheduled_utc="2026-12-04T17:00:00Z",
        status=Status.FINAL,
    )


def _stat(name: str, value, display: str) -> dict:
    return {"name": name, "abbreviation": name, "label": name,
            "value": value, "displayValue": display}


def _cfb_team_block(side: str, team_id: str, *, yards: str, turnovers: str,
                    pairs: str, strict_yards=None) -> dict:
    block = {
        "homeAway": side,
        "team": {"id": team_id},
        "statistics": [
            _stat("totalYards", "-" if strict_yards is None else strict_yards, yards),
            _stat("turnovers", "-", turnovers),
            _stat("completionAttempts", "-", pairs),
            _stat("totalPenaltiesYards", "-", "6-40"),
            _stat("thirdDownEff", 0.5833, "7-12"),
            _stat("possessionTime", 2128, "35:28"),
        ],
    }
    return block


def _cfb_payload(**home_overrides) -> dict:
    return {
        "header": {"id": "401869535"},
        "boxscore": {
            "players": [],
            "teams": [
                _cfb_team_block("home", HOME, yards="327", turnovers="1", pairs="24/33",
                                **home_overrides),
                _cfb_team_block("away", AWAY, yards="273", turnovers="0", pairs="9/18"),
            ],
        },
        "drives": {
            "previous": [
                {"team": {"id": HOME}, "offensivePlays": 9, "yards": 75.0, "isScore": True},
                {"team": {"id": HOME}, "offensivePlays": 6, "yards": 12.0, "isScore": False},
                {"team": {"id": AWAY}, "offensivePlays": 11, "yards": 80.0, "isScore": True},
            ]
        },
    }


class TestTeamContainer:
    def test_team_statistics_are_read_when_players_is_empty(self):
        """Measured failure 1: real cfb puts team stats under teams[], not players[]."""
        box, gaps = parse_box_score(_cfb_payload(), _game(), LEAGUES["cfb"])
        assert box is not None, [g.reason for g in gaps]
        assert box.missing == ()
        assert box.home.stat("total_yards") == 327.0
        assert box.away.stat("total_yards") == 273.0

    def test_players_pass_still_wins_when_it_resolves_both_sides(self):
        """The teams[] pass is additive: a basketball players[] payload is untouched."""
        def bball(side, team_id, fgm):
            return {"homeAway": side, "team": {"id": team_id}, "statistics": [
                _stat("fieldGoalsMade", fgm, str(fgm)),
                _stat("fieldGoalsAttempted", 20, "20"),
                _stat("turnovers", 5, "5"),
            ]}
        payload = {
            "boxscore": {
                "players": [bball("home", HOME, 11), bball("away", AWAY, 13)],
                # A conflicting teams[] block that must NOT be consulted.
                "teams": [bball("home", HOME, 99), bball("away", AWAY, 99)],
            }
        }
        box, gaps = parse_box_score(payload, _game("nba"), LEAGUES["nba"])
        assert box is not None, [g.reason for g in gaps]
        assert box.home.stat("field_goals_made") == 11.0
        assert box.away.stat("field_goals_made") == 13.0


class TestDisplayFallback:
    def test_dash_value_is_recovered_from_an_exact_display(self):
        """Measured failure 2: value='-' while displayValue carries the number."""
        box, _ = parse_box_score(_cfb_payload(), _game(), LEAGUES["cfb"])
        assert box is not None
        assert box.home.stat("turnovers") == 1.0
        assert box.away.stat("turnovers") == 0.0
        assert "total_yards" in box.display_parsed
        assert "turnovers" in box.display_parsed

    def test_made_attempts_pair_becomes_two_statistics(self):
        box, _ = parse_box_score(_cfb_payload(), _game(), LEAGUES["cfb"])
        assert box is not None
        assert box.home.stat("pass_completions") == 24.0
        assert box.home.stat("pass_attempts") == 33.0
        assert box.away.stat("pass_completions") == 9.0
        assert box.away.stat("pass_attempts") == 18.0

    def test_renderings_are_never_parsed_as_numbers(self):
        """'6-40' is a penalty summary, not a measurement; it must stay absent."""
        box, _ = parse_box_score(_cfb_payload(), _game(), LEAGUES["cfb"])
        assert box is not None
        assert box.home.stat("total_penalties_yards") is None
        assert "total_penalties_yards" not in box.display_parsed

    def test_strict_value_wins_on_collision(self):
        """A raw number always beats a conflicting rendering."""
        box, _ = parse_box_score(
            _cfb_payload(strict_yards=200), _game(), LEAGUES["cfb"]
        )
        assert box is not None
        assert box.home.stat("total_yards") == 200.0


class TestDrives:
    def test_drives_aggregate_per_side(self):
        drives, gaps = parse_drives(_cfb_payload(), _game(), LEAGUES["cfb"])
        assert drives is not None, [g.reason for g in gaps]
        assert drives.home.drives == 2
        assert drives.home.scoring_drives == 1
        assert drives.home.plays == 15
        assert drives.home.yards == 87.0
        assert drives.away.drives == 1
        assert drives.away.scoring_drives == 1

    def test_drive_for_an_unknown_team_fails_closed(self):
        payload = _cfb_payload()
        payload["drives"]["previous"].append(
            {"team": {"id": "someone-else"}, "offensivePlays": 3, "yards": 9.0,
             "isScore": False}
        )
        drives, gaps = parse_drives(payload, _game(), LEAGUES["cfb"])
        assert drives is None
        assert any(g.field == "drives.identity" for g in gaps)

    def test_non_boolean_isscore_fails_closed(self):
        payload = _cfb_payload()
        payload["drives"]["previous"][0]["isScore"] = 1
        drives, gaps = parse_drives(payload, _game(), LEAGUES["cfb"])
        assert drives is None
        assert any(g.field == "drives.shape" for g in gaps)
