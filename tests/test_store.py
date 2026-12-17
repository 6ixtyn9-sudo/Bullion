"""Warehouse schema durability: cached-database migration and forecast restore."""

from __future__ import annotations

import sqlite3

from bullion.models import ActualResult, Game, Status
from bullion.store import Store

DAY = "2026-11-28"


def _legacy_predictor_table(path) -> None:
    """A database created before ``predicted_margin`` existed."""
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE predictor_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL,
            league TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            observed_utc TEXT NOT NULL,
            prob_home REAL NOT NULL,
            expected_home REAL,
            expected_away REAL,
            UNIQUE (game_id, provider, observed_utc)
        )
        """
    )
    conn.commit()
    conn.close()


def test_a_cached_database_gains_new_predictor_columns_on_open(tmp_path):
    path = tmp_path / "cached.sqlite"
    _legacy_predictor_table(path)

    with Store(path) as store:
        columns = {
            row["name"]
            for row in store.conn.execute("PRAGMA table_info(predictor_snapshots)").fetchall()
        }
        assert "predicted_margin" in columns
        store.record_predictor(
            game_id="401",
            league="nfl",
            provider="espn",
            model="espn_fpi",
            observed_utc="2026-11-28T12:00:00Z",
            prob_home=0.62,
            expected_home=None,
            expected_away=None,
            predicted_margin=-3.5,
        )
        stored = store.conn.execute(
            "SELECT predicted_margin FROM predictor_snapshots"
        ).fetchone()
        assert stored["predicted_margin"] == -3.5

    # Re-opening an already-migrated warehouse must be a no-op, not an error.
    with Store(path) as store:
        assert store.counts()["predictor_snapshots"] == 1


def _final_game(game_id: str = "401") -> Game:
    return Game(
        game_id=game_id,
        league="nhl",
        season="2026",
        home_team_id="10",
        away_team_id="20",
        home_name="Home Club",
        away_name="Away Club",
        scheduled_utc=f"{DAY}T18:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=3, away_score=1),
    )


def _frozen_row(game_id: str = "401") -> dict:
    return {
        "forecast_id": "fid-restored",
        "game_id": game_id,
        "league": "nhl",
        "market": "moneyline",
        "period": "full_game",
        "source": "nhl_poisson",
        "selection": "home",
        "line": None,
        "raw_probability": 0.62,
        "push_probability": 0.0,
        "observed_day": DAY,
        "created_utc": f"{DAY}T15:00:00Z",
    }


def test_restoring_frozen_forecasts_is_idempotent_and_feeds_calibration(tmp_path):
    with Store(tmp_path / "db.sqlite") as store:
        store.upsert_game(_final_game())
        row = _frozen_row()

        assert store.restore_forecasts([row]) == 1
        assert store.restore_forecasts([row]) == 0, "re-running a restore must not duplicate"
        assert store.counts()["forecast_snapshots"] == 1

        observations = store.calibration_observations("nhl", "2026-11-30T00:00:00Z")
        assert len(observations) == 1
        assert observations[0]["raw_probability"] == 0.62
        assert observations[0]["observed_day"] == DAY


# ---------------------------------------------------------------------------
# Superseded basketball seed rows (the pre-F4 arithmetic cleanup)
# ---------------------------------------------------------------------------


def _seed_row(forecast_id: str, game_id: str, league: str, source: str) -> dict:
    return {
        "forecast_id": forecast_id,
        "game_id": game_id,
        "league": league,
        "market": "moneyline",
        "period": "full_game",
        "source": source,
        "selection": "home",
        "line": None,
        "raw_probability": 0.62,
        "push_probability": 0.0,
        "observed_day": DAY,
        "created_utc": f"{DAY}T15:00:00Z",
    }


def _forecast_ids(store: Store) -> set[str]:
    return {
        row["forecast_id"]
        for row in store.conn.execute("SELECT forecast_id FROM forecast_snapshots")
    }


def test_pre_f4_basketball_seed_rows_are_retired_once_and_live_rows_survive(tmp_path):
    """Both kept generations go, one open only, and nothing else is touched."""
    path = tmp_path / "db.sqlite"
    with Store(path) as store:
        # Pre-F4 arithmetic, seeded under the plain tag.
        store.restore_forecasts(
            [_seed_row("fid-old", "g-old", "nba", "empirical_score")],
            provenance="walk_forward_seed",
        )
        # The briefly-suffixed generation: the marker the guard looks for.
        store.restore_forecasts(
            [_seed_row("fid-legacy", "g-legacy", "nba", "empirical_score_v2")],
            provenance="walk_forward_seed",
        )
        # A live pre-tip snapshot in the same lane, on the same tag.
        store.restore_forecasts(
            [_seed_row("fid-live", "g-live", "nba", "empirical_score")], provenance="live"
        )
        # Another sport's seed rows are not this migration's business.
        store.restore_forecasts(
            [_seed_row("fid-cfb", "g-cfb", "cfb", "empirical_score")],
            provenance="walk_forward_seed",
        )
        assert store.counts()["forecast_snapshots"] == 4

    with Store(path) as store:  # opening the warehouse is what runs the migration
        assert _forecast_ids(store) == {"fid-live", "fid-cfb"}
        # The wager identity is free again, so the ~7s replay can actually land;
        # a relabel alone would have collided on the primary key here.
        assert (
            store.restore_forecasts(
                [_seed_row("fid-old", "g-old", "nba", "empirical_score")],
                provenance="walk_forward_seed",
            )
            == 1
        )
        # No suffixed seed row is left, so the guard can never re-fire.
        assert store._drop_superseded_seed_rows() == 0
        assert _forecast_ids(store) == {"fid-live", "fid-cfb", "fid-old"}

    with Store(path) as store:  # and a second open is a plain no-op
        assert store.counts()["forecast_snapshots"] == 3


def test_the_cleanup_needs_the_marker_and_never_guesses_from_age(tmp_path):
    """A warehouse that never saw the suffixed tag keeps its history."""
    path = tmp_path / "db.sqlite"
    with Store(path) as store:
        store.restore_forecasts(
            [_seed_row("fid-keep", "g-keep", "ncaa_m", "empirical_score")],
            provenance="walk_forward_seed",
        )
    with Store(path) as store:
        assert _forecast_ids(store) == {"fid-keep"}
        assert store._drop_superseded_seed_rows() == 0
        assert store.counts()["forecast_snapshots"] == 1


def test_pre_tip_side_prices_picks_one_snapshot_per_market_and_line(tmp_path):
    """The paired book Brier needs ONE book's full quote, not a mix.

    The newest pre-tip snapshot per ``(game, market, line)`` wins, ties break on
    the alphabetically first book, and a snapshot with a single usable side is
    unusable for devigging, so it is dropped rather than half-answered.
    """
    from bullion.models import BookQuote

    store = Store(tmp_path / "bullion.db")
    base = dict(game_id="g1", book="DraftKings", observed_utc="2026-11-27T12:00:00Z", pre_match=True)
    store.record_quotes(
        [
            BookQuote(market="moneyline", side_prices={"home": 1.80, "away": 2.10}, **base),
            # Newer, and therefore the one that pairs with the settled row.
            BookQuote(
                market="moneyline",
                observed_utc="2026-11-27T18:00:00Z",
                side_prices={"home": 1.91, "away": 1.99},
                **{k: v for k, v in base.items() if k != "observed_utc"},
            ),
        ],
        league="nhl",
    )
    store.record_quotes(
        [
            BookQuote(
                market="total",
                line=5.5,
                observed_utc="2026-11-27T18:00:00Z",
                side_prices={"over": 1.95, "under": 1.95},
                **{k: v for k, v in base.items() if k != "observed_utc"},
            ),
            # One usable side: missing evidence, never a 0% chance.
            BookQuote(
                market="spread",
                line=-1.5,
                observed_utc="2026-11-27T18:00:00Z",
                side_prices={"home": 1.91, "away": 1.0},
                **{k: v for k, v in base.items() if k != "observed_utc"},
            ),
        ],
        league="nhl",
    )

    prices = store.pre_tip_side_prices("nhl")
    assert prices[("g1", "moneyline", None)] == {"home": 1.91, "away": 1.99}
    assert prices[("g1", "total", 5.5)] == {"over": 1.95, "under": 1.95}
    assert ("g1", "spread", -1.5) not in prices
    store.close()


def test_pre_tip_side_prices_ignores_quotes_observed_after_the_tip(tmp_path):
    """A settled fixture's paired book probability must be frozen at its tip.

    A payload fetched after the tip can still advertise ``pre_match=1`` (stale
    scoreboard state, suspended market), and because the query used to take the
    newest pre-tip snapshot per fixture, every later fetch rewrote the pairing
    for an ALREADY SETTLED game. That moved the same segment's ``book_brier``
    between runs on unchanged results — observed in production as
    0.3201 -> 0.2620 on nba moneyline with ten extra games — so the benchmark
    could not gate anything. The tip bound fixes both the contamination and the
    drift: no row observed at/after ``scheduled_utc`` may pair.
    """
    from bullion.models import BookQuote

    store = Store(tmp_path / "bullion.db")
    store.upsert_game(
        Game(
            game_id="g1",
            league="nhl",
            season="2026",
            home_team_id="H",
            away_team_id="A",
            home_name="Home",
            away_name="Away",
            scheduled_utc="2026-11-27T18:00:00Z",
            status=Status.SCHEDULED,
        )
    )
    base = dict(
        game_id="g1", book="DraftKings", market="moneyline", pre_match=True
    )
    store.record_quotes(
        [
            BookQuote(
                side_prices={"home": 1.80, "away": 2.10},
                observed_utc="2026-11-27T12:00:00Z",
                **base,
            ),
            BookQuote(
                side_prices={"home": 1.91, "away": 1.99},
                observed_utc="2026-11-27T17:00:00Z",
                **base,
            ),
        ],
        league="nhl",
    )
    opening = store.pre_tip_side_prices("nhl")
    # Newest PRE-TIP snapshot, not the opening one.
    assert opening[("g1", "moneyline", None)] == {"home": 1.91, "away": 1.99}

    store.record_quotes(
        [
            # In play, flagged pre_match by a stale payload. Must never pair.
            BookQuote(
                side_prices={"home": 1.01, "away": 26.0},
                observed_utc="2026-11-27T19:30:00Z",
                **base,
            ),
            # Exactly at the tip: also excluded, the model never saw it pre-game.
            BookQuote(
                side_prices={"home": 1.05, "away": 12.0},
                observed_utc="2026-11-27T18:00:00Z",
                **base,
            ),
        ],
        league="nhl",
    )
    after = store.pre_tip_side_prices("nhl")
    assert after == opening, "the settled pairing moved when post-tip rows arrived"
    store.close()


def test_pre_tip_side_prices_keeps_working_without_a_game_row(tmp_path):
    """No ``games`` record means no tip time to bound: keep the old evidence."""
    from bullion.models import BookQuote

    store = Store(tmp_path / "bullion.db")
    store.record_quotes(
        [
            BookQuote(
                game_id="orphan",
                book="DraftKings",
                market="moneyline",
                observed_utc="2026-11-27T12:00:00Z",
                side_prices={"home": 1.80, "away": 2.10},
                pre_match=True,
            )
        ],
        league="nhl",
    )
    assert store.pre_tip_side_prices("nhl")[("orphan", "moneyline", None)] == {
        "home": 1.80,
        "away": 2.10,
    }
    store.close()


def test_book_snapshot_census_is_empty_and_harmless_on_a_fresh_store(tmp_path):
    """Instrumentation must answer on an empty store, not raise.

    The census runs inside the daily job; a store with no quotes at all is the
    normal state of a cold cache, so it has to report nothing rather than cost
    the run its lanes.
    """
    store = Store(tmp_path / "bullion.db")
    assert store.book_snapshot_census() == []
    assert store.book_snapshot_census("nhl") == []
    store.close()


def test_book_snapshot_census_counts_post_tip_snapshots(tmp_path):
    """``post_tip`` is the number the frozen pre-tip rule now rejects.

    Without it there is no way to tell "the quote store is young" from "the
    join drops rows", and the count of pre_match snapshots observed at or after
    kickoff is the only direct evidence that the contamination existed.
    """
    from bullion.models import BookQuote

    store = Store(tmp_path / "bullion.db")
    store.upsert_game(
        Game(
            game_id="g1",
            league="nhl",
            season="2026",
            home_team_id="H",
            away_team_id="A",
            home_name="Home",
            away_name="Away",
            scheduled_utc="2026-11-27T18:00:00Z",
            status=Status.SCHEDULED,
        )
    )
    base = dict(game_id="g1", book="DraftKings", market="moneyline", pre_match=True)
    store.record_quotes(
        [
            BookQuote(
                side_prices={"home": 1.91, "away": 1.99},
                observed_utc="2026-11-27T17:00:00Z",
                **base,
            ),
            # In play but flagged pre_match: exactly the row the tip bound rejects.
            BookQuote(
                side_prices={"home": 1.01, "away": 26.0},
                observed_utc="2026-11-27T19:30:00Z",
                **base,
            ),
        ],
        league="nhl",
    )
    # A quote for a fixture the games table has never seen: counted, not judged.
    store.record_quotes(
        [
            BookQuote(
                game_id="orphan",
                book="DraftKings",
                market="moneyline",
                observed_utc="2026-11-27T12:00:00Z",
                side_prices={"home": 1.80, "away": 2.10},
                pre_match=True,
            )
        ],
        league="nhl",
    )

    (row,) = store.book_snapshot_census("nhl")
    assert row["league"] == "nhl"
    assert row["snapshots"] == 3
    assert row["games_with_quotes"] == 2  # g1 and the orphan
    assert row["post_tip"] == 1  # only the in-play row for a KNOWN fixture
    assert row["first_seen"] == "2026-11-27T12:00:00Z"
    assert row["last_seen"] == "2026-11-27T19:30:00Z"
    store.close()
