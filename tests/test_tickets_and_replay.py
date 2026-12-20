"""End-to-end gate -> receipt -> settlement -> replay contract tests."""

from __future__ import annotations

import itertools
import json
import math
import random
import re
from pathlib import Path
from typing import Optional

import pytest

from bullion.calibration import CalibrationBook
from bullion.models import LEAGUES, ActualResult, BookQuote, Forecast, Game, Status
from bullion.replay import (
    DayEvidence,
    ReplaySpec,
    check_parity,
    policy_limits as replay_policy_limits,
    compare_variants,
    load_evidence,
    merge_days,
    replay,
    select_tickets,
)
from bullion.tickets import (
    EDGE_FLAG_THRESHOLD,
    MAX_CLAIMED_EDGE,
    MIN_ROI_SAMPLES,
    PRICE_WEIGHT,
    calibration_history_by_market,
    settled_pick_history_by_market,
    shadow_pick_history_by_market,
    shadow_unlock,
    RANKING_METRIC_BLEND,
    RANKING_METRIC_KELLY,
    GatePolicy,
    NO_BET_SCHEMA,
    attach_quotes,
    build_accas,
    eligible_rows,
    expected_value,
    kelly_log_growth,
    kelly_stake_fraction,
    freeze_receipt,
    latest_quotes,
    pick_row,
    render_card,
    render_performance,
    roi_band,
    row_price,
    score_forecasts,
    grade_row,
    settle_lane,
)

DAY = "2026-11-28"
SEGMENT = ("nhl", "moneyline", "full_game", "nhl_poisson")
SOURCE = "nhl_poisson"


def _calibrated_report(n: int = 40, probability: float = 0.62, wins: int = 25):
    book = CalibrationBook()
    for index in range(n):
        book.add(SEGMENT, probability, 1 if index < wins else 0, "2026-11-01", f"hist{index}")
    return book.report(SEGMENT, DAY)


def _game(index: int, *, league: str = "nhl", final: str = "win") -> Game:
    game = Game(
        game_id=f"g{league}{index}",
        league=league,
        season="2026",
        home_team_id=f"h{index}",
        away_team_id=f"a{index}",
        home_name=f"Home {index}",
        away_name=f"Away {index}",
        scheduled_utc=f"2026-11-28T{18 + index % 4}:00:00Z",
        status=Status.SCHEDULED,
    )
    if final == "win":
        game.actual = ActualResult(home_score=4, away_score=1)
    elif final == "loss":
        game.actual = ActualResult(home_score=1, away_score=4)
    elif final == "push":
        game.actual = ActualResult(home_score=2, away_score=2)
    if final:
        game.status = Status.FINAL
    return game


def _pool(
    tmp_path: Path,
    *,
    n: int = 4,
    price: float = 1.95,
    probability: float = 0.62,
    report=None,
    prior_roi=None,
    league_key: str = "nhl",
    source: str = SOURCE,
    probabilities=None,
    policy: Optional[GatePolicy] = None,
    calibration=None,
):
    league = LEAGUES[league_key]
    probability_at = (
        (lambda index: probability)
        if probabilities is None
        else (lambda index: probabilities[index % len(probabilities)])
    )
    if report is None:
        report = _calibrated_report(probability=probability)
    reports = {(league_key, "moneyline", "full_game", source): report}
    forecasts = []
    quotes = []
    for index in range(n):
        game = _game(index, league=league_key)
        forecast = Forecast(
            game_id=game.game_id,
            league=league_key,
            scheduled_utc=game.scheduled_utc,
            home_name=game.home_name,
            away_name=game.away_name,
            market="moneyline",
            selection="home",
            raw_probability=probability_at(index),
            source=source,
        )
        forecasts.append(forecast)
        quotes.append(
            BookQuote(
                game_id=game.game_id,
                book="DraftKings",
                market="moneyline",
                observed_utc="2026-11-28T12:00:00Z",
                side_prices={"home": price, "away": 1.9},
                pre_match=True,
            )
        )
    if prior_roi is None:
        prior_roi = {"status": "positive", "n": 8, "roi": 0.05}
    # These fixtures price 0.62 at @1.95 — a +21% claim the live 0.15 sanity cap
    # now (rightly) refuses. The cap has its own tests; what the rest of this
    # file exercises is the gate -> receipt -> settlement -> replay contract, so
    # the cap is switched off here rather than weakened in production.
    scored = score_forecasts(
        forecasts,
        quotes,
        league=league,
        reports=reports,
        prior_roi=prior_roi,
        prior_calibration_by_market=calibration,
        policy=policy or GatePolicy(max_claimed_edge=None),
    )
    return league, [pick_row(forecast, DAY) for forecast in scored]


def _freeze(tmp_path: Path, rows, *, league, legs: int = 2, limit: int = 1):
    eligible = eligible_rows(rows, policy=GatePolicy())
    tickets = build_accas(eligible, legs=legs, limit=limit)
    policy = {
        "requested_legs": legs,
        "limit": limit,
        "min_leg_odds": 1.20,
        "max_leg_odds": 3.00,
        "price_weight": 0.15,
        "allow_provisional": False,
        "require_disjoint_legs": True,
        "forbid_conflicting_game_sides": True,
    }
    receipt = freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=rows,
        accas=tickets,
        selection_policy=policy,
        decision_state={"status": "frozen", "planned_cutoff_utc": "2026-11-28T14:00:00Z"},
    )
    return receipt, tickets


def _three_market_board(games: int = 67, league_key: str = "nhl"):
    """A real-sized board: ``games`` fixtures, each with three priced markets.

    Priced the way a live board is priced — a short moneyline favourite, and
    spread/total legs near even money. Pairs of favourites sit *below* the acca
    floor, so they dominate any confidence-ranked walk and starve it.
    """
    league = LEAGUES[league_key]
    surfaces = (
        ("moneyline", "home", None, 1.50, 0.78, 32),
        ("spread", "home", -1.5, 1.92, 0.55, 22),
        ("total", "over", 5.5, 1.98, 0.53, 21),
    )
    reports = {}
    for market, _selection, _line, _price, probability, wins in surfaces:
        segment = (league_key, market, "full_game", SOURCE)
        book = CalibrationBook()
        for index in range(40):
            book.add(
                segment,
                probability,
                1 if index < wins else 0,
                "2026-11-01",
                f"{market}{index}",
            )
        reports[segment] = book.report(segment, DAY)

    forecasts, quotes = [], []
    for index in range(games):
        game = _game(index, league=league_key)
        for market, selection, line, price, probability, _wins in surfaces:
            forecasts.append(
                Forecast(
                    game_id=game.game_id,
                    league=league_key,
                    scheduled_utc=game.scheduled_utc,
                    home_name=game.home_name,
                    away_name=game.away_name,
                    market=market,
                    selection=selection,
                    line=line,
                    raw_probability=probability,
                    source=SOURCE,
                )
            )
            other = "away" if market in {"moneyline", "spread"} else "under"
            quotes.append(
                BookQuote(
                    game_id=game.game_id,
                    book="DraftKings",
                    market=market,
                    observed_utc="2026-11-28T12:00:00Z",
                    side_prices={selection: price, other: 2.05},
                    line=line,
                    pre_match=True,
                )
            )
    scored = score_forecasts(
        forecasts,
        quotes,
        league=league,
        reports=reports,
        prior_roi={"status": "positive", "n": 8, "roi": 0.05},
        # See ``_pool``: a synthetic board prices edges the live cap refuses.
        policy=GatePolicy(max_claimed_edge=None),
    )
    return league, [pick_row(forecast, DAY) for forecast in scored]


def test_a_sixty_seven_fixture_board_still_returns_three_acca_lines():
    """P0-N1: the acca walk starved to zero on every slate of 46+ fixtures.

    The cheapest pairs on a big board are two short favourites, whose combined
    price sits under the ``@3.00`` floor. A bounded best-first walk spent its
    whole budget inside that useless region; with two legs the space is small
    enough to enumerate, so the floor can no longer hide the in-band pairs.
    """
    league, rows = _three_market_board()
    assert len(rows) == 201
    eligible = eligible_rows(rows, policy=GatePolicy())
    tickets = build_accas(
        eligible,
        legs=2,
        limit=3,
        min_combined_odds=3.00,
        max_combined_odds=4.50,
    )
    assert len(tickets) == 3, "a 67-fixture slate must still fill the lane"
    for ticket in tickets:
        assert 3.00 <= ticket["combined_decimal_odds"] <= 4.50
        fixtures = {leg["game_id"] for leg in ticket["legs"]}
        assert len(fixtures) == 2, "two legs from one fixture are one bet"
    used = [leg["game_id"] for ticket in tickets for leg in ticket["legs"]]
    assert len(set(used)) == len(used), "frozen accas never share a fixture"


def test_gate_rejects_uncalibrated_negative_ev_and_out_of_band_prices():
    _, rows = _pool(None, report=_calibrated_report(n=10), prior_roi={"status": "positive", "n": 9, "roi": 0.02})
    reasons = set(rows[0]["eligibility"]["reasons"])
    assert "calibration_not_sufficient_for_accas" in reasons
    assert not rows[0]["eligibility"]["acca_eligible"]

    _, rows = _pool(None, price=1.50)
    assert "non_positive_expected_value" in rows[0]["eligibility"]["reasons"]

    _, rows = _pool(None, price=3.40)
    assert "price_outside_ticket_band" in rows[0]["eligibility"]["reasons"]

    _, rows = _pool(None, prior_roi={"status": "insufficient_sample", "n": 3, "roi": None})
    assert "prior_roi_insufficient_sample" in rows[0]["eligibility"]["reasons"]


def test_cold_start_is_only_admitted_when_the_lane_has_zero_settled_picks():
    _, rows = _pool(None, prior_roi={"status": "cold_start", "n": 0, "roi": None})
    assert rows[0]["eligibility"]["acca_eligible"]
    assert rows[0]["eligibility"]["cold_start_admitted"]


def test_expected_value_accounts_for_push_mass():
    assert expected_value(0.5, 0.0, 2.0) == pytest.approx(0.0)
    assert expected_value(0.5, 0.1, 2.0) > 0.0


def test_receipt_is_ma_golide_schema_compatible_and_write_once(tmp_path):
    league, rows = _pool(tmp_path)
    receipt, tickets = _freeze(tmp_path, rows, league=league)
    assert receipt is not None
    assert receipt["schema_version"] == "magolide.paper_ticket_receipt"
    assert receipt["status"] == "frozen"
    assert receipt["paper_only"] is True
    assert receipt["stake_units_per_acca"] == 1.0
    assert receipt["stake_units_per_position"] == 1.0
    for key in ("accas", "singles", "candidate_pool", "selection_policy", "ticket_decision"):
        assert key in receipt
    assert len(receipt["accas"]) == 1
    assert len(receipt["accas"][0]["legs"]) == 2
    assert receipt["accas"][0]["combined_decimal_odds"] == pytest.approx(1.95**2, rel=1e-6)

    # Fields Ma_Golide's replay loader reads directly.
    row = receipt["candidate_pool"][0]
    for key in (
        "forecast_id",
        "pick_id",
        "game_id",
        "league",
        "scheduled_utc",
        "home",
        "away",
        "market",
        "period",
        "selection",
        "raw_probability",
        "calibrated_probability",
        "book",
        "eligibility",
        "calibration",
    ):
        assert key in row
    for key in (
        "provider",
        "book",
        "observed_utc",
        "pre_match",
        "main_line",
        "frozen",
        "price_provenance",
        "selected_decimal_price",
        "side_prices",
    ):
        assert key in row["book"]
    assert row["period"] == "full_game"
    assert row["market"] == "moneyline"

    frozen_bytes = (tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json").read_bytes()
    again = freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-29T15:00:00Z",
        candidate_pool=[],
        accas=[],
    )
    assert again is not None
    assert (tmp_path / "nhl" / f"auto_tickets_{DAY}_decision.json").read_bytes() == frozen_bytes


def test_no_bet_lock_is_terminal(tmp_path):
    league, rows = _pool(tmp_path, report=_calibrated_report(n=5))
    receipt, _ = _freeze(tmp_path, rows, league=league)
    assert receipt is None
    assert (tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json").exists()
    assert freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T16:00:00Z",
        candidate_pool=rows,
        accas=[],
    ) is None


def test_settlement_grades_pool_legs_and_positions(tmp_path):
    league, rows = _pool(tmp_path, n=4)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    games = {game.game_id: game for game in (_game(index, final="win") for index in range(4))}
    report = settle_lane(tmp_path, league, games)
    assert report is not None
    assert report["settled_positions"] == 1
    assert report["wins"] == 1
    assert report["profit_units"] == pytest.approx(1.95**2 - 1)
    assert report["low_sample_flag"] is True
    day = report["history"][0]
    assert set(day["candidate_pool_outcomes"].values()) == {"win"}
    assert len(day["candidate_pool_outcomes"]) == 4
    assert day["positions"][0]["leg_outcomes"] == ["win", "win"]

    performance = json.loads(
        (tmp_path / "nhl" / "auto_tickets_performance.json").read_text()
    )
    assert performance["schema_version"] == "magolide.paper_ticket_performance"


def test_losing_leg_loses_the_acca(tmp_path):
    league, rows = _pool(tmp_path, n=4)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    first_leg = receipt["accas"][0]["legs"][0]["game_id"]
    games = {}
    for index in range(4):
        game = _game(index, final="win")
        if game.game_id == first_leg:
            game = _game(index, final="loss")
        games[game.game_id] = game
    report = settle_lane(tmp_path, league, games)
    assert report["losses"] == 1
    assert report["profit_units"] == pytest.approx(-1.0)


def test_parity_is_vacuously_true_with_no_frozen_receipt():
    parity = check_parity([])
    assert parity["parity"] is True
    assert parity["vacuous"] is True
    assert parity["checked"] == 0


def test_parity_fails_and_the_harness_exits_non_zero_on_a_tampered_receipt(tmp_path):
    import importlib.util

    league, rows = _pool(tmp_path, n=4)
    _freeze(tmp_path, rows, league=league)
    receipt_path = next(tmp_path.glob("*/auto_tickets_*_decision.json"))
    receipt = json.loads(receipt_path.read_text())
    receipt["accas"][0]["combined_decimal_odds"] = 99.0  # frozen price tampered with
    receipt["accas"][0]["legs"][0]["price_evidence"]["selected_decimal_price"] = 2.50
    receipt_path.write_text(json.dumps(receipt))

    days = load_evidence(tmp_path)
    parity = check_parity(days)
    assert parity["parity"] is False
    assert parity["mismatched"] == 1
    assert parity["vacuous"] is False

    spec = importlib.util.spec_from_file_location(
        "bullion_replay_harness", Path(__file__).resolve().parents[1] / "scripts" / "replay_harness.py"
    )
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    assert harness.main(["--parity", "--localdata", str(tmp_path), "--json"]) == 1


def test_replay_parity_and_settled_replay(tmp_path):
    league, rows = _pool(tmp_path, n=4)
    _freeze(tmp_path, rows, league=league)
    games = {game.game_id: game for game in (_game(index, final="win") for index in range(4))}
    settle_lane(tmp_path, league, games)

    days = load_evidence(tmp_path)
    assert len(days) == 1
    parity = check_parity(days)
    assert parity["parity"] is True
    assert parity["checked"] == 1 and parity["matched"] == 1

    result = replay(days, ReplaySpec())
    assert result["settled_days"] == 1
    assert result["tickets_settled"] == 1
    assert result["profit_units"] == pytest.approx(1.95**2 - 1, rel=1e-6)
    assert result["low_sample"] is True


def test_three_leg_variant_rebuilds_from_the_same_frozen_pool(tmp_path):
    league, rows = _pool(tmp_path, n=4)
    _freeze(tmp_path, rows, league=league, legs=3)
    games = {game.game_id: game for game in (_game(index, final="win") for index in range(4))}
    settle_lane(tmp_path, league, games)
    days = load_evidence(tmp_path)
    assert check_parity(days)["parity"] is True
    assert len(days[0].receipt["accas"][0]["legs"]) == 3


def test_paired_ab_refuses_a_no_op_and_reports_low_sample(tmp_path):
    league, rows = _pool(tmp_path, n=4)
    _freeze(tmp_path, rows, league=league)
    games = {game.game_id: game for game in (_game(index, final="win") for index in range(4))}
    settle_lane(tmp_path, league, games)
    days = load_evidence(tmp_path)
    no_op = compare_variants(days, ReplaySpec(), ReplaySpec())
    assert no_op["status"] == "no_op"

    real = compare_variants(days, ReplaySpec(legs=2), ReplaySpec(legs=3))
    assert real["status"] in {"ok", "insufficient", "no_op"}
    if real["status"] == "ok":
        assert real["low_sample"] is True


def test_cross_sport_merge_builds_a_cross_league_acca(tmp_path):
    nhl_league, nhl_rows = _pool(tmp_path, n=2, probabilities=[0.66, 0.60])
    _freeze(tmp_path, nhl_rows, league=nhl_league)
    nfl_league, nfl_rows = _pool(tmp_path, n=2, league_key="nfl", probabilities=[0.70, 0.58])
    _freeze(tmp_path, nfl_rows, league=nfl_league)

    days = load_evidence(tmp_path)
    assert {day.league for day in days} == {"NHL", "NFL"}
    merged = merge_days(days)
    assert len(merged) == 1
    tickets = select_tickets(merged[0], ReplaySpec(legs=2, limit=3))
    assert tickets, "a cross-sport pool must produce at least one acca"
    cross = [
        ticket
        for ticket in tickets
        if len({leg["league"] for leg in ticket["legs"]}) == 2
    ]
    assert cross, "at least one acca must span both sports"
    assert all(3.0 <= ticket["combined_decimal_odds"] <= 4.0 for ticket in cross)


def test_daily_cap_limits_tickets_without_filler_legs(tmp_path):
    league, rows = _pool(tmp_path, n=8)
    receipt, _ = _freeze(tmp_path, rows, league=league, limit=3)
    assert len(receipt["accas"]) == 3
    used_legs = [
        leg["forecast_id"] for acca in receipt["accas"] for leg in acca["legs"]
    ]
    assert len(used_legs) == len(set(used_legs)), "no leg may be reused across tickets"
    assert all(len(acca["legs"]) == 2 for acca in receipt["accas"])


def test_two_tickets_never_share_a_fixture():
    """Correlated tickets are one bet wearing two stakes.

    Six fixtures, two markets each, all inside the band. Without the fixture
    rule the second ticket happily re-uses a game the first one already bets on
    (only its wager key is spent), so the card stakes one opinion twice.
    """
    rows = []
    for game in range(6):
        rows.append(_viable_row(f"g{game}", "moneyline", 1.95, 0.56))
        rows.append(_viable_row(f"g{game}", "total", 1.95, 0.56, line=5.5, selection="over"))
    tight = build_accas(rows, legs=2, limit=3, min_combined_odds=None, max_combined_odds=None)
    assert len(tight) == 3
    used = [leg["game_id"] for ticket in tight for leg in ticket["legs"]]
    assert len(set(used)) == len(used) == 6, "three tickets, six distinct fixtures"
    assert all(
        ticket["ticket_fixture_policy"] == "no_cross_ticket_fixture_reuse" for ticket in tight
    )

    loose = build_accas(
        rows,
        legs=2,
        limit=3,
        min_combined_odds=None,
        max_combined_odds=None,
        require_disjoint_games=False,
    )
    assert len(loose) == 3
    assert len({leg["game_id"] for ticket in loose for leg in ticket["legs"]}) < 6


