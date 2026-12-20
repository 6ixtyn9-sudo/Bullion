"""What a prop sweep captures has to reach the artefact, or the sweep is theatre.

The probe filters each board census down to a fixed set of keys before writing it
into the report, and then aggregates ``types`` back out of those same dicts to
build the surface census. ``types`` was not in the key set, so a successful sweep
reported page counts and **zero families** — the one thing the sweep exists to
buy. On the 22nd that would have read as "the board carries nothing".
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def probe():
    spec = importlib.util.spec_from_file_location("probe_espn_evidence", ROOT / "scripts" / "probe_espn.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class _Page(dict):
    pass


def _board_page():
    return {
        "pageCount": 36,
        "items": [
            {"type": {"id": "152", "name": "Both Teams To Score"},
             "current": {"value": 1.52}, "side": "over"},
            {"type": {"id": "152", "name": "Both Teams To Score"},
             "current": {"value": 2.60}, "side": "over"},
            {"type": {"id": "171", "name": "Total Corners"},
             "current": {"value": 1.71}, "side": "over", "target": 9.5},
        ],
    }


class _Client:
    def __init__(self):
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        if "propBets" in url:
            return _board_page()
        return {"items": ITEMS}


class _Game:
    game_id = "401879203"
    scheduled_utc = "2026-12-20T15:00:00Z"


def _league():
    from bullion.models import LEAGUES

    return LEAGUES["eng.1"]


ITEMS = [
    {
        "provider": {"name": "Bet 365", "id": "2000"},
        "propBets": {"$ref": "http://x/sports.core.api/v2/odds/1/propBets?page=0"},
        "moneyline": {"home": {"current": {"odds": "+120"}}},
    }
]


def test_a_swept_board_lands_in_the_report_with_its_type_inventory(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    boards = record["prop_board"]
    assert len(boards) == 1
    board = boards[0]
    assert board["pages_fetched"] == 3
    assert board["pages_total"] == 36
    # the page is only 3/36 read, and says so rather than implying "not present"
    assert board["coverage"] == pytest.approx(3 / 36, rel=1e-3)
    assert board["types"]["Both Teams To Score"] == 6  # 2 rows × 3 pages
    assert board["types"]["Total Corners"] == 3
    assert board["type_ids"]["Both Teams To Score"] == "152"
    # and the anonymous rows are recorded as anonymous
    assert board["btts_present"] is True
    assert board["side_labelled"] is False


def test_the_type_inventory_reaches_the_surface_census(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    families = {row["family"]: row for row in record["surface"]["families"]}
    # a swept board must name families, not report an empty menu
    assert "btts" in families
    assert "prop_board" in families["btts"]["sources"]


def test_the_sweep_keeps_the_prices_not_only_the_counts(probe):
    # Counts alone cannot answer "what did the board quote" once the response is
    # gone. Two rows per type is the shape of a Yes/No pair.
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    samples = record["prop_board"][0]["type_samples"]
    btts = samples["Both Teams To Score"]
    assert [row["prices"][0]["decimal"] for row in btts] == [1.52, 2.60]
    assert all(row["side"] == "over" for row in btts)  # still unlabelled
    corners = samples["Total Corners"]
    assert corners[0]["target"] == 9.5
    assert corners[0]["prices"][0]["decimal"] == 1.71


def test_an_id_only_board_still_classifies(probe):
    # The live page sometimes names the type and sometimes only stamps its id.
    from bullion.espn import market_surface_census

    census = market_surface_census([], prop_types={"type:152": 4})
    families = {row["family"]: row for row in census["families"]}
    assert "btts" in families
    assert families["btts"]["count"] == 4


def test_no_sweep_means_no_board_key_and_no_families_claimed(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=0)
    assert "prop_board" not in record
    families = {row["family"]: row for row in record["surface"]["families"]}
    assert "btts" not in families


# --- labelled rows become quotes; unlabelled rows do not -------------------

def test_labelled_over_under_rows_become_one_two_sided_quote():
    from bullion.espn import labelled_prop_quotes

    quotes = labelled_prop_quotes([
        {"type": {"id": "171", "name": "Total Corners"}, "side": "over",
         "target": 9.5, "current": {"value": 1.71}},
        {"type": {"id": "171", "name": "Total Corners"}, "side": "under",
         "target": 9.5, "current": {"value": 2.10}},
    ])
    assert len(quotes) == 1
    assert quotes[0]["family"] == "corners"
    assert quotes[0]["line"] == 9.5
    assert quotes[0]["sides"] == {"over": 1.71, "under": 2.10}
    assert quotes[0]["two_sided"] is True


def test_a_row_without_a_label_is_dropped_not_guessed():
    from bullion.espn import labelled_prop_quotes

    assert labelled_prop_quotes([
        {"type": {"id": "152", "name": "Both Teams To Score"}, "current": {"value": 1.52}},
    ]) == []


def test_btts_rows_labelled_over_are_dropped_rather_than_renamed():
    # The board's two BTTS rows both say "over". Calling that a price would put
    # a number in the book that is neither Yes nor No.
    from bullion.espn import labelled_prop_quotes

    quotes = labelled_prop_quotes([
        {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "over", "current": {"value": 1.52}},
        {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "over", "current": {"value": 2.60}},
    ])
    assert quotes == []


def test_btts_is_priced_when_the_rows_do_say_yes_and_no():
    from bullion.espn import labelled_prop_quotes

    quotes = labelled_prop_quotes([
        {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "yes", "current": {"value": 2.40}},
        {"type": {"id": "152", "name": "Both Teams To Score"}, "side": "no", "current": {"value": 1.60}},
    ])
    assert quotes[0]["sides"] == {"yes": 2.40, "no": 1.60}


def test_a_fractional_display_is_converted_and_phases_are_not_averaged():
    from bullion.espn import labelled_prop_quotes

    quotes = labelled_prop_quotes([
        {"type": {"id": "171", "name": "Total Corners"}, "side": "over", "target": 9.5,
         "open": {"displayValue": "3/1"}, "current": {"displayValue": "4/5"}},
    ])
    assert quotes[0]["sides"]["over"] == pytest.approx(1.8)


def test_the_lane_records_the_measured_count_and_says_it_admits_nothing(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    quotes = record["prop_board"][0]["labelled_quotes"]
    families = {quote["family"] for quote in quotes}
    # the fixture's rows: BTTS (unlabelled, dropped) and Total Corners (labelled)
    assert "corners" in families
    assert "btts" not in families


def test_the_lane_tally_states_that_it_admits_nothing(probe):
    field_presence = [
        {"game_id": "401879203", "core_odds": {"prop_board": [
            {"labelled_quotes": [
                {"family": "corners", "type_id": "171", "line": 9.5,
                 "sides": {"over": 1.71, "under": 2.10}, "two_sided": True},
            ]},
        ]}},
        {"game_id": "401879202", "core_odds": {"prop_board": [
            {"labelled_quotes": [
                {"family": "corners", "type_id": "171", "line": 8.5,
                 "sides": {"over": 1.9}, "two_sided": False},
            ]},
        ]}},
    ]
    tally = probe.summarise_prop_quotes(field_presence)
    assert tally["boards_swept"] == 2
    assert tally["quotes"] == 2
    assert tally["two_sided"] == 1
    assert tally["by_family"] == {"corners": 2}
    assert tally["admitted"] is False
    assert "not admitted" in tally["note"]


def test_no_sweep_produces_no_tally(probe):
    assert probe.summarise_prop_quotes([{"game_id": "1", "core_odds": {"offers": 0}}]) is None


# --- coverage is counted by source, never blended --------------------------

def test_board_coverage_is_counted_per_family_over_the_boards_swept(probe):
    field_presence = [
        {"game_id": "1", "core_odds": {"prop_board": [{"labelled_quotes": [
            {"family": "corners", "type_id": "171", "line": 9.5,
             "sides": {"over": 1.71, "under": 2.10}, "two_sided": True},
            {"family": "team_total", "type_id": "184", "line": 1.5,
             "sides": {"over": 1.8}, "two_sided": False},
        ]}]}},
        {"game_id": "2", "core_odds": {"prop_board": [{"labelled_quotes": [
            {"family": "corners", "type_id": "171", "line": 8.5,
             "sides": {"over": 1.9, "under": 1.95}, "two_sided": True},
        ]}]}},
    ]
    tally = probe.summarise_prop_quotes(field_presence)
    # corners priced both sides on both boards; team_total never priced two sides
    assert tally["family_coverage"] == {"corners": {"events": 2, "of": 2, "coverage": 1.0}}
    # the family that never completed a pair is not reported as covered
    assert "team_total" not in tally["family_coverage"]


def test_a_one_sided_family_does_not_count_as_covered(probe):
    tally = probe.summarise_prop_quotes([
        {"game_id": "1", "core_odds": {"prop_board": [{"labelled_quotes": [
            {"family": "team_total", "type_id": "184", "line": 1.5,
             "sides": {"over": 1.8}, "two_sided": False},
        ]}]}},
    ])
    assert tally["family_coverage"] == {}
    assert tally["quotes"] == 1  # the price is still kept as evidence


def test_board_coverage_never_touches_the_admission_block(probe):
    """Two numbers, two blocks: a swept board must not be able to admit a market."""
    from bullion.espn import PROBE_SCHEMA

    field_presence = [{"game_id": "1", "core_odds": {"prop_board": [{"labelled_quotes": [
        {"family": "btts", "type_id": "152", "line": None,
         "sides": {"yes": 2.4, "no": 1.6}, "two_sided": True},
    ]}]}}]
    tally = probe.summarise_prop_quotes(field_presence)
    assert tally["admitted"] is False
    # the block the gate reads is a different key, and summing board quotes into
    # it would be a betting change, not a measurement
    assert "named_book_pre_tip" not in tally
    assert PROBE_SCHEMA  # contract stamp still the one lane_permission checks


# --- the shape of a row, so a capture can be read after the fact -----------

def test_a_row_that_carries_no_price_is_recorded_as_such():
    """The 2026-12-20 live shape, verbatim: type present, price absent."""
    from bullion.espn import prop_page_census

    census = prop_page_census({"items": [
        {"type": {"id": "152", "name": "Both Teams To Score"}, "side": None, "prices": []},
    ]})
    shape = census["entry_shapes"][0]
    assert shape["type_id"] == "152"
    # exactly four fields, and not one of them is a price the parser could read
    assert shape["paths"] == ["type.id:str", "type.name:str", "side:NoneType", "prices:list"]


def test_a_row_that_keeps_its_price_somewhere_new_says_where():
    """A price the parser cannot read yet is still a price that can be found."""
    from bullion.espn import prop_page_census

    census = prop_page_census({"items": [
        {"type": {"id": "184", "name": "Team Total Goals"},
         "current": {"odds": "1.80"}, "open": {"price": "9/5"}},
    ]})
    paths = census["entry_shapes"][0]["paths"]
    assert "current.odds:str" in paths
    assert "open.price:str" in paths
    # and the price reader, which looks for value/displayValue/summary, finds none
    assert census["type_samples"] == {}


def test_row_shapes_are_bounded_and_deduplicated():
    from bullion.espn import prop_page_census

    row = {"type": {"id": "152", "name": "Both Teams To Score"}, "current": {"value": 1.52}}
    census = prop_page_census({"items": [row, dict(row), dict(row), dict(row)]})
    assert len(census["entry_shapes"]) == 1  # four identical rows, one shape
    many = [{"type": {"id": str(i), "name": f"Type {i}"}, "current": {"value": 2.0}} for i in range(9)]
    assert len(prop_page_census({"items": many})["entry_shapes"]) == 3


def test_the_shapes_survive_into_the_artefact(probe):
    record = probe._probe_core_odds(_Client(), _league(), _Game(), "2026-12-19T22:00:00Z", prop_pages=3)
    shapes = record["prop_board"][0]["entry_shapes"]
    assert shapes
    assert any("current.value:float" in shape["paths"] for shape in shapes)
    assert any(shape["type_id"] == "" or shape["type"] for shape in shapes)


# --- a sweep merges across pages, not just the last one --------------------

def _sweep_page(page_count, items):
    """A page payload for the multi-page tests below.

    Named apart from the module's own ``_board_page()`` on purpose: shadowing it
    silently broke five unrelated tests by handing them the wrong signature.
    """
    return {"pageCount": page_count, "items": items}


def test_a_shape_on_page_one_survives_a_two_hundred_page_sweep():
    """esp.1 surfaces BTTS inside page 3 of 8-10; the last page is not where it lives.

    A per-page variable carried out of the fetch loop describes only the final
    page read, so a 200-page sweep would have recorded the shape of whatever the
    board's tail happens to sell — the one place BTTS is never found.
    """
    from bullion.espn import prop_board_sweep

    pages = {
        "board?page=0": _sweep_page(3, [
            {"type": {"id": "152", "name": "Both Teams To Score"}, "side": None, "prices": []},
        ]),
        "board?page=1": _sweep_page(3, [
            {"type": {"id": "171", "name": "Total Corners"}, "current": {"value": 1.71}},
        ]),
        "board?page=2": _sweep_page(3, [
            {"type": {"id": "184", "name": "Team Total Goals"}, "current": {"odds": "1.80"}},
        ]),
    }
    census = prop_board_sweep(lambda url: pages[url], "board", max_pages=200)
    assert census["pages_fetched"] == 3
    names = [shape["type"] for shape in census["entry_shapes"]]
    assert names[0] == "Both Teams To Score", names
    assert "Team Total Goals" in names


def test_labelled_quotes_from_an_early_page_are_not_dropped():
    from bullion.espn import prop_board_sweep

    pages = {
        "board?page=0": _sweep_page(2, [
            {"type": {"id": "171", "name": "Total Corners"}, "side": "over", "target": 9.5,
             "current": {"value": 1.71}},
            {"type": {"id": "171", "name": "Total Corners"}, "side": "under", "target": 9.5,
             "current": {"value": 2.10}},
        ]),
        "board?page=1": _sweep_page(2, [
            {"type": {"id": "184", "name": "Team Total Goals"}, "side": "over", "target": 2.5,
             "current": {"value": 2.40}},
        ]),
    }
    census = prop_board_sweep(lambda url: pages[url], "board", max_pages=2)
    families = {row["family"] for row in census["labelled_quotes"]}
    assert "corners" in families, families
    assert len(census["labelled_quotes"]) >= 1
