"""Parser safety tests on SYNTHETIC_FIXTURE payloads (no live ESPN data)."""

from __future__ import annotations

import pytest

from bullion.espn import (
    EspnIdentityError,
    EspnParseError,
    et_days_for_sast_day,
    event_id_from_ref,
    game_from_summary,
    lane_permission,
    parse_pickcenter,
    parse_predictor,
    parse_scoreboard,
    parse_summary,
    scoreboard_finals,
    summary_scheduled_utc,
    summary_status,
)
from bullion.models import LEAGUES, BookQuote, Forecast, Status
from bullion.tickets import attach_quotes

from .factories import SYNTHETIC, close, event, offer, predictor, summary

OBSERVED = "2026-11-28T09:00:00Z"
NHL = LEAGUES["nhl"]


def _scoreboard_payload():
    offers = [
        offer(
            moneyline={"home": close(150), "away": close(-170)},
            spread={
                "home": close(-155, "-1.5"),
                "away": close(135, "+1.5"),
            },
            total={
                "over": close(-110, "o6.5"),
                "under": close(-110, "u6.5"),
            },
        )
    ]
    return {"events": [event(offers=offers)]}


def test_scoreboard_parses_sides_from_markers_not_array_order():
    parsed = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED)
    assert SYNTHETIC  # payload is synthetic, never claimed as live
    assert len(parsed.games) == 1
    game = parsed.games[0]
    assert (game.home_team_id, game.away_team_id) == ("10", "20")
    assert game.scheduled_utc == "2026-11-28T23:00:00Z"
    assert game.status is Status.SCHEDULED
    markets = {quote.market for quote in parsed.quotes}
    assert markets == {"moneyline", "spread", "total"}
    prices = {quote.market: quote.side_prices for quote in parsed.quotes}
    assert prices["moneyline"] == {"home": 2.5, "away": 1.5882352941176472}
    assert all(quote.pre_match for quote in parsed.quotes)
    assert all(quote.provenance == "named_book" for quote in parsed.quotes)
    total = next(quote for quote in parsed.quotes if quote.market == "total")
    assert total.line == 6.5
    spread = next(quote for quote in parsed.quotes if quote.market == "spread")
    assert spread.line == -1.5


def test_missing_odds_records_gap_and_never_invents_prices():
    parsed = parse_scoreboard({"events": [event(offers=[])]}, NHL, OBSERVED)
    assert parsed.quotes == []
    assert any(gap.field == "pickcenter" for gap in parsed.gaps)


def test_placeholder_competitors_are_skipped_not_guessed():
    payload = {"events": [event()]}
    payload["events"][0]["competitions"][0]["competitors"][0]["team"]["displayName"] = "TBD"
    parsed = parse_scoreboard(payload, NHL, OBSERVED)
    assert parsed.games == []


def test_missing_home_away_markers_quarantines_event():
    payload = _scoreboard_payload()
    for competitor in payload["events"][0]["competitions"][0]["competitors"]:
        competitor.pop("homeAway")
    parsed = parse_scoreboard(payload, NHL, OBSERVED)
    assert parsed.games == []
    assert parsed.gaps


def test_soccer_draw_price_path_and_gap_when_absent():
    soccer = LEAGUES["eng.1"]
    with_draw = offer(
        moneyline={"home": close(120), "away": close(240), "draw": close(230)},
    )
    parsed = parse_scoreboard({"events": [event(offers=[with_draw])]}, soccer, OBSERVED)
    ml = next(quote for quote in parsed.quotes if quote.market == "moneyline")
    assert "draw" in ml.side_prices

    without_draw = offer(moneyline={"home": close(120), "away": close(240)})
    parsed = parse_scoreboard({"events": [event(offers=[without_draw])]}, soccer, OBSERVED)
    assert any(
        gap.field == "pickcenter.moneyline.draw" for gap in parsed.gaps
    ), "a three-way lane must disclose a missing draw price"


def test_post_tip_quote_raises_at_the_ticket_boundary():
    forecast = Forecast(
        game_id="401",
        league="nhl",
        scheduled_utc="2026-11-28T23:00:00Z",
        home_name="Home",
        away_name="Away",
        market="moneyline",
        selection="home",
        raw_probability=0.55,
        source="nhl_poisson",
    )
    quote = BookQuote(
        game_id="401",
        book="DraftKings",
        market="moneyline",
        observed_utc="2026-11-28T23:30:00Z",
        side_prices={"home": 1.9, "away": 1.9},
        pre_match=True,
    )
    with pytest.raises(ValueError, match="post-tip"):
        attach_quotes([forecast], [quote])

    quote.pre_match = False
    with pytest.raises(ValueError, match="post-tip"):
        attach_quotes([forecast], [quote])


def test_predictor_orientation_follows_team_ref_not_array_position():
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    # Statistics attached to the away side, exactly the proven BPI variant.
    evidence = parse_predictor(predictor(stats_on="away", projection=40.0), game)
    assert evidence.stats_side == "away"
    assert evidence.prob_home == pytest.approx(0.60)
    assert evidence.expected_home == pytest.approx(2.6)
    assert evidence.expected_away == pytest.approx(3.2)

    home_side = parse_predictor(predictor(stats_on="home", projection=60.0), game)
    assert home_side.prob_home == pytest.approx(0.60)


def test_predictor_contradiction_raises_instead_of_swapping():
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    with pytest.raises(EspnIdentityError):
        parse_predictor(predictor(home_ref="99", away_ref="98"), game)
    with pytest.raises(EspnIdentityError):
        parse_predictor(predictor(home_ref="10", away_ref="10"), game)
    incomplete = predictor()
    incomplete["awayTeam"]["statistics"] = [{"name": "teamChanceLoss", "value": 45.0}]
    with pytest.raises(EspnParseError):
        parse_predictor(incomplete, game)


def test_summary_requires_post_state_and_matching_teams():
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    final_game, gaps = parse_summary(summary(), game, NHL)
    assert final_game.status is Status.FINAL
    assert final_game.actual is not None
    assert final_game.actual.home_score == 3.0
    assert final_game.actual.periods == ((1.0, 1.0), (1.0, 1.0), (1.0, 0.0))
    assert final_game.actual.overtime_periods == 0
    assert final_game.actual.regulation_scores() == (3.0, 2.0)
    assert gaps == []

    with pytest.raises(EspnIdentityError):
        parse_summary(summary(state="in"), game, NHL)
    with pytest.raises(EspnIdentityError):
        parse_summary(summary(home="77", away="78"), game, NHL)


