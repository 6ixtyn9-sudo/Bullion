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


# ---------------------------------------------------------------------------
# End-to-end: the validation that was asserted in a PR body, now pinned in CI
# ---------------------------------------------------------------------------

import datetime  # noqa: E402
import random  # noqa: E402
import sqlite3  # noqa: E402

from bullion.engines import normal_cdf  # noqa: E402
from bullion.espn import GameBox, TeamBox  # noqa: E402
from bullion.models import ActualResult, Game, Status  # noqa: E402
from bullion.store import Store  # noqa: E402

LANE = "ncaa_m"
SIGMA = 13.0


def _build_warehouse(path, signal: bool, seed: int) -> None:
    """A warehouse with realistic box-score magnitudes.

    Offensive rating sd ~7, possessions ~68, so the tilt sd is ~6.7 margin
    points against an outcome sigma of 13 -- the regime the real lane is in.
    ``signal=True`` puts the tilt in the true margin and hides it from the
    model; ``signal=False`` leaves the outcome independent of the tilt.
    """
    rng = random.Random(seed)
    store = Store(path)
    teams = [f"t{i}" for i in range(16)]
    rating = {t: 105.0 + rng.gauss(0, 7.0) for t in teams}
    gid = 0
    for day in range(40):
        pairs = rng.sample(range(16), 16)
        for k in range(5):
            h, a = teams[pairs[2 * k]], teams[pairs[2 * k + 1]]
            gid += 1
            game_id = str(930000 + gid)
            sched = (datetime.datetime(2026, 1, 1) + datetime.timedelta(days=day)).strftime(
                "%Y-%m-%dT19:00:00Z"
            )
            hr = rating[h] + rng.gauss(0, 2.0)
            ar = rating[a] + rng.gauss(0, 2.0)
            poss = 68.0 + rng.gauss(0, 4.0)
            tilt = ((hr - ar) / 100.0) * poss
            margin = rng.gauss(0, 6.0) + (tilt if signal else 0.0) + rng.gauss(0, 8.0)
            game = Game(
                game_id=game_id,
                league=LANE,
                season=2026,
                home_team_id=h,
                away_team_id=a,
                home_name=h,
                away_name=a,
                scheduled_utc=sched,
                status=Status.FINAL,
                neutral_site=False,
            )
            game.actual = ActualResult(
                home_score=70.0 + margin / 2,
                away_score=70.0 - margin / 2,
                periods=(),
                overtime_periods=0,
            )
            store.upsert_game(
                game,
                GameBox(
                    game_id=game_id,
                    home=TeamBox(team_id=h, side="home", stats={}),
                    away=TeamBox(team_id=a, side="away", stats={}),
                    possessions=poss,
                    home_offensive_rating=hr,
                    away_offensive_rating=ar,
                ),
            )
    store.conn.commit()
    rows, fid = [], 0
    for row in store.conn.execute(
        "SELECT game_id, scheduled_utc FROM games WHERE league=?", (LANE,)
    ):
        p_home = 1.0 - normal_cdf((0.0 - rng.gauss(0, 6.0)) / SIGMA)
        for selection, p in (("home", p_home), ("away", 1.0 - p_home)):
            fid += 1
            rows.append(
                (
                    f"f{fid}",
                    row["game_id"],
                    LANE,
                    "moneyline",
                    "full_game",
                    "empirical_score",
                    selection,
                    None,
                    min(max(p, 0.01), 0.99),
                    0.0,
                    row["scheduled_utc"][:10],
                    "2026-01-01T00:00:00Z",
                    "walk_forward_seed",
                )
            )
    store.conn.executemany(
        "INSERT INTO forecast_snapshots (forecast_id, game_id, league, market, period, source,"
        " selection, line, raw_probability, push_probability, observed_day, created_utc,"
        " provenance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        rows,
    )
    store.conn.commit()
    store.close()


def _run_gate(db_path, draws: int = 2000):
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return gate.gate_lane(conn, LANE, draws)
    finally:
        conn.close()


def test_gate_rejects_a_tilt_with_no_signal(tmp_path):
    """Noise arm: the tilt cannot help, and the gate must not say CANDIDATE."""
    db = tmp_path / "noise.db"
    _build_warehouse(db, signal=False, seed=21)
    result = _run_gate(db)
    assert result["status"] == "measured", result
    assert result["verdict"].split(" ")[0] in {"NULL", "WORSE", "REJECTED"}
    assert result["delta"] > 0  # the tilt degrades Brier


def test_gate_accepts_a_tilt_the_model_cannot_see(tmp_path):
    """Signal arm: the tilt carries real information the model misses."""
    db = tmp_path / "signal.db"
    _build_warehouse(db, signal=True, seed=22)
    result = _run_gate(db)
    assert result["status"] == "measured", result
    assert result["verdict"].startswith("CANDIDATE")
    assert result["delta"] < 0
    assert result["ci"][1] < 0  # the interval excludes zero in the improving direction


def test_gate_reports_the_outcome_base_rate(tmp_path):
    """A degenerate population must be visible, not silently scored."""
    db = tmp_path / "base.db"
    _build_warehouse(db, signal=False, seed=23)
    result = _run_gate(db)
    assert 0.0 <= result["outcome_base_rate"] <= 1.0
    assert result["outcome_counts"]["win"] + result["outcome_counts"]["loss"] == result[
        "paired_rows"
    ]


def test_sigma_moves_the_result_materially(tmp_path):
    """The gate's sigma is a prior, not the engine's fitted value, and it matters.

    The gate originally claimed a narrower sigma scales the tilt and its standard
    error together, so the verdict could not move. It does move. On this fixture
    (noise arm, 200 fixtures) z falls from +3.36 at sigma=8 to +2.14 at sigma=20
    and the delta shrinks 3.5x. On a larger warehouse (480 fixtures) the same
    sweep took the noise arm from WORSE at sigma=8 (z +2.24) to NULL at
    sigma=12.5 (z +1.12) and z +0.23 at sigma=20 -- the verdict flipped. So the
    verdict is not guaranteed sigma-robust, and a non-CANDIDATE result cannot
    license retiring the feature without re-running at the fitted sigma.

    What is pinned here is the reproducible part: sigma moves both the delta and
    z substantially, in the direction the docstring claims.
    """
    db = tmp_path / "sigma.db"
    _build_warehouse(db, signal=False, seed=21)

    def _at(sigma):
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            return gate.gate_lane(conn, LANE, 2000, sigma=sigma)
        finally:
            conn.close()

    def _z(result):
        return result["delta"] / ((result["ci"][1] - result["ci"][0]) / 3.92)

    narrow, prior, wide = _at(8.0), _at(12.5), _at(20.0)
    for result in (narrow, prior, wide):
        assert result["status"] == "measured"
        assert result["sigma_override"] is True
    # a narrower sigma amplifies the same tilt, so the delta grows
    assert narrow["delta"] > prior["delta"] > wide["delta"] > 0
    # and z moves by more than rounding error across the realistic range
    assert abs(_z(narrow)) - abs(_z(wide)) > 0.5
    # the override reaches the reported sigma, not just the internal arithmetic
    assert (narrow["sigma"], prior["sigma"], wide["sigma"]) == (8.0, 12.5, 20.0)
