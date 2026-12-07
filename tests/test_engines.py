"""Engine math and calibration honesty tests."""

from __future__ import annotations

import pytest

import math

from bullion.calibration import (
    CalibrationBook,
    devig_probability,
    fit_platt,
    logit,
    sigmoid,
)
from bullion.engines import Result, fit_ratings, normal_line_probs, rates_for
from bullion.engines import football as football_engine
from bullion.engines import nhl as nhl_engine
from bullion.engines import soccer as soccer_engine
from bullion.models import BookQuote, Game, Status


def _results(league: str, *, n: int = 40, home_goals: float = 1.6, away_goals: float = 1.2):
    rows = []
    for index in range(n):
        day = f"2026-10-{(index % 28) + 1:02d}"
        first, second = f"t{index % 4}", f"t{(index + 1) % 4}"
        # Alternate home/away so ratings are identifiable, as a real schedule is.
        home_first = index % 2 == 0
        rows.append(
            Result(
                home_id=first if home_first else second,
                away_id=second if home_first else first,
                home_score=home_goals if home_first else away_goals,
                away_score=away_goals if home_first else home_goals,
                day=day,
            )
        )
    return rows


def _game(league: str = "nhl") -> Game:
    return Game(
        game_id="g1",
        league=league,
        season="2026",
        home_team_id="h0",
        away_team_id="a1",
        home_name="Home",
        away_name="Away",
        scheduled_utc="2026-11-30T00:00:00Z",
        status=Status.SCHEDULED,
    )


def _quotes(league: str, *, total_line: float = 5.5, spread_line: float = -1.5):
    return [
        BookQuote(
            game_id="g1",
            book="DraftKings",
            market="total",
            observed_utc="2026-11-29T12:00:00Z",
            side_prices={"over": 1.95, "under": 1.87},
            line=total_line,
            pre_match=True,
        ),
        BookQuote(
            game_id="g1",
            book="DraftKings",
            market="spread",
            observed_utc="2026-11-29T12:00:00Z",
            side_prices={"home": 1.91, "away": 1.91},
            line=spread_line,
            pre_match=True,
        ),
        BookQuote(
            game_id="g1",
            book="DraftKings",
            market="moneyline",
            observed_utc="2026-11-29T12:00:00Z",
            side_prices={"home": 1.85, "away": 1.95},
            pre_match=True,
        ),
    ]


# ---------------------------------------------------------------------------
# NHL
# ---------------------------------------------------------------------------


def test_nhl_moneyline_is_two_way_and_includes_overtime():
    forecasts = nhl_engine.forecast(
        _game(), _quotes("nhl"), results=_results("nhl"), reference_day="2026-11-30"
    )
    moneyline = [row for row in forecasts if row.market == "moneyline"]
    assert len(moneyline) == 2
    assert sum(row.raw_probability for row in moneyline) == pytest.approx(1.0, abs=1e-9)
    assert all(row.raw_probability > 0 for row in moneyline)
    # The official final contains the OT/SO goal, so the expected total must
    # exceed the regulation-only expectation.
    home_rate, away_rate = 1.6, 1.2
    margin, total, _draw = nhl_engine._final_distributions(home_rate, away_rate)
    assert sum(margin.values()) == pytest.approx(1.0, abs=1e-9)
    assert sum(total.values()) == pytest.approx(1.0, abs=1e-9)
    # A regulation tie always becomes a one-goal final (OT/SO), never a draw.
    assert 1 in margin and -1 in margin and max(margin) >= 2
    assert margin[1] > 0 and margin[-1] > 0


def test_nhl_puckline_and_total_probabilities_are_complementary():
    forecasts = nhl_engine.forecast(
        _game(),
        _quotes("nhl", total_line=6.0, spread_line=-1.5),
        results=_results("nhl"),
        reference_day="2026-11-30",
    )
    by_market = {}
    for row in forecasts:
        by_market.setdefault(row.market, {})[row.selection] = row
    total = by_market["total"]
    assert total["over"].raw_probability + total["under"].raw_probability == pytest.approx(
        1.0, abs=1e-9
    )
    assert total["over"].push_probability == pytest.approx(total["under"].push_probability)
    assert total["over"].push_probability > 0, "an integer total carries real push mass"
    spread = by_market["spread"]
    assert spread["home"].raw_probability + spread["away"].raw_probability == pytest.approx(
        1.0, abs=1e-9
    )
    assert spread["home"].line == -1.5


def test_nhl_without_history_emits_nothing():
    assert nhl_engine.forecast(_game(), _quotes("nhl"), results=[], reference_day="2026-11-30") == []


# ---------------------------------------------------------------------------
# Football
# ---------------------------------------------------------------------------


def test_football_fpi_surface_requires_a_real_predictor():
    game = _game("nfl")
    assert (
        football_engine.forecast(
            game,
            _quotes("nfl"),
            results=_results("nfl"),
            reference_day="2026-11-30",
            surface=football_engine.FPI_SOURCE,
            predictor=None,
        )
        == []
    ), "no silent fallback from a missing provider prediction"


def test_football_surfaces_are_distinct_and_normalise():
    game = _game("nfl")
    empirical = football_engine.forecast(
        game,
        _quotes("nfl", total_line=44.5, spread_line=-2.5),
        results=_results("nfl", n=30, home_goals=24, away_goals=20),
        reference_day="2026-11-30",
    )
    moneyline = [row for row in empirical if row.market == "moneyline"]
    assert sum(row.raw_probability for row in moneyline) == pytest.approx(1.0, abs=1e-9)
    total = [row for row in empirical if row.market == "total"]
    assert sum(row.raw_probability for row in total) == pytest.approx(1.0, abs=1e-9)
    integer_over, integer_push = normal_line_probs(44.0, 13.0, 44.0, "over")
    assert integer_push > 0
    assert 0.0 < integer_over < 1.0


def test_football_surface_resolution_uses_brier_skill_only():
    fpi = football_engine.FPI_SOURCE
    empirical = football_engine.EMPIRICAL_SOURCE
    assert football_engine.resolve_surface({fpi: 0.20, empirical: 0.24}) == fpi
    assert football_engine.resolve_surface({fpi: 0.24, empirical: 0.20}) == empirical
    assert football_engine.resolve_surface({fpi: 0.21, empirical: 0.211}) is None
    assert football_engine.resolve_surface({fpi: 0.21}) is None


# ---------------------------------------------------------------------------
# Soccer
# ---------------------------------------------------------------------------


def test_soccer_one_x_two_sums_to_one_and_draw_is_present():
    forecasts = soccer_engine.forecast(
        _game("eng.1"), _quotes("eng.1", total_line=2.5, spread_line=-0.5),
        results=_results("eng.1", home_goals=1.6, away_goals=1.2),
        reference_day="2026-11-30",
    )
    probabilities = {row.selection: row.raw_probability for row in forecasts if row.market == "moneyline"}
    assert set(probabilities) == {"home", "draw", "away"}
    assert sum(probabilities.values()) == pytest.approx(1.0, abs=1e-9)
    assert probabilities["draw"] > 0.15