def test_the_combined_odds_floor_is_off_by_default_and_none_safe():
    """``None`` means "no floor" everywhere a combined band is evaluated."""
    from bullion.tickets import DEFAULT_MAX_COMBINED_ODDS, DEFAULT_MIN_COMBINED_ODDS

    assert DEFAULT_MIN_COMBINED_ODDS is None
    assert DEFAULT_MAX_COMBINED_ODDS == 5.00

    rows = [
        _leg_row(0, price=1.35, probability=0.78),
        _leg_row(1, price=1.40, probability=0.76),
    ]
    # A pair at @1.89 was unrepresentable under the old 3.30 floor.
    tickets = build_accas(rows, legs=2, limit=1, min_combined_odds=None, max_combined_odds=5.0)
    assert len(tickets) == 1
    assert tickets[0]["combined_decimal_odds"] == pytest.approx(1.89)
    # No floor, no ceiling: still safe, still one ticket.
    unbounded = build_accas(rows, legs=2, limit=1, min_combined_odds=None, max_combined_odds=None)
    assert len(unbounded) == 1
    # The ceiling is still a ceiling when it is set.
    assert build_accas(rows, legs=2, limit=1, min_combined_odds=None, max_combined_odds=1.50) == []


def test_performance_ledger_prints_one_model_vs_book_brier_line(tmp_path):
    """One summary line for the model-vs-book Brier, never leg-level rows."""
    league, rows = _pool(tmp_path, n=4)
    _freeze(tmp_path, rows, league=league, limit=1)
    report = settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))

    assert report["selected_leg_n"] == 2
    assert report["selected_leg_book_brier"] is not None
    assert report["selected_leg_model_brier"] is not None
    assert report["selected_leg_brier_delta"] == pytest.approx(
        report["selected_leg_model_brier"] - report["selected_leg_book_brier"], abs=2e-6
    )
    stored = json.loads((tmp_path / "nhl" / "auto_tickets_performance.json").read_text())
    assert stored["selected_leg_book_brier"] == report["selected_leg_book_brier"]

    text = (tmp_path / "nhl" / "auto_tickets_performance.txt").read_text()
    lines = [line for line in text.splitlines() if "vs book" in line]
    assert len(lines) == 1, "exactly one Brier line, not one per leg"
    assert re.search(r"Brier \d\.\d{4} vs book \d\.\d{4} \([+-]\d\.\d{4}\)", lines[0])
    assert "SETTLED" not in text, "leg-level grade rows belong on the dated card"


def test_the_ledger_brier_line_shows_which_side_won():
    """The sign IS the message: negative beat the book, positive trailed it."""
    from bullion.tickets import _book_brier_line

    ahead = _book_brier_line(
        {
            "selected_leg_model_brier": 0.1800,
            "selected_leg_book_brier": 0.2150,
            "selected_leg_brier_delta": -0.0350,
            "selected_leg_n": 12,
        }
    )
    behind = _book_brier_line(
        {
            "selected_leg_model_brier": 0.2400,
            "selected_leg_book_brier": 0.2056,
            "selected_leg_brier_delta": 0.0344,
            "selected_leg_n": 12,
        }
    )
    assert "(-0.0350)" in ahead and "(+0.0344)" in behind
    # No literal escape survived into the text, and no abs() hides the sign.
    for line in (ahead, behind):
        assert "\\" not in line and "±" not in line
        assert re.search(r"Brier \d\.\d{4} vs book \d\.\d{4} \([+-]\d\.\d{4}\)", line)
    assert _book_brier_line({}) == "BRIER    n/a (no settled leg with a usable book price yet)"


def test_a_one_sided_leg_still_counts_in_the_ledger(tmp_path):
    """A compacted quote has a real price; the ledger keeps the settled leg."""
    league, rows = _pool(tmp_path, n=4)
    for row in rows:
        row["book"]["side_prices"] = {"home": row["book"]["side_prices"]["home"]}
    _freeze(tmp_path, rows, league=league, limit=1)
    report = settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))
    # 1 / 1.95, not a devigged number: the implied probability is all there is.
    price = 1.95
    assert report["selected_leg_n"] == 2
    # Every leg wins here, so both Briers are one squared error each.
    assert report["selected_leg_book_brier"] == pytest.approx((1 / price - 1) ** 2)
    assert report["selected_leg_model_brier"] == pytest.approx(
        (0.622692 - 1) ** 2, abs=1e-3
    )
    text = (tmp_path / "nhl" / "auto_tickets_performance.txt").read_text()
    assert "vs book" in text


def test_missing_legs_produce_no_ticket_and_no_flat_curve(tmp_path):
    league, rows = _pool(tmp_path, n=1)
    assert build_accas(eligible_rows(rows), legs=2) == []
    days = load_evidence(tmp_path)
    assert days == []
    empty = replay(days, ReplaySpec())
    assert empty["settled_days"] == 0
    assert empty["mean_daily_log_growth"] is None
    assert "zero settled bet-days" in empty["note"]


def test_roi_band_requires_samples_and_recency():
    empty = roi_band([], as_of_day=DAY)
    assert empty["status"] == "cold_start"
    # The one admission that spends no evidence says so out loud.
    assert empty["flag"] == "prior_roi_cold_start_provisional"
    assert empty["provisional"] is True
    few = [("2026-11-01", 1.9, "win")] * (MIN_ROI_SAMPLES - 1)
    assert roi_band(few, as_of_day=DAY)["status"] == "insufficient_sample"
    wins = [("2026-11-01", 1.9, "win")] * MIN_ROI_SAMPLES
    band = roi_band(wins, as_of_day=DAY)
    assert band["status"] == "positive"
    assert band["minimum_samples"] == MIN_ROI_SAMPLES
    losses = [("2026-11-01", 1.9, "loss")] * MIN_ROI_SAMPLES
    assert roi_band(losses, as_of_day=DAY)["status"] == "non_positive"


def test_a_four_win_one_loss_run_at_short_prices_is_not_admitted():
    """4W-1L @1.80 is +0.44 unshrunk — and still not evidence of an edge."""
    run = [("2026-11-01", 1.80, "win")] * 4 + [("2026-11-01", 1.80, "loss")]
    band = roi_band(run, as_of_day=DAY)
    assert band["status"] == "insufficient_sample"
    # Pad the count, keep the shape: now it has the samples, so it must clear
    # BOTH floors. 15W-5L at @1.35 is +0.25 units over 20 stakes — the raw band
    # is positive, and it still dies on the shrunk floor (+0.01 < +0.02).
    padded = [("2026-11-01", 1.35, "win")] * 15 + [("2026-11-01", 1.35, "loss")] * 5
    thin = roi_band(padded, as_of_day=DAY)
    assert thin["status"] == "non_positive"
    assert thin["unshrunk_profit"] > 0.0, "the raw band made money; the floor is what refused it"
    assert thin["roi"] <= 0.02
    assert thin["minimum_shrunk_roi"] == 0.02
    # Twenty short-priced wins is a real band, and it clears both floors.
    wins = [("2026-11-01", 1.80, "win")] * 20
    assert roi_band(wins, as_of_day=DAY)["status"] == "positive"


def test_card_renders_sast_and_paper_only_language(tmp_path):
    league, rows = _pool(tmp_path)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    card = render_card(receipt)
    assert "SAST" in card
    assert "paper only" in card.lower()
    assert "No profit, edge, or readiness claim" in card
    assert "named-book pre-tip only" in card
    assert "calibrated n>=30" in card
    # Nothing settled yet, so every leg and the ticket itself stay PENDING.
    assert "⏳ PENDING" in card
    assert "FINAL" not in card


def test_settled_card_moves_to_the_lane_root_and_shows_the_result(tmp_path):
    """The dated card is a lane-root view that refreshes; the receipt is frozen."""
    league, rows = _pool(tmp_path)
    _freeze(tmp_path, rows, league=league)
    lane = tmp_path / "nhl"
    receipt_path = lane / f"auto_tickets_{DAY}_decision.json"
    frozen_bytes = receipt_path.read_bytes()

    settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))

    assert not (lane / "cards").exists(), "the card no longer hides inside cards/"
    card = (lane / f"auto_tickets_{DAY}.txt").read_text()
    assert card.startswith(f"BULLION PAPER TICKETS — NHL {DAY}")
    assert "CURRENT PAPER BANK (all dates): 102." in card
    assert "✅ WIN" in card
    assert "FINAL 4-1" in card, "a settled leg carries its official score"
    assert "⏳ PENDING" not in card, "no frozen PENDING may outlive a result"
    assert "net +2." in card
    assert receipt_path.read_bytes() == frozen_bytes, "the receipt itself is immutable"


def _stub_leg(*, game_id: str, selection: str = "home", price: float = 1.95, outcome=None) -> dict:
    return {
        "game_id": game_id,
        "home": "Home 1",
        "away": "Away 1",
        "scheduled_utc": "2026-11-28T18:00:00Z",
        "market": "moneyline",
        "selection": selection,
        "line": None,
        "calibrated_probability": 0.62,
        "grade_status": outcome or "pending",
        "outcome": outcome,
        "book": {"book": "DraftKings", "selected_decimal_price": price},
    }


def _stub_position(*, status: str, profit, legs, odds: float = 1.90, stake: float = 1.0) -> dict:
    return {
        "ticket_type": "acca",
        "grade_status": status,
        "profit_units": profit,
        "stake_units": stake,
        "combined_decimal_odds": odds,
        "estimated_joint_win_probability": 0.5,
        "leg_count": len(legs),
        "legs": legs,
        "bookmakers": ["DraftKings"],
    }


def _stub_report() -> dict:
    settled_legs = [_stub_leg(game_id="g1", outcome="win"), _stub_leg(game_id="g2", outcome="win")]
    pending_legs = [_stub_leg(game_id="g3"), _stub_leg(game_id="g4")]
    return {
        "schema_version": "magolide.paper_ticket_performance",
        "league": "NHL",
        "settled_positions": 1,
        "pending_positions": 1,
        "wins": 1,
        "losses": 0,
        "pushes": 0,
        "hit_rate": 1.0,
        "settled_stake_units": 1.0,
        "profit_units": 0.9,
        "roi": 0.9,
        "low_sample_flag": True,
        "low_sample_note": "[LOW SAMPLE: n < 30] no profit, edge, or readiness claim is supported",
        "history": [
            {
                "date": "2026-11-26",
                "decision_id": "dec-nobet",
                "frozen_at": "2026-11-26T14:00:00Z",
                "status": "frozen_no_bet",
                "positions": [],
            },
            {
                "date": "2026-11-27",
                "decision_id": "dec-win",
                "frozen_at": "2026-11-27T14:00:00Z",
                "status": "frozen",
                "positions": [
                    _stub_position(status="win", profit=0.9, legs=settled_legs, odds=1.90)
                ],
            },
            {
                "date": "2026-11-28",
                "decision_id": "dec-held",
                "frozen_at": "2026-11-28T14:00:00Z",
                "status": "frozen",
                "positions": [
                    _stub_position(status="pending", profit=None, legs=pending_legs, odds=3.80)
                ],
            },
        ],
    }


def test_performance_render_tracks_bank_record_bet_days_and_held():
    report = _stub_report()
    text = render_performance(report)

    assert text.startswith("BULLION AUTO-TICKETS (ROLLING) — NHL paper performance")
    # 100-unit base, +0.900 banked, the held ticket's stake reserved at cost.
    assert "BANK     100.900 units   x1.009 of the 100-unit base" in text
    assert "CAPITAL  99.900 free / 1.000 reserved paper units" in text
    assert "RECORD   ✅ WIN 1W (100.0% hit) · ROI +90.0%" in text
    assert "OPEN     1 held paper positions · 2 awaiting legs in open tickets" in text
    assert "LEGS     2 settled legs across 1 settled positions" in text
    assert "[LOW SAMPLE: n < 30]" in text

    # BET-DAYS, oldest first: the no-bet day, the settled day, then the held one.
    assert "BET-DAYS, oldest first (3)" in text
    table = text.split("BET-DAYS, oldest first (3)")[1].split("\n\n")[0]
    rows = [line for line in table.splitlines() if line.strip()]
    assert [row.split()[0] for row in rows] == ["2026-11-26", "2026-11-27", "2026-11-28"]
    assert rows[0].split()[1] == "—", "a no-bet day has no record to show"
    assert "1W-0L" in rows[1] and "staked 1.000" in rows[1]
    assert "returned 1.900" in rows[1] and "net +0.900" in rows[1]
    assert "bank* 100.900" in rows[1]
    assert "pending 1.000" in rows[2] and "bank* 100.900" in rows[2]

    held = text.split("HELD (not yet settled; stake counted as committed)")[1]
    held = held.split("NOTES")[0]
    assert "ACCA #1 @3.800 stake 1.000 · receipt dec-held" in held
    assert "TIP-OFF Sat 2026-11-28 20:00 SAST" in held
    assert "@1.950" in held and "DraftKings" in held and "⏳ PENDING" in held

    # The ledger is day-level: settled leg detail lives on the dated card only,
    # so the rolling view must not dump the last few settled days again. (The
    # RECORD line's ✅ WIN badge is a count, not a leg dump, and stays.)
    assert "SETTLED" not in text
    assert "· ✅ WIN · net +0.900u" not in text
    assert "net +0.900u" not in text

    assert render_performance(report) == text, "rendering is deterministic"


def test_performance_render_is_empty_before_any_receipt():
    text = render_performance({"league": "NHL", "history": []})
    assert "BANK     100.000 units" in text
    assert "RECORD   no settled paper positions yet" in text
    assert "BET-DAYS, oldest first (0)" in text
    assert "HELD (not yet settled; stake counted as committed)\n  None." in text
    assert "SETTLED" not in text, "no settled-leg dump, even with nothing settled"


def _three_way_pool(
    n: int = 4,
    *,
    selection: str = "home",
    probability: float = 0.55,
    leg_price: float = 1.95,
):
    """A soccer lane priced by a real three-way quote (draw included).

    The calibration segment is pooled over the three outcomes, which is what a
    1X2 market actually is: a single-outcome draw segment at p~0.3 would score a
    Brier that says nothing about the home/away prices being booked.
    """
    league = LEAGUES["eng.1"]
    source = "dixon_coles"
    segment = (league.key, "moneyline", "full_game", source)
    book = CalibrationBook()
    for index in range(40):
        book.add(segment, 0.55, 1 if index < 22 else 0, "2026-11-01", f"hist{index}")
        book.add(segment, 0.26, 1 if index < 10 else 0, "2026-11-01", f"hist{index}")
        book.add(segment, 0.19, 1 if index < 8 else 0, "2026-11-01", f"hist{index}")
    reports = {segment: book.report(segment, DAY)}

    forecasts, quotes = [], []
    for index in range(n):
        game = _game(index, league=league.key)
        forecasts.append(
            Forecast(
                game_id=game.game_id,
                league=league.key,
                scheduled_utc=game.scheduled_utc,
                home_name=game.home_name,
                away_name=game.away_name,
                market="moneyline",
                selection=selection,
                raw_probability=probability,
                alternative_probabilities={"home": 0.55, "draw": 0.26, "away": 0.19},
                source=source,
            )
        )
        prices = {"home": leg_price, "draw": 3.40, "away": 4.20}
        prices[selection] = leg_price
        quotes.append(
            BookQuote(
                game_id=game.game_id,
                book="DraftKings",
                market="moneyline",
                observed_utc="2026-11-28T09:30:00Z",
                side_prices=prices,
                pre_match=True,
            )
        )
    scored = score_forecasts(
        forecasts,
        quotes,
        league=league,
        reports=reports,
        prior_roi={"status": "positive", "n": 8, "roi": 0.05},
        # See ``_pool``: a synthetic board prices edges the live cap refuses.
        policy=GatePolicy(max_claimed_edge=None),
    )
    return league, [pick_row(forecast, DAY) for forecast in scored]


def test_three_way_quote_prices_a_home_leg_and_freezes_within_the_band(tmp_path):
    league, rows = _three_way_pool()
    eligible = eligible_rows(rows, policy=GatePolicy())
    assert eligible, "calibrated 0.55 at 1.95 is +EV behind a named-book quote"
    assert all(row["book"]["side_prices"]["draw"] == pytest.approx(3.40) for row in eligible), (
        "the quote carries the draw price, so the moneyline is a genuine three-way price"
    )

    tickets = build_accas(eligible, legs=2, limit=1, min_combined_odds=3.00, max_combined_odds=4.50)
    assert len(tickets) == 1
    ticket = tickets[0]
    assert 3.00 <= ticket["combined_decimal_odds"] <= 4.50
    assert all(leg["selection"] == "home" for leg in ticket["legs"])
    assert all(
        leg["book"]["selected_decimal_price"] == pytest.approx(1.95) for leg in ticket["legs"]
    )

    receipt, _ = _freeze(tmp_path, rows, league=league)
    assert receipt["schema_version"] == "magolide.paper_ticket_receipt"
    assert [leg["selection"] for leg in receipt["accas"][0]["legs"]] == ["home", "home"]
    assert all(
        leg["price_evidence"]["selected_decimal_price"] == pytest.approx(1.95)
        for leg in receipt["accas"][0]["legs"]
    )

    finals = {}
    for row in rows:
        game = _game(0, league="eng.1")
        game.game_id = row["game_id"]
        game.actual = ActualResult(home_score=2, away_score=1)
        game.status = Status.FINAL
        finals[game.game_id] = game
    report = settle_lane(tmp_path, league, finals)
    assert report["settled_positions"] == 1
    assert report["wins"] == 1


def test_a_draw_leg_is_priced_but_the_leg_band_keeps_it_off_the_ticket(tmp_path):
    """A draw is quotable and gradable; it is the [1.20, 3.00] band that excludes it."""
    league, rows = _three_way_pool(selection="draw", probability=0.28, leg_price=3.40)
    row = rows[0]
    assert row["book"]["selected_decimal_price"] == pytest.approx(3.40)
    assert row["book"]["side_prices"]["draw"] == pytest.approx(3.40)
    assert row["eligibility"]["brier_cap"] == 0.22
    eligible = eligible_rows(rows, policy=GatePolicy())
    assert eligible == []
    assert "price_outside_ticket_band" in row["eligibility"]["reasons"]


def test_draw_selection_loses_when_the_game_is_not_level():
    from bullion.tickets import resolve_outcome

    assert resolve_outcome("moneyline", "draw", None, 2.0, 2.0) == "win"
    assert resolve_outcome("moneyline", "draw", None, 2.0, 1.0) == "loss"
    assert resolve_outcome("moneyline", "home", None, 2.0, 2.0) == "loss"


# ---------------------------------------------------------------------------
# Silent-stall regressions: the ROI band and the no-bet lock (2026-11-26 audit)
# ---------------------------------------------------------------------------


def _final_games(game_ids, *, home_score: int = 4, away_score: int = 1) -> dict:
    games = {}
    for game_id in game_ids:
        game = _game(0)
        game.game_id = game_id
        game.actual = ActualResult(home_score=home_score, away_score=away_score)
        game.status = Status.FINAL
        games[game_id] = game
    return games


def test_settled_pick_history_counts_only_the_model_side(tmp_path):
    """Bug 3: grading both sides made ROI identically the bookmaker's vig."""
    league, rows = _pool(tmp_path, n=1)  # home @1.95, calibrated p=0.62 (+EV)
    home = rows[0]
    away = json.loads(json.dumps(home))
    away.update(
        {
            "forecast_id": "fid-away",
            "pick_id": "fid-away",
            "selection": "away",
            "calibrated_probability": 0.35,
            "raw_probability": 0.35,
            "book": {**home["book"], "selected_decimal_price": 1.95},
        }
    )
    freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=[home, away],
        accas=[],
        selection_policy={"min_leg_odds": 1.20, "max_leg_odds": 3.00},
        decision_state={"status": "frozen_no_bet"},
    )
    settle_lane(tmp_path, league, _final_games([home["game_id"]]))

    from bullion.tickets import settled_pick_history

    picks = settled_pick_history(tmp_path, league)
    assert picks == [(DAY, pytest.approx(1.95), "win")], (
        "the -EV away side must never enter the ROI band"
    )