def test_summary_without_linescores_keeps_final_but_discloses_gap():
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = summary()
    for competitor in payload["header"]["competitions"][0]["competitors"]:
        competitor.pop("linescores")
    final_game, gaps = parse_summary(payload, game, NHL)
    assert final_game.actual.home_score == 3.0
    assert final_game.actual.periods == ()
    assert any(gap.field == "boxscore.linescores" for gap in gaps)


def test_overtime_periods_become_overtime_evidence():
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = summary(
        home_score="4",
        away_score="3",
        home_lines=[{"value": 1}, {"value": 1}, {"value": 1}, {"value": 1}],
        away_lines=[{"value": 1}, {"value": 1}, {"value": 1}, {"value": 0}],
    )
    final_game, _ = parse_summary(payload, game, NHL)
    assert final_game.actual.overtime_periods == 1
    assert final_game.actual.regulation_scores() == (3.0, 3.0)


def _live_report(moneyline=0.8, total=0.8, sample=8, status="ok", draw=None):
    markets = {
        "moneyline": {"event_coverage": moneyline, "sample_size": sample, "status": status},
        "total": {"event_coverage": total, "sample_size": sample, "status": status},
    }
    if draw is not None:
        markets["moneyline_draw"] = {
            "event_coverage": draw,
            "sample_size": sample,
            "status": status,
        }
    return {
        "schema_version": "bullion.espn_probe",
        "mode": "live",
        "captured_utc": "2026-11-27T00:00:00Z",
        "leagues": {"nhl": {"coverage": {"named_book_pre_tip": markets}}},
    }


def test_lane_permission_is_fail_closed_without_live_probe():
    assert lane_permission(None, NHL).research_only
    fake = {"schema_version": "bullion.espn_probe", "mode": "synthetic", "leagues": {}}
    assert lane_permission(fake, NHL).research_only
    missing_lane = {"schema_version": "bullion.espn_probe", "mode": "live", "leagues": {}}
    assert lane_permission(missing_lane, NHL).reason == "espn_probe_league_missing"


def test_lane_permission_needs_a_sample_behind_every_coverage_number():
    thin = _live_report(moneyline=1.0, total=1.0, sample=2)
    permission = lane_permission(thin, NHL)
    assert permission.research_only
    assert permission.reason == "espn_probe_coverage_insufficient_sample"

    unmeasured = _live_report(moneyline=0.0, total=0.0, sample=0, status="no_pre_match_events")
    permission = lane_permission(unmeasured, NHL)
    assert permission.research_only
    assert permission.reason == "espn_probe_no_pre_match_events"

    measured_zero = _live_report(moneyline=0.0, total=0.0, sample=8)
    permission = lane_permission(measured_zero, NHL)
    assert permission.research_only
    assert permission.reason == "named_book_coverage_below_50pct"

    covered = _live_report(moneyline=0.8, total=0.2, sample=8)
    permission = lane_permission(covered, NHL)
    assert permission.allows("moneyline")
    assert not permission.allows("total"), "under 50% coverage stays research-only"
    assert permission.captured_utc == "2026-11-27T00:00:00Z"


def _soccer_report(draw_coverage):
    report = _live_report(moneyline=0.9, total=0.9, draw=draw_coverage)
    report["leagues"]["eng.1"] = report["leagues"].pop("nhl")
    return report


def test_soccer_lane_requires_a_draw_price_before_1x2_tickets():
    soccer = LEAGUES["eng.1"]
    assert not lane_permission(_soccer_report(0.1), soccer).allows("moneyline")
    assert lane_permission(_soccer_report(0.9), soccer).allows("moneyline")
    assert lane_permission(_soccer_report(0.9), soccer).allows("total")


def test_sast_day_maps_to_the_two_eastern_days_it_can_occupy():
    assert et_days_for_sast_day("2026-11-26") == ["20261125", "20261126"]
    assert et_days_for_sast_day("2026-07-04") == ["20260703", "20260704"]
    # A 22:30 SAST game is 12:30 ET the same SAST day; a 02:00 SAST game is the
    # previous ET evening. Both live inside the two requested ET days.
    assert et_days_for_sast_day("2026-12-31") == ["20261230", "20261231"]


def test_core_event_refs_strip_their_query_suffix():
    ref = (
        "http://sports.core.api.espn.com/v2/sports/football/leagues/"
        "college-football/events/401856879?lang=en&region=us"
    )
    assert event_id_from_ref(ref) == "401856879"
    assert event_id_from_ref("http://x/events/740780?lang=en") == "740780"
    assert event_id_from_ref("http://x/teams/10") is None
    assert event_id_from_ref(None) is None


def _pickcenter_payload(entries, state="pre"):
    return {
        "header": {"competitions": [{"status": {"type": {"state": state}}}]},
        "pickcenter": entries,
        "odds": [],
    }


def test_pickcenter_nested_shape_is_parsed_as_named_book_quotes():
    """SYNTHETIC_FIXTURE — nesting copied from the proven scoreboard offer paths."""
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = _pickcenter_payload(
        [
            {
                "provider": {"displayName": "DraftKings"},
                "moneyline": {"home": close(-120), "away": close(110)},
                "pointSpread": {"home": close(-110, "-1.5"), "away": close(-110, "+1.5")},
                "total": {"over": close(-110, "o6.5"), "under": close(-110, "u6.5")},
            }
        ]
    )
    parsed = parse_pickcenter(payload, game, OBSERVED)
    assert {quote.market for quote in parsed.quotes} == {"moneyline", "spread", "total"}
    assert all(quote.book == "DraftKings" for quote in parsed.quotes)
    assert all(quote.pre_match for quote in parsed.quotes)
    assert all(quote.provenance == "named_book" for quote in parsed.quotes)
    assert parsed.gaps == []