def test_soccer_score_matrix_is_normalised_and_rho_moves_low_scores():
    base = soccer_engine.score_matrix(1.5, 1.1, 0.0)
    positive = soccer_engine.score_matrix(1.5, 1.1, 0.15)
    negative = soccer_engine.score_matrix(1.5, 1.1, -0.15)
    assert sum(sum(row) for row in base) == pytest.approx(1.0, abs=1e-9)
    assert sum(sum(row) for row in positive) == pytest.approx(1.0, abs=1e-9)
    # Dixon-Coles: positive rho shifts low-score mass from the diagonal
    # (0-0, 1-1) to one-goal results; negative rho does the reverse.
    assert positive[0][0] < base[0][0]
    assert positive[1][1] < base[1][1]
    assert positive[0][1] > base[0][1]
    assert negative[0][0] > base[0][0]


def test_soccer_totals_have_half_line_and_integer_behaviour():
    forecasts = soccer_engine.forecast(
        _game("eng.1"),
        _quotes("eng.1", total_line=2.0, spread_line=-0.5),
        results=_results("eng.1"),
        reference_day="2026-11-30",
    )
    total = {row.selection: row for row in forecasts if row.market == "total"}
    assert total["over"].push_probability > 0
    assert total["over"].raw_probability + total["under"].raw_probability == pytest.approx(
        1.0, abs=1e-9
    )
    half = soccer_engine.forecast(
        _game("eng.1"),
        _quotes("eng.1", total_line=2.5, spread_line=-0.5),
        results=_results("eng.1"),
        reference_day="2026-11-30",
    )
    half_total = {row.selection: row for row in half if row.market == "total"}
    assert half_total["over"].push_probability == 0.0


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------


def test_calibration_excludes_same_day_and_future_results():
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    for index in range(40):
        book.add(segment, 0.6, 1, "2026-11-01", f"history{index}")
    book.add(segment, 0.6, 0, "2026-11-28", "same-day")  # the scoring day itself
    book.add(segment, 0.6, 0, "2026-12-05", "future")  # future
    report = book.report(segment, "2026-11-28")
    assert report.n == 40
    assert report.sufficient, report.reasons
    assert report.brier == pytest.approx(0.16, abs=1e-9)


def test_calibration_requires_thirty_samples():
    book = CalibrationBook()
    segment = ("nhl", "total", "full_game", "nhl_poisson")
    for index in range(29):
        book.add(segment, 0.5, 1, "2026-11-01", f"history{index}")
    report = book.report(segment, "2026-11-28")
    assert not report.sufficient
    assert "insufficient_walk_forward_samples" in report.reasons
    assert report.calibrate(0.55) == 0.55, "provisional rows keep the raw probability"


def test_calibration_brier_cap_rejects_a_bad_segment():
    book = CalibrationBook()
    segment = ("eng.1", "moneyline", "full_game", "dixon_coles")
    for index in range(40):
        book.add(segment, 0.9, 1 if index % 5 == 0 else 0, "2026-11-01", f"history{index}")
    report = book.report(segment, "2026-11-28", brier_cap=0.22, cap_vs_base_rate=True)
    assert not report.sufficient
    assert "brier_above_cap" in report.reasons or "not_better_than_base_rate" in report.reasons


def test_platt_shrinks_overconfidence_and_stays_monotone():
    pairs = [(0.9, 1)] * 20 + [(0.9, 0)] * 40
    a, b = fit_platt(pairs)
    shrunk = sigmoid(a * logit(0.9) + b)
    assert 0.3 < shrunk < 0.9
    assert sigmoid(a * logit(0.6) + b) < shrunk


def test_signed_intercept_fits_the_home_bias_of_a_two_way_market():
    """One signed intercept, not two mirrored ones that cancel to zero.

    Eight fixtures, model says 0.55 home every time, home wins every time. The
    pooled fit this used to do put home rows at ``+x`` and away rows at ``-x``,
    so the intercept gradient cancelled to ~0 and the model's home bias stayed
    uncorrected. With a signed intercept the correction is identifiable.
    """
    segment = ("ncaa_m", "moneyline", "full_game", "empirical_score")
    book = CalibrationBook()
    for index in range(8):
        book.add(segment, 0.55, 1, "2026-11-01", f"g{index}", selection="home")
        book.add(segment, 0.45, 0, "2026-11-01", f"g{index}", selection="away")
    report = book.report(segment, "2026-11-02", min_samples=8)

    assert report.sufficient, report.reasons
    assert report.directional is True
    assert report.per_class is False
    assert report.b_dir > 0.0, "home winning every time must raise the home side"
    assert report.b == 0.0, "the pooled intercept is unidentifiable here"
    assert report.platt_b == pytest.approx(report.b_dir)
    assert report.to_dict()["platt"]["directional"] is True

    home = report.calibrate(0.55, "home")
    away = report.calibrate(0.45, "away")
    assert home > 0.55, "the fit must push the home side up"
    assert home + away == pytest.approx(1.0, abs=1e-12), (
        "a two-way market must stay exactly complementary"
    )
    # Same slope, opposite sign: the away side of a 0.62 home price is the 0.38
    # away price, mirrored.
    assert report.calibrate(0.62, "home") + report.calibrate(0.38, "away") == pytest.approx(
        1.0, abs=1e-12
    )
    # An unlabelled call (legacy callers, tests) keeps the shared intercept.
    assert report.calibrate(0.55) == pytest.approx(sigmoid(report.a * logit(0.55)))


def test_three_way_segments_keep_a_per_selection_intercept():
    """1X2 is not a mirrored pair: each class keeps its own ``b_c``."""
    segment = ("eng.1", "moneyline", "full_game", "dixon_coles")
    book = CalibrationBook()
    for index in range(30):
        # Home is systematically underpriced: it wins 15 of 30 while the model
        # only ever quotes 0.45 for it.
        outcome = "home" if index < 15 else ("draw" if index < 23 else "away")
        for selection, probability in (("home", 0.45), ("draw", 0.30), ("away", 0.25)):
            book.add(
                segment,
                probability,
                int(selection == outcome),
                "2026-11-01",
                f"g{index}",
                selection=selection,
            )
    report = book.report(segment, "2026-11-02", min_samples=30, brier_cap=0.22)

    assert report.per_class is True
    assert report.directional is False
    assert set(report.b_by_class) == {"home", "draw", "away"}
    assert report.b_by_class["home"] > 0.0, "home wins a third of the time at 0.40"
    assert report.platt_b == report.b == 0.0
    assert report.calibrate(0.45, "home") > report.calibrate(0.45, "away")


def test_devig_strips_the_hold_on_a_two_and_three_way_quote():
    # Two-way: 1.91/1.91 sums to 104.7% implied, so each side is 50%.
    assert devig_probability({"home": 1.91, "away": 1.91}, "home") == pytest.approx(0.5)
    assert devig_probability({"home": 1.91, "away": 1.91}, "away") == pytest.approx(0.5)
    # Three-way: the overround is removed multiplicatively across all sides.
    prices = {"home": 2.40, "draw": 3.40, "away": 3.10}
    total = sum(1.0 / price for price in prices.values())
    assert devig_probability(prices, "draw") == pytest.approx((1 / 3.40) / total)
    assert sum(devig_probability(prices, side) for side in prices) == pytest.approx(1.0)
    # A missing side is missing evidence, not a 0% chance.
    assert devig_probability({"home": 1.91}, "home") is None
    assert devig_probability({"home": 0.0, "away": 1.91}, "away") is None


