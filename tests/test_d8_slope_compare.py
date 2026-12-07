"""Round-4 pins for the paired slope comparison (the D8 gate tooling).

The acceptance gate is graded on a paired/bootstrap delta over the SAME
fixtures, not on two independent slope estimates: with se(b) ~ 0.052 on the
current 189, a 5% relative bar is a ~0.35-sigma event under the null and
independent estimates pass or fail on fixture draw.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "d8_margin_slope", ROOT / "scripts" / "d8_margin_slope.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_se_slope_matches_the_closed_form():
    m = _load()
    # ys ~ 0 + 1.1*x on x = 1..4: sxx=5, sxy=5.5, syy=8.75, sse=8.75-1.1*5.5=2.7
    xs = [1.0, 2.0, 3.0, 4.0]
    ys = [1.0, 3.0, 2.0, 5.0]
    _, _, slope, _ = m.ols(xs, ys)
    assert slope == 1.1
    se, mde = m.se_slope(xs, ys, slope)
    assert abs(se - (2.7 / 2 / 5.0) ** 0.5) < 1e-12
    assert mde == 2.0 * se


def test_se_slope_is_orientation_invariant():
    m = _load()
    xs = [1.0, 2.0, 3.0, 4.0]
    ys = [1.0, 3.0, 2.0, 5.0]
    fwd, _ = m.se_slope(xs, ys, 1.1)
    rev, _ = m.se_slope([-x for x in xs], ys, -1.1)
    assert fwd == rev


def test_paired_compare_is_quiet_on_identical_rows():
    m = _load()
    lines = [-8.0 + 0.5 * i for i in range(40)]
    model = [0.78 * x + 3.0 for x in lines]
    r = m.paired_compare(lines, model, list(model), boots=200, seed=7)
    assert r["slope_old"] == r["slope_new"]
    assert r["delta"] == 0.0 and r["paired_z"] == 0.0
    assert r["n_eff_implied"] is None  # a null cannot read a sample off itself
    assert r["grade"] == "direction consistent, not confirmed"


def test_paired_compare_confirms_a_known_shift():
    m = _load()
    lines = [-8.0 + 0.5 * i for i in range(40)]
    old = [0.78 * x + 3.0 for x in lines]
    new = [0.93 * x + 3.0 for x in lines]  # +0.15 slope, ~+19% relative
    r = m.paired_compare(lines, old, new, boots=400, seed=7)
    assert 0.14 < r["delta"] < 0.16
    assert r["paired_z"] >= 2.0
    assert r["grade"] == "confirmed"
    # the round-5 inversion: n = 4*0.78/0.15 - 2 = 18.8
    assert abs(r["n_eff_implied"] - 18.8) < 0.2


def test_paired_rows_skips_moved_lines_and_normalizes_sign():
    m = _load()

    def mk(line):
        return {"_spread_main": {"book": {"line": line}}, "_ml_any": {"expected_margin": 5.0}}

    games_old = {"a": mk(-3.0), "b": mk(5.5), "c": mk(2.25), "d": mk(-7.0)}
    games_new = {"a": mk(-3.0), "b": mk(6.0), "c": mk(2.25), "d": mk(-7.5)}
    lines, old, new, skipped, sign = m.paired_rows(games_old, games_new)
    assert skipped == 2  # b and d moved; a and c kept
    assert lines == [-3.0, 2.25] and old == [5.0, 5.0] and new == [5.0, 5.0]
    assert sign in (1.0, -1.0)