def test_pickcenter_flat_variant_and_unknown_shape_fail_closed():
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    flat = _pickcenter_payload(
        [
            {
                "provider": {"name": "ESPN BET"},
                "homeTeamOdds": {"moneyLine": -135},
                "awayTeamOdds": {"moneyLine": 115},
                "spread": -1.5,
                "overUnder": 6.5,
            }
        ]
    )
    parsed = parse_pickcenter(flat, game, OBSERVED)
    assert [quote.market for quote in parsed.quotes] == ["moneyline"]
    assert parsed.quotes[0].side_prices["home"] == pytest.approx(1.7407407407407407)

    unknown = _pickcenter_payload([{"provider": {"displayName": "DraftKings"}, "weirdKey": 1}])
    parsed = parse_pickcenter(unknown, game, OBSERVED)
    assert parsed.quotes == []
    assert any(gap.field == "pickcenter.shape_unrecognised" for gap in parsed.gaps)
    assert "weirdKey" in parsed.gaps[0].reason

    absent = parse_pickcenter({"header": {"competitions": []}}, game, OBSERVED)
    assert any(gap.field == "pickcenter.absent" for gap in absent.gaps)


def test_pickcenter_quotes_flip_to_post_tip_when_the_game_has_started():
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = _pickcenter_payload(
        [{"provider": {"displayName": "DraftKings"}, "moneyline": {"home": close(-120), "away": close(110)}}],
        state="in",
    )
    parsed = parse_pickcenter(payload, game, OBSERVED)
    assert parsed.quotes and not parsed.quotes[0].pre_match


def test_game_from_summary_builds_a_final_and_accepts_the_requested_event_id():
    payload = {
        "header": {
            "season": {"year": 2026},
            "competitions": [
                {
                    "id": "ignored",
                    "date": "2026-11-25T00:00:00Z",
                    "status": {"type": {"state": "post"}},
                    "neutralSite": False,
                    "venue": {"fullName": "Some Arena"},
                    "competitors": [
                        {
                            "homeAway": "home",
                            "id": "h1",
                            "team": {"id": "h1", "displayName": "Home Club"},
                        },
                        {
                            "homeAway": "away",
                            "id": "a1",
                            "team": {"id": "a1", "displayName": "Away Club"},
                        },
                    ],
                }
            ],
        }
    }
    game = game_from_summary(payload, NHL, "401892780")
    assert game.game_id == "401892780", "the requested id must win over an absent header id"
    assert game.status is Status.FINAL
    assert (game.home_team_id, game.away_team_id) == ("h1", "a1")
    assert game.scheduled_utc == "2026-11-25T00:00:00Z"

    with pytest.raises(EspnIdentityError):
        game_from_summary(
            {**payload, "header": {**payload["header"], "competitions": [
                {**payload["header"]["competitions"][0], "status": {"type": {"state": "in"}}}
            ]}},
            NHL,
        )


def test_a_two_way_soccer_moneyline_is_not_quoted_as_one_x_two():
    """A soccer ML without its draw price is draw-no-bet, not 1X2."""
    soccer = LEAGUES["eng.1"]
    parsed = parse_scoreboard(
        {"events": [event(offers=[offer(moneyline={"home": close(120), "away": close(240)})])]},
        soccer,
        OBSERVED,
    )
    assert not [quote for quote in parsed.quotes if quote.market == "moneyline"], (
        "grading a 2-way price as 1X2 would settle level games as losses"
    )
    assert any(gap.field == "pickcenter.moneyline.draw" for gap in parsed.gaps)

    three_way = parse_scoreboard(
        {
            "events": [
                event(
                    offers=[
                        offer(
                            moneyline={
                                "home": close(120),
                                "away": close(240),
                                "draw": close(230),
                            }
                        )
                    ]
                )
            ]
        },
        soccer,
        OBSERVED,
    )
    assert [quote for quote in three_way.quotes if quote.market == "moneyline"]


def test_dual_sided_predictor_accepts_a_tie_above_one_percent():
    """The complement check has to include the tie mass it is checking."""
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = {
        "homeTeam": {
            "team": {"$ref": "http://x/teams/10"},
            "statistics": [
                {"name": "gameProjection", "value": 60.0},
                {"name": "teamChanceLoss", "value": 38.5},
                {"name": "teamChanceTie", "value": 1.5},
            ],
        },
        "awayTeam": {
            "team": {"$ref": "http://x/teams/20"},
            "statistics": [
                {"name": "gameProjection", "value": 38.5},
                {"name": "teamChanceLoss", "value": 60.0},
                {"name": "teamChanceTie", "value": 1.5},
            ],
        },
    }
    evidence = parse_predictor(payload, game)
    assert evidence.prob_tie == pytest.approx(0.015)
    assert evidence.prob_home + (1.0 - evidence.prob_home) == pytest.approx(1.0)
    assert evidence.prob_home > 0.6  # conditioned on the game not ending level


def test_a_quote_never_mixes_a_closed_price_with_an_open_one():
    """Home ``close`` + away ``open`` is not a snapshot of any real book."""
    mixed = {
        "provider": {"displayName": "DraftKings"},
        "moneyline": {
            "home": {"close": {"odds": -140}},
            "away": {"open": {"odds": 115}},
        },
    }
    parsed = parse_scoreboard({"events": [event(offers=[mixed])]}, NHL, OBSERVED)
    assert not [quote for quote in parsed.quotes if quote.market == "moneyline"], (
        "a half-closed quote must not be emitted"
    )

    both_phases = {
        "provider": {"displayName": "DraftKings"},
        "moneyline": {
            "home": {"close": {"odds": -140}, "open": {"odds": -200}},
            "away": {"close": {"odds": 115}, "open": {"odds": 160}},
        },
    }
    parsed = parse_scoreboard({"events": [event(offers=[both_phases])]}, NHL, OBSERVED)
    ml = next(quote for quote in parsed.quotes if quote.market == "moneyline")
    assert ml.side_prices["home"] == pytest.approx(1.7142857142857144)
    assert ml.side_prices["away"] == pytest.approx(2.15), "both sides come from close"


def test_quarter_lines_are_flagged_in_every_league_not_only_soccer():
    """P3-N5: a split stake is a split stake in hockey, football and tennis too."""
    quarter = offer(
        moneyline={"home": close(-140), "away": close(120)},
        spread={"home": close(-110, "-0.25"), "away": close(-110, "+0.25")},
        total={"over": close(-110, "o5.75"), "under": close(-110, "u5.75")},
    )
    parsed = parse_scoreboard({"events": [event(offers=[quarter])]}, NHL, OBSERVED)
    assert {quote.market for quote in parsed.quotes} == {"moneyline"}
    split_gaps = [gap for gap in parsed.gaps if gap.field == "pickcenter.line.split"]
    assert len(split_gaps) == 2, "the hockey spread and total are both disclosed"