def test_devig_accepts_a_one_sided_quote_only_when_asked():
    """A compacted quote still has a real price; the gate may not use it.

    The paired book gate needs TWO sides, because a one-sided snapshot cannot
    show what the book made the other side — normalizing across it compares a
    model against vig. The settled-leg ledger is different: a leg frozen with
    only its own price has no other evidence, so ``1 / price`` is kept rather
    than dropping a settled wager from the sample.
    """
    # Strict (default): not a devigged number, so no value at all.
    assert devig_probability({}, "home", selected_price=1.91) is None
    assert devig_probability({"home": 1.91}, "home", selected_price=1.91) is None
    assert devig_probability({"away": 2.10}, "home", selected_price=1.91) is None

    # Lenient: the recorded price is the only evidence there is.
    assert devig_probability(
        {}, "home", selected_price=1.91, allow_single_side_fallback=True
    ) == pytest.approx(1 / 1.91)
    assert devig_probability(
        {"home": 1.91}, "home", selected_price=1.91, allow_single_side_fallback=True
    ) == pytest.approx(1 / 1.91)
    # Nothing usable at all stays ``None`` even when asked: a price at or below
    # 1.0 is not a probability source.
    assert (
        devig_probability({}, "home", selected_price=None, allow_single_side_fallback=True)
        is None
    )
    assert (
        devig_probability({}, "home", selected_price=1.0, allow_single_side_fallback=True)
        is None
    )
    # A two-sided quote is devigged normally either way, not treated as one-sided.
    two_way = {"home": 1.91, "away": 1.91}
    assert devig_probability(
        two_way, "home", selected_price=1.91, allow_single_side_fallback=True
    ) == pytest.approx(0.5)


def test_devig_never_normalises_across_a_stale_quote():
    """The selected price wins: normalizing across a foreign snapshot is a lie.

    A stale quote is a ONE-SIDED answer, so the strict caller must get ``None``:
    returning the vigged ``1 / selected_price`` while it claimed
    ``allow_single_side_fallback=False`` was exactly the bypass that flag exists
    to stop (2.4pp of phantom book strength at 1.91).
    """
    stale = {"home": 2.10, "away": 1.75}
    # The record's price is 1.91, not this snapshot's 2.10 -> no fair price.
    assert devig_probability(stale, "home", selected_price=1.91) is None
    assert devig_probability(
        stale, "home", selected_price=1.91, allow_single_side_fallback=True
    ) == pytest.approx(1 / 1.91)
    # A matching price (within 1e-6) devigs normally under either flag.
    assert devig_probability(stale, "home", selected_price=2.10) == pytest.approx(
        (1 / 2.10) / ((1 / 2.10) + (1 / 1.75))
    )
    assert devig_probability(stale, "home", selected_price=1.0) is None


def _book_beating_history():
    """40 fixtures where the BOOK knows more than a constant model can.

    20 are one-sided home wins the book prices at 0.90; 20 are coin flips it
    prices at 0.50 and home wins half of. The model says 0.55 on every game, so
    even after Platt (which can only bend one constant) it cannot reach the
    book: the best constant sits at 0.75 and scores ~0.19 against the book's
    ~0.13. That is the case the gate exists for, and the case a monotone
    recalibration must NOT be allowed to switch off.
    """
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    book = CalibrationBook()
    for index in range(40):
        if index < 20:
            home_won, book_home = True, 0.90
        else:
            home_won, book_home = index % 2 == 0, 0.50
        book.add(
            segment,
            0.55,
            int(home_won),
            "2026-11-01",
            f"g{index}",
            selection="home",
            book_probability=book_home,
        )
        book.add(
            segment,
            0.45,
            int(not home_won),
            "2026-11-01",
            f"g{index}",
            selection="away",
            book_probability=1.0 - book_home,
        )
    return segment, book


def test_trailing_the_book_still_fits_platt_and_only_flags_the_verdict():
    """``worse_than_book`` must never disable the calibration it asks for.

    Before this split the reason was appended to ``report.reasons``, which made
    the report insufficient and skipped ``_fit_report`` — so a segment whose RAW
    probability trailed the book never fitted the signed intercept that exists
    precisely to correct such a tilt. The verdict is now its own field.
    """
    segment, book = _book_beating_history()
    report = book.report(segment, "2026-11-02", min_book_brier_games=30)

    # 1. The fit happened, and it is the signed two-way fit.
    assert report.sufficient is True, report.reasons
    assert report.directional is True
    assert report.b_dir > 0.0, "the model is under-pricing home, so b_dir must lift it"
    assert report.b == 0.0

    # 2. The verdict is separate, and it is "trails".
    assert report.n_book_games == 40
    assert report.brier_delta > 0.0
    assert report.beats_book is False
    assert "worse_than_book" not in report.reasons, "a verdict is not a calibration failure"
    assert report.to_dict()["beats_book"] is False
    assert report.to_dict()["brier_delta_vs_book"] > 0

    # 3. The paired score is the PUBLISHED probability, not the raw constant:
    #    raw would score 0.2275 (the headline number), the calibrated fit scores
    #    lower — and still above the book, which is why the verdict is "trails".
    assert report.paired_model_brier < 0.2275 - 1e-6
    assert report.paired_model_brier > report.book_brier


def test_the_book_verdict_needs_its_own_fixture_floor():
    """Below the floor the comparison is noise, so it says nothing."""
    segment, book = _book_beating_history()
    thin = book.report(segment, "2026-11-02", min_book_brier_games=41)
    assert thin.beats_book is None
    assert thin.sufficient is True
    disabled = book.report(segment, "2026-11-02", min_book_brier_games=0)
    assert disabled.beats_book is None


def test_a_model_sharper_than_the_book_is_not_blocked():
    segment = ("nhl", "total", "full_game", "nhl_poisson")
    book = CalibrationBook()
    for index in range(40):
        over = 1 if index % 2 == 0 else 0
        book.add(
            segment,
            0.62 if over else 0.38,
            over,
            "2026-11-01",
            f"g{index}",
            selection="over" if over else "under",
            book_probability=0.55 if over else 0.45,
        )
    report = book.report(segment, "2026-11-02", min_book_brier_games=30)
    assert report.n_book_games == 40
    assert report.brier_delta < 0
    assert report.beats_book is True
    assert "worse_than_book" not in report.reasons


def test_calibration_fails_closed_when_a_sample_has_no_fixture_id():
    """P2-N4: rows without a fixture cannot be weighted, so they cannot count.

    Two-sided markets already emit several rows per fixture; weighting them per
    game is the only thing stopping 15 fixtures from reporting as 30 samples. A
    row with no ``game_id`` makes that weight unknowable, and guessing 1.0 would
    restore exactly the inflation the per-game gate exists to prevent.
    """
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    for index in range(40):
        book.add(segment, 0.62, 1 if index < 25 else 0, "2026-11-01")
    report = book.report(segment, "2026-11-28")
    assert report.n == 40
    assert report.n_games == 0, "an unattributable sample has no game count at all"
    assert "observations_missing_game_id" in report.reasons
    assert not report.sufficient
    assert report.calibrate(0.62) == 0.62, "it must not calibrate anything either"


