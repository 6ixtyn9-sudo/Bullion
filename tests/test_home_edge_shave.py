"""Pins for the P1 harness's clamp-pair disclosure (review round 4).

A receipt's ``model_fit`` cannot show whether the home-edge bound is active or
how much edge it removes: the engine clamps ``home_factor =
min(home_factor, hf_max)`` before writing, so ``home_factor == home_factor_max``
is the signature of an active bound whether the underlying fit wanted 1.10 or
1.23. The harness joins the bound-on and bound-off runs per game and discloses
both sides; these pins hold that reporting honest. The engine clamp invariant
itself is pinned by P1's tests in ``test_engines.py``.
"""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]

HF_MAX = 1.083438


def _load():
    spec = importlib.util.spec_from_file_location(
        "home_edge_acceptance", ROOT / "scripts" / "home_edge_acceptance.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(gid, margin):
    return SimpleNamespace(game_id=gid, market="moneyline", expected_margin=margin)


def test_clamped_pair_reports_both_sides_and_positive_shave():
    m = _load()
    on_fits = {"g1": {"home_factor": HF_MAX, "home_factor_max": HF_MAX}}
    off_fits = {"g1": {"home_factor": 1.23, "home_factor_max": HF_MAX}}
    pair = m._shave_pair(on_fits, off_fits, [_row("g1", 6.0)], [_row("g1", 9.8)])
    assert pair["n_paired"] == 1 and pair["n_clamped"] == 1
    assert pair["home_factor_disclosed_mean"] == HF_MAX
    assert pair["home_factor_unbounded_max"] == 1.23
    assert pair["shave_pts_mean"] == 3.8 and pair["shave_pts_max"] == 3.8
    # the engine invariant the disclosure exists to make visible
    assert pair["home_factor_disclosed_mean"] == min(
        pair["home_factor_unbounded_max"], pair["home_factor_max"]
    )


def test_unclamped_pair_is_quiet():
    m = _load()
    fit = {"home_factor": 1.06, "home_factor_max": HF_MAX}
    pair = m._shave_pair({"g1": fit}, {"g1": dict(fit)}, [_row("g1", 4.0)], [_row("g1", 4.0)])
    assert pair["n_clamped"] == 0 and pair["shave_pts_mean"] == 0.0


def test_unjoinable_games_are_skipped():
    m = _load()
    on_fits = {"g1": {"home_factor": 1.06, "home_factor_max": HF_MAX}}
    pair = m._shave_pair(on_fits, {}, [_row("g1", 4.0)], [])
    assert pair["n_paired"] == 0 and pair["home_factor_max"] is None