def test_soccer_quarter_lines_are_flagged_instead_of_priced_as_binary():
    """A .25/.75 line is two half-stakes; binary grading would be wrong."""
    soccer = LEAGUES["eng.1"]
    quarter = offer(
        moneyline={"home": close(120), "away": close(240), "draw": close(230)},
        spread={"home": close(-110, "-0.25"), "away": close(-110, "+0.25")},
        total={"over": close(-110, "o2.75"), "under": close(-110, "u2.75")},
    )
    parsed = parse_scoreboard({"events": [event(offers=[quarter])]}, soccer, OBSERVED)
    markets = {quote.market for quote in parsed.quotes}
    assert markets == {"moneyline"}
    split_gaps = [gap for gap in parsed.gaps if gap.field == "pickcenter.line.split"]
    assert len(split_gaps) == 2, "both the split spread and the split total are disclosed"

    half = offer(
        moneyline={"home": close(120), "away": close(240), "draw": close(230)},
        spread={"home": close(-110, "-0.5"), "away": close(-110, "+0.5")},
        total={"over": close(-110, "o2.5"), "under": close(-110, "u2.5")},
    )
    parsed = parse_scoreboard({"events": [event(offers=[half])]}, soccer, OBSERVED)
    assert {quote.market for quote in parsed.quotes} == {"moneyline", "spread", "total"}


# ---------------------------------------------------------------------------
# Terminal-but-unplayed events: canceled / postponed must never read as 0-0
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status_name", "completed", "expected"),
    [
        ("STATUS_CANCELED", False, Status.CANCELLED),
        ("STATUS_CANCELLED", False, Status.CANCELLED),
        ("STATUS_ABANDONED", False, Status.CANCELLED),
        ("STATUS_FORFEIT", False, Status.CANCELLED),
        ("STATUS_POSTPONED", False, Status.POSTPONED),
        ("STATUS_FINAL", True, Status.FINAL),
        ("STATUS_FINAL", None, Status.FINAL),
        # An unfinished "post" without a terminal name is not a result either.
        ("STATUS_FINAL", False, Status.UNKNOWN),
    ],
)
def test_terminal_status_names_win_over_a_post_state(status_name, completed, expected):
    """ESPN sends ``state="post"``, ``completed=false`` and ``"0"`` scores for these."""
    payload = {
        "events": [
            event(
                event_id="t1",
                state="post",
                status_name=status_name,
                completed=completed,
                home_score="0",
                away_score="0",
                offers=[],
            )
        ]
    }
    parsed = parse_scoreboard(payload, NHL, OBSERVED)
    assert parsed.games[0].status is expected

    finals, _ = scoreboard_finals(payload, NHL)
    if expected is Status.FINAL:
        assert [game.game_id for game in finals] == ["t1"]
    else:
        assert finals == [], "a canceled/postponed event is not a final"
        assert parsed.games[0].actual is None


@pytest.mark.parametrize("status_name", ["STATUS_CANCELED", "STATUS_POSTPONED"])
def test_summary_refuses_a_terminal_but_unplayed_event(status_name):
    """No fake 0-0 final, and no permanent unparseable-final loop either."""
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = summary(
        state="post",
        status_name=status_name,
        completed=False,
        home_score="0",
        away_score="0",
    )
    assert summary_status(payload) in {Status.CANCELLED, Status.POSTPONED}
    with pytest.raises(EspnIdentityError):
        parse_summary(payload, game, NHL)
    with pytest.raises(EspnIdentityError):
        game_from_summary(payload, NHL, "401")


def test_post_without_completed_is_still_a_final():
    """``completed`` absent is not evidence the game was unplayed."""
    payload = summary(state="post")
    assert summary_status(payload) is Status.FINAL
    payload["header"]["competitions"][0]["status"]["type"]["completed"] = True
    assert summary_status(payload) is Status.FINAL

    unfinished = summary(state="post", completed=False)
    assert summary_status(unfinished) is Status.UNKNOWN


def test_summary_status_and_scheduled_utc_fail_closed_on_empty_payloads():
    assert summary_status({}) is Status.UNKNOWN
    assert summary_scheduled_utc({}) is None
    payload = summary(state="pre", date="2026-12-05T02:00:00+00:00")
    assert summary_status(payload) is Status.SCHEDULED
    assert summary_scheduled_utc(payload) == "2026-12-05T02:00:00Z"


def test_scoreboard_quotes_are_post_tip_when_the_clock_passed_the_tip():
    """SYNTHETIC_FIXTURE — the write-time clock bound, not just the status.

    The payload still declares the fixture SCHEDULED because a provider's state
    can lag its own start time. That is precisely the case the old ``store``
    docstring claimed could produce ``pre_match = 1``; it cannot, because the
    writer compares the observation against the tip before setting the flag.
    Nothing downstream needs to re-derive this, and ``post_tip`` in the census
    can only go non-zero if a fixture's scheduled time later moves earlier.
    """
    payload = _scoreboard_payload()
    parsed = parse_scoreboard(payload, NHL, "2026-11-28T23:30:00Z")
    assert parsed.games and parsed.games[0].status is Status.SCHEDULED
    assert parsed.games[0].scheduled_utc == "2026-11-28T23:00:00Z"
    assert parsed.quotes, "the odds are still parsed, they are just not pre-tip"
    assert not any(quote.pre_match for quote in parsed.quotes)


def test_pickcenter_quotes_stay_post_tip_when_the_payload_state_lags_the_clock():
    """SYNTHETIC_FIXTURE — ``state == 'pre'`` is not sufficient for pre_match.

    A stale pickcenter payload answers "pre" for a fixture whose scheduled time
    has passed. The clock branch is what refuses it; without that branch the
    store would hold in-play prices labelled pre-tip and the settlement Brier
    would be re-derived from information the model never had.
    """
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = _pickcenter_payload(
        [
            {
                "provider": {"displayName": "DraftKings"},
                "moneyline": {"home": close(-120), "away": close(110)},
            }
        ],
        state="pre",
    )
    parsed = parse_pickcenter(payload, game, "2026-11-28T23:30:00Z")
    assert parsed.quotes, "a lagging payload is still parsed"
    assert not any(quote.pre_match for quote in parsed.quotes)