def test_calibration_counts_unique_games_not_correlated_sides():
    """A fixture with three quoted sides is one observation, not three."""
    segment = ("nfl", "moneyline", "full_game", "espn_fpi")
    book = CalibrationBook()
    for index in range(10):
        for side, probability, outcome in (("home", 0.6, 1), ("away", 0.35, 0), ("draw", 0.05, 0)):
            book.add(segment, probability, outcome, "2026-11-01", f"game{index}")
    report = book.report(segment, "2026-11-28")

    assert report.n == 30, "thirty rows were recorded"
    assert report.n_games == 10, "but only ten fixtures were actually settled"
    assert not report.sufficient
    assert "insufficient_walk_forward_samples" in report.reasons

    for index in range(10, 30):
        book.add(segment, 0.6, 1, "2026-11-01", f"game{index}")
        book.add(segment, 0.35, 0, "2026-11-01", f"game{index}")
    report = book.report(segment, "2026-11-28")
    assert report.n_games == 30
    assert report.to_dict()["n_games"] == 30


def test_calibration_weights_every_fixture_equally():
    """One row in game A must weigh as much as three rows in game B."""
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    book = CalibrationBook()
    book.add(segment, 1.0, 1, "2026-11-01", "quiet")  # single-row fixture, perfect
    for _ in range(3):
        book.add(segment, 0.0, 1, "2026-11-01", "busy")  # three-row fixture, all wrong
    report = book.report(segment, "2026-11-28")

    # Unweighted this is 0.75 (three of four rows are wrong); per fixture it is
    # half of the games right and half wrong, i.e. 0.5.
    assert report.brier == pytest.approx(0.5)
    assert report.n == 4
    assert report.n_games == 2


def _home_advantage_history(*, neutral_half: bool, flags_honest: bool = True):
    """A noiseless league with a true 1.15 home advantage.

    Every fourth game is a neutral-site fixture when ``neutral_half`` is set:
    a tournament or a neutral-venue showcase, priced with no home edge at all.
    """
    true_factor = 1.15
    scale = math.sqrt(true_factor)
    rows = []
    for index in range(40):
        home, away = f"t{index % 4}", f"t{(index + 1) % 4}"
        neutral = neutral_half and index % 4 == 0
        factor = 1.0 if neutral else scale
        rows.append(
            Result(
                home_id=home,
                away_id=away,
                home_score=2.0 * factor,
                away_score=2.0 / factor,
                day=f"2026-10-{(index % 28) + 1:02d}",
                neutral_site=neutral if flags_honest else False,
            )
        )
    return rows


def test_neutral_site_rows_do_not_drag_the_home_factor_toward_one():
    """A 15% league stays at 1.15 even with a quarter of its games neutral.

    A neutral fixture has no home edge. Counting it as a home game adds equal
    home and away scoring to the home-factor ratio, which pulls the fitted
    advantage toward 1.0 and inflates every residual sigma on the circuit.
    """
    honest = fit_ratings(
        _home_advantage_history(neutral_half=True), reference_day="2026-12-01"
    )
    assert honest["home_factor"] == pytest.approx(1.15, abs=0.01)

    # The same history with the neutral flags ignored is exactly the bug.
    blinded = fit_ratings(
        _home_advantage_history(neutral_half=True, flags_honest=False),
        reference_day="2026-12-01",
    )
    assert blinded["home_factor"] < honest["home_factor"] - 0.005


def test_history_without_neutral_rows_is_bit_for_bit_unchanged():
    """The flag is additive: no neutral fixture means the old arithmetic."""
    default = fit_ratings(_results("nhl"), reference_day="2026-12-01")
    explicit = fit_ratings(
        [
            Result(
                home_id=row.home_id,
                away_id=row.away_id,
                home_score=row.home_score,
                away_score=row.away_score,
                day=row.day,
                neutral_site=False,
            )
            for row in _results("nhl")
        ],
        reference_day="2026-12-01",
    )
    assert default == explicit
    assert default["home_factor"] == explicit["home_factor"]


def test_nhl_overtime_always_adds_exactly_one_goal():
    """NHL OT is sudden death and a shootout winner is credited one goal."""
    from bullion.engines import MAX_GOALS, poisson_pmf

    assert nhl_engine.OT_GOAL_DISTRIBUTION == {1: 1.0}, (
        "a drawn regulation game cannot also be drawn after overtime"
    )
    home_rate = away_rate = 1.35
    _margin, total, regulation_draw = nhl_engine._final_distributions(home_rate, away_rate)

    expected: dict[int, float] = {}
    for home_goals in range(MAX_GOALS + 1):
        for away_goals in range(MAX_GOALS + 1):
            probability = poisson_pmf(home_rate, home_goals) * poisson_pmf(away_rate, away_goals)
            extra = 1 if home_goals == away_goals else 0
            expected[home_goals + away_goals + extra] = (
                expected.get(home_goals + away_goals + extra, 0.0) + probability
            )
    assert regulation_draw > 0.2, "the OT rule has to matter at these rates"
    # The production distribution renormalises the truncated Poisson grid.
    total_sum = sum(expected.values())
    expected = {goals: value / total_sum for goals, value in expected.items()}
    assert set(total) == set(expected)
    for goals, probability in expected.items():
        assert total[goals] == pytest.approx(probability, abs=1e-12)


def test_fpi_surface_uses_the_projected_margin_without_expected_scores():
    """ESPN FPI publishes ``teamPredPtDiff`` and no expected score."""
    from bullion.espn import PredictorEvidence

    game = Game(
        game_id="401",
        league="nfl",
        season="2026",
        home_team_id="10",
        away_team_id="20",
        home_name="Home",
        away_name="Away",
        scheduled_utc="2026-11-28T23:00:00Z",
    )
    predictor_evidence = PredictorEvidence(
        prob_home=0.62,
        expected_home=None,
        expected_away=None,
        stats_side="home",
        predicted_margin=-3.5,
    )
    quotes = [
        BookQuote(
            game_id="401",
            book="DraftKings",
            market="spread",
            observed_utc="2026-11-28T12:00:00Z",
            side_prices={"home": 1.9, "away": 1.9},
            line=-2.5,
            pre_match=True,
        ),
        BookQuote(
            game_id="401",
            book="DraftKings",
            market="total",
            observed_utc="2026-11-28T12:00:00Z",
            side_prices={"over": 1.9, "under": 1.9},
            line=45.0,
            pre_match=True,
        ),
    ]
    forecasts = football_engine.forecast(
        game,
        quotes,
        results=[],
        reference_day="2026-11-28",
        surface=football_engine.FPI_SOURCE,
        predictor=predictor_evidence,
    )
    spreads = [row for row in forecasts if row.market == "spread"]
    assert spreads, "a projected margin is enough to price a spread"
    assert all(row.expected_margin == pytest.approx(-3.5) for row in spreads)
    # No expected score means no expected total, so totals stay unpriced.
    assert not [row for row in forecasts if row.market == "total"]
    home = next(row for row in forecasts if row.market == "moneyline" and row.selection == "home")
    assert home.expected_margin == pytest.approx(-3.5)


