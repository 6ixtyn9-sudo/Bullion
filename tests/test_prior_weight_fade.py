"""Forward-only shrinkage corrections: ncaa_w 6.0 -> 1.5, cfb 2.0 -> 0.5.

Evidence: the round-4 leverage sweep (``localdata/_backfill/leverage_ncaa_w.json``,
``leverage_cfb.json``) measured both changes CI-excluded better on the full
walk-forward finals population, on train AND on holdout, with the calibration
slope moving the right way (ncaa_w 1.78 -> 1.13: expansion, not flattening).

These tests pin the three things that make the change safe:
  * before the fade day nothing moves, so frozen receipts and backtests reproduce;
  * on and after the fade day the corrected weight is what reaches ``fit_ratings``;
  * lanes with no correction are untouched, and an unknown reference day falls
    back to the historical weight rather than silently applying the new one.
"""

from __future__ import annotations

from bullion.engines import basketball, football

FADE = "2026-12-15"


def test_ncaa_w_before_fade_keeps_historical_weight():
    assert basketball.lane_prior_weight("ncaa_w", "2026-12-14") == 6.0
    assert basketball.lane_prior_weight("ncaa_w", "2025-11-01") == 6.0


def test_ncaa_w_on_and_after_fade_uses_corrected_weight():
    assert basketball.lane_prior_weight("ncaa_w", FADE) == 1.5
    assert basketball.lane_prior_weight("ncaa_w", "2027-03-01") == 1.5


def test_cfb_before_fade_keeps_historical_weight():
    assert football.lane_prior_weight("cfb", "2026-12-14") == 2.0


def test_cfb_on_and_after_fade_uses_corrected_weight():
    assert football.lane_prior_weight("cfb", FADE) == 0.5
    assert football.lane_prior_weight("cfb", "2027-01-10") == 0.5


def test_lanes_without_a_correction_are_untouched():
    assert basketball.lane_prior_weight("nba", "2026-12-20") == 4.0
    assert basketball.lane_prior_weight("ncaa_m", "2026-12-20") == 2.0
    assert football.lane_prior_weight("nfl", "2026-12-20") == 4.0


def test_unknown_reference_day_falls_back_to_historical_weight():
    """No day -> no correction. Applying a forward-only change blind is the bug."""
    assert basketball.lane_prior_weight("ncaa_w") == 6.0
    assert football.lane_prior_weight("cfb") == 2.0


def test_timestamped_reference_day_is_compared_on_its_date_part():
    """Ticks carry full timestamps; the fade is a calendar day."""
    assert basketball.lane_prior_weight("ncaa_w", "2026-12-15T06:16:00Z") == 1.5
    assert basketball.lane_prior_weight("ncaa_w", "2026-12-14T23:59:00Z") == 6.0


def test_fit_lane_ratings_honours_the_fade(monkeypatch):
    """The helper is wired into the real fit, not just exported alongside it."""
    seen = {}

    def spy(*args, **kwargs):
        seen["prior_weight"] = kwargs.get("prior_weight")
        return {}

    monkeypatch.setattr(basketball, "fit_ratings", spy)
    basketball.fit_lane_ratings("ncaa_w", [], reference_day="2026-12-20")
    assert seen["prior_weight"] == 1.5
    basketball.fit_lane_ratings("ncaa_w", [], reference_day="2026-12-10")
    assert seen["prior_weight"] == 6.0
