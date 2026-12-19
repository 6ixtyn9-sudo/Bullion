"""The summary payload is kept, not just the three markets parsed out of it.

Half-time scorelines, corner and card counts, the goal timeline and player stats
are all in the summary and nothing else records them. Before this, the parser
read three markets and the rest was discarded with the response, which is why
40-odd quoted market families had no data behind them.
"""

from __future__ import annotations

from bullion.store import Store

FULL = {
    "header": {"competitions": [{"status": {"type": {"name": "STATUS_FULL_TIME"}}}]},
    "boxscore": {
        "teams": [
            {
                "homeAway": "home",
                "statistics": [
                    {"name": "wonCorners", "displayValue": "7"},
                    {"name": "yellowCards", "displayValue": "2"},
                    {"name": "possessionPct", "displayValue": "58.4"},
                ],
            },
            {"homeAway": "away", "statistics": [{"name": "wonCorners", "displayValue": "3"}]},
        ],
        "players": [{"athlete": {"id": "1"}, "statistics": [{"name": "totalGoals", "displayValue": "2"}]}],
    },
    "scoringPlays": [
        {"clock": {"displayValue": "23'"}, "team": {"id": "9"}, "scoringType": {"abbreviation": "G"}},
        {"clock": {"displayValue": "67'"}, "team": {"id": "9"}, "scoringType": {"abbreviation": "G"}},
    ],
    "rosters": [{"roster": [{"athlete": {"id": "1"}, "stats": [{"name": "shots"}]}]}],
}


def test_payload_round_trips_with_the_detail_markets_intact():
    store = Store(":memory:")
    digest = store.save_detail("401879203", FULL, captured_utc="2026-12-19T22:00:00Z")
    rows = store.details_for_game("401879203")
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert rows[0]["payload_sha256"] == digest
    assert rows[0]["captured_utc"] == "2026-12-19T22:00:00Z"
    corners = payload["boxscore"]["teams"][0]["statistics"][0]
    assert corners["displayValue"] == "7"
    assert [p["clock"]["displayValue"] for p in payload["scoringPlays"]] == ["23'", "67'"]
    assert payload["boxscore"]["players"][0]["statistics"][0]["displayValue"] == "2"


def test_the_same_payload_stored_twice_costs_nothing():
    store = Store(":memory:")
    first = store.save_detail("g1", FULL)
    second = store.save_detail("g1", FULL)
    assert first == second
    assert len(store.details_for_game("g1")) == 1


def test_a_changed_payload_is_kept_beside_the_old_one():
    store = Store(":memory:")
    store.save_detail("g1", FULL, captured_utc="2026-12-19T21:00:00Z")
    live = {**FULL, "scoringPlays": FULL["scoringPlays"][:1]}
    store.save_detail("g1", live, captured_utc="2026-12-19T21:30:00Z")
    rows = store.details_for_game("g1")
    assert len(rows) == 2
    # oldest first, so a timeline can be rebuilt in order
    assert len(rows[0]["payload"]["scoringPlays"]) == 2
    assert len(rows[1]["payload"]["scoringPlays"]) == 1


def test_a_corrupt_row_is_skipped_not_fatal():
    store = Store(":memory:")
    store.save_detail("g1", FULL)
    store.conn.execute(
        "INSERT INTO game_details VALUES (?,?,?,?)",
        ("g1", "2026-12-20T00:00:00Z", "deadbeef", "{not json"),
    )
    store.conn.commit()
    rows = store.details_for_game("g1")
    assert len(rows) == 1
    assert rows[0]["payload_sha256"] != "deadbeef"