def test_surface_tiebreak_is_deterministic_when_briers_are_indistinguishable():
    assert football_engine.resolve_surface(
        {football_engine.FPI_SOURCE: 0.201, football_engine.EMPIRICAL_SOURCE: 0.202}
    ) is None, "a coin flip is not a measurement"
    assert (
        football_engine.tiebreak_surface(
            {football_engine.FPI_SOURCE: 0.201, football_engine.EMPIRICAL_SOURCE: 0.202}
        )
        == football_engine.FPI_SOURCE
    )
    assert (
        football_engine.tiebreak_surface(
            {football_engine.FPI_SOURCE: 0.2, football_engine.EMPIRICAL_SOURCE: 0.2}
        )
        == football_engine.EMPIRICAL_SOURCE
    ), "an exact tie falls back to the empirical surface"
    assert football_engine.tiebreak_surface({football_engine.FPI_SOURCE: 0.2}) == (
        football_engine.FPI_SOURCE
    )
    assert football_engine.tiebreak_surface({}) is None


def test_class_frequency_baseline_blocks_pooled_baseline_vacuity():
    """Regression for the audit's vacuous-base-rate catch.

    The pooled base rate is always 0.2500 for two-sided moneyline (home+away
    rows pool to rate 0.5), so a model WORSE than blindly predicting the
    realized home-win rate could pass ``not_better_than_base_rate``. The
    tightened per-selection class-frequency baseline blocks that: the model
    below (constant 0.55 with a 70% home league, Brier 0.2325) passes the old
    pooled gate but fails the tightened one (baseline 0.21).
    """
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    for index in range(40):
        home_won = 1 if index % 10 < 7 else 0
        book.add(segment, 0.55, home_won, "2026-11-01", f"g{index}", selection="home")
        book.add(segment, 0.55, 1 - home_won, "2026-11-01", f"g{index}", selection="away")
    report = book.report(segment, "2026-11-28", cap_vs_base_rate=True)
    assert report.n_games == 40
    # Tightened baseline = p(1-p) with p = 0.7 realized home rate.
    assert report.baseline_brier == pytest.approx(0.7 * 0.3, abs=1e-9)
    assert not report.sufficient
    assert "not_better_than_base_rate" in report.reasons


def test_class_frequency_baseline_admits_a_real_signal():
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    for index in range(40):
        home_won = 1 if index % 10 < 7 else 0
        p_home = 0.9 if home_won else 0.5
        book.add(segment, p_home, home_won, "2026-11-01", f"g{index}", selection="home")
        book.add(segment, 1 - p_home, 1 - home_won, "2026-11-01", f"g{index}", selection="away")
    report = book.report(segment, "2026-11-28", cap_vs_base_rate=True)
    assert report.sufficient, report.reasons
    assert report.brier < report.baseline_brier


def test_class_frequency_baseline_falls_back_without_selection_labels():
    """Rows fed without a selection keep the pooled base rate (back-compat)."""
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    for index in range(40):
        book.add(segment, 0.5, index % 2, "2026-11-01", f"g{index}")
    report = book.report(segment, "2026-11-28", cap_vs_base_rate=True)
    assert report.baseline_brier == pytest.approx(0.25, abs=1e-9)



def _two_way_history(book, segment, probabilities, outcomes, *, paired):
    """One fixture per index, both sides, weighted like a real two-way market."""
    for index, (probability, outcome) in enumerate(zip(probabilities, outcomes)):
        book.add(
            segment,
            probability,
            outcome,
            "2026-11-01",
            f"g{index}",
            selection="home",
            book_probability=probability if paired else None,
        )
        book.add(
            segment,
            1 - probability,
            1 - outcome,
            "2026-11-01",
            f"g{index}",
            selection="away",
            book_probability=(1 - probability) if paired else None,
        )


def test_one_sided_two_way_history_stays_complementary():
    """``{home}``-only history is DIRECTIONAL from day one, not ``per_class``.

    Requiring both sides sent a one-sided two-way segment to ``per_class``, where
    ``away`` kept a 0.0 offset: ``calibrate(0.55, "home") + calibrate(0.45,
    "away")`` measured 0.968..1.048 instead of 1, and the mode flipped again the
    day the other side first settled.
    """
    book = CalibrationBook()
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    outcomes = [1, 0, 1, 1, 0, 1, 0, 1, 1, 1] * 4
    for index, won in enumerate(outcomes):
        book.add(segment, 0.55, won, "2026-11-01", f"g{index}", selection="home")
    report = book.report(segment, "2026-11-28")
    assert report.sufficient, report.reasons
    assert report.directional and not report.per_class
    assert report.b_by_class == {}
    for probability in (0.05, 0.25, 0.40, 0.55, 0.70, 0.90):
        total = report.calibrate(probability, "home") + report.calibrate(
            1 - probability, "away"
        )
        assert total == pytest.approx(1.0, abs=1e-12)


def _skewed_three_way_report(seed: int = 11, games: int = 300):
    """A soccer-shaped 1X2 ladder: the live path that owns ``per_class``."""
    import random

    book = CalibrationBook()
    segment = ("uefa.champions", "moneyline", "full_game", "soccer_poisson")
    rng = random.Random(seed)
    # A model publishes a different triple per fixture, which is what lets the
    # per-class intercepts drift the tuple total off 1.0 (a constant triple
    # leaves the fit almost on the simplex, and no drift to test).
    triples = ((0.45, 0.28, 0.27), (0.60, 0.25, 0.15), (0.55, 0.30, 0.15))
    for index in range(games):
        roll = rng.random()
        triple = triples[0] if roll < 0.5 else (triples[1] if roll < 0.8 else triples[2])
        draw = rng.random() < 0.22
        home = (not draw) and rng.random() < 0.60
        for selection, probability in zip(("home", "draw", "away"), triple):
            won = (
                (selection == "home" and home)
                or (selection == "draw" and draw)
                or (selection == "away" and not home and not draw)
            )
            book.add(
                segment,
                probability,
                1 if won else 0,
                "2026-11-01",
                f"g{index}",
                selection=selection,
            )
    return segment, book.report(segment, "2026-11-28", brier_cap=0.25)


def test_per_class_market_normalises_to_the_simplex():
    """``calibrate_market`` renormalises a 3-way tuple; ``calibrate`` alone cannot.

    Independent per-class intercepts left the triple summing to 0.954..1.051, so
    at FAIR odds the model claimed +3%..+11% edges that exist only because the
    tuple over-counts the outcome space — inside the 15% cap, so those legs
    traded.
    """
    _segment, report = _skewed_three_way_report()
    assert report.sufficient and report.per_class
    raw = {"home": 0.45, "draw": 0.28, "away": 0.27}
    independent = {key: report.calibrate(value, key) for key, value in raw.items()}
    normalised = report.calibrate_market(raw)
    # This fixture (seed 11) drifts upward; the drift inflates EVERY claim, and
    # dividing by the tuple total is what removes it.
    assert sum(independent.values()) > 1.02
    assert sum(normalised.values()) == pytest.approx(1.0, abs=1e-9)
    for key, value in raw.items():
        fair = 1.0 / value
        assert normalised[key] * fair - 1.0 < independent[key] * fair - 1.0
    # A partial tuple is NOT renormalised: the missing side's mass is unknown.
    partial = report.calibrate_market({"home": 0.45, "draw": 0.28})
    assert partial["home"] == pytest.approx(independent["home"], abs=1e-12)
    assert partial["draw"] == pytest.approx(independent["draw"], abs=1e-12)


