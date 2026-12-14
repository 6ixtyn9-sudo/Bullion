"""Walk-forward football rate features from box scores and drives.

Every feature is computed from a fixture's own box and drives, and every
reduction is walk-forward: a team's prior for week N uses strictly earlier
fixtures only. A missing input propagates as ``None`` — never 0.0 — because a
missing term biases a rate in a KNOWN direction and a biased rate is worse
than no rate.

Pre-registered 2026-12-08, before any run. The gate is a seeded paired
bootstrap on per-fixture discrimination over the same fixtures; that comparator
was retired on 2026-12-08 with the other one-off measurement scripts, so the
pilot is OFF in production (``runner.box_features`` defaults False) until the
gate is rebuilt:

* ``MIN_PRIOR_GAMES = 3`` — below this, priors are ``None`` and the model
  change is inert for that fixture (cold-start behaviour unchanged).
* The model change consumes exactly two priors per side —
  ``points_per_drive`` and ``drives`` — as
  ``margin += (ppd_home - ppd_away) * (drives_home + drives_away) / 2``.
  Dimensionally honest, no fitted constant: a per-drive scoring edge times
  the expected drive count IS an expected-points gap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from bullion.espn import DriveStats, GameBox


@dataclass(frozen=True)
class TeamGameFeatures:
    """One side's rate features for one fixture, plus its opponent's id."""

    game_id: str
    team_id: str
    opponent_team_id: str
    scheduled_utc: str
    side: str  # "home" | "away"
    points: Optional[float]
    yards_per_play: Optional[float]
    plays: Optional[float]
    drives: Optional[float]
    points_per_drive: Optional[float]
    third_down_rate: Optional[float]
    #: Drives per minute of possession. ``None`` unless both inputs exist.
    pace: Optional[float]


def _divide(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def team_game_features(
    game_id: str,
    scheduled_utc: str,
    box: GameBox,
    drives: DriveStats,
    points_home: Optional[float],
    points_away: Optional[float],
) -> Tuple[Optional[TeamGameFeatures], Optional[TeamGameFeatures]]:
    """Both sides' features for one fixture, or ``None`` per side it cannot build.

    ``plays`` is rushing attempts plus pass attempts — the two attempt counts
    the box carries. Yards-per-play divides total yards by that. Points per
    drive divides the final score by drive count. Pace divides drives by
    possession minutes (``possession_seconds`` is ESPN's own team stat).
    """
    features: List[Optional[TeamGameFeatures]] = []
    for side, team_box, drive_stats, points, opponent_id in (
        ("home", box.home, drives.home, points_home, box.away.team_id),
        ("away", box.away, drives.away, points_away, box.home.team_id),
    ):
        rush_att = team_box.stat("rushing_attempts")
        pass_att = team_box.stat("pass_attempts")
        total_yards = team_box.stat("total_yards")
        plays = None
        if rush_att is not None and pass_att is not None:
            plays = rush_att + pass_att
        possession_seconds = team_box.stat("possession_seconds")
        pace = None
        if possession_seconds is not None and possession_seconds > 0:
            pace = _divide(drive_stats.drives, possession_seconds / 60.0)
        features.append(
            TeamGameFeatures(
                game_id=game_id,
                team_id=team_box.team_id,
                opponent_team_id=opponent_id,
                scheduled_utc=scheduled_utc,
                side=side,
                points=points,
                yards_per_play=_divide(total_yards, plays),
                plays=plays,
                drives=float(drive_stats.drives),
                points_per_drive=_divide(points, float(drive_stats.drives)),
                third_down_rate=team_box.stat("third_down_efficiency"),
                pace=pace,
            )
        )
    return features[0], features[1]


def _mean(values: Sequence[float]) -> Optional[float]:
    usable = [value for value in values if value is not None]
    if not usable:
        return None
    return sum(usable) / len(usable)


def walk_forward_priors(
    rows: Sequence[TeamGameFeatures],
    min_prior_games: int = 3,
) -> Dict[Tuple[str, str], Dict[str, Optional[float]]]:
    """Per (game_id, team_id): that team's means over strictly earlier games.

    A row's prior never includes the row itself, never includes a game played
    at the same instant, and is ``None`` for every feature until the team has
    ``min_prior_games`` earlier games with that feature measured. Defensive
    priors are the points-per-drive the OPPONENT produced in those earlier
    games — what the team allowed.
    """
    by_team: Dict[str, List[TeamGameFeatures]] = {}
    for row in sorted(rows, key=lambda row: (row.scheduled_utc, row.team_id)):
        by_team.setdefault(row.team_id, []).append(row)

    out: Dict[Tuple[str, str], Dict[str, Optional[float]]] = {}
    for team_id, games in by_team.items():
        for index, row in enumerate(games):
            prior_games = [
                earlier
                for earlier in games[:index]
                if earlier.scheduled_utc < row.scheduled_utc
            ]
            if len(prior_games) < min_prior_games:
                continue
            offense: Dict[str, Optional[float]] = {
                "yards_per_play": _mean([g.yards_per_play for g in prior_games]),
                "points_per_drive": _mean([g.points_per_drive for g in prior_games]),
                "drives": _mean([g.drives for g in prior_games]),
                "third_down_rate": _mean([g.third_down_rate for g in prior_games]),
                "pace": _mean([g.pace for g in prior_games]),
            }
            opponents: Dict[str, List[Optional[float]]] = {
                "points_per_drive": [],
                "yards_per_play": [],
            }
            for earlier in prior_games:
                opponent_rows = [
                    other
                    for other in rows
                    if other.game_id == earlier.game_id
                    and other.team_id == earlier.opponent_team_id
                ]
                for opponent_row in opponent_rows:
                    opponents["points_per_drive"].append(opponent_row.points_per_drive)
                    opponents["yards_per_play"].append(opponent_row.yards_per_play)
            defense: Dict[str, Optional[float]] = {
                "allowed_points_per_drive": _mean(opponents["points_per_drive"]),
                "allowed_yards_per_play": _mean(opponents["yards_per_play"]),
            }
            out[(row.game_id, row.team_id)] = {"offense": offense, "defense": defense}
    return out


def margin_tilt_inputs(
    priors: Dict[Tuple[str, str], Dict[str, Optional[float]]],
    game_id: str,
    home_team_id: str,
    away_team_id: str,
) -> Optional[Dict[str, Optional[float]]]:
    """The two prior pairs the pre-registered margin tilt consumes, or ``None``.

    ``None`` whenever either side lacks a prior (fewer than ``min_prior_games``
    earlier games) or either side's points-per-drive / drives prior is
    ``None`` — the tilt is then inert for the fixture, exactly as a cold start
    should be.
    """
    home = priors.get((game_id, home_team_id))
    away = priors.get((game_id, away_team_id))
    if not home or not away:
        return None
    bundle: Dict[str, Optional[float]] = {}
    for side, block in (("home", home), ("away", away)):
        offense = block.get("offense") or {}
        for field in ("points_per_drive", "drives"):
            value = offense.get(field)
            if value is None:
                return None
            bundle[f"{side}_{field}"] = value
    return bundle