def test_a_postponed_fixture_is_counted_once_by_prior_roi(tmp_path):
    """P2-N3: a refrozen postponement is the same wager, not a second pick.

    The fixture is pushed to a later day, refunded at the first freeze and
    frozen again on the new date at a new price. Two receipts, one fixture: the
    ROI band must see one settled pick, at the price that was actually staked.
    """
    from bullion.tickets import settled_pick_history

    league, rows = _pool(tmp_path, n=3)
    policy = {"min_leg_odds": 1.20, "max_leg_odds": 3.00}
    first = rows[0]
    freeze_receipt(
        tmp_path,
        league=league,
        day="2026-11-28",
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=[first],
        accas=[],
        selection_policy=policy,
    )
    refrozen = json.loads(json.dumps(first))
    refrozen.update({"date": "2026-11-29", "forecast_id": "fid-refrozen", "pick_id": "fid-refrozen"})
    refrozen["book"].update(
        {"observed_utc": "2026-11-29T12:00:00Z", "selected_decimal_price": 2.05}
    )
    freeze_receipt(
        tmp_path,
        league=league,
        day="2026-11-29",
        captured_utc="2026-11-29T15:00:00Z",
        candidate_pool=[refrozen],
        accas=[],
        selection_policy=policy,
    )
    settle_lane(tmp_path, league, _final_games([first["game_id"]]))

    picks = settled_pick_history(tmp_path, league)
    assert picks == [("2026-11-28", pytest.approx(1.95), "win")], (
        "one fixture contributes one pick, at the price of its first freeze"
    )


def test_no_bet_lock_preserves_and_grades_its_pool(tmp_path):
    """Bug 4: a no-bet lock used to discard the pool, so nothing accrued."""
    league, rows = _pool(tmp_path, n=4, report=_calibrated_report(n=5))
    receipt, _ = _freeze(tmp_path, rows, league=league)
    assert receipt is None
    no_bet_path = tmp_path / "nhl" / f"auto_tickets_{DAY}_no_bet.json"
    no_bet = json.loads(no_bet_path.read_text())
    assert no_bet["schema_version"] == "magolide.no_bet_decision"
    assert len(no_bet["candidate_pool"]) == 4
    assert no_bet["selection_policy"]["requested_legs"] == 2
    assert no_bet["positions"] == []
    assert no_bet["decision_id"]

    report = settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))
    day = next(item for item in report["history"] if item["date"] == DAY)
    assert day["status"] == "frozen_no_bet"
    assert day["positions"] == []
    assert len(day["candidate_pool_outcomes"]) == 4
    assert set(day["candidate_pool_outcomes"].values()) == {"win"}
    # A no-bet day moves ticket P&L by exactly nothing.
    assert report["settled_positions"] == 0
    assert report["profit_units"] == 0.0


def test_no_bet_day_replays_as_a_zero_ticket_day_with_parity(tmp_path):
    league, rows = _pool(tmp_path, n=4, report=_calibrated_report(n=5))
    _freeze(tmp_path, rows, league=league)
    settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))

    days = load_evidence(tmp_path)
    assert len(days) == 1, "a no-bet lock with a frozen pool is replayable evidence"
    assert days[0].candidate_pool
    parity = check_parity(days)
    assert parity["parity"] is True, parity["mismatches"]
    assert parity["checked"] == 1 and parity["matched"] == 1
    result = replay(days, ReplaySpec())
    assert result["no_ticket_days"] == 1
    assert result["settled_days"] == 0

    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "bullion_replay_harness",
        Path(__file__).resolve().parents[1] / "scripts" / "replay_harness.py",
    )
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    assert harness.main(["--parity", "--localdata", str(tmp_path), "--json"]) == 0


def test_prior_roi_escapes_insufficient_sample_through_no_bet_pools(tmp_path):
    """n < floor must be escapable: graded no-bet pools keep adding picks.

    Day 1 settles part of the floor and freezes no-bet (blocked by
    ``prior_roi_insufficient_sample``). Without grading that day's pool, day 2
    would freeze no-bet for the same reason, add nothing, and deadlock forever.
    """
    from bullion.tickets import settled_pick_history

    half = MIN_ROI_SAMPLES // 2
    league, rows = _pool(tmp_path, n=MIN_ROI_SAMPLES + 2)
    games = _final_games([row["game_id"] for row in rows])
    policy = {"min_leg_odds": 1.20, "max_leg_odds": 3.00}

    freeze_receipt(
        tmp_path,
        league=league,
        day="2026-11-26",
        captured_utc="2026-11-26T15:00:00Z",
        candidate_pool=rows[:half],
        accas=[],
        selection_policy=policy,
    )
    settle_lane(tmp_path, league, games)
    blocked = roi_band(settled_pick_history(tmp_path, league), as_of_day="2026-11-28")
    assert blocked["status"] == "insufficient_sample"
    assert blocked["n"] == half

    freeze_receipt(
        tmp_path,
        league=league,
        day="2026-11-27",
        captured_utc="2026-11-27T15:00:00Z",
        candidate_pool=rows[half:],
        accas=[],
        selection_policy=policy,
    )
    settle_lane(tmp_path, league, games)
    escaped = roi_band(settled_pick_history(tmp_path, league), as_of_day="2026-11-29")
    assert escaped["n"] == MIN_ROI_SAMPLES + 2
    assert escaped["status"] in {"positive", "non_positive"}, escaped


def test_harness_reports_no_bet_days_explicitly(tmp_path):
    import importlib.util

    league, rows = _pool(tmp_path, n=4, report=_calibrated_report(n=5))
    _freeze(tmp_path, rows, league=league)
    settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))
    spec = importlib.util.spec_from_file_location(
        "bullion_replay_harness",
        Path(__file__).resolve().parents[1] / "scripts" / "replay_harness.py",
    )
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    days = harness.load_evidence(tmp_path)
    assert len(days) == 1
    report_meta = harness.check_parity(days)
    assert report_meta["checked"] == 1 and report_meta["parity"] is True


def test_no_bet_pool_feeds_counterfactual_replay_at_parity(tmp_path):
    """A declined pool is still replayable evidence, not a dead end.

    Four eligible legs at 2.20 combine to 4.84 for two legs, outside the frozen
    [3.00, 4.50] acca band — a genuine no-bet at parity. Widening that band in
    the replay harness then has to be able to bet the same frozen pool.

    The price is 2.20 rather than the 2.90 this test used to use: at a 0.62
    calibrated probability that was a +80% claimed edge, i.e. exactly the broken
    input ``MAX_CLAIMED_EDGE`` now rejects, so no leg would have been eligible.
    """
    league, rows = _pool(tmp_path, n=4, price=2.20)
    policy = {
        "requested_legs": 2,
        "limit": 1,
        "min_leg_odds": 1.20,
        "max_leg_odds": 3.00,
        "price_weight": 0.15,
        "min_combined_odds": 3.00,
        "max_combined_odds": 4.50,
    }
    eligible = eligible_rows(rows, policy=GatePolicy())
    assert len(eligible) == 4
    assert build_accas(
        eligible, legs=2, limit=1, min_combined_odds=3.00, max_combined_odds=4.50
    ) == []

    assert (
        freeze_receipt(
            tmp_path,
            league=league,
            day=DAY,
            captured_utc="2026-11-28T15:00:00Z",
            candidate_pool=rows,
            accas=[],
            selection_policy=policy,
            decision_state={"status": "frozen_no_bet", "planned_cutoff_utc": "2026-11-28T14:00:00Z"},
        )
        is None
    )
    settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))

    days = load_evidence(tmp_path)
    assert check_parity(days)["parity"] is True
    frozen = replay(days, ReplaySpec())
    assert frozen["no_ticket_days"] == 1 and frozen["settled_days"] == 0

    wide = replay(days, ReplaySpec(min_combined_odds=0.0, max_combined_odds=1_000_000.0))
    assert wide["settled_days"] == 1
    assert wide["tickets_settled"] == 1
    assert wide["profit_units"] > 0


def _level_game(game_id: str = "nfl-tie", *, league: str = "nfl", home=20.0, away=20.0) -> Game:
    game = Game(
        game_id=game_id,
        league=league,
        season="2026",
        home_team_id="h1",
        away_team_id="a1",
        home_name="Home Club",
        away_name="Away Club",
        scheduled_utc="2026-11-28T18:00:00Z",
        status=Status.FINAL,
        actual=ActualResult(home_score=home, away_score=away),
    )
    return game


def test_a_two_way_moneyline_tie_pushes_and_a_three_way_tie_is_a_draw():
    from bullion.tickets import resolve_outcome

    for selection in ("home", "away"):
        assert resolve_outcome("moneyline", selection, None, 20.0, 20.0, has_draw=False) == "push"
    assert resolve_outcome("moneyline", "draw", None, 20.0, 20.0, has_draw=True) == "win"
    assert resolve_outcome("moneyline", "home", None, 20.0, 20.0, has_draw=True) == "loss"
    assert resolve_outcome("moneyline", "home", None, 24.0, 20.0, has_draw=False) == "win"
    assert resolve_outcome("moneyline", "away", None, 24.0, 20.0, has_draw=False) == "loss"


def _nfl_leg(forecast_id: str, game_id: str, *, price: float = 1.95) -> dict:
    return {
        "forecast_id": forecast_id,
        "pick_id": forecast_id,
        "game_id": game_id,
        "league": "nfl",
        "market": "moneyline",
        "period": "full_game",
        "selection": "home",
        "line": None,
        "raw_probability": 0.6,
        "calibrated_probability": 0.62,
        "push_probability": 0.0,
        "eligibility": {"acca_eligible": True, "reasons": []},
        "book": {
            "book": "DraftKings",
            "selected_decimal_price": price,
            "side_prices": {"home": price, "away": 1.9},
        },
    }


def test_a_pushed_leg_leaves_the_rest_of_the_acca_live(tmp_path):
    """A two-way tie voids one leg; the other leg still settles at its own price."""
    league = LEAGUES["nfl"]
    legs = [_nfl_leg("fid-tie", "nfl-tie"), _nfl_leg("fid-win", "nfl-win")]
    freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=[dict(leg) for leg in legs],
        accas=[
            {
                "acca_id": "acca-1",
                "legs": [dict(leg) for leg in legs],
                "leg_count": 2,
                "combined_decimal_odds": 1.95 * 1.95,
                "estimated_joint_win_probability": 0.38,
                "stake_units": 1.0,
            }
        ],
        selection_policy={"min_leg_odds": 1.20, "max_leg_odds": 3.00},
    )
    games = {
        "nfl-tie": _level_game("nfl-tie"),
        "nfl-win": _level_game("nfl-win", home=27.0, away=17.0),
    }
    report = settle_lane(tmp_path, league, games)

    position = report["history"][0]["positions"][0]
    assert position["leg_outcomes"] == ["push", "win"]
    assert position["push_legs"] == 1
    assert position["effective_decimal_odds"] == pytest.approx(1.95)
    assert position["profit_units"] == pytest.approx(0.95)
    assert report["profit_units"] == pytest.approx(0.95)

    all_push = {
        "nfl-tie": _level_game("nfl-tie"),
        "nfl-win": _level_game("nfl-win", home=20.0, away=20.0),
    }
    report = settle_lane(tmp_path, league, all_push)
    position = report["history"][0]["positions"][0]
    assert position["grade_status"] == "push"
    assert position["profit_units"] == 0.0


def _viable_row(
    game_id: str,
    market: str,
    price: float,
    probability: float,
    *,
    line: float | None = None,
    selection: str = "home",
) -> dict:
    return {
        "forecast_id": f"{game_id}-{market}-{selection}",
        "pick_id": f"{game_id}-{market}-{selection}",
        "game_id": game_id,
        "league": "nfl",
        "market": market,
        "period": "full_game",
        "selection": selection,
        "line": line,
        "raw_probability": probability,
        "calibrated_probability": probability,
        "push_probability": 0.0,
        "eligibility": {"acca_eligible": True, "reasons": []},
        "book": {
            "book": "DraftKings",
            "selected_decimal_price": price,
            "side_prices": {selection: price, "away": 1.9, "under": 1.9},
        },
    }


def test_eligible_rows_keeps_the_priced_markets_an_acca_needs():
    """One row per game discarded exactly the legs that reach the @3.00 floor."""
    rows = []
    for index in range(4):
        game = f"game{index}"
        rows.append(_viable_row(game, "moneyline", 1.30, 0.80))
        rows.append(_viable_row(game, "spread", 1.95, 0.55, line=-2.5))
    eligible = eligible_rows(rows, policy=GatePolicy())

    assert len(eligible) == 8, "both the favourite and the spread stay available"
    tickets = build_accas(
        eligible,
        legs=2,
        limit=1,
        min_combined_odds=3.00,
        max_combined_odds=4.50,
    )
    assert tickets, "two @1.95 legs combine to @3.80, inside the band"
    ticket = tickets[0]
    assert ticket["combined_decimal_odds"] == pytest.approx(1.95**2)
    assert {leg["market"] for leg in ticket["legs"]} == {"spread"}
    assert len({leg["game_id"] for leg in ticket["legs"]}) == 2


def test_acca_assembly_refuses_two_legs_from_one_fixture():
    """Same-game exclusivity is enforced where the combination is built."""
    rows = [
        _viable_row("one-game", "moneyline", 1.30, 0.80),
        _viable_row("one-game", "spread", 1.95, 0.55, line=-2.5),
    ]
    assert build_accas(rows, legs=2, min_leg_odds=1.20, max_leg_odds=3.00) == []


def test_roi_band_ignores_pushed_picks():
    wins = [("2026-11-01", 1.20, "win")] * 5
    losses = [("2026-11-01", 1.90, "loss")] * 2
    baseline = roi_band(wins + losses, as_of_day=DAY)
    with_pushes = roi_band(wins + losses + [("2026-11-01", 1.95, "push")] * 20, as_of_day=DAY)

    assert with_pushes == baseline, "a push returns its own stake; it is not evidence"
    assert baseline["n"] == 7


def test_replay_settles_a_ticket_even_when_a_same_day_leg_is_pending():
    from bullion.replay import DayEvidence

    pool = []
    for index in range(4):
        pool.append(_viable_row(f"game{index}", "moneyline", 1.95, 0.70))
    day = DayEvidence(
        date=DAY,
        lane="nfl",
        league="NFL",
        decision_id="d1",
        frozen_at="2026-11-28T15:00:00Z",
        receipt={"schema_version": "magolide.paper_ticket_receipt"},
        candidate_pool=pool,
        selection_policy={"requested_legs": 2, "limit": 2},
        outcomes_by_fid={},
    )
    rebuilt = select_tickets(day, ReplaySpec(legs=2, limit=2))
    assert len(rebuilt) == 2
    settled_ids = {leg["forecast_id"] for leg in rebuilt[0]["legs"]}
    day.outcomes_by_fid = {forecast_id: "win" for forecast_id in settled_ids}

    result = replay([day], ReplaySpec(legs=2, limit=2))
    assert result["tickets_settled"] == 1
    assert result["pending_days"] == 1
    assert result["settled_days"] == 1, "one settled ticket is a settled day"
    assert result["profit_units"] == pytest.approx(1.95**2 - 1.0, rel=1e-6)


# ---------------------------------------------------------------------------
# Option 1 (exact Kelly log-growth ranking) + Option A (two-tier edge tripwire)
# ---------------------------------------------------------------------------


def _leg_row(
    index: int,
    *,
    price: float,
    probability: float,
    market: str = "moneyline",
    selection: str = "home",
    line=None,
    game_id=None,
    period: str = "full_game",
):
    """A minimal row that ``build_accas`` accepts, priced like a real leg."""
    return {
        "forecast_id": f"f{index}-{market}-{selection}",
        "league": "nhl",
        "game_id": game_id if game_id is not None else f"g{index}",
        "market": market,
        "period": period,
        "selection": selection,
        "line": line,
        "scheduled_utc": "2026-11-28T18:00:00Z",
        "raw_probability": probability,
        "calibrated_probability": probability,
        "book": {"book": "TestBook", "selected_decimal_price": price},
    }


def _leg_keys(ticket):
    return [
        (leg["game_id"], leg["market"], leg["selection"], leg.get("line"))
        for leg in ticket["legs"]
    ]


def test_kelly_log_growth_is_exact_full_kelly():
    """``g*`` must be the real log growth of the full-Kelly stake, not a proxy."""
    growth = kelly_log_growth(1.05 / 1.30, 1.30)
    assert growth == pytest.approx(0.004346, abs=1e-6)
    assert kelly_log_growth(1.05 / 3.00, 3.00) == pytest.approx(0.000620, abs=1e-6)
    assert growth / kelly_log_growth(1.05 / 3.00, 3.00) == pytest.approx(7.01, abs=0.01)

    # Rebuild g* from the reported stake fraction: same number to float noise.
    # The win branch grows by f*(O-1), not by f; that is the whole point of
    # scoring the *stake*, not the price.
    for probability, price in ((0.60, 1.80), (0.45, 2.50), (0.30, 4.20)):
        fraction = kelly_stake_fraction(probability, price)
        assert 0.0 < fraction < 1.0
        rebuilt = probability * math.log(1.0 + fraction * (price - 1.0)) + (
            1.0 - probability
        ) * math.log(1.0 - fraction)
        assert kelly_log_growth(probability, price) == pytest.approx(rebuilt, abs=1e-12)

    # No edge, no growth: a bet that cannot win a unit is not a bet.
    assert kelly_log_growth(0.35, 2.00) == float("-inf")
    assert kelly_log_growth(0.50, 2.00) == float("-inf")

    # At a fixed edge the exact objective prefers the shorter price.
    short = kelly_log_growth(1.05 / 1.30, 1.30)
    mid = kelly_log_growth(1.05 / 2.00, 2.00)
    long = kelly_log_growth(1.05 / 3.00, 3.00)
    assert short > mid > long > 0.0


def test_kelly_stake_fraction_matches_closed_form():
    assert kelly_stake_fraction(0.45, 2.50) == pytest.approx(0.125 / 1.5, abs=1e-12)
    assert kelly_stake_fraction(0.60, 2.00) == pytest.approx(0.20, abs=1e-12)
    assert kelly_stake_fraction(0.40, 2.00) == 0.0
    assert kelly_stake_fraction(0.30, 2.00) == 0.0


def _wager_key(row):
    return (
        row.get("league"),
        row.get("game_id"),
        row.get("market"),
        row.get("period"),
        row.get("selection"),
        row.get("line"),
    )


def _best_combo(
    rows,
    *,
    min_legs,
    max_legs,
    min_combined_odds,
    max_combined_odds,
    min_leg_odds=1.20,
    max_leg_odds=3.00,
    max_claimed_edge=None,
):
    """Highest-growth in-band combination: enumerated, no pruning at all."""
    usable = []
    for row in rows:
        price = row_price(row)
        probability = float(row["calibrated_probability"])
        if price is None or not (min_leg_odds <= price <= max_leg_odds):
            continue
        if max_claimed_edge is not None and probability * price - 1.0 > max_claimed_edge:
            continue
        usable.append(row)
    usable.sort(
        key=lambda row: (row_price(row), str(row.get("game_id")), str(row.get("forecast_id")))
    )

    scored = []
    for size in range(min_legs, max_legs + 1):
        for combo in itertools.combinations(usable, size):
            if len({row["game_id"] for row in combo}) != size:
                continue
            price = math.prod(row_price(row) for row in combo)
            if not (min_combined_odds <= price <= max_combined_odds):
                continue
            probability = math.prod(
                float(row["calibrated_probability"]) for row in combo
            )
            growth = kelly_log_growth(probability, price)
            if growth == float("-inf"):
                continue
            scored.append(
                (
                    -growth,
                    -probability,
                    price,
                    tuple(str(row["forecast_id"]) for row in combo),
                    combo,
                )
            )
    if not scored:
        return None
    # ``_kelly`` builds its tie-break tuple in canonical (price, game, id)
    # order, so the reference has to as well or an exact tie reads as a bug.
    scored.sort(key=lambda item: item[:4])
    return scored[0][4]


