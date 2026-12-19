"""Every leg on a day comes from a different fixture; a lane cap is opt-in.

The fixture rule is already enforced: ``walk_forward`` keeps a ``used_games``
set for the whole day, so no two tickets can share a fixture even across cards.
What was never enforced is the same idea one level up — nothing stopped twelve
of fourteen legs landing on two lanes. ``max_legs_per_lane_per_day`` is that
rule, off by default because it is a betting change and the ledger is n=11 days.
"""

from __future__ import annotations

from pathlib import Path
from collections import Counter

import pytest

from bullion.replay import _autobet_module

LOCALDATA = Path(__file__).resolve().parents[1] / "localdata"

needs_ledger = pytest.mark.skipif(
    not (LOCALDATA / "bullion").is_dir(), reason="needs a local ledger"
)


def _day_fixtures(record):
    for day in record:
        counts = Counter()
        for card in (day.get("cards") or {}).values():
            for ticket in card.get("tickets") or []:
                for leg in ticket["legs"]:
                    counts[(leg["league"], leg["game"])] += 1
        yield day["date"], counts


@needs_ledger
def test_no_fixture_is_bet_twice_on_the_same_day():
    mod = _autobet_module()
    rule = mod.Rule()
    pool, _ = mod.load_pool(LOCALDATA, rule)
    record = mod.walk_forward(dict(pool), rule, starting_bank=100.0, stake_frac=0.25)
    repeats = {date: [k for k, n in counts.items() if n > 1] for date, counts in _day_fixtures(record)}
    repeats = {date: keys for date, keys in repeats.items() if keys}
    assert repeats == {}


@needs_ledger
def test_a_lane_cap_only_ever_removes_legs_and_stays_inside_it():
    mod = _autobet_module()
    pool, _ = mod.load_pool(LOCALDATA, mod.Rule())
    capped = mod.walk_forward(
        dict(pool), mod.Rule(max_legs_per_lane_per_day=4), starting_bank=100.0, stake_frac=0.25
    )
    uncapped = mod.walk_forward(dict(pool), mod.Rule(), starting_bank=100.0, stake_frac=0.25)
    legs = lambda rec: sum(  # noqa: E731
        len(t["legs"])
        for day in rec
        for card in (day.get("cards") or {}).values()
        for t in card.get("tickets") or []
    )
    assert legs(capped) <= legs(uncapped)
    for day in capped:
        lanes = Counter()
        for card in (day.get("cards") or {}).values():
            for ticket in card.get("tickets") or []:
                for leg in ticket["legs"]:
                    lanes[leg["league"]] += 1
        assert not lanes or max(lanes.values()) <= 4


def test_the_cap_is_off_unless_asked_for():
    mod = _autobet_module()
    assert mod.Rule().max_legs_per_lane_per_day is None