# ---------------------------------------------------------------------------
# A missing quote must say when it was missing
#   2026-12-03: ncaa_w recorded "no odds offers on event" for two fixtures that
#   had finished 16-23 hours earlier. ESPN wipes a scoreboard's odds at the
#   final horn while its core feed keeps the whole open/close lifecycle, so the
#   gap read as a starved market when it was a stale scan of a finished game.
# ---------------------------------------------------------------------------


def _game(**overrides):
    from bullion.models import Game, Status  # noqa: F401

    base = dict(
        game_id="401906084",
        league="ncaa_w",
        season="2026",
        home_team_id="251",
        away_team_id="97",
        home_name="Louisville",
        away_name="Texas",
        scheduled_utc="2026-12-03T02:15:00Z",
    )
    base.update(overrides)
    return Game(**base)


def test_a_finished_game_is_not_reported_as_an_unpriced_market():
    from bullion.espn import _quotes_from_event
    from bullion.models import Status

    game = _game(status=Status.FINAL)
    quotes, gaps = _quotes_from_event({}, {}, game, "2026-12-03T19:16:19Z")
    assert quotes == []
    assert len(gaps) == 1
    assert gaps[0].reason == "no odds offers on event"
    assert gaps[0].state == "final", "the gap must carry the state it was seen in"
    assert gaps[0].to_dict()["state"] == "final"


def test_a_pre_tip_game_keeps_its_gap_honest():
    from bullion.espn import _quotes_from_event
    from bullion.models import Status

    game = _game(status=Status.SCHEDULED)
    _, gaps = _quotes_from_event({}, {}, game, "2026-12-03T00:15:00Z")
    assert gaps[0].state == "pre_tip"


def test_event_state_covers_the_four_moments_that_matter():
    from bullion.espn import event_state_at
    from bullion.models import Status

    assert event_state_at(_game(status=Status.FINAL), "2026-12-03T19:16:19Z") == "final"
    assert event_state_at(_game(status=Status.LIVE), "2026-12-03T03:00:00Z") == "in_progress"
    assert event_state_at(_game(), "2026-12-03T00:15:00Z") == "pre_tip"
    assert event_state_at(_game(), "2026-12-03T02:30:00Z") == "started"


def test_a_gap_without_a_state_serialises_exactly_as_before():
    from bullion.models import CoverageGap

    gap = CoverageGap("ncaa_w", "pickcenter.provider", "offer without book", "401")
    assert "state" not in gap.to_dict(), "no churn for gaps that are not time-sensitive"


def test_core_odds_url_points_at_the_core_feed_not_the_scoreboard():
    from bullion.espn import core_odds_url
    from bullion.models import LEAGUES

    url = core_odds_url(LEAGUES["ncaa_w"], "401906084")
    assert url.startswith("http://sports.core.api.espn.com/") or url.startswith(
        "https://sports.core.api.espn.com/"
    )
    assert "/basketball/leagues/womens-college-basketball/events/401906084/competitions/401906084/odds" in url


# ---------------------------------------------------------------------------
# Slate census: coverage measured on the fixtures in hand (2026-12-14)
# ---------------------------------------------------------------------------


def _census_game(game_id: str, status=None) -> object:
    from bullion.models import Game, Status

    return Game(
        game_id=game_id,
        league="eng.1",
        season="2026",
        home_team_id="h",
        away_team_id="a",
        home_name="Home",
        away_name="Away",
        scheduled_utc="2026-12-14T20:00:00Z",
        status=Status.SCHEDULED if status is None else status,
    )


def _census_quote(game_id: str, market="moneyline", **kwargs) -> object:
    from bullion.models import BookQuote

    payload = dict(
        game_id=game_id,
        book="DraftKings",
        market=market,
        observed_utc="2026-12-14T12:00:00Z",
        side_prices={"home": 2.0, "away": 1.9, "draw": 3.4},
        pre_match=True,
    )
    payload.update(kwargs)
    return BookQuote(**payload)


def test_slate_census_counts_the_fixtures_in_hand():
    from bullion.espn import slate_coverage

    games = [_census_game(f"g{i}") for i in range(4)]
    quotes = [_census_quote("g0"), _census_quote("g1"), _census_quote("g2", market="total")]
    census = slate_coverage(games, quotes, three_way=True)
    assert census["moneyline"] == {"offered": 4, "priced": 2, "coverage": 0.5}
    assert census["total"] == {"offered": 4, "priced": 1, "coverage": 0.25}
    assert census["spread"]["priced"] == 0


def test_slate_census_ignores_what_is_not_evidence():
    """Post-tip, predictor-only, drawless three-way and settled games never count."""
    from bullion.espn import slate_coverage
    from bullion.models import Status

    games = [
        _census_game("g0"),
        _census_game("g1"),
        _census_game("g2"),
        _census_game("g3", status=Status.FINAL),
    ]
    quotes = [
        _census_quote("g0"),
        _census_quote("g1", pre_match=False),
        _census_quote("g2", provider="espn_predictor"),
        _census_quote("g3", pre_match=False),
    ]
    census = slate_coverage(games, quotes, three_way=True)
    assert census["moneyline"] == {"offered": 3, "priced": 1, "coverage": 0.3333}


def test_a_two_way_moneyline_does_not_price_a_drawing_league():
    from bullion.espn import slate_coverage

    games = [_census_game("g0")]
    quote = _census_quote("g0", side_prices={"home": 2.0, "away": 1.9})
    assert slate_coverage(games, [quote], three_way=True)["moneyline"]["priced"] == 0
    assert slate_coverage(games, [quote], three_way=False)["moneyline"]["priced"] == 1


def test_slate_admission_refuses_a_single_parsed_row():
    """Three observations, not three fixtures — and never one lone price."""
    from bullion.espn import slate_admission

    # One fixture priced across three markets: three observations, admitted.
    one_game_three_markets = {
        "moneyline": {"offered": 1, "priced": 1, "coverage": 1.0},
        "spread": {"offered": 1, "priced": 1, "coverage": 1.0},
        "total": {"offered": 1, "priced": 1, "coverage": 1.0},
    }
    assert slate_admission(one_game_three_markets) == frozenset(
        {"moneyline", "spread", "total"}
    )

    # One fixture priced in one market: a feed glitch is indistinguishable.
    lone_row = {
        "moneyline": {"offered": 1, "priced": 1, "coverage": 1.0},
        "spread": {"offered": 1, "priced": 0, "coverage": 0.0},
        "total": {"offered": 1, "priced": 0, "coverage": 0.0},
    }
    assert slate_admission(lone_row) == frozenset()

    # Coverage below the bar is refused however many rows were parsed.
    thin = {
        "moneyline": {"offered": 6, "priced": 1, "coverage": 0.1667},
        "total": {"offered": 6, "priced": 1, "coverage": 0.1667},
    }
    assert slate_admission(thin) == frozenset()