def _brute_force_kelly(rows, *, min_legs, max_legs, limit, **bands):
    """The residual-pool argmax loop, with every combination enumerated.

    ``build_accas`` re-selects on the pool left over after each ticket, so the
    reference has to as well; this compares the *search*, not a different
    selection rule.
    """
    remaining, used_wagers, used_sides, used_games, output = list(rows), set(), set(), set(), []
    require_disjoint_games = bands.pop("require_disjoint_games", True)
    while len(output) < limit:
        pool = [
            row
            for row in remaining
            if _wager_key(row) not in used_wagers
            and (not require_disjoint_games or row["game_id"] not in used_games)
            and (row["game_id"], row["market"], row["selection"]) not in used_sides
        ]
        best = _best_combo(pool, min_legs=min_legs, max_legs=max_legs, **bands)
        if best is None:
            break
        output.append(best)
        for row in best:
            used_wagers.add(_wager_key(row))
            used_games.add(row["game_id"])
            used_sides.add((row["game_id"], row["market"], row["selection"]))
    return output


@pytest.mark.parametrize("max_legs", [2, 3])
def test_exact_kelly_search_matches_brute_force(max_legs):
    """The price-sorted window walk must visit exactly the combinations it scores."""
    prices = [1.35, 1.55, 1.72, 1.90, 2.05, 2.30, 2.55, 2.80]
    rows = []
    for index, price in enumerate(prices):
        rows.append(
            _leg_row(index, price=price, probability=round(1.22 / price, 4))
        )
        # A second market on the same fixture: in the pool, never in one acca.
        rows.append(
            _leg_row(
                index,
                price=round(price * 0.92, 2),
                probability=round(1.18 / (price * 0.92), 4),
                market="total",
                selection="over",
                line=5.5,
            )
        )

    reference = _brute_force_kelly(
        rows,
        min_legs=2,
        max_legs=max_legs,
        limit=3,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    tickets = build_accas(
        rows,
        min_legs=2,
        max_legs=max_legs,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
        forbid_alt_line_reuse=True,
    )
    assert reference, "the fixture must contain in-band combinations"
    assert [_leg_keys(ticket) for ticket in tickets] == [
        [(row["game_id"], row["market"], row["selection"], row.get("line")) for row in combo]
        for combo in reference
    ]
    growths = [ticket["ranking_score"] for ticket in tickets]
    assert growths == sorted(growths, reverse=True)
    for ticket in tickets:
        assert 3.30 - 1e-9 <= ticket["combined_decimal_odds"] <= 5.00 + 1e-9
        assert ticket["ranking_metric"] == RANKING_METRIC_KELLY
        assert ticket["kelly_fraction"] > 0.0
        assert ticket["leg_count"] == len(ticket["legs"])


def test_exact_kelly_matches_brute_force_on_a_real_board():
    """The last-leg frontier must lose no optimum on a realistic slate."""
    _league, rows = _three_market_board(games=15)
    eligible = eligible_rows(rows, policy=GatePolicy())
    assert len(eligible) == 45
    bands = {"min_combined_odds": 3.30, "max_combined_odds": 5.00}
    reference = _brute_force_kelly(
        eligible, min_legs=2, max_legs=3, limit=3, **bands
    )
    tickets = build_accas(
        eligible,
        min_legs=2,
        max_legs=3,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        **bands,
    )
    assert reference
    assert [ticket["leg_count"] for ticket in tickets] == [len(combo) for combo in reference]
    for ticket, combo in zip(tickets, reference):
        assert ticket["ranking_score"] == pytest.approx(
            kelly_log_growth(
                math.prod(row["calibrated_probability"] for row in combo),
                math.prod(row_price(row) for row in combo),
            ),
            abs=1e-7,
        )
        assert ticket["combined_decimal_odds"] == pytest.approx(
            math.prod(row_price(row) for row in combo)
        )


def _multi_market_board(seed: int, games: int = 8, correlated: bool = True):
    """Fixtures with three priced markets, the shape that made the bug bite."""
    rng = random.Random(seed)
    rows = []
    for game in range(games):
        strength = rng.uniform(0.45, 0.80)
        for market, selection in (
            ("moneyline", "home"),
            ("spread", "home"),
            ("total", "over"),
        ):
            price = round(rng.uniform(1.30, 2.60), 2)
            if correlated:
                probability = min(
                    0.95, max(0.30, strength + rng.uniform(-0.06, 0.06))
                )
            else:
                probability = rng.uniform(0.45, 0.80)
            # inside the 40% per-leg edge cap, so both sides of the frontier legal
            probability = min(probability, 1.38 / price)
            rows.append(
                _leg_row(
                    0,
                    price=price,
                    probability=round(probability, 4),
                    market=market,
                    selection=selection,
                    game_id=f"G{game}",
                )
            )
    rows.sort(key=lambda row: (row_price(row), str(row["game_id"]), str(row["forecast_id"])))
    return rows


def test_frontier_never_lets_a_fixture_collision_mask_a_legal_leg():
    """The trap: a same-fixture leg must not raise the dominance bar.

    ``f3`` sits on ``G1`` — already in the ticket — at a higher price and a
    higher probability than ``f2``. If it is allowed to prune the scan (it
    cannot be chosen, so it must not dominate), ``(f0, f1, f2)`` disappears and
    the build silently settles for ``(f1, f2, f3)`` at a worse growth rate.
    """
    rows = [
        _leg_row(0, price=1.40, probability=0.78, game_id="G1"),
        _leg_row(1, price=1.50, probability=0.72, game_id="G2"),
        _leg_row(2, price=1.80, probability=0.60, game_id="G3"),
        _leg_row(3, price=1.85, probability=0.61, game_id="G1"),
    ]
    tickets = build_accas(
        rows,
        min_legs=2,
        max_legs=3,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
        forbid_alt_line_reuse=True,
    )
    assert tickets
    assert [leg["forecast_id"].split("-")[0] for leg in tickets[0]["legs"]] == [
        "f0",
        "f1",
        "f2",
    ]
    assert tickets[0]["combined_decimal_odds"] == pytest.approx(3.78)
    assert tickets[0]["ranking_score"] == pytest.approx(0.012800, abs=1e-6)
    reference = _brute_force_kelly(
        rows,
        min_legs=2,
        max_legs=3,
        limit=3,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    assert [sorted(leg["forecast_id"] for leg in ticket["legs"]) for ticket in tickets] == [
        sorted(row["forecast_id"] for row in combo) for combo in reference
    ]


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4, 5, 6, 7])
def test_kelly_matches_brute_force_on_multi_market_seeds(seed):
    """Multi-market boards, correlated and not, against exhaustive enumeration."""
    rows = _multi_market_board(seed, games=8, correlated=seed % 2 == 0)
    eligible = eligible_rows(rows, policy=GatePolicy(max_claimed_edge=None))
    reference = _brute_force_kelly(
        eligible,
        min_legs=2,
        max_legs=3,
        limit=3,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    tickets = build_accas(
        eligible,
        min_legs=2,
        max_legs=3,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
        forbid_alt_line_reuse=True,
    )
    assert [sorted(leg["forecast_id"] for leg in ticket["legs"]) for ticket in tickets] == [
        sorted(row["forecast_id"] for row in combo) for combo in reference
    ]


def test_kelly_prefers_shorter_price_at_equal_edge():
    """Equal edge, different price: exact log growth takes the short ticket."""
    rows = [
        _leg_row(0, price=2.00, probability=1.20 / 2.00),
        _leg_row(1, price=2.00, probability=1.20 / 2.00),
        _leg_row(2, price=2.10, probability=1.20 / 2.10),
        _leg_row(3, price=2.10, probability=1.20 / 2.10),
    ]
    tickets = build_accas(
        rows,
        min_legs=2,
        max_legs=2,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    assert tickets[0]["combined_decimal_odds"] == pytest.approx(4.00)
    assert [ticket["combined_decimal_odds"] for ticket in tickets] == sorted(
        ticket["combined_decimal_odds"] for ticket in tickets
    )


def test_two_and_three_leg_tickets_compete_in_one_pool():
    """Short-priced legs make 3-leg tickets; mid-priced legs make 2-leg ones."""
    rows = [
        _leg_row(index, price=1.50, probability=1.30 / 1.50) for index in range(6)
    ] + [_leg_row(10 + index, price=1.90, probability=1.06 / 1.90) for index in range(4)]

    mixed = build_accas(
        rows,
        min_legs=2,
        max_legs=3,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    pairs_only = build_accas(
        rows,
        min_legs=2,
        max_legs=2,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    assert [ticket["leg_count"] for ticket in mixed] == [3, 3, 2]
    assert {ticket["leg_count"] for ticket in pairs_only} == {2}
    # A superset of candidates can never rank a worse number one.
    assert mixed[0]["ranking_score"] > pairs_only[0]["ranking_score"]

    pinned = build_accas(
        rows,
        legs=3,
        limit=2,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    assert [ticket["leg_count"] for ticket in pinned] == [3, 3]
    assert [ticket["acca_id"] for ticket in pinned] == [
        ticket["acca_id"] for ticket in mixed[:2]
    ]


def test_pairs_are_not_pruned_by_a_three_leg_ceiling():
    """Regression: a 2-leg pool under ``max_legs=3`` must still find its pairs.

    The window walk used to bound the cheapest completion with *all* remaining
    legs, so four 1.90 legs (pair 3.61, triple 6.86) were pruned to nothing.
    """
    rows = [_leg_row(index, price=1.90, probability=1.06 / 1.90) for index in range(4)]
    tickets = build_accas(
        rows,
        min_legs=2,
        max_legs=3,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
    )
    assert [ticket["leg_count"] for ticket in tickets] == [2, 2]
    assert all(ticket["combined_decimal_odds"] == pytest.approx(3.61) for ticket in tickets)


def test_leg_range_validation_is_explicit():
    rows = [_leg_row(0, price=1.60, probability=0.70)]
    with pytest.raises(ValueError):
        build_accas(rows, min_legs=1, max_legs=3)
    with pytest.raises(ValueError):
        build_accas(rows, min_legs=3, max_legs=2)
    with pytest.raises(ValueError):
        build_accas(rows, min_legs=2, max_legs=7)
    with pytest.raises(ValueError):
        build_accas(rows, ranking_metric="not_a_metric")


def test_default_build_accas_contract_is_still_two_leg_blend():
    """``build_accas(rows)`` is the pre-Option-1 contract: two legs, blend."""
    rows = [
        _leg_row(0, price=1.95, probability=0.60),
        _leg_row(1, price=1.90, probability=0.61),
    ]
    tickets = build_accas(rows)
    assert tickets
    assert all(ticket["leg_count"] == 2 for ticket in tickets)
    assert all(ticket["ranking_metric"] == RANKING_METRIC_BLEND for ticket in tickets)
    assert all(ticket["ranking_price_weight"] == PRICE_WEIGHT for ticket in tickets)
    assert all(ticket["kelly_fraction"] > 0.0 for ticket in tickets)


def test_edge_tripwire_flags_at_ten_percent_and_refuses_above_fifteen(tmp_path):
    """One number does not do both jobs: the cap rejects, the flag annotates.

    Calibration moves a raw 0.50 to 0.562 and a raw 0.61 to 0.618, so the
    claimed edges below are the calibrated ones — the tripwire reads the number
    the ticket is actually built on, not the model's raw output.
    """
    quiet = _pool(tmp_path, n=4, price=2.00, probability=0.50, policy=GatePolicy())
    rows = quiet[1]
    eligible = eligible_rows(rows, policy=GatePolicy())
    assert len(eligible) == 4
    assert all(
        row["eligibility"]["claimed_edge"] == pytest.approx(0.1247, abs=1e-4)
        for row in eligible
    )
    assert all(row["eligibility"]["edge_implausible"] for row in eligible)
    assert MAX_CLAIMED_EDGE == 0.15 and EDGE_FLAG_THRESHOLD == 0.10
    # Up to the flag line nothing is tagged: a 0.618 claim at @1.70 is +5%.
    tight = _pool(tmp_path, n=4, price=1.70, probability=0.61, policy=GatePolicy())
    rows = tight[1]
    eligible = eligible_rows(rows, policy=GatePolicy())
    assert len(eligible) == 4, rows[0]["eligibility"]["reasons"]
    assert all(0.0 < row["eligibility"]["claimed_edge"] < EDGE_FLAG_THRESHOLD for row in eligible)
    assert not any(row["eligibility"]["edge_implausible"] for row in eligible)

    # 12.5% is above the audit line and below the cap: it trades, tagged.
    assert EDGE_FLAG_THRESHOLD < 0.1247 < MAX_CLAIMED_EDGE

    broken = _pool(tmp_path, n=4, price=2.00, probability=0.775, policy=GatePolicy())
    rows = broken[1]
    assert eligible_rows(rows, policy=GatePolicy()) == []
    assert all(
        "edge_above_sanity_cap" in row["eligibility"]["reasons"] for row in rows
    )
    # The cap is a rejection, not a housekeeping filter: the row still records
    # what it claimed, so an audit can see why it was refused.
    assert all(
        row["eligibility"]["claimed_edge"] == pytest.approx(0.55, abs=1e-6)
        for row in rows
    )


def test_edge_cap_is_off_for_legacy_policy_and_on_by_default():
    assert GatePolicy().max_claimed_edge == MAX_CLAIMED_EDGE
    assert GatePolicy(max_claimed_edge=None).max_claimed_edge is None
    assert GatePolicy().to_policy_dict()["max_claimed_edge"] == MAX_CLAIMED_EDGE
    assert GatePolicy().to_policy_dict()["edge_flag_threshold"] == EDGE_FLAG_THRESHOLD

    rows = [
        _leg_row(0, price=2.00, probability=0.775),  # +55%
        _leg_row(1, price=2.00, probability=0.775),
    ]
    assert build_accas(rows, min_combined_odds=None, max_combined_odds=None) != []
    capped = build_accas(
        rows,
        min_combined_odds=None,
        max_combined_odds=None,
        max_claimed_edge=MAX_CLAIMED_EDGE,
    )
    assert capped == []


def test_ticket_and_card_carry_the_edge_audit_tag(tmp_path):
    league, rows = _pool(tmp_path, n=4, price=2.00, probability=0.61)
    eligible = eligible_rows(rows, policy=GatePolicy())
    tickets = build_accas(
        eligible,
        min_legs=2,
        max_legs=2,
        limit=1,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
        edge_flag_threshold=EDGE_FLAG_THRESHOLD,
    )
    assert tickets
    ticket = tickets[0]
    assert ticket["edge_implausible"] is True
    assert ticket["edge_implausible_leg_count"] == 2
    assert all(leg["edge_implausible"] for leg in ticket["legs"])

    receipt = freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=rows,
        accas=tickets,
        selection_policy={
            "requested_legs": 2,
            "min_legs": 2,
            "max_legs": 2,
            "limit": 1,
            "ranking_metric": RANKING_METRIC_KELLY,
            "edge_flag_threshold": EDGE_FLAG_THRESHOLD,
            "max_claimed_edge": MAX_CLAIMED_EDGE,
        },
        decision_state={"status": "frozen", "planned_cutoff_utc": "2026-11-28T14:00:00Z"},
    )
    card = render_card(receipt)
    # The card prints the line the RECEIPT was frozen under, not today's.
    assert card.count(f"[EDGE>{EDGE_FLAG_THRESHOLD * 100:g}% AUDIT]") == 2
    assert "kelly_log_growth" in card

    # A receipt frozen before the key existed keeps the 15% line it was
    # published under instead of being silently re-tagged at 10%.
    legacy = dict(receipt)
    legacy["selection_policy"] = {
        key: value
        for key, value in (receipt.get("selection_policy") or {}).items()
        if key != "edge_flag_threshold"
    }
    assert render_card(legacy).count("[EDGE>15% AUDIT]") == 2


def test_replay_legacy_receipt_defaults_to_the_old_policy(tmp_path):
    """A pre-Option-1 receipt replays as blend / fixed legs / no edge cap."""
    league, rows = _pool(tmp_path, n=4, price=2.20)
    _freeze(tmp_path, rows, league=league, legs=2, limit=1)
    settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))
    day = load_evidence(tmp_path)[0]
    limits = replay_policy_limits(day, ReplaySpec())
    assert limits["ranking_metric"] == RANKING_METRIC_BLEND
    assert limits["min_legs"] == 2 and limits["max_legs"] == 2
    assert limits["max_claimed_edge"] is None
    assert limits["edge_flag_threshold"] is None
    assert limits["forbid_alt_line_reuse"] is False
    assert check_parity([day])["parity"] is True
    replayed = select_tickets(day, ReplaySpec())
    assert [ticket["leg_count"] for ticket in replayed] == [2]
    assert replayed[0]["ranking_metric"] == RANKING_METRIC_BLEND


def test_replay_spec_reads_option_1_keys_from_a_new_receipt(tmp_path):
    league, rows = _pool(tmp_path, n=6, price=2.20)
    policy = GatePolicy()
    eligible = eligible_rows(rows, policy=policy)
    tickets = build_accas(
        eligible,
        min_legs=2,
        max_legs=3,
        limit=2,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=3.30,
        max_combined_odds=5.00,
        max_claimed_edge=policy.max_claimed_edge,
        edge_flag_threshold=policy.edge_flag_threshold,
    )
    if not tickets:
        pytest.skip("pool has no in-band combination")
    freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=rows,
        accas=tickets,
        selection_policy={
            "requested_legs": 3,
            "min_legs": 2,
            "max_legs": 3,
            "limit": 2,
            "min_leg_odds": 1.20,
            "max_leg_odds": 3.00,
            "price_weight": 0.15,
            "min_combined_odds": 3.30,
            "max_combined_odds": 5.00,
            "ranking_metric": RANKING_METRIC_KELLY,
            "forbid_alt_line_reuse": True,
            "max_claimed_edge": policy.max_claimed_edge,
            "edge_flag_threshold": policy.edge_flag_threshold,
        },
        decision_state={"status": "frozen", "planned_cutoff_utc": "2026-11-28T14:00:00Z"},
    )
    settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))
    day = load_evidence(tmp_path)[0]
    limits = replay_policy_limits(day, ReplaySpec())
    assert limits["ranking_metric"] == RANKING_METRIC_KELLY
    assert limits["min_legs"] == 2 and limits["max_legs"] == 3
    assert limits["max_claimed_edge"] == MAX_CLAIMED_EDGE
    assert limits["edge_flag_threshold"] == EDGE_FLAG_THRESHOLD
    assert limits["forbid_alt_line_reuse"] is True
    assert check_parity([day])["parity"] is True
    replayed = select_tickets(day, ReplaySpec())
    assert [ticket["acca_id"] for ticket in replayed] == [t["acca_id"] for t in tickets]


