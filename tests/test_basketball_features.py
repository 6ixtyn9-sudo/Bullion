"""The ncaa_m box-feature chain, tested offline against SYNTHETIC payloads.

Everything here is built in-memory: the box payloads are the exact shape
``Store.box_for_game`` returns (``_box_payload``), and the Store tests run on
``:memory:`` sqlite. No recorded ESPN payload is required, so none of these
tests can die on a missing fixture file.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bullion.basketball_features import (  # noqa: E402
    MIN_PRIOR_GAMES,
    TeamGameFeatures,
    game_features_from_payload,
    margin_tilt_inputs,
    walk_forward_priors,
)
from bullion.engines import Result  # noqa: E402
from bullion.engines.basketball import BPI_SOURCE, forecast  # noqa: E402
from bullion.espn import GameBox, TeamBox  # noqa: E402
from bullion.models import (  # noqa: E402
    ActualResult,
    BookQuote,
    Game,
    LEAGUES,
    Status,
)
from bullion.runner import _basketball_box_tilt  # noqa: E402
from bullion.store import Store  # noqa: E402


def _payload(
    *,
    possessions=66.0,
    home_rating=110.0,
    away_rating=100.0,
    home_team_id="10",
    away_team_id="20",
):
    """The exact dict ``games.box_json`` stores (``_box_payload`` shape)."""
    payload = {
        "game_id": "900",
        "possessions": possessions,
        "missing": [],
        "home": {"team_id": home_team_id, "stats": {"field_goals_made": 25.0}},
        "away": {"team_id": away_team_id, "stats": {"field_goals_made": 22.0}},
    }
    if home_rating is not None:
        payload["home_offensive_rating"] = home_rating
    if away_rating is not None:
        payload["away_offensive_rating"] = away_rating
    return payload


class TestFeatureLayer:
    def test_both_sides_built_with_opponent_linkage(self):
        home, away = game_features_from_payload(
            "900", "2026-12-05T19:00:00Z", _payload(),
            home_team_id="10", away_team_id="20",
        )
        assert home.team_id == "10" and home.side == "home"
        assert home.opponent_team_id == "20"
        assert away.team_id == "20" and away.side == "away"
        assert away.opponent_team_id == "10"
        assert home.possessions == 66.0 and away.possessions == 66.0
        assert home.points_per_100_possessions == 110.0
        assert away.points_per_100_possessions == 100.0

    def test_absent_payload_yields_none_both_sides(self):
        assert game_features_from_payload(
            "900", "2026-12-05T19:00:00Z", None,
            home_team_id="10", away_team_id="20",
        ) == (None, None)

    def test_missing_shared_possessions_kills_both_sides(self):
        payload = _payload()
        del payload["possessions"]
        assert game_features_from_payload(
            "900", "2026-12-05T19:00:00Z", payload,
            home_team_id="10", away_team_id="20",
        ) == (None, None)

    def test_zero_possessions_kills_both_sides(self):
        assert game_features_from_payload(
            "900", "2026-12-05T19:00:00Z", _payload(possessions=0.0),
            home_team_id="10", away_team_id="20",
        ) == (None, None)

    def test_missing_side_rating_kills_only_that_feature(self):
        payload = _payload(away_rating=None)
        home, away = game_features_from_payload(
            "900", "2026-12-05T19:00:00Z", payload,
            home_team_id="10", away_team_id="20",
        )
        assert home is not None and home.points_per_100_possessions == 110.0
        # The away row still exists (its possessions prior can use it), but its
        # rating feature is None — never zero.
        assert away is not None
        assert away.possessions == 66.0
        assert away.points_per_100_possessions is None

    def test_non_numeric_inputs_are_none_never_zero(self):
        for bad in ("66", True, [66.0]):
            payload = _payload(possessions=bad)
            assert game_features_from_payload(
                "900", "2026-12-05T19:00:00Z", payload,
                home_team_id="10", away_team_id="20",
            ) == (None, None)
        home, _ = game_features_from_payload(
            "900", "2026-12-05T19:00:00Z", _payload(home_rating="110"),
            home_team_id="10", away_team_id="20",
        )
        assert home is not None
        assert home.points_per_100_possessions is None

    def test_team_identity_mismatch_refuses_the_box(self):
        assert game_features_from_payload(
            "900", "2026-12-05T19:00:00Z", _payload(home_team_id="99"),
            home_team_id="10", away_team_id="20",
        ) == (None, None)


def _row(game_id, team_id, opponent, scheduled, possessions, rating):
    return TeamGameFeatures(
        game_id=game_id, team_id=team_id, opponent_team_id=opponent,
        scheduled_utc=scheduled, side="home",
        possessions=possessions, points_per_100_possessions=rating,
    )


class TestWalkForward:
    FIXTURE_INSTANT = "2026-12-05T19:00:00Z"

    def _rows(self):
        rows = [
            _row(f"p{week}", "10", f"opp-{week}",
                 f"2026-11-{28 - week * 2:02d}T19:00:00Z", 66.0 + week, 110.0 + week)
            for week in (3, 2, 1)
        ]
        rows.append(_row("900", "10", "20", self.FIXTURE_INSTANT, None, None))
        return rows

    def test_min_prior_games_constant_is_the_pre_registered_three(self):
        assert MIN_PRIOR_GAMES == 3

    def test_prior_uses_strictly_earlier_games_only(self):
        priors = walk_forward_priors(self._rows())
        bundle = priors.get(("900", "10"))
        assert bundle is not None
        # Exactly the three earlier games: ratings 111+112+113, possessions
        # 67+68+69. The fixture's own (None) row never enters its own prior.
        assert bundle["offense"]["points_per_100_possessions"] == pytest.approx(112.0)
        assert bundle["offense"]["possessions"] == pytest.approx(68.0)

    def test_cold_team_has_no_prior(self):
        rows = self._rows()[:1]  # one earlier game: below MIN_PRIOR_GAMES
        rows.append(_row("900", "10", "20", self.FIXTURE_INSTANT, None, None))
        assert ("900", "10") not in walk_forward_priors(rows)

    def test_same_instant_games_never_leak_into_the_prior(self):
        rows = self._rows()
        twin = _row("twin", "10", "opp-twin", self.FIXTURE_INSTANT, 66.0, 500.0)
        priors = walk_forward_priors(rows + [twin])
        assert priors[("900", "10")]["offense"]["points_per_100_possessions"] == pytest.approx(112.0)

    def test_prior_game_without_a_feature_is_skipped_for_that_feature(self):
        rows = [
            _row("p1", "10", "o1", "2026-11-26T19:00:00Z", 66.0, 110.0),
            _row("p2", "10", "o2", "2026-11-28T19:00:00Z", 68.0, None),
            _row("p3", "10", "o3", "2026-11-30T19:00:00Z", 70.0, 114.0),
            _row("900", "10", "20", self.FIXTURE_INSTANT, None, None),
        ]
        bundle = walk_forward_priors(rows)[("900", "10")]
        assert bundle["offense"]["possessions"] == pytest.approx((66.0 + 68.0 + 70.0) / 3.0)
        assert bundle["offense"]["points_per_100_possessions"] == pytest.approx((110.0 + 114.0) / 2.0)

    def test_tilt_inputs_bridge(self):
        priors = walk_forward_priors(self._rows())
        inputs = margin_tilt_inputs(priors, "900", "10", "20")
        # The away side is cold: the bridge refuses the tilt.
        assert inputs is None
        priors[("900", "20")] = {
            "offense": {"points_per_100_possessions": 100.0, "possessions": 64.0},
        }
        assert margin_tilt_inputs(priors, "900", "10", "20") == {
            "home_points_per_100_possessions": 112.0,
            "home_possessions": 68.0,
            "away_points_per_100_possessions": 100.0,
            "away_possessions": 64.0,
        }


class TestEngineSeam:
    TILT = {
        "home_points_per_100_possessions": 110.0,
        "away_points_per_100_possessions": 100.0,
        "home_possessions": 66.0,
        "away_possessions": 64.0,
    }
    TILT_POINTS = ((110.0 - 100.0) / 100.0) * ((66.0 + 64.0) / 2.0)  # 6.5

    def _game(self, league="ncaa_m"):
        return Game(
            game_id="900", league=league, season="2026",
            home_team_id="10", away_team_id="20",
            home_name="Home Club", away_name="Away Club",
            scheduled_utc="2026-12-05T19:00:00Z",
        )

    def _results(self):
        # Each team needs two appearances for the rating fit to rate them.
        return [
            Result(home_id="10", away_id="20", home_score=78, away_score=70,
                   day="2026-12-05", scheduled_utc="2026-12-05T19:00:00Z"),
            Result(home_id="10", away_id="30", home_score=80, away_score=72,
                   day="2026-11-28", scheduled_utc="2026-11-28T19:00:00Z"),
            Result(home_id="40", away_id="20", home_score=66, away_score=74,
                   day="2026-11-28", scheduled_utc="2026-11-28T19:00:00Z"),
        ]

    def _forecast(self, league="ncaa_m", box_features=None, surface=None, spread=False):
        game = self._game(league)
        quote = BookQuote(
            game_id="900", book="DraftKings",
            market="spread" if spread else "moneyline",
            observed_utc="2026-12-05T15:00:00Z",
            side_prices={"home": 1.92, "away": 1.92},
            line=-4.5 if spread else None,
            provider="espn", pre_match=True, main_line=True if spread else None,
        )
        kwargs = {
            "game": game,
            "quotes": [quote],
            "results": self._results(),
            "reference_day": "2026-12-05",
            "box_features": box_features,
        }
        if surface is not None:
            kwargs["surface"] = surface
        return forecast(**kwargs)

    def test_no_box_features_is_the_untouched_path(self):
        without = self._forecast()
        explicit = self._forecast(box_features={})
        assert without and explicit
        assert [f.raw_probability for f in without] == [f.raw_probability for f in explicit]

    def test_ncaa_m_tilt_moves_expected_margin_by_the_pre_registered_formula(self):
        without = self._forecast()
        with_tilt = self._forecast(box_features=self.TILT)
        ml_without = next(f for f in without if f.market == "moneyline" and f.selection == "home")
        ml_with = next(f for f in with_tilt if f.market == "moneyline" and f.selection == "home")
        assert ml_with.expected_margin == pytest.approx(
            ml_without.expected_margin + self.TILT_POINTS, abs=1e-3
        )
        assert ml_with.raw_probability > ml_without.raw_probability

    def test_cold_priors_leave_the_fixture_inert(self):
        cold = dict(self.TILT, home_possessions=None)
        without = self._forecast()
        with_cold = self._forecast(box_features=cold)
        assert [f.raw_probability for f in with_cold] == [f.raw_probability for f in without]

    def test_tilt_is_inert_for_non_ncaa_m_leagues(self):
        without = self._forecast(league="nba")
        with_tilt = self._forecast(league="nba", box_features=self.TILT)
        assert without and with_tilt
        assert [(f.market, f.raw_probability) for f in with_tilt] == [
            (f.market, f.raw_probability) for f in without
        ]

    def test_tilt_is_inert_on_the_bpi_surface_even_for_ncaa_m(self):
        from bullion.espn import PredictorEvidence
        predictor = PredictorEvidence(
            prob_home=0.62, expected_home=76.0, expected_away=71.0, stats_side="away",
        )
        without = self._forecast(surface=BPI_SOURCE, spread=True)
        with_tilt = self._forecast(surface=BPI_SOURCE, box_features=self.TILT, spread=True)
        assert [(f.market, f.raw_probability) for f in with_tilt] == [
            (f.market, f.raw_probability) for f in without
        ]
        del predictor  # built only to prove the BPI call itself is constructible

    def test_ncaa_m_spread_moves_by_the_anchored_share_of_the_tilt(self):
        line = -4.5
        without = self._forecast(spread=True)
        with_tilt = self._forecast(spread=True, box_features=self.TILT)
        spread_without = next(f for f in without if f.market == "spread" and f.selection == "home")
        spread_with = next(f for f in with_tilt if f.market == "spread" and f.selection == "home")
        ml_with = next(f for f in with_tilt if f.market == "moneyline" and f.selection == "home")
        assert spread_with.raw_probability != spread_without.raw_probability
        # The anchored mean is 0.20 x tilted model + 0.80 x market margin, and
        # the spread forecast discloses that mean as its expected_margin.
        assert spread_with.expected_margin == pytest.approx(
            0.20 * ml_with.expected_margin + 0.80 * (-line), abs=1e-3
        )

    def test_alternate_line_ladder_stays_monotonic_under_the_tilt(self):
        game = self._game()
        quotes = [
            BookQuote(game_id="900", book="DraftKings", market="spread",
                      observed_utc="2026-12-05T15:00:00Z",
                      side_prices={"home": 1.92, "away": 1.92}, line=line,
                      provider="espn", pre_match=True, main_line=line == -4.5)
            for line in (-6.5, -4.5, -2.5)
        ]
        forecasts = forecast(game, quotes, results=self._results(),
                             reference_day="2026-12-05", box_features=self.TILT)
        home = [f for f in forecasts if f.market == "spread" and f.selection == "home"]
        by_line = {f.line: f.raw_probability for f in home}
        assert by_line[-6.5] < by_line[-4.5] < by_line[-2.5]


class TestRunnerTiltBuilder:
    def _game_box(self, game_id, home_id, away_id, possessions, home_rating, away_rating,
                  scheduled="2026-11-28T19:00:00Z", final=True):
        game = Game(
            game_id=game_id, league="ncaa_m", season="2026",
            home_team_id=home_id, away_team_id=away_id,
            home_name="Home", away_name="Away", scheduled_utc=scheduled,
            status=Status.FINAL if final else Status.SCHEDULED,
        )
        if final:
            game.actual = ActualResult(home_score=78.0, away_score=70.0)
        box = GameBox(
            game_id=game_id,
            home=TeamBox(home_id, "home", {"field_goals_made": 25.0}),
            away=TeamBox(away_id, "away", {"field_goals_made": 22.0}),
            possessions=possessions,
            home_offensive_rating=home_rating,
            away_offensive_rating=away_rating,
        )
        return game, box

    def _store(self):
        store = Store(":memory:")
        # Three boxed priors for team 10 (ratings 110, 111, 112).
        for week, (poss, rating) in enumerate(((66.0, 110.0), (68.0, 111.0), (70.0, 112.0))):
            game, box = self._game_box(f"p{week}", "10", f"opp-{week}", poss, rating, 100.0)
            store.upsert_game(game, box=box)
        # A prior for team 20 that tips AFTER the availability cutoff but
        # BEFORE the fixture: it must be excluded by the availability rule.
        late, box_late = self._game_box(
            "late", "30", "20", 64.0, 90.0, 99.0,
            scheduled="2026-12-05T14:00:00Z",
        )
        store.upsert_game(late, box=box_late)
        # A prior game with NO box: contributes nothing to any prior.
        unboxed, _ = self._game_box("unboxed", "10", "40", None, None, None,
                                    scheduled="2026-11-25T19:00:00Z")
        store.upsert_game(unboxed)
        # A boxed prior whose team ids do not match its game row: refused.
        game, box = self._game_box("mismatch", "10", "50", 66.0, 115.0, 100.0,
                                   scheduled="2026-11-24T19:00:00Z")
        store.upsert_game(game, box=box)
        store.conn.execute(
            "UPDATE games SET home_team_id='99' WHERE game_id='mismatch'"
        )
        store.conn.commit()
        return store

    FIXTURE = Game(
        game_id="900", league="ncaa_m", season="2026",
        home_team_id="10", away_team_id="20",
        home_name="Home", away_name="Away",
        scheduled_utc="2026-12-05T19:00:00Z",
    )

    def test_one_warm_side_is_not_enough(self):
        # Team 10 has three usable boxed priors, team 20 has none: the bridge
        # refuses the tilt for the fixture.
        with self._store() as store:
            tilt = _basketball_box_tilt(
                store, LEAGUES["ncaa_m"], self.FIXTURE, "2026-12-05T15:15:00Z"
            )
        assert tilt is None

    def test_warm_both_sides_produce_the_full_bundle(self):
        with self._store() as store:
            for week, (poss, rating) in enumerate(((63.0, 100.0), (65.0, 101.0), (67.0, 102.0))):
                game, box = self._game_box(
                    f"q{week}", f"opp2-{week}", "20", poss, 95.0, rating,
                    scheduled=f"2026-11-{20 + week:02d}T19:00:00Z",
                )
                store.upsert_game(game, box=box)
            tilt = _basketball_box_tilt(
                store, LEAGUES["ncaa_m"], self.FIXTURE, "2026-12-05T15:15:00Z"
            )
        assert tilt == {
            "home_points_per_100_possessions": pytest.approx(111.0),
            "home_possessions": pytest.approx(68.0),
            "away_points_per_100_possessions": pytest.approx(101.0),
            "away_possessions": pytest.approx(65.0),
        }

    def test_result_availability_delay_excludes_late_finals(self):
        # A final that tips AFTER the availability cutoff must not enter the
        # prior even though it is strictly earlier than the fixture. The
        # cutoff is the instant results became readable: a larger cutoff makes
        # MORE games available (scheduled_utc <= available_utc).
        with self._store() as store:
            priors = store.team_finals(
                "ncaa_m", "20",
                before_utc="2026-12-05T19:00:00Z",
                available_utc="2026-12-05T13:00:00Z",
            )
            assert [g.game_id for g in priors] == []
            priors = store.team_finals(
                "ncaa_m", "20",
                before_utc="2026-12-05T19:00:00Z",
                available_utc="2026-12-05T15:00:00Z",
            )
            assert [g.game_id for g in priors] == ["late"]