def test_slate_admission_keeps_the_bar_at_exactly_half():
    from bullion.espn import slate_admission

    census = {
        "spread": {"offered": 4, "priced": 2, "coverage": 0.5},
        "total": {"offered": 4, "priced": 2, "coverage": 0.5},
    }
    assert slate_admission(census) == frozenset({"spread", "total"})


# --- markets the parser cannot price ---------------------------------------
# The soccer lanes have never suggested both-teams-to-score because ESPN's feed
# does not quote it: 12 sampled pre-match offers across the six soccer lanes
# carry the same eight keys (details, drawOdds, link, moneyline, overUnder,
# pointSpread, provider, total) and no BTTS container. But a market nobody
# parses looks exactly like a market nobody offers, so the parser now names it.


def test_the_shipped_soccer_entry_shape_raises_no_unparsed_market_gap():
    from bullion.espn import _unparsed_market_gaps

    entry = {
        "provider": {"name": "DraftKings"},
        "details": "DK",
        "link": {"href": "x"},
        "moneyline": {"home": {"close": {"odds": "-110"}}},
        "pointSpread": {"home": {"close": {"odds": "-110", "line": "0.5"}}},
        "total": {"over": {"close": {"odds": "-105", "line": "2.5"}}},
        "overUnder": 2.5,
        "drawOdds": {"moneyLine": 280},
    }
    assert _unparsed_market_gaps(entry, "ita.1", "401874813") == []


@pytest.mark.parametrize(
    "key, container",
    [
        ("bothTeamsToScore", {"yes": {"close": {"odds": "+105"}}, "no": {"close": {"odds": "-125"}}}),
        ("teamTotal", {"home": {"over": {"current": {"odds": "-110", "line": "1.5"}}}}),
        ("drawNoBet", {"home": {"current": {"moneyLine": -180}}}),
    ],
)
def test_a_quoted_market_the_parser_cannot_price_is_named_not_dropped(key, container):
    from bullion.espn import _unparsed_market_gaps

    entry = {
        "provider": {"name": "DraftKings"},
        "moneyline": {"home": {"close": {"odds": "-110"}}},
        "total": {"over": {"close": {"odds": "-105", "line": "2.5"}}},
        key: container,
    }
    gaps = _unparsed_market_gaps(entry, "eng.1", "1")
    assert [gap.field for gap in gaps] == [f"pickcenter.market.{key}"]
    assert "not parsed" in gaps[0].reason


def test_the_gap_does_not_turn_a_missing_market_into_a_quoted_one():
    """The guard reports; it never invents a price, so the quote set is unchanged.

    ``pickcenter.shape_unrecognised`` already fires when *nothing* parses. It
    cannot fire here: the moneyline and total parse fine, so without this guard an
    entry that also quoted BTTS would look exactly like one that did not.
    """
    game = parse_scoreboard(_scoreboard_payload(), NHL, OBSERVED).games[0]
    payload = _pickcenter_payload(
        [
            {
                "provider": {"displayName": "DraftKings"},
                "moneyline": {"home": close(-120), "away": close(110)},
                "total": {"over": close(-110, "o6.5"), "under": close(-110, "u6.5")},
                "bothTeamsToScore": {"yes": close(105), "no": close(-125)},
            }
        ]
    )
    parsed = parse_pickcenter(payload, game, OBSERVED)
    assert {quote.market for quote in parsed.quotes} == {"moneyline", "total"}
    assert any(gap.field == "pickcenter.market.bothTeamsToScore" for gap in parsed.gaps)
    assert not any(gap.field.endswith("shape_unrecognised") for gap in parsed.gaps)


# --- the surface the probe was blind to ------------------------------------
# A second look at ESPN's core /odds feed found price surfaces this parser has
# never read: DraftKings' propBets board (both-teams-to-score lives there) and
# the Bet 365 item's bettingOdds block (Double Chance, Goal Line O/U, First
# Goalscorer). The earlier claim that "the feed does not quote BTTS" was an
# absence in a 12-offer, one-surface artefact — the probe recorded offers and
# providers but never the item's keys, so it could not show a market family it
# was not already looking for.


def test_a_price_surface_reference_is_named_not_ignored():
    from bullion.espn import _unparsed_market_gaps

    entry = {
        "provider": {"name": "DraftKings"},
        "moneyline": {"home": {"close": {"odds": "-110"}}},
        "propBets": {"$ref": "https://sports.core.api.espn.com/v2/.../propBets?limit=25"},
    }
    gaps = _unparsed_market_gaps(entry, "esp.1", "1")
    assert [gap.field for gap in gaps] == ["pickcenter.market.propBets"]
    assert "not read" in gaps[0].reason


def test_bet365_value_shaped_prices_are_recognised_as_a_market():
    from bullion.espn import _unparsed_market_gaps

    entry = {
        "provider": {"name": "Bet 365"},
        "moneyline": {"home": {"close": {"odds": "-110"}}},
        "bettingOdds": {
            "doubleChance": {"homeAway": {"value": 1.25, "summary": "1/4"}},
            "goalLine": {"over": {"value": 1.9, "summary": "9/10"}},
        },
    }
    assert [gap.field for gap in _unparsed_market_gaps(entry, "ger.1", "2")] == [
        "pickcenter.market.bettingOdds"
    ]


def test_the_core_odds_census_names_what_the_parser_cannot_price():
    from bullion.espn import odds_item_census

    items = [
        {
            "provider": {"name": "DraftKings"},
            "moneyline": {"home": {"close": {"odds": "-110"}}},
            "propBets": {"$ref": "https://sports.core.api.espn.com/v2/propBets?page=1"},
        },
        {
            "provider": {"name": "Bet 365"},
            "bettingOdds": {"doubleChance": {"homeAway": {"value": 1.25, "summary": "1/4"}}},
        },
    ]
    census = odds_item_census(items)
    assert "propBets" in census["item_keys"]
    assert census["betting_odds_keys"] == ["doubleChance"]
    assert census["market_refs"] == ["https://sports.core.api.espn.com/v2/propBets?page=1"]
    # the type names live behind the ref, so absence here is not absence at the book
    assert census["btts_quoted"] is False