def test_replay_rebuilds_nothing_when_the_whole_card_was_dialled_to_zero(tmp_path):
    """A card the dial sized at zero everywhere publishes nothing on schema 9.

    2026-12-15 ncaa_m and 2026-12-16 cfb both froze
    ``no_position_may_carry_a_stake`` with zero positions while the pool still
    held eligible legs, and a replay that stopped at selection rebuilt positions
    that were never staked. The runner's test is the card, not the position: if
    every position weighs zero it publishes nothing. Reading the veto field
    instead misses most of them -- ``no_edge_after_record`` and
    ``refused_before_sizing`` zero a stake without any override being involved.
    """
    league, rows = _pool(tmp_path, n=4, price=2.20)
    for row in rows:
        eligibility = row.setdefault("eligibility", {})
        eligibility["admission_stake"] = 0.0
        eligibility["admission_stake_reason"] = "no_edge_after_record"
        eligibility["admission_stake_vetoed_by"] = None
    freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=rows,
        accas=[],
        selection_policy={
            "requested_legs": 2,
            "limit": 3,
            "min_leg_odds": 1.20,
            "max_leg_odds": 3.00,
            "price_weight": 0.15,
            "allow_provisional": False,
            "require_disjoint_legs": True,
            "forbid_conflicting_game_sides": True,
        },
        decision_state={
            "status": "frozen_no_bet",
            "planned_cutoff_utc": "2026-11-28T14:00:00Z",
        },
        reason="no_position_may_carry_a_stake",
    )
    day = load_evidence(tmp_path)[0]
    assert select_tickets(day, ReplaySpec()) == []
    assert check_parity([day])["parity"] is True


def test_one_staked_leg_keeps_the_zero_stake_positions_riding_with_it(tmp_path):
    """Money anywhere on the card means the card is published, zeros included.

    esp.1 2026-12-14 published three positions, two of them at 0.000000 units,
    and parity expects all three back. Only an all-zero card is dropped.
    """
    from bullion.replay import _published_positions

    league, rows = _pool(tmp_path, n=4, price=2.20)
    for row in rows:
        row.setdefault("eligibility", {})["admission_stake"] = 0.0
    rows[0]["eligibility"]["admission_stake"] = 0.02
    freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=rows,
        accas=[],
        selection_policy={"requested_legs": 2, "limit": 3, "min_leg_odds": 1.20},
        decision_state={"status": "frozen_no_bet"},
        reason="no_position_may_carry_a_stake",
    )
    day = load_evidence(tmp_path)[0]
    positions = select_tickets(day, ReplaySpec())
    assert positions, "a card with one staked leg still carries positions"
    assert _published_positions(day, positions) == positions


def test_the_zero_stake_card_rule_reads_the_receipt_vintage(tmp_path):
    """Schema 8 and older published all-zero cards; schema 9 refuses them.

    nhl 2026-12-14 is the receipt that proves it: one position at 0.000000
    units, stamped schema 8, frozen at 22:15Z the day before commit e49cca1
    added the refusal and bumped the schema to 9. The vintage is read from the
    receipt's own stamp, so both eras replay against the rule that produced
    them. A pool that predates the dial field is "no opinion", not "no stake",
    and keeps its positions too.
    """
    from bullion.replay import _published_positions

    league, rows = _pool(tmp_path, n=4, price=2.20)
    for row in rows:
        row.setdefault("eligibility", {})["admission_stake"] = 0.0
    freeze_receipt(
        tmp_path,
        league=league,
        day=DAY,
        captured_utc="2026-11-28T15:00:00Z",
        candidate_pool=rows,
        accas=[],
        selection_policy={"requested_legs": 2, "limit": 3, "min_leg_odds": 1.20},
        decision_state={"status": "frozen_no_bet"},
        reason="no_position_may_carry_a_stake",
    )
    day = load_evidence(tmp_path)[0]
    position = {"acca_id": "probe", "legs": [rows[0]], "leg_count": 1}
    assert _published_positions(day, [position]) == []

    day.receipt["receipt_schema_version"] = 8
    assert _published_positions(day, [position]) == [position]

    day.receipt["receipt_schema_version"] = 9
    for row in rows:
        (row.get("eligibility") or {}).pop("admission_stake", None)
    assert _published_positions(day, [position]) == [position]


def test_harness_variant_parsing_accepts_option_1_keys():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "bullion_replay_harness_variants",
        Path(__file__).resolve().parents[1] / "scripts" / "replay_harness.py",
    )
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    parsed = harness.parse_variant(
        "min_odds=2.6,max_odds=9,min_legs=2,max_legs=3,"
        "ranking_metric=kelly_log_growth,max_claimed_edge=0.4,"
        "edge_flag_threshold=0.15,forbid_alt_line_reuse=false,legs=3",
        ReplaySpec(),
    )
    assert parsed.min_combined_odds == pytest.approx(2.6)
    assert parsed.max_combined_odds == pytest.approx(9.0)
    assert parsed.min_legs == 2 and parsed.max_legs == 3 and parsed.legs == 3
    assert parsed.ranking_metric == RANKING_METRIC_KELLY
    assert parsed.max_claimed_edge == pytest.approx(0.4)
    assert parsed.edge_flag_threshold == pytest.approx(0.15)
    assert parsed.forbid_alt_line_reuse is False

    with pytest.raises(SystemExit):
        harness.parse_variant("not_a_key=1", ReplaySpec())
    with pytest.raises(SystemExit):
        harness.parse_variant("ranking_metric=made_up", ReplaySpec())


# ---------------------------------------------------------------------------
# Multi-tick quote hygiene: the warehouse keeps every snapshot, pricing may not
# ---------------------------------------------------------------------------

PRE_TIP = "2026-11-28T23:00:00Z"


def _quote(
    *,
    book: str = "DraftKings",
    market: str = "moneyline",
    line=None,
    observed: str = "2026-11-28T08:15:00Z",
    prices=None,
    game_id: str = "q1",
) -> BookQuote:
    return BookQuote(
        game_id=game_id,
        book=book,
        market=market,
        observed_utc=observed,
        side_prices=dict(prices or {"home": 1.75, "away": 2.10}),
        line=line,
        pre_match=True,
    )


def _quote_forecast(
    *, market: str = "moneyline", line=None, selection: str = "home", game_id: str = "q1"
) -> Forecast:
    return Forecast(
        game_id=game_id,
        league="nhl",
        scheduled_utc=PRE_TIP,
        home_name="Home",
        away_name="Away",
        market=market,
        line=line,
        selection=selection,
        raw_probability=0.55,
        source=SOURCE,
    )


def test_latest_quotes_keeps_the_newest_price_not_the_best_historical_one():
    """A better 08:15Z price is dead once the book repriced at 16:15Z."""
    stale = _quote(observed="2026-11-28T08:15:00Z", prices={"home": 2.20, "away": 1.70})
    fresh = _quote(observed="2026-11-28T16:15:00Z", prices={"home": 1.75, "away": 2.10})
    assert latest_quotes([stale, fresh]) == [fresh]

    forecast = _quote_forecast()
    priced = attach_quotes([forecast], [stale, fresh])
    assert len(priced) == 1
    assert priced[0].book is fresh
    assert priced[0].book.price_for("home") == pytest.approx(1.75)


def test_latest_quotes_drops_the_dead_line_when_a_book_moves_its_spread():
    """``line`` is not part of the grouping key: -3.5 is superseded by -6.5."""
    dead = _quote(
        market="spread",
        line=-3.5,
        observed="2026-11-28T08:15:00Z",
        prices={"home": 2.05, "away": 1.80},
    )
    live = _quote(
        market="spread",
        line=-6.5,
        observed="2026-11-28T16:15:00Z",
        prices={"home": 1.91, "away": 1.91},
    )
    kept = latest_quotes([dead, live])
    assert kept == [live]
    assert {quote.line for quote in kept} == {-6.5}

    # The engine inputs are what actually matters: unfiltered history would
    # average the dead -3.5 into a -5.0 anchor nobody quoted.
    from bullion.engines import quoted_lines
    from bullion.engines.basketball import _anchor_line

    assert quoted_lines([dead, live], "spread") == [-6.5, -3.5]
    assert _anchor_line([dead, live], "spread") == pytest.approx(-5.0)
    assert quoted_lines(kept, "spread") == [-6.5]
    assert _anchor_line(kept, "spread") == pytest.approx(-6.5)

    # The dead -3.5 line cannot be priced any more, and it must not price a
    # forecast that was built on it.
    assert attach_quotes([_quote_forecast(market="spread", line=-3.5)], [dead, live]) == []
    priced = attach_quotes([_quote_forecast(market="spread", line=-6.5)], [dead, live])
    assert len(priced) == 1
    assert priced[0].book.line == -6.5


def test_latest_quotes_still_compares_distinct_books_side_by_side():
    """Two books are a live choice; one book's two ticks are not."""
    draftkings_stale = _quote(
        book="DraftKings", observed="2026-11-28T08:15:00Z", prices={"home": 2.40, "away": 1.55}
    )
    draftkings_live = _quote(
        book="DraftKings", observed="2026-11-28T16:15:00Z", prices={"home": 1.75, "away": 2.10}
    )
    bet365_live = _quote(
        book="Bet365", observed="2026-11-28T16:10:00Z", prices={"home": 1.95, "away": 1.95}
    )
    kept = latest_quotes([draftkings_stale, draftkings_live, bet365_live])
    assert kept == [draftkings_live, bet365_live]

    priced = attach_quotes([_quote_forecast()], kept)
    assert len(priced) == 1
    # Best *live* book wins: 1.95 at Bet365, never the dead 2.40 at DraftKings.
    assert priced[0].book.book == "Bet365"
    assert priced[0].book.price_for("home") == pytest.approx(1.95)


def test_latest_quotes_keeps_every_alt_line_from_one_live_snapshot():
    """One snapshot legitimately quotes several lines; they all survive."""
    main = _quote(market="total", line=6.5, observed="2026-11-28T16:15:00Z")
    alt = _quote(market="total", line=7.5, observed="2026-11-28T16:15:00Z")
    stale_alt = _quote(market="total", line=5.5, observed="2026-11-28T08:15:00Z")
    kept = latest_quotes([stale_alt, main, alt])
    assert kept == [main, alt]
    assert latest_quotes([]) == []


def test_attach_quotes_still_rejects_a_post_tip_snapshot_a_newer_one_covered():
    """Fail-closed survives the filter: lateness is never forgiven by freshness."""
    late = _quote(observed="2026-11-28T23:30:00Z", prices={"home": 1.90, "away": 1.90})
    late.pre_match = False
    fresh = _quote(observed="2026-11-28T23:40:00Z", prices={"home": 1.80, "away": 2.00})
    fresh.pre_match = False
    with pytest.raises(ValueError, match="post-tip"):
        attach_quotes([_quote_forecast()], [late, fresh])


# ---------------------------------------------------------------------------
# Off fixtures: a canceled leg voids, a postponed leg stays pending
# ---------------------------------------------------------------------------


def test_grade_row_voids_a_canceled_fixture_and_pends_a_postponed_one():
    row = {"market": "moneyline", "selection": "home", "line": None}
    canceled = Game(
        game_id="c1",
        league="nhl",
        season="2026",
        home_team_id="h",
        away_team_id="a",
        home_name="Home",
        away_name="Away",
        scheduled_utc="2026-11-28T23:00:00Z",
        status=Status.CANCELLED,
    )
    assert canceled.actual is None
    assert grade_row(row, canceled) == "push", "a fixture that is off cannot lose a stake"

    postponed = Game(
        game_id="p1",
        league="nhl",
        season="2026",
        home_team_id="h",
        away_team_id="a",
        home_name="Home",
        away_name="Away",
        scheduled_utc="2026-11-28T23:00:00Z",
        status=Status.POSTPONED,
    )
    assert grade_row(row, postponed) is None, "a postponed leg is pending, not void"


def test_settle_lane_voids_a_canceled_leg_inside_a_multileg_ticket(tmp_path):
    league, rows = _pool(tmp_path, n=4)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    assert receipt is not None
    canceled_leg = receipt["accas"][0]["legs"][0]["game_id"]
    games = {}
    for index in range(4):
        game = _game(index, final="win")
        games[game.game_id] = game
    games[canceled_leg].status = Status.CANCELLED
    games[canceled_leg].actual = None
    report = settle_lane(tmp_path, league, games)
    assert report is not None
    position = report["history"][0]["positions"][0]
    legs = receipt["accas"][0]["leg_count"]
    assert position["leg_outcomes"].count("push") == 1
    assert position["grade_status"] == "win"
    # The voided leg contributes 1.0 to the product; the others still pay 1.95.
    assert position["effective_decimal_odds"] == pytest.approx(1.95 ** (legs - 1))
    assert position["profit_units"] == pytest.approx(1.95 ** (legs - 1) - 1)


# ---------------------------------------------------------------------------
# P0: cross-market prior_roi pollution (2026-11-29)
#
# A lane's markets do not share an edge. Pooling them into one ROI band let an
# uncalibrated, losing ``total`` book veto a profitable calibrated
# ``moneyline`` book on the same lane — and let a sanity-capped (broken) row
# win the best-side slot outright.
# ---------------------------------------------------------------------------

ROI_DAY = "2026-11-27"
ROI_AS_OF = "2026-11-28"


def _roi_row(
    forecast_id: str,
    *,
    market: str,
    price: float,
    probability: float,
    game_id: str,
    selection: str = "home",
    line=None,
) -> dict:
    return {
        "forecast_id": forecast_id,
        "pick_id": forecast_id,
        "game_id": game_id,
        "market": market,
        "period": "full_game",
        "selection": selection,
        "line": line,
        "calibrated_probability": probability,
        "raw_probability": probability,
        "push_probability": 0.0,
        "book": {
            "book": "DraftKings",
            "selected_decimal_price": price,
            "provenance": "named_book",
        },
    }


