"""The pace-feature gate's arithmetic, pinned.

The gate's end-to-end behaviour (noise -> WORSE, injected signal -> CANDIDATE) was
validated against synthetic warehouses; these pin the two properties the rest of
the gate depends on: the probability conversion is an exact identity at zero tilt,
and the tilt moves the two sides in opposite directions.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

_spec = importlib.util.spec_from_file_location(
    "pace_feature_gate", ROOT / "scripts" / "pace_feature_gate.py"
)
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def test_zero_tilt_is_an_exact_identity_on_both_sides() -> None:
    # ``normal_ppf`` is a bisection, so the round trip is float-approximate
    # rather than bit-exact; the property being pinned is that it loses nothing.
    for selection in ("home", "away"):
        for p in (0.05, 0.3, 0.5, 0.7, 0.95):
            assert gate.tilted_probability(p, selection, 0.0, 12.5) == pytest.approx(p, abs=1e-9)


def test_a_positive_tilt_raises_home_and_lowers_away() -> None:
    tilt = 7.0  # +10 rating gap over 70 possessions
    assert gate.tilted_probability(0.55, "home", tilt, 12.5) > 0.55
    assert gate.tilted_probability(0.45, "away", tilt, 12.5) < 0.45


def test_the_two_sides_stay_complementary() -> None:
    tilt = 4.0
    home = gate.tilted_probability(0.62, "home", tilt, 12.5)
    away = gate.tilted_probability(0.38, "away", tilt, 12.5)
    assert home + away == pytest.approx(1.0, abs=1e-9)


def test_margin_tilt_is_dimensionally_an_expected_points_gap() -> None:
    """Points-per-possession edge times expected possessions is points."""
    bundle = {
        "home_points_per_100_possessions": 115.0,
        "away_points_per_100_possessions": 105.0,
        "home_possessions": 70.0,
        "away_possessions": 70.0,
    }
    assert gate.margin_tilt(bundle) == 7.0
    # an even rating gap over an even possession count tilts nothing
    assert gate.margin_tilt({**bundle, "away_points_per_100_possessions": 115.0}) == 0.0


def test_a_narrower_sigma_moves_the_probability_further() -> None:
    """The lane prior is narrower than the engine's fitted sigma."""
    tilt = 5.0
    wide = gate.tilted_probability(0.55, "home", tilt, 15.0)
    narrow = gate.tilted_probability(0.55, "home", tilt, 12.5)
    assert narrow > wide > 0.55


def test_the_draws_argument_actually_binds() -> None:
    """``--draws`` must reach the resampling, not just the reported number.

    ``seed_calibration_trial.bootstrap`` reads the module constant ``DRAWS`` and
    takes no count, so a flag handed to it is decorative -- which is how this gate
    shipped its first validation run at 10,000 draws while reporting 2,000.

    The property pinned is inequality, not direction: a converged bootstrap gives
    near-identical intervals at 400 and 20,000 draws, so "fewer draws, wider
    interval" is not reliable. But if the argument were ignored both calls would
    be byte-identical, so any difference proves it binds.
    """
    import random

    # a spread of magnitudes, not a degenerate alternating series: with only two
    # distinct values the resampled mean is nearly constant and nothing responds.
    diffs = [random.Random(i).gauss(0.0, 0.02) for i in range(50)]
    point, lo_a, hi_a, se_a = gate._bootstrap(diffs, random.Random(1), 400)
    _, lo_b, hi_b, se_b = gate._bootstrap(diffs, random.Random(1), 20000)
    assert point == pytest.approx(sum(diffs) / len(diffs))
    assert (lo_a, hi_a) != (lo_b, hi_b)
    assert se_a != se_b