@pytest.mark.parametrize(
    "prop_type", ["Both Teams To Score", "BTTS", "Both Teams to Score - Yes"]
)
def test_the_census_sees_btts_when_the_payload_names_it(prop_type):
    from bullion.espn import odds_item_census

    items = [
        {
            "provider": {"name": "DraftKings"},
            "propBets": {"items": [{"name": prop_type, "odds": {"value": 1.54, "summary": "27/50"}}]},
        }
    ]
    census = odds_item_census(items)
    assert census["btts_quoted"] is True


# --- the full menu, and what blocks each item on it ------------------------
# The provider quotes far more than three markets: 24 prop types on one EPL
# fixture plus a second book's own block. "Not restricted" means enumerating
# them and naming the gate, not adding markets one at a time as they come up.


@pytest.mark.parametrize(
    "market, selection, line, home, away, expected",
    [
        ("btts", "yes", None, 1, 0, "loss"),
        ("btts", "no", None, 1, 0, "win"),
        ("btts", "yes", None, 2, 3, "win"),
        ("btts", "under", None, 0, 0, "win"),
        ("double_chance", "home_draw", None, 1, 1, "win"),
        ("double_chance", "home_away", None, 1, 1, "loss"),
        ("draw_no_bet", "home", None, 2, 2, "push"),
        ("draw_no_bet", "away", None, 1, 2, "win"),
        ("odd_even", "odd", None, 1, 2, "win"),
        ("odd_even", "even", None, 1, 2, "loss"),
        ("correct_score", "2-3", None, 2, 3, "win"),
        ("correct_score", "2-2", None, 2, 3, "loss"),
        ("team_total", "home_over", 1.5, 2, 0, "win"),
        ("team_total", "home_under", 1.5, 2, 0, "loss"),
        ("team_total", "away_over", 0.5, 2, 0, "loss"),
        ("asian_handicap", "home", -0.5, 2, 1, "win"),
        ("asian_handicap", "home", -0.25, 2, 1, None),
        ("mystery_market", "home", None, 1, 1, None),
    ],
)
def test_every_score_only_market_settles_from_the_final_score(
    market, selection, line, home, away, expected
):
    from bullion.tickets import resolve_outcome

    assert resolve_outcome(market, selection, line, home, away) == expected


def test_the_surface_census_names_the_gate_for_each_family():
    from bullion.espn import market_surface_census

    items = [
        {
            "provider": {"name": "DraftKings"},
            "moneyline": {"home": {"close": {"odds": "-140"}}},
            "total": {"over": {"close": {"odds": "-110"}}},
            "propBets": {"$ref": "http://x/propBets"},
        },
        {
            "provider": {"name": "Bet 365"},
            "bettingOdds": {
                "doubleChance": {"homeAway": {"value": 1.25, "summary": "1/4"}},
                "goalLine": {"over": {"value": 1.9, "summary": "9/10"}},
                "firstGoalscorer": {"$ref": "http://x/fgs"},
            },
        },
    ]
    census = market_surface_census(
        items,
        prop_types={"Both Teams To Score": 6, "Correct Score": 8, "Total Corners": 2},
    )
    rows = {row["family"]: row for row in census["families"]}
    # parsed + graded + priced = ready
    assert rows["moneyline"]["ready"] and rows["total"]["ready"]
    # BTTS is parsed where the payload names its sides (Bet 365 keys them), so it
    # is ready; the prop board's anonymous rows still refuse at parse time.
    assert rows["btts"]["ready"] and rows["btts"]["blockers"] == []
    # quoted, gradeable, priceable — the parser is the only thing missing
    assert rows["correct_score"]["blockers"] == ["parser"]
    assert rows["double_chance"]["blockers"] == ["parser"]
    # quoted but ungradeable: a corner count is not in the stored box score
    assert rows["corners"]["blockers"] == ["parser", "grader", "model"]
    assert "corner counts" in rows["corners"]["gate"]["needs"]
    assert census["totals"]["prop_board_refs"] == 1
    assert census["totals"]["ready"] == 3


def test_the_census_never_claims_a_family_it_cannot_name():
    from bullion.espn import classify_market_family, market_surface_census

    assert classify_market_family("Both Teams To Score") == "btts"
    assert classify_market_family("Both Teams to Score - 2nd Half") == "btts_2h"
    assert classify_market_family("", "284") == "correct_score"
    assert classify_market_family("Total Corners") == "corners"
    assert classify_market_family("something the book invented") == "unclassified"
    census = market_surface_census([], prop_types={"something the book invented": 3})
    row = census["families"][0]
    assert row["family"] == "unclassified"
    assert row["ready"] is False
    assert "no gate rule" in row["gate"]["needs"]

