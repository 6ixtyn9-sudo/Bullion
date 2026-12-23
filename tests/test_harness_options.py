"""An option the harness accepts has to do something, or say that it did not.

``stake_frac=0.04`` ran at 25 %, ``kelly_frac`` and ``allow_provisional`` were
dropped, and ``--card --until`` printed the whole record. None of them failed.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

import bullion_autobet as autobet  # noqa: E402
import replay_harness as harness  # noqa: E402
from bullion.replay import ReplaySpec, _filter_pool, compare_variants, ev_floor_report, load_evidence, replay  # noqa: E402

BASE = ReplaySpec(stake_mode="daily_pct", stake_frac=0.25, daily_pct=0.25, kelly_frac=0.25, kelly_fraction=0.25)


@pytest.mark.parametrize("key", ["stake_frac", "daily_pct"])
def test_either_name_sets_the_stake(key: str) -> None:
    spec = harness.parse_variant(f"{key}=0.04", BASE)
    assert (spec.stake_frac, spec.daily_pct) == (0.04, 0.04)


@pytest.mark.parametrize("key", ["kelly_frac", "kelly_fraction"])
def test_either_name_sets_kelly(key: str) -> None:
    spec = harness.parse_variant(f"{key}=0.1", BASE)
    assert (spec.kelly_frac, spec.kelly_fraction) == (0.1, 0.1)


def test_two_names_that_disagree_are_refused() -> None:
    with pytest.raises(SystemExit):
        harness.parse_variant("stake_frac=0.04,daily_pct=0.25", BASE)
    with pytest.raises(SystemExit):
        harness.main(["--stake-frac", "0.04", "--daily-pct", "0.25"])


def test_provisional_and_trailing_book_filters_drop_what_they_name() -> None:
    clean = {"forecast_id": "a", "eligibility": {"acca_eligible": True, "provisional_reasons": []}}
    cold = {"forecast_id": "b", "eligibility": {"acca_eligible": True, "provisional_reasons": ["prior_roi_insufficient_sample"]}}
    trails = {"forecast_id": "c", "eligibility": {"acca_eligible": True, "provisional_reasons": ["worse_than_book"]}}
    pool = [clean, cold, trails]
    assert _filter_pool(pool, ReplaySpec()) == pool
    assert _filter_pool(pool, harness.parse_variant("admit_trailing_book=false", BASE)) == [clean, cold]
    assert _filter_pool(pool, harness.parse_variant("allow_provisional=false", BASE)) == [clean]
    with pytest.raises(SystemExit):
        harness.parse_variant("allow_provisional=true", BASE)


@pytest.mark.parametrize("flag", ["--lane=nba", "--since=2026-12-12", "--until=2026-12-12"])
def test_a_filter_the_card_cannot_honour_is_refused(flag: str) -> None:
    with pytest.raises(SystemExit):
        harness.main(["--card", flag])


def test_a_variant_that_changes_nothing_says_so(capsys) -> None:
    harness.main(["--stake-mode", "daily_pct", "--variant", "slots=3"])  # the live card's own limit
    assert "NO EFFECT" in capsys.readouterr().out
    harness.main(["--stake-mode", "daily_pct", "--variant", "stake_frac=0.04"])
    assert "NO EFFECT" not in capsys.readouterr().out


def test_ev_floor_rows_match_the_replay_they_summarise() -> None:
    days = load_evidence(ROOT / "localdata")
    rows = ev_floor_report(ROOT / "localdata", days, floors=(None, 0.02), stake_frac=0.04)["rows"]
    by = {(row["surface"], row["floor"]): row for row in rows}
    plain = replay(days, ReplaySpec(stake_mode="daily_pct", stake_frac=0.04))
    assert by[("lanes", None)]["flat_profit"] == pytest.approx(plain["flat_profit"], abs=1e-5)
    assert by[("lanes", None)]["mean"] == 0.0
    ab = compare_variants(
        days,
        ReplaySpec(stake_mode="daily_pct", stake_frac=0.04, min_claimed_edge=0.02),
        ReplaySpec(stake_mode="daily_pct", stake_frac=0.04),
    )
    assert by[("lanes", 0.02)]["mean"] == pytest.approx(ab["mean_daily_log_growth_diff"], abs=1e-6)
    assert by[("lanes", 0.02)]["settled"] <= by[("lanes", None)]["settled"]
    assert by[("lanes, trailing-book legs out", None)]["settled"] < by[("lanes", None)]["settled"]
    assert by[("edge", 0.02)]["mean"] == 0.0


def test_rehearsing_edge_early_does_not_move_the_committed_switch() -> None:
    assert autobet.edge_observed_from(autobet.Rule()) == autobet.EDGE_OBSERVED_FROM
    assert autobet.edge_observed_from(autobet.Rule(edge_observed_from="2026-12-09")) == "2026-12-09"