def test_paired_book_brier_is_scored_out_of_sample():
    """A model that IS the book must not clear ``beats_book`` on in-sample luck.

    Scored by the curve that fitted the same rows, a 30-game live-only segment
    whose model equals the book cleared ``beats_book`` in 261 of 261 tenable
    segments (mean optimism +0.0077 Brier). Scored by fixture-grouped held-out
    folds it clears about 15% of them, and a genuinely sharper model still wins.
    """
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    verdicts, deltas = [], []
    for seed in range(20):
        import random

        rng = random.Random(seed)
        book = CalibrationBook()
        probabilities, outcomes = [], []
        for _ in range(30):
            quoted = rng.uniform(0.35, 0.65)
            probabilities.append(quoted)
            outcomes.append(1 if rng.random() < quoted else 0)
        _two_way_history(book, segment, probabilities, outcomes, paired=True)
        # A loose capacity cap: this test is about the paired verdict, not about
        # whether 30 coin-flip fixtures happen to land under 0.25.
        report = book.report(
            segment, "2026-11-28", min_samples=30, brier_cap=1.0, min_book_brier_games=30
        )
        assert report.sufficient, report.reasons
        verdicts.append(report.beats_book)
        deltas.append(report.brier_delta)
    false_positives = sum(1 for verdict in verdicts if verdict)
    assert false_positives <= 6, verdicts  # 3 of 20 measured; was 20 of 20
    assert sum(deltas) / len(deltas) >= -0.002

    sharper = []
    for seed in range(20):
        import random

        rng = random.Random(seed)
        book = CalibrationBook()
        probabilities, outcomes = [], []
        for _ in range(60):
            truth = rng.uniform(0.30, 0.70)
            probabilities.append(truth)
            outcomes.append(1 if rng.random() < truth else 0)
        book_rows = [
            (probability, outcome, min(0.9, max(0.1, probability + rng.gauss(0, 0.12))))
            for probability, outcome in zip(probabilities, outcomes)
        ]
        for index, (probability, outcome, quoted) in enumerate(book_rows):
            book.add(
                segment,
                probability,
                outcome,
                "2026-11-01",
                f"g{index}",
                selection="home",
                book_probability=quoted,
            )
            book.add(
                segment,
                1 - probability,
                1 - outcome,
                "2026-11-01",
                f"g{index}",
                selection="away",
                book_probability=1 - quoted,
            )
        report = book.report(
            segment, "2026-11-28", min_samples=30, brier_cap=1.0, min_book_brier_games=30
        )
        assert report.sufficient, report.reasons
        sharper.append(report)
    assert sum(1 for report in sharper if report.beats_book) >= 12  # 16 of 20 measured
    assert sum(report.brier_delta for report in sharper) / len(sharper) < -0.01


def test_implausible_book_benchmark_is_flagged_and_never_trusted():
    """A "book" worse than a coin flip is broken data, not a beaten opponent.

    Production nba moneyline carried a paired book Brier of 0.3201 — worse than
    the 0.25 an uninformative 50/50 split scores — and 0.2620 a day later on the
    same segment with ten more games. No devigged closing line is
    anti-predictive on a settled sample, so the pairing was wrong (mutable
    snapshot / wrong side) and "beats the book" was measuring the defect. The
    report has to say so, and the gate fails closed on it.
    """
    segment = ("nba", "moneyline", "full_game", "empirical_score")

    inverted = CalibrationBook()
    for index in range(40):
        home_won = 1 if index % 2 else 0
        inverted.add(
            segment,
            0.5,
            home_won,
            "2026-11-01",
            f"g{index}",
            selection="home",
            # 0.9 on the side that LOST: exactly what a wrong pairing looks like.
            book_probability=0.1 if home_won else 0.9,
        )
    broken = inverted.report(segment, "2026-11-28", uniform_brier=0.25)
    assert broken.book_brier > 0.25
    assert broken.book_benchmark_implausible is True
    assert broken.to_dict()["book_benchmark_implausible"] is True

    sane = CalibrationBook()
    for index in range(40):
        home_won = 1 if index % 2 else 0
        sane.add(
            segment,
            0.5,
            home_won,
            "2026-11-01",
            f"g{index}",
            selection="home",
            book_probability=0.62 if home_won else 0.38,
        )
    healthy = sane.report(segment, "2026-11-28", uniform_brier=0.25)
    assert healthy.book_brier < 0.25
    assert healthy.book_benchmark_implausible is False
    # 3-way (or unspecified) segments do not get the check: the uniform
    # baseline differs there, so only an explicit ``uniform_brier`` opts in.
    unchecked = sane.report(segment, "2026-11-28")
    assert unchecked.book_benchmark_implausible is False


def _miscalibrated_but_skilled(games: int):
    """Raw probabilities at 0.999/0.001, truth at 0.8/0.4: wildly overconfident.

    The ranking is informative — the model separates two clearly different
    fixtures — but the raw number is so extreme that its Brier (0.2994) loses to
    the base rate (0.2400) and to the lane cap. A walk-forward fit recovers
    ~0.8/0.4 and scores ~0.20, which is the probability the segment would
    actually publish.
    """
    segment = ("nhl", "moneyline", "full_game", "nhl_poisson")
    book = CalibrationBook()
    half = games // 2
    for index in range(games):
        strong = index < half
        home_won = (index % 5 != 0) if strong else (index % 5 < 2)
        book.add(
            segment,
            0.999 if strong else 0.001,
            1 if home_won else 0,
            "2026-11-01",
            f"g{index}",
            selection="home",
        )
    return segment, book


def test_base_rate_and_cap_judge_the_published_probability_not_the_raw_tilt():
    """The recalibration deadlock: the fit was withheld by the test it must pass.

    ``_fit_report`` only ran for a ``sufficient`` segment, so a segment could
    only be fitted after proving it did not need fitting. Production nhl
    moneyline sat 0.0004 Brier behind its own base rate and could never be
    recalibrated out of it. The verdict now asks what the segment would
    PUBLISH — fold-fitted by fixture, so the fit never sees the games it scores.
    """
    segment, book = _miscalibrated_but_skilled(240)
    report = book.report(segment, "2026-11-28", cap_vs_base_rate=True)
    # The raw tilt really does lose to both bars, which is why it was stuck.
    assert report.brier > report.baseline_brier
    assert report.brier > report.brier_cap
    # The published probability clears them, and is the number now judged.
    assert report.oos_brier is not None
    assert report.oos_brier < report.baseline_brier
    assert report.oos_brier <= report.brier_cap
    assert report.reasons == []
    assert report.sufficient is True
    # And the full-history fit is what gets published afterwards.
    assert report.a != 1.0
    assert report.calibrate(0.999, "home") < 0.9
    assert report.calibrate(0.001, "home") > 0.1

    # Below the evidence floor the comparison is noise, so the strict raw
    # verdict stands and nothing is "rescued" on an unmeasurable fit.
    segment, small = _miscalibrated_but_skilled(40)
    thin = small.report(segment, "2026-11-28", cap_vs_base_rate=True)
    assert thin.oos_brier is None
    assert thin.sufficient is False
    assert "not_better_than_base_rate" in thin.reasons