# --- the observed inventory, as a test corpus ------------------------------
# 2026-12-20 live census: 101 distinct types across 4 fixtures (eng.1 881 rows /
# 36 pages / 60 types, eng.1 837/34/60, esp.1 189/8/38, nba 1,000/51/44+). The
# classifier is measured against what the board actually publishes, not against
# the families we happened to think of.
OBSERVED_PROP_TYPES = [
    ("1", "Total Points"), ("2", "Total Assists"), ("3", "Total Rebounds"),
    ("4", "Total 3-Point Field Goals"), ("6", "Total Blocks"),
    ("37", "First Goalscorer"), ("38", "Last Goalscorer"), ("39", "To Score 2+ Goals"),
    ("40", "To Score 3+ Goals"), ("72", "1st Half Total"), ("73", "1st Half Moneyline"),
    ("74", "1st Half Spread"), ("75", "1st Quarter Total"), ("76", "1st Quarter Moneyline"),
    ("77", "1st Quarter Spread"), ("78", "2nd Quarter Total"), ("79", "2nd Quarter Moneyline"),
    ("80", "2nd Quarter Spread"), ("81", "3rd Quarter Total"), ("82", "3rd Quarter Moneyline"),
    ("83", "3rd Quarter Spread"), ("84", "4th Quarter Total"), ("85", "4th Quarter Moneyline"),
    ("86", "4th Quarter Spread"), ("87", "Total Points and Assists"),
    ("88", "Total Points and Rebounds"), ("89", "Total Assists and Rebounds"),
    ("90", "Total Points, Rebounds, and Assists"), ("92", "To Record a Double Double"),
    ("93", "To Record a Triple Double"), ("94", "First Basket"),
    ("96", "1st Team FG Scorer"), ("97", "1st Team FG Scorer Exact"),
    ("98", "Team Total Points"), ("99", "Team 1st Half Total Points"),
    ("101", "Team Total 3-Pointers Made"), ("150", "First Team to Score"),
    ("152", "Both Teams To Score"), ("153", "Will There Be Overtime?"),
    ("154", "Total Goals - Odd/Even"), ("208", "Tackles Milestones"),
    ("218", "Points Milestones"), ("219", "Assists Milestones"), ("220", "Rebounds Milestones"),
    ("221", "3-Point Field Goals Milestones"), ("222", "Steals Milestones"),
    ("223", "Blocks Milestones"), ("224", "Assists Milestones - 1st Quarter"),
    ("225", "Points + Assists + Rebounds Milestones"), ("226", "Points + Assists Milestones"),
    ("227", "Points + Rebounds Milestones"), ("230", "Anytime Goalscorer"),
    ("253", "Team Total Goals"), ("254", "First Corner"), ("255", "1st Half Team Total Goals"),
    ("256", "Team Clean Sheet"), ("257", "Total Corners"), ("258", "Corners - Handicap"),
    ("259", "Last Corner"), ("260", "Team Total Corners"),
    ("261", "Both Teams to Score - 1st Half"), ("262", "Both Teams to Score - 2nd Half"),
    ("264", "To Receive a Card"), ("265", "To Receive a Red Card"),
    ("266", "Shots Milestones"), ("267", "Shots on Target Milestones"),
    ("268", "Offsides Milestones"), ("269", "Fouls Committed Milestones"),
    ("270", "Fouls Milestones"), ("271", "Goalkeeper Saves Milestones"),
    ("272", "To Score in Both Halves"), ("273", "To Outscore the Opposition"),
    ("275", "Shots on Target - Left Foot"), ("276", "Shots on Target - Right Foot"),
    ("277", "Shots on Target - Header"), ("278", "Shots on Target - Outside Box"),
    ("279", "First Team Goalscorer"), ("281", "First To Receive a Card"),
    ("282", "Double Chance"), ("283", "Half Time or Full Time"), ("284", "Correct Score"),
    ("285", "First Goal Method of Scoring"), ("286", "2nd Half Moneyline"),
    ("287", "To Score 1st Half"), ("288", "To Score 2nd Half"),
    ("289", "To Win Both Halves"), ("290", "To Win by 2 Goals or More"),
    ("293", "Race to 3 Corners"), ("294", "Race to 5 Corners"), ("295", "Race to 7 Corners"),
    ("296", "Race to 9 Corners"), ("297", "Exact Goals Scored"), ("298", "Total Goals (Bands)"),
    ("300", "Exact Team Total Goals"), ("301", "To Win From Behind"),
    ("302", "1st Half Total Corners"), ("303", "2nd Half Total Corners"),
    ("304", "Team Total Corners - 1st Half"), ("305", "Team Total Corners - 2nd Half"),
    ("308", "First Goal (Team)"), ("311", "Team Total Goals - Odd/Even"),
]


def test_every_observed_prop_type_classifies_and_has_a_gate():
    """101 live types, none silently dropped."""
    from bullion.espn import MARKET_GATES, classify_market_family

    assert len(OBSERVED_PROP_TYPES) == 101
    unclassified = [
        (type_id, name)
        for type_id, name in OBSERVED_PROP_TYPES
        if classify_market_family(name, type_id) == "unclassified"
    ]
    assert unclassified == []
    gated = [
        (type_id, name)
        for type_id, name in OBSERVED_PROP_TYPES
        if classify_market_family(name, type_id) not in MARKET_GATES
    ]
    assert gated == []
    families = {classify_market_family(name, type_id) for type_id, name in OBSERVED_PROP_TYPES}
    assert len(families) >= 30, "the inventory spans many families, not a handful"


def test_the_gates_are_honest_about_what_each_family_needs():
    from bullion.espn import MARKET_GATES

    # BTTS is the exception: a keyed block is priced, the anonymous board is not.
    assert MARKET_GATES["btts"]["parsed"] and MARKET_GATES["btts"]["needs"].strip()
    # score-only markets: grader and model exist, the parser does not
    for family in ("double_chance", "correct_score", "team_total", "odd_even",
                   "total_goals_bands", "exact_goals", "win_by_two", "clean_sheet"):
        gate = MARKET_GATES[family]
        assert gate["graded"] and gate["priced"] and not gate["parsed"], family
    # half markets share one missing field
    for family in ("btts_1h", "btts_2h", "ht_ft", "first_half_total", "to_win_both_halves"):
        assert "half-time" in MARKET_GATES[family]["needs"], family
    # corners share one blocker, and it is no longer "we keep none of it"
    for family in ("corners_total", "team_corners", "first_corner", "corner_race"):
        assert "game_details" in MARKET_GATES[family]["needs"], family
    # player markets share one
    for family in ("goalscorer", "player_shots", "gk_saves", "player_milestone"):
        assert "player" in MARKET_GATES[family]["needs"], family


def test_the_btts_side_is_refused_rather_than_assumed():
    """`shorter decimal = yes` inverts whenever No is favoured. So: no guess."""
    from bullion.espn import btts_side_labels

    rows = [
        {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "over",
         "current": {"value": 1.52, "displayValue": "13/25"}},
        {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "over",
         "current": {"value": 2.60, "displayValue": "8/5"}},
    ]
    answer = btts_side_labels(rows)
    assert answer["labelled"] is False
    assert "assumption" in answer["reason"]
    assert answer["sides"] == []

    labelled = [
        {"side": "yes", "current": {"value": 1.52}},
        {"side": "no", "current": {"value": 2.60}},
    ]
    answer = btts_side_labels(labelled)
    assert answer["labelled"] is True
    assert [side["label"] for side in answer["sides"]] == ["yes", "no"]
