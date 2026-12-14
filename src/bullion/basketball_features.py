"""Walk-forward basketball pace features from stored box scores.

Every feature is computed from a fixture's own stored box payload
(``games.box_json`` as :meth:`~bullion.store.Store.box_for_game` returns it),
and every reduction is walk-forward: a team's prior for a fixture at instant T
uses strictly earlier fixtures only. A missing input propagates as ``None`` —
never 0.0 — because a truncated possession estimate biases pace in a KNOWN
direction and a biased pace is worse than no pace.

Pre-registered 2026-12-08, before any run. The gate that decides whether the
feature survives is a seeded paired bootstrap over the same fixtures — the
delta in per-fixture discrimination, with its interval stated before the run.
That comparator was retired on 2026-12-08 with the other one-off measurement
scripts, so the pilot is OFF in production (``runner.box_features`` defaults
False) and must not be switched on until the gate is rebuilt from committed
receipts:

* ``MIN_PRIOR_GAMES = 3`` — below this, priors are ``None`` and the model
  change is inert for that fixture (cold-start behaviour unchanged). A prior
  game with no stored box, or with a box whose required derived numbers are
  absent, contributes no row at all: the count is of USABLE prior games.
* The model change consumes exactly two priors per side —
  ``points_per_100_possessions`` (the box parser's offensive rating: 100 x
  points / estimated possessions) and ``possessions`` — as

      margin += ((pp100_home - pp100_away) / 100.0)
                * (possessions_home + possessions_away) / 2.0

  Dimensionally honest, no fitted constant: a per-possession scoring edge (in
  points) times the expected possession count IS an expected-points gap. This
  is the same shape the cfb tilt pre-registered (per-drive scoring edge times
  expected drives), and the /100 is a unit conversion, not a weight.
* Cut-off rule, exactly as the cfb reducer states it: a team's prior for a
  fixture at instant T is the mean of that team's earlier games with
  ``scheduled_utc`` strictly less than T. A game at the same instant never
  leaks into the prior. For the prior POPULATION the runner applies the same
  result-availability rule the ratings fit applies (``scheduled_utc`` at or
  before ``as_of`` minus ``RESULT_AVAILABLE_AFTER_HOURS``), so a box-feature
  prior never knows a result the fit could not have known.
* Defensive adjustment is deliberately NOT consumed in this pilot. The stored
  payload carries only each side's own offensive rating; an opponent-adjusted
  rating would need a second reduction whose weight is another choice made
  before evidence exists. The tilt therefore prices the offensive gap only,
  exactly as the cfb tilt does.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

MIN_PRIOR_GAMES = 3


@dataclass(frozen=True)
class TeamGameFeatures:
    """One side's pace features for one fixture, plus its opponent's id."""

    game_id: str
    team_id: str
    opponent_team_id: str
    scheduled_utc: str
    side: str  # "home" | "away"
    #: Estimated possessions for the whole fixture (the box parser's shared
    #: estimate). ``None`` when the payload could not support it.
    possessions: Optional[float]
    #: That side's offensive rating: 100 x points / possessions. ``None`` when
    #: the payload could not support it.
    points_per_100_possessions: Optional[float]


def _number(value: Any) -> Optional[float]:
    """A finite number, or ``None`` — booleans and strings are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


def game_features_from_payload(
    game_id: str,
    scheduled_utc: str,
    payload: Optional[Dict[str, Any]],
    *,
    home_team_id: str,
    away_team_id: str,
) -> Tuple[Optional[TeamGameFeatures], Optional[TeamGameFeatures]]:
    """Both sides' pace features from one stored box payload, or ``None`` each.

    The payload is the JSON ``games.box_json`` stores: ``possessions``,
    ``home_offensive_rating`` / ``away_offensive_rating``, and per-side
    ``team_id`` blocks. A payload whose team ids do not match the fixture's two
    team ids is refused outright — a box attached to the wrong game is not a
    smaller version of the truth. A side is ``None`` whenever its own rating is
    absent, and both sides are ``None`` when the shared possessions estimate is
    absent: the tilt consumes the pair, so half a feature is no feature.
    """
    if not isinstance(payload, dict):
        return None, None
    possessions = _number(payload.get("possessions"))
    if possessions is None or possessions <= 0.0:
        return None, None
    home_block = payload.get("home") if isinstance(payload.get("home"), dict) else {}
    away_block = payload.get("away") if isinstance(payload.get("away"), dict) else {}
    if (
        str(home_block.get("team_id") or "") != str(home_team_id)
        or str(away_block.get("team_id") or "") != str(away_team_id)
    ):
        return None, None
    home_rating = _number(payload.get("home_offensive_rating"))
    away_rating = _number(payload.get("away_offensive_rating"))
    out: List[Optional[TeamGameFeatures]] = []
    for side, block, rating, opponent_id in (
        ("home", home_block, home_rating, str(away_team_id)),
        ("away", away_block, away_rating, str(home_team_id)),
    ):
        out.append(
            TeamGameFeatures(
                game_id=game_id,
                team_id=str(block.get("team_id") or ""),
                opponent_team_id=opponent_id,
                scheduled_utc=scheduled_utc,
                side=side,
                possessions=possessions,
                points_per_100_possessions=rating,
            )
        )
    return out[0], out[1]


def _mean(values: Sequence[Optional[float]]) -> Optional[float]:
    usable = [value for value in values if value is not None]
    if not usable:
        return None
    return sum(usable) / len(usable)


def walk_forward_priors(
    rows: Sequence[TeamGameFeatures],
    min_prior_games: int = MIN_PRIOR_GAMES,
) -> Dict[Tuple[str, str], Dict[str, Optional[float]]]:
    """Per (game_id, team_id): that team's means over strictly earlier games.

    A row's prior never includes the row itself and never includes a game at
    the same instant; it is ``None`` for a feature until the team has
    ``min_prior_games`` earlier games carrying that feature measured.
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
                "points_per_100_possessions": _mean(
                    [g.points_per_100_possessions for g in prior_games]
                ),
                "possessions": _mean([g.possessions for g in prior_games]),
            }
            out[(row.game_id, row.team_id)] = {"offense": offense}
    return out


def margin_tilt_inputs(
    priors: Dict[Tuple[str, str], Dict[str, Optional[float]]],
    game_id: str,
    home_team_id: str,
    away_team_id: str,
) -> Optional[Dict[str, Optional[float]]]:
    """The two prior pairs the pre-registered margin tilt consumes, or ``None``.

    ``None`` whenever either side lacks a prior (fewer than ``min_prior_games``
    earlier games with a stored box) or either side's rating / possessions
    prior is ``None`` — the tilt is then inert for the fixture, exactly as a
    cold start should be.
    """
    home = priors.get((game_id, home_team_id))
    away = priors.get((game_id, away_team_id))
    if not home or not away:
        return None
    bundle: Dict[str, Optional[float]] = {}
    for side, block in (("home", home), ("away", away)):
        offense = block.get("offense") or {}
        for field in ("points_per_100_possessions", "possessions"):
            value = offense.get(field)
            if value is None:
                return None
            bundle[f"{side}_{field}"] = value
    return bundle
