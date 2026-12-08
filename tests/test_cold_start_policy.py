"""The lane-scoped cold start: authorised 2026-12-08, and deliberately narrow.

The deadlock it answers, in the gate's own arithmetic: ``roi_band`` returns
``cold_start`` (admitted, flagged provisional) at exactly zero settled picks and
``insufficient_sample`` (blocked) at one to nine. A lane in that middle band can
never bet, so it can never settle, so it can never reach the ten observations
that would let it bet. The five European lanes sat there on 2026-12-08 while
their moneylines were the only segments in the system whose paired Brier beat the
devigged book.

What these tests hold fixed: the admission is lane-scoped, it is visible on the
row, it cannot rescue a band that has made money and failed the shrinkage bar,
and no threshold moved.
"""

from __future__ import annotations

from bullion.calibration import CalibrationReport
from bullion.models import LEAGUES, BookQuote, Forecast
from bullion.tickets import (
    COLD_START_ADMITTED_LANES,
    MIN_ROI_SAMPLES,
    MIN_SHRUNK_ROI,
    GatePolicy,
    gate_forecast,
)

INSUFFICIENT = {"status": "insufficient_sample", "n": 4, "minimum_samples": 10}
NON_POSITIVE = {"status": "non_positive", "n": 12, "minimum_samples": 10, "roi": 0.004}
POSITIVE = {"status": "positive", "n": 12, "minimum_samples": 10, "roi": 0.031}


def _forecast(league: str = "eng.1") -> Forecast:
    return Forecast(
        game_id="g1",
        league=league,
        scheduled_utc="2026-12-09T20:00:00Z",
        home_name="Home",
        away_name="Away",
        market="moneyline",
        selection="home",
        raw_probability=0.54,
        source="test",
        book=BookQuote(
            book="TestBook",
            game_id="g1",
            market="moneyline",
            line=None,
            main_line=True,
            pre_match=True,
            observed_utc="2026-12-09T18:00:00Z",
            provenance="named_book",
            provider="espn",
            side_prices={"home": 2.02, "away": 1.80},
        ),
    )


def _report() -> CalibrationReport:
    return CalibrationReport(
        segment=("eng.1", "moneyline", "full_game", "home"),
        n=400,
        brier=0.20,
        baseline_brier=0.25,
        sufficient=True,
        book_brier=0.21,
        paired_model_brier=0.20,
        n_book_games=200,
        n_games=200,
        beats_book=True,
    )


def _gate(league: str, prior_roi: dict, policy: GatePolicy | None = None) -> dict:
    forecast = _forecast(league)
    gate_forecast(
        forecast,
        report=_report(),
        league=LEAGUES[league],
        prior_roi=prior_roi,
        policy=policy or GatePolicy(),
    )
    return forecast.eligibility


class TestThePolicyAdmits:
    def test_a_listed_lane_in_the_deadlock_band_is_admitted_and_flagged(self):
        elig = _gate("eng.1", INSUFFICIENT)
        assert elig["reasons"] == []
        assert elig["acca_eligible"] is True
        # The row must say, out loud, that no settled evidence admitted it.
        assert elig["cold_start_admitted"] is True
        assert elig["prior_roi_cold_start_provisional"] is True

    def test_every_listed_lane_behaves_the_same_way(self):
        for lane in ("eng.1", "esp.1", "fra.1", "ger.1", "ita.1"):
            assert _gate(lane, INSUFFICIENT)["acca_eligible"] is True, lane

    def test_a_positive_band_is_untouched_by_this_policy(self):
        # Admission on merit must not be relabelled as a cold start.
        elig = _gate("eng.1", POSITIVE)
        assert elig["acca_eligible"] is True
        assert elig["cold_start_admitted"] is False
        assert elig["prior_roi_cold_start_provisional"] is False


class TestThePolicyDoesNotAdmit:
    def test_an_unlisted_lane_in_the_same_band_is_still_blocked(self):
        for lane in ("ncaa_m", "nba", "nhl", "cfb", "nfl", "ncaa_w"):
            elig = _gate(lane, INSUFFICIENT)
            assert elig["reasons"] == ["prior_roi_insufficient_sample"], lane
            assert elig["acca_eligible"] is False, lane

    def test_a_listed_lane_whose_band_lost_money_is_still_blocked(self):
        # The policy answers "not enough evidence yet", never "bad evidence".
        elig = _gate("eng.1", NON_POSITIVE)
        assert elig["reasons"] == ["prior_roi_not_positive"]
        assert elig["acca_eligible"] is False

    def test_an_empty_lane_set_reproduces_the_old_behaviour_exactly(self):
        policy = GatePolicy(cold_start_admitted_lanes=frozenset())
        elig = _gate("eng.1", INSUFFICIENT, policy)
        assert elig["reasons"] == ["prior_roi_insufficient_sample"]
        assert elig["acca_eligible"] is False

    def test_the_other_gates_still_apply_to_an_admitted_lane(self):
        # A cold-start admission is not a bypass: make the model trail the book.
        forecast = _forecast("eng.1")
        report = _report()
        report.beats_book = False
        report.paired_model_brier = 0.24
        gate_forecast(
            forecast,
            report=report,
            league=LEAGUES["eng.1"],
            prior_roi=INSUFFICIENT,
            policy=GatePolicy(),
        )
        assert "worse_than_book" in forecast.eligibility["reasons"]
        assert forecast.eligibility["acca_eligible"] is False


class TestThresholdsDidNotMove:
    def test_the_sample_and_shrinkage_bars_are_unchanged(self):
        assert MIN_ROI_SAMPLES == 10
        assert MIN_SHRUNK_ROI == 0.02

    def test_the_policy_travels_on_the_receipt(self):
        recorded = GatePolicy().to_policy_dict()
        assert recorded["min_roi_samples"] == 10
        assert recorded["cold_start_admitted_lanes"] == sorted(COLD_START_ADMITTED_LANES)
        assert recorded["cold_start_admitted_lanes"] == [
            "eng.1",
            "esp.1",
            "fra.1",
            "ger.1",
            "ita.1",
        ]


class TestTheTickStampGuard:
    """The cron payload bug of 2026-12-08, pinned so it cannot return silently."""

    def test_a_stamp_in_the_jobs_future_is_rejected(self):
        from bullion.tick_clock import implausible_scheduled_for

        reason = implausible_scheduled_for(
            "2026-12-08T19:15:00Z", "2026-12-08T10:15:18Z"
        )
        assert reason and "after the job started" in reason

    def test_a_late_dispatch_is_not_rejected(self):
        # Nine hours late is a real observation and must survive the guard.
        from bullion.tick_clock import implausible_scheduled_for

        assert (
            implausible_scheduled_for("2026-12-07T19:15:00Z", "2026-12-08T10:15:18Z")
            is None
        )

    def test_seconds_of_skew_are_tolerated(self):
        from bullion.tick_clock import implausible_scheduled_for

        assert (
            implausible_scheduled_for("2026-12-08T10:15:05Z", "2026-12-08T10:15:18Z")
            is None
        )

    def test_absent_stamp_is_not_a_rejection(self):
        from bullion.tick_clock import implausible_scheduled_for

        assert implausible_scheduled_for(None, "2026-12-08T10:15:18Z") is None