# ---------------------------------------------------------------------------
# Model-fit disclosure (D3) — one uniform shape across all four engines
# ---------------------------------------------------------------------------

MODEL_FIT_KEYS = frozenset({
    "surface", "home_factor", "home_factor_max", "league_rate", "prior_weight",
    "half_life_days", "iterations", "n", "max_home_margin_edge",
    "sigma_margin", "sigma_total", "rho", "posted_line_model_weight",
    "ot_home_win_share",
})


def test_model_fit_shape_is_uniform_across_engines():
    """Every engine stamps the SAME model_fit key set on every forecast.

    Receipts join across lanes on model_fit, so a sport that does not price a
    quantity must disclose ``None`` for it rather than omit the key — the deep
    shape is what makes D3's disclosure auditable without per-sport readers.
    """
    cases = [
        (nhl_engine, "nhl"),
        (soccer_engine, "eng.1"),
        (football_engine, "nfl"),
        (import_basketball_engine(), "nba"),
    ]
    for engine, league in cases:
        forecasts = engine.forecast(
            _game(league), _quotes(league), results=_results(league),
            reference_day="2026-11-30",
        )
        assert forecasts, league
        for forecast in forecasts:
            assert frozenset(forecast.fit_params) == MODEL_FIT_KEYS, (
                f"{engine.__name__} {forecast.market}/{forecast.selection}: "
                f"{sorted(frozenset(forecast.fit_params) ^ MODEL_FIT_KEYS)}"
            )
            assert forecast.fit_params["surface"] == forecast.source
            assert forecast.fit_params["n"] and forecast.fit_params["n"] > 0
            assert forecast.fit_params["home_factor"] is not None


def import_basketball_engine():
    from bullion.engines import basketball

    return basketball


def test_brier_population_labels_are_declared_on_every_report():
    """D4: three Brier numbers ship in one block and are NOT comparable.

    brier_score (cap input, all settled history, raw probabilities),
    the paired book comparison, and any receipt-side graded-subset statistic
    are different populations. Every report carries the labels inline so a
    reader cannot mistake the cap input for the verdict.
    """
    segment, book = _book_beating_history()
    report = book.report(segment, "2026-11-02", min_book_brier_games=30)
    payload = report.to_dict()
    assert "not comparable to book_brier" in payload["brier_population"]
    assert "RAW probabilities" in payload["brier_population"]
    assert "devigged pre-tip" in payload["paired_population"]
    assert "fold-fitted out of sample" in payload["paired_population"]
    assert payload["verdict_authority"].startswith(
        "brier_delta_vs_book over paired_population"
    )
    assert "n_book_games >= min_book_brier_games" in payload["verdict_authority"]


# ---------------------------------------------------------------------------
# P1: the home factor is bounded by its margin-edge consequence
# ---------------------------------------------------------------------------


def _buy_game_rows(n: int = 30, *, home_score: float = 90.0, away_score: float = 60.0):
    """One host plays EVERY game at home against a pool it never meets away.

    Venue and quality fully confounded: the ratio estimator cannot separate a
    home edge from a good team, which is exactly the schedule shape that let
    the 1.35 rate clamp permit a +21-point home margin.
    """
    return [
        Result(
            home_id="host", away_id=f"v{index}",
            home_score=home_score, away_score=away_score,
            day=f"2026-10-{(index % 28) + 1:02d}",
        )
        for index in range(n)
    ]


def _implied_margin_edge(home_factor: float, league_rate: float) -> float:
    """Expected margin the symmetric home factor implies on a balanced fixture."""
    return league_rate * (math.sqrt(home_factor) - 1.0 / math.sqrt(home_factor))


def test_margin_bound_converts_points_into_a_home_factor_ceiling():
    """The algebra: E_max/lr -> s = (e + sqrt(e^2 + 4))/2 -> hf_max = s^2."""
    rows = _buy_game_rows()
    bound = fit_ratings(
        rows, reference_day="2026-11-30", prior_weight=4.0, max_home_margin_edge=6.0
    )
    league_rate = bound["league_rate"]
    e = 6.0 / league_rate
    s = (e + math.sqrt(e * e + 4.0)) / 2.0
    assert bound["home_factor_max"] == pytest.approx(s * s, rel=1e-12)
    # Points-scale scoring level, college band: the ceiling sits near the
    # audit's headline 1.0882-at-lr-71 number.
    assert 70.0 < league_rate < 80.0
    assert bound["home_factor_max"] == pytest.approx(1.083, abs=0.002)
    # And the empty-history shape carries the historical default, not None.
    empty = fit_ratings([], reference_day="2026-11-30")
    assert empty["home_factor_max"] == 1.35


def test_margin_bound_caps_the_implied_edge_the_clamp_permitted():
    """Unbounded: the 1.35 clamp permits ~+22 points at a scoring level of 74.

    Bounded at 6.0 points: the cap binds (hf == hf_max) and the margin edge
    the fitted factor implies stays inside the constant. Same rows, same
    priors - the ONLY change is the ceiling.
    """
    rows = _buy_game_rows()
    free = fit_ratings(rows, reference_day="2026-11-30", prior_weight=4.0)
    bound = fit_ratings(
        rows, reference_day="2026-11-30", prior_weight=4.0, max_home_margin_edge=6.0
    )
    league_rate = free["league_rate"]
    assert free["home_factor"] == 1.35  # the rate clamp, saturated
    assert _implied_margin_edge(free["home_factor"], league_rate) > 20.0
    assert bound["home_factor"] <= bound["home_factor_max"]  # cap respected
    assert bound["home_factor"] < free["home_factor"]  # and binding
    assert _implied_margin_edge(bound["home_factor"], bound["league_rate"]) <= 6.0 + 1e-9


def test_margin_bound_is_inert_on_balanced_schedules():
    """Where the fit is healthy the cap never bites - byte-identical ratings.

    A points-scale league whose true home edge is small (78 vs 74) and a
    goals-scale league near its own scoring level both recover the same home
    factor with and without the bound, so P1 costs nothing on balanced data.
    """
    cases = [
        (build_rows(78.0, 74.0), dict(prior_weight=4.0, half_life_days=120.0), 6.0),
        (build_rows(1.15, 1.05), dict(prior_weight=4.0, half_life_days=240.0), 0.45),
        (build_rows(1.15, 1.05), dict(prior_weight=16.0, half_life_days=120.0), 0.6),
    ]
    for rows, kwargs, bound_value in cases:
        free = fit_ratings(rows, reference_day="2026-11-30", **kwargs)
        bound = fit_ratings(
            rows, reference_day="2026-11-30", max_home_margin_edge=bound_value, **kwargs
        )
        assert free["home_factor"] == bound["home_factor"], (bound_value, kwargs)
        assert free["attack"] == bound["attack"]
        assert free["defence"] == bound["defence"]
        assert bound["home_factor"] < bound["home_factor_max"]


