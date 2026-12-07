"""Opening vs closing line: two benchmarks, one gate.

The system used to compare the model against the newest pre-tip quote only.
That answers "can the model beat a price it was allowed to see?", which is the
wrong question for a model whose whole claim is that it finds value before the
market does. These tests pin the second reader, the second verdict, and — most
importantly — that adding the second verdict changed no admission rule.
"""

from __future__ import annotations

import pytest

from bullion.calibration import CalibrationBook, devig_probability
from bullion.models import BookQuote, Game, Status
from bullion.store import Store

DAY = "2026-11-28"
OBSERVED = "2026-11-27T12:00:00Z"


def _game(store: Store, game_id: str = "g1", tip: str = "2026-11-28T20:00:00Z") -> None:
    store.upsert_game(
        Game(
            game_id=game_id,
            league="nhl",
            season="2026",
            home_team_id="h",
            away_team_id="a",
            home_name="Home",
            away_name="Away",
            scheduled_utc=tip,
            status=Status.SCHEDULED,
        )
    )


def _quote(game_id: str, observed: str, home: float, away: float) -> BookQuote:
    return BookQuote(
        game_id=game_id,
        book="DraftKings",
        market="moneyline",
        observed_utc=observed,
        side_prices={"home": home, "away": away},
        pre_match=True,
    )


def test_opening_reader_returns_the_first_pre_tip_snapshot_not_the_last(tmp_path):
    store = Store(tmp_path / "b.db")
    _game(store)
    store.record_quotes(
        [
            _quote("g1", "2026-11-27T12:00:00Z", 1.80, 2.10),   # open
            _quote("g1", "2026-11-27T17:00:00Z", 1.91, 1.99),   # mid
            _quote("g1", "2026-11-28T09:00:00Z", 2.10, 1.80),   # close
        ],
        league="nhl",
    )
    assert store.opening_pre_tip_side_prices("nhl")[("g1", "moneyline", None)] == {
        "home": 1.80,
        "away": 2.10,
    }
    assert store.pre_tip_side_prices("nhl")[("g1", "moneyline", None)] == {
        "home": 2.10,
        "away": 1.80,
    }
    store.close()


def test_an_opening_price_is_never_a_post_tip_snapshot(tmp_path):
    """"Earliest row" must not resurrect a stale in-play fetch as the open.

    The tip bound is the same clause the closing reader uses: a payload fetched
    after the game started can carry ``pre_match=1`` from a lagging provider,
    and it must not become the opening line just by being early in the table.
    """
    store = Store(tmp_path / "b.db")
    _game(store, tip="2026-11-28T20:00:00Z")
    store.record_quotes(
        [
            _quote("g1", "2026-11-28T21:30:00Z", 1.01, 26.0),  # in play, after tip
            _quote("g1", "2026-11-28T19:00:00Z", 1.85, 2.05),  # real open
        ],
        league="nhl",
    )
    assert store.opening_pre_tip_side_prices("nhl")[("g1", "moneyline", None)] == {
        "home": 1.85,
        "away": 2.05,
    }
    store.close()


def test_a_single_snapshot_fixture_shows_open_equals_close_and_zero_movement(tmp_path):
    store = Store(tmp_path / "b.db")
    _game(store)
    store.record_quotes([_quote("g1", OBSERVED, 1.80, 2.10)], league="nhl")
    opening = store.opening_pre_tip_side_prices("nhl")
    closing = store.pre_tip_side_prices("nhl")
    assert opening == closing
    store.close()


def _book_with_movement(samples: int = 40) -> CalibrationBook:
    """A segment where the close is sharp and the open is not.

    Each fixture: true home probability 0.6, open priced at 2.00/2.00 (a
    coin flip, no information), close priced at 1.6667/2.50 (exactly the
    truth). The model publishes 0.60 every time. So the model TIES the close
    and BEATS the open, which is the "was early, market caught up" shape the
    second verdict exists to name.
    """
    book = CalibrationBook(track_inputs=True)
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    wins = 0
    for index in range(samples):
        outcome = 1 if index % 5 in (0, 1, 2) else 0
        wins += outcome
        assert wins in range(0, samples + 1)
        close = {"home": 5 / 3, "away": 2.5}      # devigs to 0.60 / 0.40
        opening = {"home": 2.0, "away": 2.0}      # devigs to 0.50 / 0.50
        book.add(
            segment,
            probability=0.60,
            outcome=outcome,
            result_day=f"2026-11-{10 + (index % 10):02d}",
            game_id=f"g{index}",
            selection="home",
            book_probability=devig_probability(close, "home"),
            book_probability_open=devig_probability(opening, "home"),
        )
    return book