def _write_graded_pool(tmp_path, graded, *, lane: str = "ncaa_m", edge_cap=0.40):
    """One frozen pool plus the performance ledger that grades it."""
    lane_dir = tmp_path / LEAGUES[lane].lane
    lane_dir.mkdir(parents=True, exist_ok=True)
    pool = [row for row, _outcome in graded]
    outcomes = {row["forecast_id"]: outcome for row, outcome in graded}
    policy = {"min_leg_odds": 1.20, "max_leg_odds": 3.00, "max_claimed_edge": edge_cap}
    (lane_dir / f"auto_tickets_{ROI_DAY}_no_bet.json").write_text(
        json.dumps(
            {
                "schema_version": "magolide.no_bet_decision",
                "status": "frozen_no_bet",
                "league": "NCAA_M",
                "date": ROI_DAY,
                "target_date": ROI_DAY,
                "captured_at": f"{ROI_DAY}T12:00:00Z",
                "frozen_at": f"{ROI_DAY}T12:00:00Z",
                "decision_id": "p0-prior-roi",
                "paper_only": True,
                "candidate_pool": pool,
                "selection_policy": policy,
            }
        ),
        encoding="utf-8",
    )
    (lane_dir / "auto_tickets_performance.json").write_text(
        json.dumps(
            {
                "history": [
                    {
                        "date": ROI_DAY,
                        "status": "frozen_no_bet",
                        "positions": [],
                        "candidate_pool_outcomes": outcomes,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )


def _scored_eligibility(
    *,
    league_key: str = "ncaa_m",
    market: str = "moneyline",
    selection: str = "home",
    price: float = 1.95,
    probability: float = 0.62,
    prior_roi=None,
    prior_roi_by_market=None,
    report=None,
    policy=None,
):
    """Gate one forecast and return its stamped eligibility block."""
    from bullion.tickets import pick_row

    source = "empirical_score"
    segment = (league_key, market, "full_game", source)
    if report is None:
        book = CalibrationBook()
        for index in range(40):
            book.add(
                segment, probability, 1 if index < 25 else 0, "2026-11-01", f"h{index}"
            )
        report = book.report(segment, DAY)
    game = _game(0, league=league_key)
    forecast = Forecast(
        game_id=game.game_id,
        league=league_key,
        scheduled_utc=game.scheduled_utc,
        home_name=game.home_name,
        away_name=game.away_name,
        market=market,
        selection=selection,
        raw_probability=probability,
        source=source,
        line=5.5 if market == "total" else None,
    )
    quote = BookQuote(
        game_id=game.game_id,
        book="DraftKings",
        market=market,
        observed_utc="2026-11-28T12:00:00Z",
        side_prices={selection: price, "other": 1.9},
        line=5.5 if market == "total" else None,
        pre_match=True,
    )
    scored = score_forecasts(
        [forecast],
        [quote],
        league=LEAGUES[league_key],
        reports={segment: report},
        prior_roi=prior_roi,
        prior_roi_by_market=prior_roi_by_market,
        # These cases are about which ROI band (or which book verdict) applies,
        # not about the sanity cap: 0.62 at @1.95 is a +21% claim the live cap
        # refuses.
        policy=policy or GatePolicy(max_claimed_edge=None),
    )
    assert len(scored) == 1
    return pick_row(scored[0], DAY)["eligibility"]


def test_a_losing_uncalibrated_market_cannot_veto_a_profitable_one(tmp_path):
    """The 2026-11-28 live shape: moneyline +12.8%, total -44.3%."""
    from bullion.tickets import settled_pick_history, settled_pick_history_by_market

    league = LEAGUES["ncaa_m"]
    graded = []
    # Twenty per market: the prior-ROI sample floor is 20 now, and the whole
    # point of this case is that each market's own band is measurable.
    for index in range(20):
        graded.append(
            (
                _roi_row(f"ml{index}", market="moneyline", price=1.95, probability=0.62, game_id=f"g{index}"),
                "win",
            )
        )
        graded.append(
            (
                _roi_row(
                    f"tot{index}",
                    market="total",
                    price=1.95,
                    probability=0.62,
                    game_id=f"g{index}",
                    selection="over",
                    line=5.5,
                ),
                "loss",
            )
        )
    _write_graded_pool(tmp_path, graded)

    # These fixtures carry no ``eligibility``/``calibration`` block: they model
    # rows frozen before the clean filter existed, which is what this test is
    # about (per-market isolation). The filter itself is covered in
    # tests/test_r2_integrity.py, and it is default-on — so asking for the
    # legacy shape is now explicit.
    by_market = settled_pick_history_by_market(tmp_path, league, clean_only=False)
    assert set(by_market) == {"moneyline", "total"}
    assert roi_band(by_market["moneyline"], as_of_day=ROI_AS_OF)["status"] == "positive"
    assert roi_band(by_market["total"], as_of_day=ROI_AS_OF)["status"] == "non_positive"
    # The old lane-wide band is exactly the bug: the losing market drags it under.
    pooled = roi_band(
        settled_pick_history(tmp_path, league, clean_only=False), as_of_day=ROI_AS_OF
    )
    assert pooled["status"] == "non_positive"
    assert pooled["n"] == 40
    assert settled_pick_history(tmp_path, league, market="total", clean_only=False) == [
        (ROI_DAY, pytest.approx(1.95), "loss")
    ] * 20


def test_a_profitable_market_is_admitted_while_the_lane_band_is_negative():
    lane_band = {"status": "non_positive", "n": 30, "roi": -0.096}
    scoped = _scored_eligibility(
        prior_roi=lane_band,
        prior_roi_by_market={"moneyline": {"status": "positive", "n": 22, "roi": 0.128}},
    )
    assert scoped["acca_eligible"] is True, scoped["reasons"]

    unbeaten = _scored_eligibility(prior_roi=lane_band)
    assert "prior_roi_not_positive" in unbeaten["reasons"]


def test_a_total_market_is_judged_by_its_own_losses(tmp_path):
    bands = {
        "moneyline": {"status": "positive", "n": 22, "roi": 0.128},
        "total": {"status": "non_positive", "n": 24, "roi": -0.443},
    }
    total = _scored_eligibility(
        market="total", selection="over", prior_roi=bands["moneyline"], prior_roi_by_market=bands
    )
    assert "prior_roi_not_positive" in total["reasons"]
    moneyline = _scored_eligibility(prior_roi=bands["moneyline"], prior_roi_by_market=bands)
    assert moneyline["acca_eligible"] is True


def test_a_market_missing_from_the_map_reads_cold_start_not_a_neighbours_losses():
    bands = {"moneyline": {"status": "non_positive", "n": 30, "roi": -0.5}}
    cold = _scored_eligibility(
        market="total", selection="over", prior_roi=bands["moneyline"], prior_roi_by_market=bands
    )
    assert "prior_roi_not_positive" not in cold["reasons"]
    assert cold["cold_start_admitted"] is True


def test_a_sanity_capped_row_cannot_win_the_best_side_slot(tmp_path):
    """A +192% 'edge' is a broken input, not the lane's best pick."""
    from bullion.tickets import settled_pick_history, settled_pick_history_by_market

    league = LEAGUES["ncaa_m"]
    clean = _roi_row("clean", market="moneyline", price=1.95, probability=0.62, game_id="g1")
    broken = _roi_row("broken", market="moneyline", price=2.95, probability=0.99, game_id="g1")
    _write_graded_pool(tmp_path, [(clean, "win"), (broken, "loss")])

    picks = settled_pick_history(tmp_path, league, clean_only=False)
    assert picks == [(ROI_DAY, pytest.approx(1.95), "win")], (
        "the capped row must be dropped before the best-side choice"
    )
    assert settled_pick_history_by_market(tmp_path, league, clean_only=False)["moneyline"] == picks
    # Opting the cap out proves the filter — not row order — is what removed it.
    assert settled_pick_history(tmp_path, league, max_claimed_edge=None, clean_only=False) == [
        (ROI_DAY, pytest.approx(2.95), "loss")
    ]


LOCALDATA = Path(__file__).resolve().parents[1] / "localdata"

#: Every lane whose receipts are committed in this checkout. The exit is a
#: property of the gate, not of one lane's data: a rule that only freed ncaa_m
#: would be the same defect wearing better manners.
LANES_WITH_RECEIPTS = sorted(
    key
    for key, league in LEAGUES.items()
    if (LOCALDATA / league.lane / "auto_tickets_performance.json").exists()
)


def test_the_runner_opens_a_refused_market_on_its_shadow_record(tmp_path):
    """The wiring, not just the rule: a shut lane runs again because it won.

    A negative clean band refuses the market; the picks that lane wanted and the
    gate refused won, so the runner opens it provisionally — and says so in the
    coverage gaps rather than doing it quietly.
    """
    from bullion.espn import EspnClient
    from bullion.runner import run_lane
    from bullion.store import Store

    from .test_basketball_lanes import (
        DAY as NBA_DAY,
        _BasketballEspn,
        _nba_probe_report,
        _seed_nba_calibration,
    )

    graded = []
    for index in range(20):
        row = _roi_row(
            f"adm{index}", market="moneyline", price=1.95, probability=0.62, game_id=f"a{index}"
        )
        row["eligibility"] = {"acca_eligible": True, "reasons": []}
        graded.append((row, "loss"))
    for index in range(12):
        row = _roi_row(
            f"ref{index}", market="moneyline", price=1.95, probability=0.62, game_id=f"r{index}"
        )
        row["eligibility"] = {
            "acca_eligible": False,
            "reasons": ["prior_roi_not_positive"],
        }
        graded.append((row, "win"))
    _write_graded_pool(tmp_path, graded, lane="nba", edge_cap=None)

    with Store(tmp_path / "bullion.db") as store:
        _seed_nba_calibration(store)
        run = run_lane(
            league=LEAGUES["nba"],
            day=NBA_DAY,
            store=store,
            localdata=tmp_path,
            client=EspnClient(fetch=_BasketballEspn()),
            as_of_utc="2026-11-28T19:15:00Z",
            probe_report=_nba_probe_report(),
        )
        written = store.conn.execute(
            "SELECT COUNT(*) FROM forecast_snapshots"
        ).fetchone()[0]
    evidence = " ".join(str(value) for gap in run.gaps for value in vars(gap).values())
    assert "gate.shadow_unlock" in evidence, (
        "the runner must record why a refused market was opened, by name",
        evidence,
    )
    assert "refused picks over" in evidence
    assert written, "the lane still wrote its forecasts"


def test_the_band_reports_when_its_newest_pick_landed():
    """Age travels with the verdict as a diagnostic — never as a gate.

    The old rule opened a lane once its newest pick was a week old, which is a
    verdict about the calendar: it re-admits a lane for being old, whether or
    not it would have won.
    """
    as_of = "2026-12-14"
    rows = [("2026-12-01", 1.90, "loss")] * 12 + [("2026-12-02", 1.90, "win")] * 8
    band = roi_band(rows, as_of_day=as_of)
    assert band["newest_day"] == "2026-12-02"
    assert band["age_days"] == 12
    assert "stale" not in band, "elapsed time must not be able to open a lane"


def test_a_winning_shadow_record_opens_the_lane_and_a_losing_one_does_not():
    band = {"status": "non_positive", "n": 20, "roi": -0.033, "weight": 17.8}
    day = "2026-11-28"

    winners = [("2026-11-27", 1.90, "win")] * 8 + [("2026-11-27", 1.90, "loss")] * 2
    opened = shadow_unlock(band, winners, as_of_day=day)
    assert opened is not None, "8W-2L on the picks it wanted is a winning record"
    assert opened["status"] == "shadow_unlocked"
    assert opened["shadow_n"] == 10
    eligibility = _scored_eligibility(prior_roi=opened)
    assert eligibility["acca_eligible"] is True, eligibility["reasons"]
    assert "prior_roi_shadow_unlock" in eligibility["reasons"]
    assert "prior_roi_not_positive" not in eligibility["reasons"]
    assert eligibility["prior_roi_shadow_unlock"] is True
    assert eligibility["prior_roi_shadow_n"] == 10

    losers = [("2026-11-27", 1.90, "win")] * 2 + [("2026-11-27", 1.90, "loss")] * 8
    assert shadow_unlock(band, losers, as_of_day=day) is None
    refused = _scored_eligibility(prior_roi=band)
    assert refused["acca_eligible"] is False
    assert "prior_roi_not_positive" in refused["reasons"]


def test_a_short_shadow_record_cannot_open_anything():
    """Three lucky picks are not a record."""
    band = {"status": "non_positive", "n": 20, "roi": -0.033, "weight": 17.8}
    three = [("2026-11-27", 1.90, "win")] * 3
    assert shadow_unlock(band, three, as_of_day="2026-11-28") is None


def test_the_shadow_channel_reads_the_refused_picks_and_nothing_else(tmp_path):
    """The two channels are complements, and neither feeds the other."""
    admitted = _roi_row(
        "admitted", market="moneyline", price=1.95, probability=0.62, game_id="g1"
    )
    admitted["eligibility"] = {"acca_eligible": True, "reasons": []}
    refused = _roi_row(
        "refused", market="moneyline", price=1.95, probability=0.62, game_id="g2"
    )
    refused["eligibility"] = {"acca_eligible": False, "reasons": ["prior_roi_not_positive"]}
    _write_graded_pool(
        tmp_path, [(admitted, "win"), (refused, "win")], edge_cap=None
    )

    league = LEAGUES["ncaa_m"]
    clean = settled_pick_history_by_market(tmp_path, league, clean_only=True)
    assert len(clean["moneyline"]) == 1, "the clean channel takes the admitted row only"

    shadow = shadow_pick_history_by_market(
        tmp_path, league, as_of_day="2026-11-28", window_days=30
    )
    assert shadow.get("moneyline") == [(ROI_DAY, pytest.approx(1.95), "win")], (
        "the shadow channel takes the refused row only — the two never overlap"
    )


def test_the_shadow_window_is_hard_edged(tmp_path):
    """A bad month cannot hold a lane down after it stopped being true."""
    refused = _roi_row("r", market="moneyline", price=1.95, probability=0.62, game_id="g1")
    refused["eligibility"] = {"acca_eligible": False, "reasons": ["prior_roi_not_positive"]}
    _write_graded_pool(tmp_path, [(refused, "win")], edge_cap=None)
    league = LEAGUES["ncaa_m"]

    inside = shadow_pick_history_by_market(
        tmp_path, league, as_of_day="2026-12-05", window_days=14
    )
    assert inside.get("moneyline")
    outside = shadow_pick_history_by_market(
        tmp_path, league, as_of_day="2026-12-20", window_days=14
    )
    assert not outside.get("moneyline"), "older than the window is not evidence"


@pytest.mark.parametrize("lane_key", LANES_WITH_RECEIPTS)
def test_every_lane_is_judged_by_its_own_shadow_record(lane_key):
    """Whichever lane, whichever market: same question, same bar."""
    league = LEAGUES[lane_key]
    shadow = shadow_pick_history_by_market(
        LOCALDATA, league, as_of_day="2026-12-14"
    )
    band = {"status": "non_positive", "n": 20, "roi": -0.033, "weight": 17.8}
    for _market, rows in shadow.items():
        if len(rows) < MIN_ROI_SAMPLES:
            continue
        record = roi_band(rows, as_of_day="2026-12-14")
        opened = shadow_unlock(band, rows, as_of_day="2026-12-14")
        assert (opened is not None) == (record.get("status") == "positive"), (
            lane_key,
            _market,
            record,
        )


def test_on_the_committed_receipts_ncaa_m_spread_stays_shut_and_total_opens():
    """The channel is not a rubber stamp: one market wins its re-test, one loses.

    ncaa_m wanted 75 spread picks the gate refused and lost 9.3u on them — that
    is a verdict about the model, not about how long it has been shut. Its total
    picks, refused for the same reason, made money, so that market earns a
    flagged re-test.
    """
    league = LEAGUES["ncaa_m"]
    shadow = shadow_pick_history_by_market(LOCALDATA, league, as_of_day="2026-12-14")
    band = {"status": "non_positive", "n": 20, "roi": -0.033, "weight": 17.8}

    spread_rows = shadow.get("spread") or []
    if len(spread_rows) < MIN_ROI_SAMPLES:
        pytest.skip("not enough refused ncaa_m spread picks in this checkout")
    spread = roi_band(spread_rows, as_of_day="2026-12-14")
    assert spread["status"] != "positive", (
        "if this fails the lane has started winning its re-test — update the "
        f"pin, do not weaken it: {spread}"
    )
    assert shadow_unlock(band, spread_rows, as_of_day="2026-12-14") is None

    total_rows = shadow.get("total") or []
    if len(total_rows) < MIN_ROI_SAMPLES:
        pytest.skip("not enough refused ncaa_m total picks in this checkout")
    total = roi_band(total_rows, as_of_day="2026-12-14")
    if total["status"] == "positive":
        opened = shadow_unlock(band, total_rows, as_of_day="2026-12-14")
        assert opened is not None and opened["status"] == "shadow_unlocked"


def test_a_band_under_the_shrunk_floor_is_refused_by_the_gate():
    """``non_positive`` must block even when the raw ROI is above zero.

    ``roi_band`` applies both floors (unshrunk profit > 0 AND shrunk ROI >
    +2%) and labels anything that misses either one ``non_positive``. The gate
    used to re-derive the verdict from ``roi > 0``, which let a +1.5% band
    through the very check that exists to refuse it.
    """
    thin = {"status": "non_positive", "n": 40, "roi": 0.015, "weight": 40.0}
    assert 0.0 < thin["roi"] <= 0.02
    eligibility = _scored_eligibility(prior_roi=thin)
    assert "prior_roi_not_positive" in eligibility["reasons"]
    assert eligibility["acca_eligible"] is False

    # The same band, once it clears the floor, is admitted.
    healthy = {"status": "positive", "n": 40, "roi": 0.05, "weight": 40.0}
    admitted = _scored_eligibility(prior_roi=healthy)
    assert "prior_roi_not_positive" not in admitted["reasons"]
    # A missing band still fails closed.
    assert "prior_roi_not_positive" in _scored_eligibility(prior_roi=None)["reasons"]


def _trailing_book_report():
    """A segment that fits cleanly and still trails the devigged book.

    20 one-sided home wins the book prices at 0.90 and 20 coin flips it prices
    at 0.50 (home wins half) against a constant 0.55 model: the best constant
    after Platt sits near 0.75 and still loses to the book's 0.13.
    """
    segment = ("ncaa_m", "moneyline", "full_game", "empirical_score")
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
            f"b{index}",
            selection="home",
            book_probability=book_home,
        )
        book.add(
            segment,
            0.45,
            int(not home_won),
            "2026-11-01",
            f"b{index}",
            selection="away",
            book_probability=1.0 - book_home,
        )
    report = book.report(segment, DAY, min_book_brier_games=30)
    assert report.beats_book is False and report.sufficient is True
    return report


def test_worse_than_book_blocks_eligibility_but_never_the_fit():
    """The paired verdict gates tickets; it must not switch calibration off."""
    report = _trailing_book_report()
    assert report.sufficient is True
    assert report.directional is True
    assert report.b_dir > 0.0
    assert "worse_than_book" not in report.reasons

    blocked = _scored_eligibility(report=report, prior_roi={"status": "positive", "n": 40, "roi": 0.05})
    assert "worse_than_book" in blocked["reasons"]
    assert blocked["acca_eligible"] is False
    assert blocked["beats_book"] is False
    assert blocked["brier_delta_vs_book"] > 0.0

    # The policy switch is honoured at the gate, not silently in the report.
    lenient = _scored_eligibility(
        report=report,
        prior_roi={"status": "positive", "n": 40, "roi": 0.05},
        policy=GatePolicy(max_claimed_edge=None, require_model_beats_book_brier=False),
    )
    assert "worse_than_book" not in lenient["reasons"]
    assert lenient["acca_eligible"] is True



def _three_way_report(seed: int = 11, games: int = 300):
    """A soccer-shaped 1X2 ladder: the live path where ``per_class`` fits."""
    league = LEAGUES["uefa.champions"]
    segment = (league.key, "moneyline", "full_game", "soccer_model")
    rng = random.Random(seed)
    triples = ((0.45, 0.28, 0.27), (0.60, 0.25, 0.15), (0.55, 0.30, 0.15))
    book = CalibrationBook()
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
    return league, segment, book.report(segment, DAY, brier_cap=0.25)


def test_three_way_published_probabilities_are_on_the_simplex():
    """``score_forecasts`` publishes a normalised 1X2 tuple, not three offsets.

    Independent per-class intercepts drifted the triple to sums of 0.954..1.051,
    so at FAIR odds the model claimed edges that existed only because the tuple
    over-counted the outcome space. Every downstream consumer — ``claimed_edge``,
    the EV gate, a ticket's Kelly stake — multiplies those numbers.
    """
    league, segment, report = _three_way_report()
    assert report.per_class and report.sufficient
    raw = {"home": 0.45, "draw": 0.28, "away": 0.27}
    game = _game(0, league=league.key)
    forecasts = [
        Forecast(
            game_id=game.game_id,
            league=league.key,
            scheduled_utc=game.scheduled_utc,
            home_name=game.home_name,
            away_name=game.away_name,
            market="moneyline",
            selection=selection,
            raw_probability=probability,
            source="soccer_model",
        )
        for selection, probability in raw.items()
    ]
    # Each side priced at the FAIR price of its own probability: no edge exists.
    quotes = [
        BookQuote(
            game_id=game.game_id,
            book="DraftKings",
            market="moneyline",
            observed_utc="2026-11-28T12:00:00Z",
            pre_match=True,
            side_prices={selection: 1.0 / probability for selection, probability in raw.items()},
        )
    ]
    scored = score_forecasts(forecasts, quotes, league=league, reports={segment: report})
    assert len(scored) == 3
    published = {forecast.selection: forecast.calibrated_probability for forecast in scored}
    assert sum(published.values()) == pytest.approx(1.0, abs=1e-9)
    for forecast in scored:
        expected = published[forecast.selection] * forecast.decimal_price - 1.0
        assert forecast.eligibility["claimed_edge"] == pytest.approx(expected, abs=1e-6)
    # The unnormalised tuple is exactly the drift the boundary removes.
    assert sum(report.calibrate(p, s) for s, p in raw.items()) > 1.02


def test_exact_kelly_matches_brute_force_without_a_combined_floor():
    """The live band is ``None..5.00``; parity was only ever tested at 3.30."""
    _league, rows = _three_market_board(games=15)
    eligible = eligible_rows(rows, policy=GatePolicy())
    reference = _brute_force_kelly(
        eligible,
        min_legs=2,
        max_legs=3,
        limit=3,
        min_combined_odds=0.0,
        max_combined_odds=5.00,
    )
    tickets = build_accas(
        eligible,
        min_legs=2,
        max_legs=3,
        limit=3,
        ranking_metric=RANKING_METRIC_KELLY,
        min_combined_odds=None,
        max_combined_odds=5.00,
        require_disjoint_games=True,
    )
    assert reference
    assert [_leg_keys(ticket) for ticket in tickets] == [
        [(row["game_id"], row["market"], row["selection"], row.get("line")) for row in combo]
        for combo in reference
    ]
    for ticket in tickets:
        assert ticket["combined_decimal_odds"] <= 5.00 + 1e-9
    games = [leg["game_id"] for ticket in tickets for leg in ticket["legs"]]
    assert len(games) == len(set(games)), "tickets on one card must not share a fixture"


def test_legacy_receipt_without_disjoint_games_replays_as_frozen():
    """A receipt predating the key replays under the old rule, not today's."""
    def day(policy):
        return DayEvidence(
            date=DAY,
            lane="nhl",
            league="nhl",
            decision_id="d-legacy",
            frozen_at="",
            receipt={},
            candidate_pool=[],
            selection_policy=policy,
            outcomes_by_fid={},
        )

    assert replay_policy_limits(day({}), ReplaySpec())["require_disjoint_games"] is False
    assert (
        replay_policy_limits(day({"require_disjoint_games": True}), ReplaySpec())[
            "require_disjoint_games"
        ]
        is True
    )


def test_gate_fails_closed_on_an_implausible_book_benchmark():
    """``beats_book`` may not admit a leg when the benchmark cannot be a book.

    The paired verdict is the gate's sharpest test, and it is worthless if the
    devigged prices were paired with the wrong snapshot or the wrong side. A
    segment whose book scores worse than an uninformative split is refused with
    its own reason — not silently rewrote to ``worse_than_book``, which would
    blame the model for broken data.
    """
    report = _calibrated_report(n=40)
    report.book_benchmark_implausible = True
    _, rows = _pool(None, report=report, prior_roi={"status": "positive", "n": 9, "roi": 0.02})
    reasons = rows[0]["eligibility"]["reasons"]
    assert "book_benchmark_implausible" in reasons
    assert not rows[0]["eligibility"]["acca_eligible"]
    assert eligible_rows(rows, policy=GatePolicy()) == []

    # The switch still belongs to the policy: a lane told to ignore the book is
    # not refused on the book's account.
    _, relaxed = _pool(
        None,
        report=report,
        prior_roi={"status": "positive", "n": 9, "roi": 0.02},
        policy=GatePolicy(max_claimed_edge=None, require_model_beats_book_brier=False),
    )
    assert "book_benchmark_implausible" not in relaxed[0]["eligibility"]["reasons"]


def test_card_discloses_an_unmeasured_book_gate_instead_of_silently_passing_it(tmp_path):
    """A cold-start admission must not read like a measured one.

    The card listed every gate except the book benchmark, so a ticket admitted
    at ``n_book_games=5`` of a 30-game floor showed ``calibrated n>=30`` and
    nothing that said the model-vs-book comparison never ran.
    """
    league, rows = _pool(tmp_path)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    receipt["selection_policy"]["min_book_brier_games"] = 30
    receipt["selection_policy"]["require_model_beats_book_brier"] = True
    legs = receipt["accas"][0]["legs"]
    for leg in legs:
        leg["eligibility"] = {
            "beats_book": None,
            "cold_start_admitted": True,
            "prior_roi_cold_start_provisional": True,
            "brier_delta_vs_book": -0.017061,
        }
        leg["calibration"] = {"beats_book": None, "n_book_games": 5, "n": 3292}
    card = render_card(receipt)
    # The gate itself is now named, conditionally on the frozen policy.
    assert "book n>=30 (blocks only on a measured trail)" in card
    # The per-leg state says the floor was not reached, with both numbers.
    assert "book: UNMEASURED (5 of 30 paired games)" in card
    assert "cold-start admission" in card
    assert "ROI cold start (0 settled rows)" in card
    # The -0.017 delta over five games is noise and must not be presented as a
    # verdict about the book.
    assert "-0.0171" not in card
    total = len(legs)
    assert f"book benchmark UNMEASURED on {total} of {total} leg(s)" in card
    # The disclosure is additive: every gate that was already named still is.
    assert "calibrated n>=30" in card
    assert "named-book pre-tip only" in card


def test_card_prints_a_measured_book_verdict_with_its_sample_and_sign(tmp_path):
    league, rows = _pool(tmp_path)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    receipt["selection_policy"]["min_book_brier_games"] = 30
    receipt["selection_policy"]["require_model_beats_book_brier"] = True
    legs = receipt["accas"][0]["legs"]
    legs[0]["eligibility"] = {"beats_book": False, "brier_delta_vs_book": 0.010438}
    legs[0]["calibration"] = {"beats_book": False, "n_book_games": 36}
    legs[1]["eligibility"] = {"beats_book": True, "brier_delta_vs_book": -0.020014}
    legs[1]["calibration"] = {"beats_book": True, "n_book_games": 40}
    card = render_card(receipt)
    # Sign follows the ledger convention: positive delta means the model trails.
    assert "book: trails (+0.0104 over 36 paired games)" in card
    assert "book: beaten (-0.0200 over 40 paired games)" in card
    assert "UNMEASURED" not in card


def test_receipt_without_book_fields_renders_exactly_as_before(tmp_path):
    """Old receipts carry no calibration/eligibility: no invented verdicts."""
    league, rows = _pool(tmp_path)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    for leg in receipt["accas"][0]["legs"]:
        leg.pop("calibration", None)
        leg.pop("eligibility", None)
    card = render_card(receipt)
    assert "book:" not in card
    assert "book n>=" not in card
    assert "UNMEASURED" not in card
    assert "calibrated n>=30" in card
    assert "MONEYLINE" in card


def _no_bet_receipt(*, priced: int = 7, eligible: int = 0) -> dict:
    return {
        "schema_version": NO_BET_SCHEMA,
        "date": "2026-12-01",
        "target_date": "2026-12-01",
        "league": "eng.1",
        "decision_id": "a" * 20,
        "frozen_at": "2026-12-01T10:15:21Z",
        "captured_at": "2026-12-01T10:15:21Z",
        "status": "frozen_no_bet",
        "paper_only": True,
        "reason": "no_qualifying_pre_tip_ticket_at_decision_cutoff",
        "candidate_pool": [],
        "positions": [],
        "ticket_decision": {"candidate_count": priced, "eligible_count": eligible},
        "selection_policy": {
            "min_samples": 30,
            "brier_cap": 0.22,
            "min_book_brier_games": 30,
            "require_model_beats_book_brier": True,
            "min_leg_odds": 1.2,
            "max_leg_odds": 3.0,
            "min_legs": 2,
            "max_legs": 3,
            "limit": 3,
            "ranking_metric": "kelly_log_growth",
        },
    }


def test_a_no_bet_day_renders_a_card_naming_what_it_priced(tmp_path):
    """A no-bet receipt is a decision, and it must be readable as one.

    The eng.1 2026-12-01 receipt froze ``pool 7 / 0 eligible`` and shipped as
    JSON only — no card — so the one artifact the zero-ticket audit is about
    had no human-readable statement of the gate basis it failed.
    """
    card = render_card(_no_bet_receipt())
    assert "no paper bet · pool 7 priced · 0 eligible · day frozen" in card
    assert "reason: no_qualifying_pre_tip_ticket_at_decision_cutoff" in card
    assert "NO PAPER BET — no single or multi-leg paper ticket" in card
    # The gate line is the same one a ticket card would show.
    assert "book n>=30 (blocks only on a measured trail)" in card
    assert "calibrated n>=30" in card
    # No positions, so no leg lines and no unmeasured-leg footnote.
    assert "UNMEASURED on" not in card
    assert "MONEYLINE" not in card


def test_settle_lane_writes_a_card_for_a_frozen_no_bet_day(tmp_path):
    """The card is written by the settle pass, so no-bet days need to be in it."""
    lane = tmp_path / "eng.1"
    lane.mkdir(parents=True)
    receipt = _no_bet_receipt()
    (lane / "auto_tickets_2026-12-01_no_bet.json").write_text(
        json.dumps(receipt), encoding="utf-8"
    )
    settle_lane(tmp_path, LEAGUES["eng.1"], {})
    card_path = lane / "auto_tickets_2026-12-01.txt"
    assert card_path.exists(), "a frozen no-bet day must publish a card"
    card = card_path.read_text(encoding="utf-8")
    assert "pool 7 priced · 0 eligible" in card
    assert "gates:" in card
    # The receipt itself is evidence and must not be rewritten by the render.
    frozen = json.loads((lane / "auto_tickets_2026-12-01_no_bet.json").read_text())
    assert frozen["decision_id"] == receipt["decision_id"]


def test_a_cold_start_band_reports_the_floor_it_admits_under():
    """``{"n": 0}`` with no floor is a count with no standard.

    The coverage dump copies ``minimum_samples`` beside every band's ``n``. A
    cold start returned no such key, so the 2026-12-01 eng.1 dump read
    ``{"n": 0, "status": "cold_start", "minimum_samples": null}`` — the one
    lane an audit most needs to read as "0 of 20" showed nothing.
    """
    band = roi_band([], as_of_day=DAY)
    assert band["status"] == "cold_start"
    assert band["n"] == 0
    assert band["minimum_samples"] == MIN_ROI_SAMPLES
    # Every other status already carried it; the floors must agree.
    few = roi_band([("2026-11-01", 1.9, "win")] * 3, as_of_day=DAY)
    assert few["minimum_samples"] == band["minimum_samples"]


def test_the_book_gate_line_states_what_the_gate_does():
    """``require_model_beats_book_brier`` is a conjunction, not a requirement.

    The predicate is ``beats_book is False and n_book_games >= floor``: an
    unmeasured comparison admits and a measured trail blocks. A card line
    reading "must beat book" described a stricter gate than the one that ran,
    on the same card that says ``book: UNMEASURED``.
    """
    from bullion.tickets import _book_gate_text

    policy = {"min_book_brier_games": 30, "require_model_beats_book_brier": True}
    text = _book_gate_text(policy)
    assert text == "book n>=30 (blocks only on a measured trail)"
    assert "must beat book" not in text
    # The floor alone, when the lane is told not to hold the book against it.
    assert _book_gate_text({"min_book_brier_games": 30}) == "book n>=30"
    # No floor in the frozen policy: say nothing rather than invent one.
    assert _book_gate_text({"require_model_beats_book_brier": True}) == ""


def test_card_states_when_the_freeze_lagged_its_planned_cutoff(tmp_path):
    """nba 2026-12-01: cutoff 18:00Z, quotes observed 19:15:24Z (+75 min).

    ``decision_cutoff`` is a floor, not a timestamp — the freeze runs on the
    first tick at or after it and uses that tick's board. The receipt records
    both instants; the card recorded neither relationship.
    """
    league, rows = _pool(tmp_path)
    receipt, _ = _freeze(tmp_path, rows, league=league)
    receipt["ticket_decision"] = {"planned_cutoff_utc": "2026-11-28T14:00:00Z"}
    for leg in receipt["accas"][0]["legs"]:
        leg["price_evidence"] = {"observed_utc": "2026-11-28T15:15:24Z"}
    card = render_card(receipt)
    assert "+75 min later" in card
    assert "planned cutoff" in card

    # A freeze at its cutoff says nothing, because there is no gap to disclose.
    receipt["ticket_decision"] = {"planned_cutoff_utc": "2026-11-28T15:15:24Z"}
    assert "planned cutoff" not in render_card(receipt)

    # No planned cutoff recorded: no line, rather than an invented one.
    receipt["ticket_decision"] = {}
    assert "planned cutoff" not in render_card(receipt)


def test_pick_row_does_not_claim_unmeasured_residual_games(tmp_path):
    _, rows = _pool(tmp_path, n=1)
    assert "residual_games" not in rows[0]


@pytest.mark.parametrize("sides", [("home", "away", "draw"), ("home", "away")])
def test_pick_training_outcome_rows_counts_sides_not_games(tmp_path, sides):
    book = CalibrationBook()
    for game in range(4):
        for side in sides:
            book.add(SEGMENT, 1 / len(sides), int(side == "home"),
                     "2026-11-01", f"game{game}", selection=side)
    report = book.report(SEGMENT, DAY)
    _, rows = _pool(tmp_path, n=1, report=report)
    assert report.n_games == 4
    assert rows[0]["training_outcome_rows"] == len(sides) * report.n_games
    assert "training_games" not in rows[0]


def test_the_brier_line_keeps_its_markets_apart():
    """A lane is three models. The delta must not average them into one number.

    Measured 2026-12-14 on the committed receipts: totals beat the closing line
    (n=41, mean paired delta -0.0265, bootstrap 95% [-0.051, -0.001]) while
    spreads (n=58, -0.0053) and moneylines (n=20, -0.0043) cannot be told apart
    from it. A lane-level average reports "slightly ahead" and hides which
    market to fix, so the split ships in the ledger.
    """
    from bullion.tickets import _selected_leg_brier

    def leg(market, selection, probability, outcome, price, sides):
        return {
            "market": market,
            "selection": selection,
            "calibrated_probability": probability,
            "outcome": outcome,
            "book": {"side_prices": sides, "selected_decimal_price": price},
        }

    report = {
        "history": [
            {
                "date": "2026-12-10",
                "positions": [
                    {
                        "legs": [
                            # totals: the model is closer than a 50/50 book
                            leg("total", "over", 0.620, "win", 1.90, {"over": 1.90, "under": 2.00}),
                            leg("total", "under", 0.400, "loss", 2.00, {"over": 1.90, "under": 2.00}),
                            # spreads: the model is worse than the book
                            leg("spread", "home", 0.400, "loss", 2.50, {"home": 2.50, "away": 1.55}),
                            leg("spread", "away", 0.520, "win", 1.55, {"home": 2.50, "away": 1.55}),
                        ]
                    }
                ],
            }
        ]
    }
    block = _selected_leg_brier(report)
    assert block is not None
    split = block["selected_leg_brier_by_market"]
    assert set(split) == {"spread", "total"}
    assert sum(m["n"] for m in split.values()) == block["selected_leg_n"] == 4
    for market, row in split.items():
        assert row["delta"] == pytest.approx(row["model_brier"] - row["book_brier"], abs=2e-6)
    # The two markets disagree in sign; the lane average would hide that.
    assert split["total"]["delta"] < 0 < split["spread"]["delta"]


def _calibration_pair(delta: float, game: str):
    """A (model, book, result, game) tuple whose paired Brier delta is ``delta``.

    With ``book=0.60`` and a winner, ``(m-1)^2 - 0.16 = delta``, so the model
    probability that produces any chosen delta is ``1 - sqrt(0.16 + delta)``.
    """
    return (1.0 - math.sqrt(0.16 + delta), 0.60, 1, game)


def test_the_calibration_band_decides_on_its_interval_not_a_sample_size():
    """``beats``/``trails`` need the whole interval on one side; else ``unknown``."""
    from bullion.tickets import CALIBRATION_MIN_PAIRS, calibration_band

    beats = calibration_band(
        [_calibration_pair(d, f"g{i}") for i, d in enumerate(
            [-0.15, -0.13, -0.14, -0.16, -0.15, -0.12, -0.15, -0.14, -0.16, -0.13])]
    )
    assert beats["verdict"] == "beats"
    assert beats["delta"] < 0 and beats["upper"] < 0
    assert beats["n_games"] == 10

    trails = calibration_band(
        [_calibration_pair(d, f"g{i}") for i, d in enumerate(
            [0.15, 0.13, 0.14, 0.16, 0.15, 0.12, 0.15, 0.14, 0.16, 0.13])]
    )
    assert trails["verdict"] == "trails"
    assert trails["lower"] > 0

    # Below the floor there is no verdict at all, only ``cold_start``.
    short = calibration_band(
        [_calibration_pair(-0.15, f"g{i}") for i in range(CALIBRATION_MIN_PAIRS - 1)]
    )
    assert short["verdict"] == "cold_start"
    assert short["status"] == "cold_start"


def test_identical_deltas_are_not_a_verdict():
    """Zero spread is zero information, not infinite confidence.

    Eight identical pairs give a standard error of exactly zero; an interval
    built on that divides by nothing and calls it significance. The band has to
    refuse to speak.
    """
    from bullion.tickets import calibration_band

    flat = calibration_band([_calibration_pair(-0.15, f"g{i}") for i in range(9)])
    assert flat["verdict"] == "unknown"
    assert flat["se"] is None


def test_admission_needs_more_than_refusal_does():
    """A market can be refused on a 90% interval and admitted only on 99%.

    ~31 lane-markets are re-tested daily, so a 90% admission bar would keep
    roughly one spurious admission in flight. Refusals are cheap and heal on
    their own ledger; admissions stake money. Same data, different bars.
    """
    from bullion.tickets import CALIBRATION_Z_ADMIT, CALIBRATION_Z_REFUSE, calibration_band

    assert CALIBRATION_Z_ADMIT > CALIBRATION_Z_REFUSE > 0
    # Mean -0.020 on a standard error of ~0.0095: 1.645*se = 0.0156 < 0.020, so
    # a 90% bar would admit; 2.33*se = 0.0221 > 0.020, so this one must not.
    deltas = [-0.05, 0.01] * 5
    band = calibration_band([_calibration_pair(d, f"g{i}") for i, d in enumerate(deltas)])
    assert band["delta"] == pytest.approx(-0.02, abs=1e-6)
    assert band["delta"] + CALIBRATION_Z_REFUSE * band["se"] < 0, "90% would have admitted"
    assert band["verdict"] == "unknown"


def test_one_fixture_does_not_count_as_many_witnesses():
    """The interval is taken across games, not across rows.

    One fixture prices several markets, and they rise and fall with the same
    result. Treating them as independent divides the standard error by sqrt(k)
    and manufactures confidence out of a handful of afternoons.
    """
    from bullion.tickets import calibration_band

    deltas = [-0.02, -0.01, -0.03, -0.04] * 3
    # Twelve picks from four fixtures...
    clustered = calibration_band(
        [_calibration_pair(d, f"g{i % 4}") for i, d in enumerate(deltas)]
    )
    assert clustered["n"] == 12 and clustered["n_games"] == 4
    # ...against the same twelve numbers spread over twelve fixtures. Different
    # amounts of evidence, so they must not produce the same interval.
    spread = calibration_band(
        [_calibration_pair(d, f"g{i}") for i, d in enumerate(deltas)]
    )
    assert spread["n_games"] == 12
    assert clustered["se"] > spread["se"]


def test_a_pair_count_does_not_buy_degrees_of_freedom():
    """Eight rows from two games is a one-degree-of-freedom standard error.

    Before the games floor, that cell emitted ``beats`` at se=0.0025 — a verdict
    built on two afternoons. The fixture count is now a floor in its own right,
    because the interval is taken across fixtures and only they add confidence.
    """
    from bullion.tickets import CALIBRATION_MIN_GAMES, calibration_band

    two_games = [
        _calibration_pair(d, g)
        for d, g in [
            (-0.15, "a"), (-0.14, "a"), (-0.16, "a"), (-0.15, "a"),
            (-0.15, "b"), (-0.13, "b"), (-0.14, "b"), (-0.16, "b"),
        ]
    ]
    assert len(two_games) == 8 >= 8
    short = calibration_band(two_games)
    assert short["n_games"] == 2 < CALIBRATION_MIN_GAMES
    assert short["verdict"] == "cold_start"
    assert short["se"] is None

    # The same evidence, once it actually comes from four fixtures, speaks.
    four = [
        _calibration_pair(d, f"g{i % CALIBRATION_MIN_GAMES}")
        for i, d in enumerate([-0.15, -0.13, -0.14, -0.16, -0.15, -0.12, -0.15, -0.14, -0.16, -0.13])
    ]
    assert calibration_band(four)["verdict"] == "beats"
def test_a_lane_that_beats_the_closing_line_is_admitted_over_a_losing_roi_band(tmp_path):
    """The canary for the ``beats`` branch: without it the path is never tested.

    The ROI band says non_positive on 20 settled picks; the measurement ledger
    says the model's probabilities have beaten the closing line across 40 graded
    picks. The noisy authority does not get the last word, and the row has to
    say which one admitted it.
    """
    _, rows = _pool(
        tmp_path,
        n=3,
        prior_roi={"status": "non_positive", "n": 20, "roi": -0.05},
        calibration={
            "moneyline": {"verdict": "beats", "n": 40, "delta": -0.031, "se": 0.008}
        },
    )
    assert rows, "the pool must still price something"
    for row in rows:
        eligibility = row["eligibility"]
        assert eligibility["acca_eligible"] is True
        assert eligibility["admission_authority"] == "calibration"
        assert "prior_roi_not_positive_but_model_beats_book" in eligibility["reasons"]
        assert "prior_roi_not_positive" not in eligibility["hard_reasons"]
        assert eligibility["prior_calibration_verdict"] == "beats"
        assert eligibility["prior_calibration_n"] == 40


def test_a_green_roi_band_cannot_admit_a_market_that_trails_the_closing_line(tmp_path):
    """The mirror: cash on a model that loses to the price is luck, not policy."""
    _, rows = _pool(
        tmp_path,
        n=3,
        prior_roi={"status": "positive", "n": 30, "roi": 0.09},
        calibration={
            "moneyline": {"verdict": "trails", "n": 50, "delta": 0.024, "se": 0.007}
        },
    )
    assert rows
    for row in rows:
        eligibility = row["eligibility"]
        assert eligibility["acca_eligible"] is False
        assert "market_trails_closing_line" in eligibility["hard_reasons"]
        assert eligibility["admission_authority"] == "refused"


def test_every_admission_names_its_authority(tmp_path):
    """No leg is admitted by nobody: the authority is always one named value."""
    _, rows = _pool(tmp_path, n=3, prior_roi={"status": "positive", "n": 30, "roi": 0.05})
    assert rows
    for row in rows:
        assert row["eligibility"]["admission_authority"] == "roi_band"

    # No calibration opinion supplied at all leaves the gate exactly as it was.
    _, untouched = _pool(
        tmp_path, n=3, prior_roi={"status": "non_positive", "n": 20, "roi": -0.05}
    )
    assert untouched
    for row in untouched:
        assert row["eligibility"]["admission_authority"] == "refused"
        assert row["eligibility"]["prior_calibration_verdict"] == "unknown"


def test_the_calibration_ledger_cannot_be_starved_by_the_gate(tmp_path):
    """The measurement ledger reads refused picks; the capital ledger does not.

    This is the structural promise PR #105 shipped with and did not pin: a gate
    that refuses everything must still leave the model's own record intact, or
    every refusal shrinks the sample it will be judged on and the gate seals its
    own evidence supply. Docstrings do not fail builds; this does.
    """
    # An uncalibrated segment as well as a losing band: nothing the capital
    # ledger will count, so `clean_only=True` is empty by construction.
    league, rows = _pool(
        tmp_path,
        n=6,
        report=_calibrated_report(n=4),
        prior_roi={"status": "non_positive", "n": 20, "roi": -0.05},
    )
    assert rows
    _freeze(tmp_path, rows, league=league, limit=1)
    settle_lane(tmp_path, league, _final_games([row["game_id"] for row in rows]))

    capital = settled_pick_history_by_market(tmp_path, league, clean_only=True)
    assert sum(len(v) for v in capital.values()) == 0, "the gate refused every pick"

    ledger = calibration_history_by_market(tmp_path, league)
    assert sum(len(v) for v in ledger.values()) >= 1, (
        "the measurement ledger must survive a refusing gate"
    )
    for market, pairs in ledger.items():
        for model_probability, book_probability, result, game in pairs:
            assert 0.0 <= model_probability <= 1.0
            assert 0.0 <= book_probability <= 1.0
            assert result in {0, 1}
            assert game, "a clustered interval needs the fixture it came from"


# ---------------------------------------------------------------------------
# The dial: stake proportional to evidence, so "level with the price" has an
# answer that is neither open nor shut.
# ---------------------------------------------------------------------------


def test_the_dial_prices_a_market_that_trails_the_closing_line_at_zero():
    """A veto is a veto: the confidence axis decides, whatever the claim says."""
    from bullion.tickets import admission_stake

    dial = admission_stake(
        probability=0.58,
        price=1.95,
        prior_calibration={"verdict": "trails", "delta": 0.02, "se": 0.01},
    )
    assert dial["stake"] == 0.0
    assert dial["reason"] == "trails_closing_line"
    assert dial["claimed_edge"] > 0, "a good-looking claim does not survive a veto"


def test_the_dial_prices_parity_at_nothing_rather_than_refusing_it():
    """"Level with the price" is a number, and the number is zero.

    The claimed edge is real to the model and the record says it did not survive
    settlement; the posterior is the blend, and the blend has nothing left to
    stake. This is what ncaa_m is: ~200 graded picks of parity, not a coin flip.
    """
    from bullion.tickets import admission_stake

    dial = admission_stake(
        probability=0.545,                     # ~+6% claimed at 1.95
        price=1.95,
        prior_roi={"status": "non_positive", "roi": -0.08, "weight": 35.0},
        prior_calibration={"verdict": "unknown", "delta": 0.006, "se": 0.006},
    )
    assert dial["claimed_edge"] > 0.05
    assert dial["posterior_edge"] < 0, "the record takes the claim below zero"
    assert dial["stake"] == 0.0
    assert dial["reason"] == "no_edge_after_record"
    assert dial["confidence"] < 0.5, "and the confidence axis agrees it is behind"


def test_the_dial_sizes_a_market_that_beats_the_price():
    """The admission branch, canaried: positive, bounded by half-Kelly, printed."""
    from bullion.tickets import DEFAULT_KELLY_FRAC, admission_stake

    dial = admission_stake(
        probability=0.56,                     # +9.2% claimed at 1.95
        price=1.95,
        prior_roi={"status": "positive", "roi": 0.05, "weight": 30.0},
        prior_calibration={"verdict": "beats", "delta": -0.03, "se": 0.008},
    )
    assert dial["reason"] == "stake"
    assert dial["confidence"] == 1.0
    assert 0 < dial["stake"] <= DEFAULT_KELLY_FRAC
    # Kelly on the posterior, times the fractional multiplier and confidence.
    assert dial["stake"] == pytest.approx(
        DEFAULT_KELLY_FRAC * dial["kelly"] * dial["confidence"], abs=2e-6
    )


def test_an_unmeasured_market_is_not_penalised_for_being_unmeasured():
    """No calibration opinion means no confidence penalty, not a zero."""
    from bullion.tickets import admission_stake

    dial = admission_stake(
        probability=0.56,
        price=1.95,
        prior_roi={"status": "cold_start", "roi": None, "weight": 0.0},
        prior_calibration=None,
    )
    assert dial["confidence"] == 1.0
    assert dial["reason"] == "stake"
    assert dial["stake"] > 0


def test_the_dial_never_exceeds_the_fractional_kelly_cap():
    """Half-Kelly stays half-Kelly: the dial can only scale down."""
    from bullion.tickets import DEFAULT_KELLY_FRAC, admission_stake

    for probability in (0.52, 0.56, 0.60, 0.70):
        dial = admission_stake(
            probability=probability,
            price=1.95,
            prior_calibration={"verdict": "beats", "delta": -0.05, "se": 0.01},
        )
        assert dial["stake"] <= DEFAULT_KELLY_FRAC


def test_the_gate_prints_the_dial_on_every_row(tmp_path):
    """Admission must be auditable as arithmetic, not as policy."""
    _, rows = _pool(tmp_path, n=2)
    assert rows
    for row in rows:
        eligibility = row["eligibility"]
        assert "admission_stake" in eligibility
        assert eligibility["admission_stake_reason"] in {
            "stake", "no_edge_after_record", "trails_closing_line", "refused_before_sizing"
        }
        # The three inputs travel with the number.
        for key in (
            "admission_confidence",
            "admission_posterior_edge",
            "admission_claimed_edge",
            "admission_roi_shrink",
        ):
            assert key in eligibility


def test_ticket_money_follows_the_dial():
    """A ticket's share of the day's budget is its legs' mean stake."""
    from bullion.tickets import _dial_weights

    tickets = [
        {"legs": [{"eligibility": {"admission_stake": 0.02}}]},
        {"legs": [{"eligibility": {"admission_stake": 0.06}}]},
        {"legs": [{"eligibility": {"admission_stake": 0.01}},
                  {"eligibility": {"admission_stake": 0.03}}]},
    ]
    assert _dial_weights(tickets) == pytest.approx([0.02, 0.06, 0.02])
    # A ticket made of unpriced legs weighs nothing.
    assert _dial_weights([{"legs": [{"eligibility": {"admission_stake": 0.0}}]}]) == [0.0]


def test_a_card_the_dial_declined_gets_no_money():
    """"No opinion" and "no stake" are different answers, and only one splits.

    A ticket whose legs never met the dial keeps the legacy equal split. A ticket
    whose legs all priced at zero must get nothing: falling back to equal stakes
    there stakes money the dial refused, which is the failure it exists to
    prevent — and it is reachable, because the rescue paths admit legs whose
    market record is negative.
    """
    from bullion.tickets import _allocate_live_stakes, _dial_weights

    declined = [
        {"legs": [{"eligibility": {"admission_stake": 0.0}}]},
        {"legs": [{"eligibility": {"admission_stake": 0.0}}]},
    ]
    weights = _dial_weights(declined)
    assert weights == [0.0, 0.0], "zero is an opinion, not an absence"
    assert _allocate_live_stakes(declined, 100.0, "daily_pct", 0.25, 0.25, weights, 0.0) == [
        0.0,
        0.0,
    ]

    # Legacy receipts carry no field at all, and keep the equal split.
    legacy = [{"legs": [{"eligibility": {"acca_eligible": True}}]}] * 2
    assert _dial_weights(legacy) is None
    assert _allocate_live_stakes(legacy, 100.0, "daily_pct", 0.25, 0.25, None, 0.0) == [
        12.5,
        12.5,
    ]


def test_the_day_is_split_equally_over_slots_and_a_refused_slot_stays_unspent():
    """A dial weight is a veto. The money is the day's, divided over the card's slots.

    Live case, Espanyol vs Celta Vigo 2026-12-14: three singles, the dial staked
    the spread and priced both totals at zero. Two earlier readings of that card
    were both wrong. Paying each position its dial fraction (0.0093 of bank) put
    2.36 units behind a 25%-of-bank day. Paying each position a share of the
    budget put 63.58 units — the whole day — on one leg of one match, because the
    other two positions had priced themselves at zero and a share of a budget
    only one ticket can claim is always 100%.

    Equal slots: the day is divided by how many positions the card may carry, a
    priced position claims one slot, a zero-priced position claims none, and an
    unclaimed slot is not redistributed.
    """
    from bullion.tickets import _allocate_live_stakes

    bank = 254.321
    card = [
        {"legs": [{"eligibility": {"admission_stake": 0.009297}}]},
        {"legs": [{"eligibility": {"admission_stake": 0.0}}]},
        {"legs": [{"eligibility": {"admission_stake": 0.0}}]},
    ]
    stakes = _allocate_live_stakes(
        card, bank, "daily_pct", 0.25, 0.25, [0.009297, 0.0, 0.0], 0.0, slots=3
    )
    assert stakes[0] == pytest.approx(bank * 0.25 / 3)
    assert stakes[1] == stakes[2] == 0.0, (
        "a zero-priced leg stakes nothing: on this card those two were the under "
        "and the over of the same 2.5 line, so paying both is a guaranteed loss"
    )
    assert sum(stakes) == pytest.approx(bank * 0.25 / 3), "one slot of three"
    assert sum(stakes) < bank * 0.25


def test_three_staked_slots_deploy_the_whole_day_equally():
    """A full card spends the day's fraction, evenly, whatever the dial's sizes are."""
    from bullion.tickets import _allocate_live_stakes

    bank = 254.321
    card = [{"legs": [{"eligibility": {"admission_stake": s}}]} for s in (0.01, 0.02, 0.03)]
    # Sizes differ by 3x; stakes do not. The ranking still uses the dial.
    stakes = _allocate_live_stakes(
        card, bank, "daily_pct", 0.25, 0.25, [0.01, 0.02, 0.03], 0.0, slots=3
    )
    assert stakes == pytest.approx([bank * 0.25 / 3] * 3)
    assert sum(stakes) == pytest.approx(bank * 0.25), "a full card deploys the day"


def test_a_slot_nothing_claims_is_not_redistributed():
    """Two priced positions on a three-slot card deploy two thirds, not all of it."""
    from bullion.tickets import _allocate_live_stakes

    card = [{"legs": [{"eligibility": {"admission_stake": v}}]} for v in (0.01, 0.0, 0.03)]
    stakes = _allocate_live_stakes(
        card, 100.0, "daily_pct", 0.25, 0.25, [0.01, 0.0, 0.03], 0.0, slots=3
    )
    assert stakes == pytest.approx([25.0 / 3, 0.0, 25.0 / 3])
    assert sum(stakes) == pytest.approx(50.0 / 3), "the third slot stays available, unspent"

    # Without a slot count the allocator falls back to the priced positions, so a
    # caller that has no card limit still cannot over-deploy the day.
    fallback = _allocate_live_stakes(
        card, 100.0, "daily_pct", 0.25, 0.25, [0.01, 0.0, 0.03], 0.0
    )
    assert fallback == pytest.approx([12.5, 0.0, 12.5])



def test_the_stake_does_not_decide_eligibility(monkeypatch, tmp_path):
    """Composition is closed, and this is the assertion that says so.

    The decided state: the dial prices, the gate admits, and a zero stake never
    moves a leg off a card. Prose alone would let that drift in either
    direction — someone "fixing" the dial into a third refusal, or opening
    composition to make a card look fuller. So force the dial to decline
    everything and require the card to come out identical.
    """
    import bullion.tickets as tickets_module

    _, baseline = _pool(tmp_path, n=4)
    before = [(row["eligibility"]["acca_eligible"]) for row in baseline]
    assert any(before), "fixture must admit something or this proves nothing"

    real_dial = tickets_module.admission_stake

    def always_declines(**kwargs):
        return {**real_dial(**kwargs), "stake": 0.0, "reason": "no_edge_after_record"}

    monkeypatch.setattr(tickets_module, "admission_stake", always_declines)
    _, declined = _pool(tmp_path, n=4)

    after = [row["eligibility"]["acca_eligible"] for row in declined]
    assert after == before, "a zero stake changed who is eligible"
    assert all(row["eligibility"]["admission_stake"] == 0.0 for row in declined)
    assert all(
        row["eligibility"]["admission_stake_reason"] == "no_edge_after_record"
        for row in declined
    )
    # And the money still respects it: an all-declined card stakes nothing.
    from bullion.tickets import _allocate_live_stakes, _dial_weights

    card = [{"legs": [row]} for row in declined[:2]]
    weights = _dial_weights(card)
    assert weights == [0.0, 0.0]
    assert _allocate_live_stakes(card, 100.0, "daily_pct", 0.25, 0.25, weights, 0.0) == [0.0, 0.0]


def test_an_override_buys_a_place_on_the_card_not_a_stake():
    """Both override reasons are real, and both are one coin-flip from nothing.

    ncaa_m's shadow unlock sat 0.65 standard errors from zero; nhl's lane-profit
    override rested on +2.60 flat units across seven settled tickets. Each bought
    a market back onto the card, and each is exactly the kind of evidence that
    must not be allowed to size a bet. So an override stakes nothing — while a
    lane with simply not enough evidence yet keeps its stake, because that is the
    only door a new lane has.
    """
    from bullion.tickets import provisional_stake_veto

    assert (
        provisional_stake_veto(["calibration_not_sufficient_for_accas", "prior_roi_shadow_unlock"])
        == "prior_roi_shadow_unlock"
    )
    assert (
        provisional_stake_veto(["prior_roi_not_positive_but_lane_profit_positive"])
        == "prior_roi_not_positive_but_lane_profit_positive"
    )
    # Not a verdict against the lane, only the absence of one: esp.1 lives here.
    assert provisional_stake_veto(["prior_roi_insufficient_sample"]) is None
    assert provisional_stake_veto([]) is None


# ---------------------------------------------------------------------------
# A publication moves no money (2026-12-14)
# ---------------------------------------------------------------------------


def _leg(outcome, price=2.0):
    return {"outcome": outcome, "book": {"selected_decimal_price": price}}


def test_a_zero_stake_loss_books_nothing():
    """nhl's 2026-12-14 publication lost and the ledger charged it -1.00u.

    ``stake_units`` was 0.0; ``or 1.0`` is falsy-blind, so a bet that risked
    nothing was settled as a one-unit bet. A publication is graded, not paid.
    """
    from bullion.tickets import _settle_position

    position = {"legs": [_leg("loss")], "stake_units": 0.0}
    _settle_position(position)
    assert position["grade_status"] == "loss"
    assert position["profit_units"] == 0.0


def test_a_zero_stake_win_credits_nothing():
    """The mirror image, and the dangerous half: a win must not mint profit.

    That profit would flow into ``settled_ticket_profit_by_market``, which is what
    the lane-profit override reads — so a publication could help buy a market back
    in with money it never put up.
    """
    from bullion.tickets import _settle_position, _position_realised_profit

    position = {"legs": [_leg("win", 3.0)], "stake_units": 0.0}
    _settle_position(position)
    assert position["grade_status"] == "win"
    assert position["profit_units"] == 0.0
    assert _position_realised_profit({**position, "profit_units": 2.0}) == 0.0


def test_a_real_stake_still_settles_normally():
    from bullion.tickets import _settle_position

    lost = {"legs": [_leg("loss")], "stake_units": 2.5}
    _settle_position(lost)
    assert lost["profit_units"] == -2.5

    won = {"legs": [_leg("win", 3.0)], "stake_units": 4.0}
    _settle_position(won)
    assert won["profit_units"] == 8.0


def test_a_receipt_with_no_stake_field_keeps_its_legacy_unit():
    """Flat one-unit receipts predate stake_units; absent is not zero."""
    from bullion.tickets import _settle_position, _position_stake

    assert _position_stake({}) == 1.0
    position = {"legs": [_leg("loss")]}
    _settle_position(position)
    assert position["profit_units"] == -1.0


def _two_position_receipt(tmp_path, league, rows, *, publication_stake=0.0):
    """Freeze one staked ticket, then add a second position that staked nothing."""
    import json as _json

    receipt, tickets = _freeze(tmp_path, rows, league=league)
    assert receipt is not None and tickets
    path = tmp_path / league.lane / f"auto_tickets_{DAY}_decision.json"
    data = _json.loads(path.read_text(encoding="utf-8"))
    paper = _json.loads(_json.dumps(data["accas"][0]))
    paper["stake_units"] = publication_stake
    paper["ticket_id"] = str(paper.get("ticket_id") or "") + "-paper"
    data["singles"] = [paper]
    path.write_text(_json.dumps(data), encoding="utf-8")
    return receipt, data


def test_a_publication_is_graded_but_never_enters_the_record_or_the_bank(tmp_path):
    """True money and a true record: only a stake can win, lose, or pay.

    Spain's ledger read 7W/2L because two zero-stake singles were booked as a win
    and a loss. The legs stay (they are evidence about picks), the money does not.
    """
    league, rows = _pool(tmp_path, n=4)
    _two_position_receipt(tmp_path, league, rows)
    games = {game.game_id: game for game in (_game(index, final="win") for index in range(4))}
    report = settle_lane(tmp_path, league, games)

    assert report["settled_positions"] == 1, "one staked position"
    assert report["published_positions"] == 1
    assert report["wins"] == 1
    assert report["losses"] == 0
    assert report["profit_units"] == pytest.approx(1.95**2 - 1), "the publication adds nothing"
    ledger = (tmp_path / league.lane / "auto_tickets_performance.txt").read_text()
    assert "stakes only" in ledger
    assert "PAPER    1 position(s) graded with no stake" in ledger


def test_a_publication_cannot_speak_for_its_market(tmp_path):
    """The lane-profit override reads this: only a staked ticket may credit a market."""
    league, rows = _pool(tmp_path, n=4)
    _two_position_receipt(tmp_path, league, rows)
    games = {game.game_id: game for game in (_game(index, final="win") for index in range(4))}
    settle_lane(tmp_path, league, games)

    import json as _json

    path = tmp_path / league.lane / "auto_tickets_performance.json"
    report = _json.loads(path.read_text(encoding="utf-8"))
    report["history"][0]["positions"].append(
        {
            "ticket_type": "single",
            "stake_units": 0.0,
            "legs": [{"market": "spread", "outcome": "win"}],
            "leg_outcomes": ["win"],
            "effective_decimal_odds": 3.0,
            "grade_status": "win",
            "profit_units": 0.0,
        }
    )
    path.write_text(_json.dumps(report), encoding="utf-8")
    from bullion.tickets import settled_ticket_profit_by_market

    by_market = settled_ticket_profit_by_market(tmp_path, league.lane)
    assert "spread" not in by_market, "a zero-stake win must not credit a market"


def test_parity_compares_positions_not_the_order_they_were_presented_in(tmp_path):
    """2026-12-20 nhl: the same three positions at the same prices, listed money-first
    by the writer and edge-first by the rebuild. A receipt is write-once, so the
    comparison is what moved — but only the order moved, never the content."""
    league, rows = _pool(tmp_path, n=6)
    _freeze(tmp_path, rows, league=league, legs=2, limit=3)
    receipt_path = next(tmp_path.glob("*/auto_tickets_*_decision.json"))
    receipt = json.loads(receipt_path.read_text())
    assert len(receipt["accas"]) >= 2, "the fixture must freeze more than one position"

    receipt["accas"].reverse()
    receipt_path.write_text(json.dumps(receipt))

    parity = check_parity(load_evidence(tmp_path))
    assert parity["mismatched"] == 0
    assert parity["parity"] is True


def test_a_reversed_receipt_with_a_tampered_price_still_fails(tmp_path):
    """Sorting must not become a way to smuggle a changed price past parity."""
    league, rows = _pool(tmp_path, n=6)
    _freeze(tmp_path, rows, league=league, legs=2, limit=3)
    receipt_path = next(tmp_path.glob("*/auto_tickets_*_decision.json"))
    receipt = json.loads(receipt_path.read_text())
    receipt["accas"].reverse()
    receipt["accas"][0]["legs"][0]["price_evidence"]["selected_decimal_price"] = 2.50
    receipt_path.write_text(json.dumps(receipt))

    parity = check_parity(load_evidence(tmp_path))
    assert parity["parity"] is False
    assert parity["mismatched"] == 1
