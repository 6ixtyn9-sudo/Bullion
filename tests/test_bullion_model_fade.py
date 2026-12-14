"""MODEL now ranks on past results (shrunk cell edge), forward-only.

Before MODEL_FADE_FROM the card ranked on raw claimed edge, so a lane/market
that kept losing to the market still got picked while the model stayed
confident. These tests pin the two properties that matter: the correction
moves with the cell's realised record, and dates before the effective date
still reproduce the committed receipts.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _autobet():
    path = Path(__file__).resolve().parents[1] / "scripts" / "bullion_autobet.py"
    spec = importlib.util.spec_from_file_location("bullion_autobet_fade_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _leg(date: str, league: str = "ncaa_m", game: str = "1") -> dict:
    return {
        "date": date,
        "league": league,
        "market": "moneyline",
        "game": game,
        "selection": "home",
        "line": None,
        "p": 0.70,
        "p_market": 0.55,
        "edge": 15.0,
        "price": 1.90,
        "cutoff": f"{date}T10:00:00Z",
        "tip": f"{date}T18:00:00Z",
        "grade": None,
        "is_fallback": False,
    }


def test_model_value_pulls_down_a_losing_cell() -> None:
    m = _autobet()
    leg = _leg("2026-12-20")
    losing = m.CellStat(n=40, games=40, class_edge_pp=-8.0, raw_class_edge_pp=-8.0,
                        raw_class_edge_se=4.0, raw_slope=0.0, market_p=0.5)
    neutral = m.CellStat(n=40, games=40, class_edge_pp=0.0, raw_class_edge_pp=0.0,
                         raw_class_edge_se=4.0, raw_slope=0.0, market_p=0.5)
    beaten = m.CellStat(n=40, games=40, class_edge_pp=+8.0, raw_class_edge_pp=+8.0,
                        raw_class_edge_se=4.0, raw_slope=0.0, market_p=0.5)
    assert m.model_value(leg, losing) < m.model_value(leg, neutral) < m.model_value(leg, beaten)
    # no evidence (cell missing / cold start) leaves the raw model value untouched
    assert m.model_value(leg, None) == pytest.approx(0.70 * 1.90 - 1.0)
    cold = m.CellStat(n=3, games=3, class_edge_pp=0.0, raw_class_edge_pp=-30.0,
                      raw_class_edge_se=20.0, raw_slope=0.0, market_p=0.5)
    assert m.model_value(leg, cold) == pytest.approx(0.70 * 1.90 - 1.0)


def test_fade_only_applies_from_effective_date() -> None:
    m = _autobet()
    rule = m.Rule()
    stats = {
        ("ncaa_m", "moneyline"): m.CellStat(
            n=40, games=40, class_edge_pp=-15.0, raw_class_edge_pp=-15.0,
            raw_class_edge_se=4.0, raw_slope=0.0, market_p=0.5,
        )
    }
    model = next(spec for spec in m.CARDS if spec.key == "model")
    before = [_leg("2026-12-13", game="a"), _leg("2026-12-13", "nhl", game="b")]
    after = [_leg("2026-12-14", game="c"), _leg("2026-12-14", "nhl", game="d")]

    m.compose(before, stats, rule, model, 1.0)
    m.compose(after, stats, rule, model, 1.0)

    # committed receipts (<= 2026-12-13) must keep the old raw-edge ordering
    assert all("model_ev" not in leg for leg in before)
    # from the effective date the shrunk cell edge is what orders the card
    assert all("model_ev" in leg for leg in after)
    assert after[0]["model_ev"] < after[0]["p"] * after[0]["price"] - 1.0