def test_the_opening_verdict_is_measured_separately_from_the_closing_one():
    book = _book_with_movement()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    assert report.n_book_games == 40
    assert report.n_book_games_open == 40
    assert report.n_book_games_moved == 40
    # The model is measured against a book that is wrong at the open and right
    # at the close, so the closing delta must be the worse of the two.
    assert report.brier_delta_vs_open < report.brier_delta
    assert report.opening_book_brier > report.book_brier


def test_a_fixture_with_no_opening_quote_is_excluded_not_imputed():
    """No copy-the-close fallback: an unmeasured open stays unmeasured."""
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    for index in range(35):
        book.add(
            segment,
            probability=0.55,
            outcome=1 if index % 2 else 0,
            result_day="2026-11-20",
            game_id=f"g{index}",
            selection="home",
            book_probability=0.52,
            book_probability_open=None if index % 2 else 0.51,
        )
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    assert report.n_book_games == 35
    assert report.n_book_games_open == 18, "only the rows that carried an open"
    assert report.brier_delta_vs_open is not None


def test_no_opening_quotes_at_all_leaves_every_opening_field_empty():
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    for index in range(35):
        book.add(
            segment,
            probability=0.55,
            outcome=1 if index % 2 else 0,
            result_day="2026-11-20",
            game_id=f"g{index}",
            selection="home",
            book_probability=0.52,
        )
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    assert report.opening_book_brier is None
    assert report.paired_model_brier_vs_open is None
    assert report.brier_delta_vs_open is None
    assert report.n_book_games_open == 0
    payload = report.to_dict()
    assert payload["brier_delta_vs_open"] is None


def test_the_opening_verdict_does_not_change_who_gets_a_ticket():
    """``beats_book`` must still be the ONLY close/open decision.

    A model that beats the open but trails the close is exactly the case where
    a second gate would quietly widen admission. The closing verdict is the
    one that gates, and this pins it: the trailing-close book above still
    reports ``beats_book`` on the close alone.
    """
    book = _book_with_movement()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    # The model beats the open here ...
    assert report.brier_delta_vs_open < 0.0
    # ... and the gate verdict is still derived from the close, not from it.
    assert report.beats_book is (report.brier_delta < 0.0)


def test_the_two_deltas_reuse_one_model_probability_per_fixture():
    """The fold fit must not be recomputed against the opening benchmark.

    If it were, ``paired_model_brier`` and ``paired_model_brier_vs_open`` would
    be scores of two DIFFERENT model probabilities over the same fixtures, and
    their difference would mix a skill change into a price change.
    """
    book = _book_with_movement()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    # Every row has both quotes, so both model sides score the identical
    # published probabilities against the identical outcomes. With a constant
    # 0.60 prediction the model Brier is identical by construction.
    assert report.paired_model_brier == pytest.approx(
        report.paired_model_brier_vs_open, abs=1e-12
    )


def test_the_opening_delta_round_trips_through_the_receipt():
    book = _book_with_movement()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    payload = report.to_dict()
    expected = report.paired_model_brier_vs_open - report.opening_book_brier
    assert payload["brier_delta_vs_open"] == pytest.approx(expected, abs=1e-6)
    # And the closing delta is still the closing delta.
    assert payload["brier_delta_vs_book"] == pytest.approx(
        report.paired_model_brier - report.book_brier, abs=1e-6
    )


def test_brier_of_an_identical_benchmark_matches_the_close():
    """Control: with no movement the two verdicts must coincide exactly."""
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    for index in range(35):
        book.add(
            segment,
            probability=0.58,
            outcome=1 if index % 2 else 0,
            result_day="2026-11-20",
            game_id=f"g{index}",
            selection="home",
            book_probability=0.52,
            book_probability_open=0.52,
        )
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    assert report.brier_delta_vs_open == pytest.approx(report.brier_delta, abs=1e-12)
    assert report.n_book_games_moved == 0
    assert report.opening_book_brier == pytest.approx(report.book_brier, abs=1e-12)


def test_opening_and_closing_brier_are_different_numbers_on_moved_fixtures():
    """Guard against the two fields being wired to one computation."""
    book = _book_with_movement()
    segment = ("nhl", "moneyline", "full_game", "empirical_score")
    report = book.report(segment, as_of_day="2026-12-01", min_book_brier_games=30)
    assert report.opening_book_brier != pytest.approx(report.book_brier, abs=1e-6)