def build_rows(home_score: float, away_score: float, n: int = 40):
    """Balanced venue-rotated schedule with a small true home edge."""
    rows = []
    for index in range(n):
        day = f"2026-10-{(index % 28) + 1:02d}"
        first, second = f"t{index % 4}", f"t{(index + 1) % 4}"
        home_first = index % 2 == 0
        rows.append(
            Result(
                home_id=first if home_first else second,
                away_id=second if home_first else first,
                home_score=home_score if home_first else away_score,
                away_score=away_score if home_first else home_score,
                day=day,
            )
        )
    return rows


def test_margin_bound_constants_are_wired_into_every_engine():
    """Each engine owns a scoring-unit-appropriate ceiling and stamps it.

    Goals-scale sports bound goals; points-scale sports bound points; the
    receipt's model_fit discloses which ceiling priced the fixture.
    """
    assert nhl_engine.MAX_HOME_MARGIN_EDGE == 0.6
    assert soccer_engine.MAX_HOME_MARGIN_EDGE == 0.45
    assert football_engine.MAX_HOME_MARGIN_EDGE == 6.0
    from bullion.engines import basketball

    assert basketball.MAX_HOME_MARGIN_EDGE == 6.0

    for engine, league in (
        (nhl_engine, "nhl"),
        (soccer_engine, "eng.1"),
        (football_engine, "nfl"),
        (basketball, "nba"),
    ):
        forecasts = engine.forecast(
            _game(league), _quotes(league), results=_results(league),
            reference_day="2026-11-30",
        )
        assert forecasts, league
        for forecast in forecasts:
            assert forecast.fit_params["max_home_margin_edge"] == (
                engine.MAX_HOME_MARGIN_EDGE
            ), league


# ---------------------------------------------------------------------------
# D8: the ncaa_m shrinkage prior follows the cfb precedent
# ---------------------------------------------------------------------------


def test_ncaa_m_prior_weight_follows_the_cfb_precedent():
    """The lane table itself is the pin: ncaa_m at 2.0, ncaa_w untouched.

    The receipt-measured slope (scripts/d8_margin_slope.py over the 189
    settled 2026-12 ncaa_m games) has the model margin moving at ~0.36x the
    market line, and the shrinkage algebra n_eff/(n_eff+pw) puts pw=6 at an
    effective sample of ~3.4 games. ncaa_w has no lane evidence of its own
    and stays at 6.0; nba/wnba keep the default.
    """
    from bullion.engines import basketball

    assert basketball.PRIOR_WEIGHTS == {
        "nba": 4.0, "wnba": 4.0, "ncaa_m": 2.0, "ncaa_w": 6.0,
    }


def test_a_lighter_prior_lets_the_evidence_through():
    """Same rows, only the prior changes: less shrinkage, larger fitted edge.

    The host plays (and wins by 30) every game, so its true rating sits far
    above 1.0; six pseudo-games of pull toward the mean must mute that more
    than two. This is the mechanism D8 trades on - if it stops holding, the
    slope premise behind the ncaa_m move is dead and the constant should be
    revisited, not silently re-pinned.
    """
    rows = _buy_game_rows()
    heavy = fit_ratings(rows, reference_day="2026-11-30", prior_weight=6.0)
    light = fit_ratings(rows, reference_day="2026-11-30", prior_weight=2.0)
    assert heavy["attack"]["host"] > 1.0
    assert light["attack"]["host"] > heavy["attack"]["host"]


# ---------------------------------------------------------------------------
# D8, review round: the pin the change is actually for - the slope
# ---------------------------------------------------------------------------

_LEAGUE_ATTACKS = {f"t{i}": 0.85 + 0.05 * i for i in range(12)}
_LEAGUE_LR, _LEAGUE_S = 71.0, math.sqrt(1.06)
_LEAGUE_DAYS = [f"2026-10-{d:02d}" for d in range(25, 32)] + [
    f"2026-11-{d:02d}" for d in range(1, 30)
]


def _league_rows() -> list:
    """Deterministic 12-team double round-robin, true attacks 0.85..1.40.

    Scores are the exact rounded generating rates (no RNG), so integer
    rounding is the only noise and shrinkage the only compression source -
    the regression below isolates the shrinkage channel cleanly.
    """
    rows = []
    for i in range(12):
        for j in range(i + 1, 12):
            for home, away in ((f"t{i}", f"t{j}"), (f"t{j}", f"t{i}")):
                rows.append(Result(
                    home_id=home, away_id=away,
                    home_score=round(_LEAGUE_LR * _LEAGUE_ATTACKS[home] * _LEAGUE_S),
                    away_score=round(_LEAGUE_LR * _LEAGUE_ATTACKS[away] / _LEAGUE_S),
                    day=_LEAGUE_DAYS[len(rows) % len(_LEAGUE_DAYS)],
                ))
    return rows


def _fitted_slope_on_true_margin(rows: list, *, prior_weight: float) -> float:
    """OLS slope of the repo's own fitted margin on the TRUE margin.

    The line is the noiseless generating margin, so the slope IS the
    shrinkage factor the prior weight applies to margins.
    """
    fit = fit_ratings(
        rows, reference_day="2026-11-30", prior_weight=prior_weight,
        max_home_margin_edge=6.0,
    )
    xs, ys = [], []
    for home, away in sorted({(r.home_id, r.away_id) for r in rows}):
        xs.append(_LEAGUE_LR * (_LEAGUE_ATTACKS[home] * _LEAGUE_S
                                - _LEAGUE_ATTACKS[away] / _LEAGUE_S))
        lam_home, lam_away = rates_for(fit, home, away)
        ys.append(lam_home - lam_away)
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mean_x) ** 2 for x in xs)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    return sxy / sxx


def test_a_lighter_prior_moves_the_margin_slope_toward_the_market():
    """The slope-response pin: fitted margins track the line harder at pw=2.

    Measured on this repo's fit + pricing path (fit_ratings + rates_for)
    against a noiseless line: 22 games/team yields slope 0.781 at pw=6 and
    0.915 at pw=2, tracking n/(n+pw); 12 games/team yields 0.656 -> 0.851.
    The band is pinned, not just the direction, so a silent regression of
    the mechanism fails loudly. This is the channel D8 trades on; how much
    of the receipts' 0.365 slope it explains is a production measurement
    (the same-189-game re-run), not an algebraic given.
    """
    rows = _league_rows()
    heavy = _fitted_slope_on_true_margin(rows, prior_weight=6.0)
    light = _fitted_slope_on_true_margin(rows, prior_weight=2.0)
    assert 0.77 < heavy < 0.79, heavy
    assert 0.90 < light < 0.93, light
    assert light - heavy > 0.10, (heavy, light)
