"""Price capture: idempotence, payload re-derivability, and close coverage.

Every test here is a behaviour constraint the mandate demands, including the
negative ones: a re-run cannot duplicate rows, a post-tip fetch cannot become a
close, an empty warehouse prints zeros. The NULL-line regression pins a defect
that was verified on the real schema before the fix was written (RT1-2).
"""

from __future__ import annotations

import json

import pytest

from bullion.espn import parse_scoreboard
from bullion.models import LEAGUES, BookQuote, Game, Status
from bullion.store import Store

from .factories import close, event, offer


def _q(
    game_id: str = "g1",
    book: str = "DraftKings",
    market: str = "moneyline",
    observed_utc: str = "2026-12-14T18:00:00Z",
    side_prices=None,
    line=None,
    pre_match: bool = True,
    payload_sha256=None,
) -> BookQuote:
    return BookQuote(
        game_id=game_id,
        book=book,
        market=market,
        observed_utc=observed_utc,
        side_prices=side_prices or {"home": 1.90, "away": 1.95},
        line=line,
        pre_match=pre_match,
        payload_sha256=payload_sha256,
    )


def _final(store: Store, game_id: str, kickoff: str, league: str = "nhl") -> None:
    store.upsert_game(
        Game(
            game_id=game_id,
            league=league,
            season="2026",
            home_team_id="h1",
            away_team_id="a1",
            home_name="Home Club",
            away_name="Away Club",
            scheduled_utc=kickoff,
            status=Status.SCHEDULED,
        )
    )


# -- idempotence (the verified NULL-line defect) ----------------------------


def test_moneyline_null_line_double_record_dedupes(tmp_path):
    """Two identical NULL-line records = ONE row.

    SQLite treats NULLs as distinct inside a UNIQUE index, so INSERT OR IGNORE
    alone never deduped moneyline rows: re-running the same tick duplicated
    every moneyline snapshot. Verified before the fix (1 + 1 -> 2 rows); this
    test fails on the unfixed store.
    """
    store = Store(tmp_path / "db.sqlite")
    assert store.record_quotes([_q()], "nhl") == 1
    assert store.record_quotes([_q()], "nhl") == 0, "same fetch timestamp must dedupe"
    assert store.counts()["book_snapshots"] == 1
    store.close()


def test_non_null_line_rows_still_dedupe_via_insert_or_ignore(tmp_path):
    """The fix must not change behaviour for lines the UNIQUE index already covers."""
    store = Store(tmp_path / "db.sqlite")
    spread = _q(market="spread", line=-1.5, side_prices={"home": 1.85, "away": 2.00})
    assert store.record_quotes([spread], "nhl") == 1
    assert store.record_quotes([spread], "nhl") == 0
    assert store.counts()["book_snapshots"] == 1
    store.close()


def test_distinct_fetch_timestamps_still_store_distinct_snapshots(tmp_path):
    """Idempotence is per fetch instant, not per fixture: a moved price is evidence."""
    store = Store(tmp_path / "db.sqlite")
    store.record_quotes([_q(observed_utc="2026-12-14T18:00:00Z")], "nhl")
    store.record_quotes([_q(observed_utc="2026-12-14T19:00:00Z")], "nhl")
    assert store.counts()["book_snapshots"] == 2
    store.close()


def test_record_quotes_failure_rolls_back_and_leaves_no_partial_batch(tmp_path):
    """A failure mid-batch must not leave a half-written transaction behind."""
    store = Store(tmp_path / "db.sqlite")
    store.record_quotes([_q()], "nhl")

    class Exploding:
        """Well-formed enough to pass the NULL-line check, then breaks mid-batch."""

        game_id = "gX"
        book = "DraftKings"
        market = "moneyline"
        observed_utc = "2026-12-14T18:00:00Z"
        line = None
        provider = "espn"
        pre_match = True
        main_line = True
        provenance = "named_book"
        payload_sha256 = None
        side_prices = None  # .items() on None -> AttributeError mid-loop

    # g2 is inserted first in the same call; the malformed quote then fails the
    # loop. Rollback must unwind g2 and leave the pre-call g1 row untouched.
    bad_batch = [
        _q(game_id="g2", observed_utc="2026-12-14T17:00:00Z"),
        Exploding(),  # type: ignore[list-item]
    ]
    with pytest.raises(AttributeError):
        store.record_quotes(bad_batch, "nhl")  # type: ignore[arg-type]
    rows = {
        row["game_id"]
        for row in store.conn.execute("SELECT game_id FROM book_snapshots").fetchall()
    }
    assert rows == {"g1"}, "rollback must unwind the partial batch"
    store.close()


# -- payload hash ------------------------------------------------------------


def _board(moneyline_home: int = -110) -> dict:
    return {
        "events": [
            event(
                event_id="e1",
                home="h1",
                away="a1",
                offers=[
                    offer(
                        book="DraftKings",
                        moneyline={
                            "home": close(moneyline_home),
                            "away": close(-110),
                        },
                    )
                ],
            )
        ]
    }


def test_payload_hash_stable_across_reparse_and_sensitive_to_payload(tmp_path):
    """The same payload hashes identically on re-parse; a changed price moves it."""
    league = LEAGUES["nhl"]
    first = parse_scoreboard(_board(), league, "2026-12-14T15:00:00Z")
    again = parse_scoreboard(_board(), league, "2026-12-14T15:00:00Z")
    moved = parse_scoreboard(_board(moneyline_home=-105), league, "2026-12-14T15:00:00Z")
    hashes_first = {q.payload_sha256 for q in first.quotes}
    assert hashes_first and None not in hashes_first
    assert hashes_first == {q.payload_sha256 for q in again.quotes}
    assert hashes_first.isdisjoint({q.payload_sha256 for q in moved.quotes})


def test_every_quote_from_one_book_row_shares_the_payload_hash(tmp_path):
    """One book entry -> moneyline + spread + total quotes, all one hash."""
    league = LEAGUES["nhl"]
    board = {
        "events": [
            event(
                event_id="e1",
                home="h1",
                away="a1",
                offers=[
                    offer(
                        book="DraftKings",
                        moneyline={"home": close(-110), "away": close(-110)},
                        spread={"home": close(-155, "-1.5"), "away": close(135, "+1.5")},
                        total={"over": close(-110, "o6.5"), "under": close(-110, "u6.5")},
                    )
                ],
            )
        ]
    }
    parsed = parse_scoreboard(board, league, "2026-12-14T15:00:00Z")
    markets = {q.market for q in parsed.quotes}
    assert {"moneyline", "spread", "total"} <= markets
    assert len({q.payload_sha256 for q in parsed.quotes}) == 1


def test_payload_hash_round_trips_through_the_store(tmp_path):
    """A stored snapshot can be re-derived: the hash survives the round trip."""
    store = Store(tmp_path / "db.sqlite")
    quote = _q(payload_sha256="ab" * 32)
    store.record_quotes([quote], "nhl")
    stored = store.quotes_for_game("g1")
    assert len(stored) == 1
    assert stored[0].payload_sha256 == "ab" * 32
    store.close()


def test_migration_adds_the_column_to_a_pre_existing_warehouse(tmp_path):
    """A warehouse built BEFORE the column gets it back, idempotently.

    Simulates the real cached-warehouse case honestly: drop the column from an
    existing file (SQLite 3.35+ DROP COLUMN), reopen, and the migration must
    re-add it without touching the stored row.
    """
    path = tmp_path / "old.sqlite"
    store = Store(path)
    store.record_quotes([_q(payload_sha256=None)], "nhl")
    store.close()
    import sqlite3

    raw = sqlite3.connect(path)
    raw.execute("ALTER TABLE book_snapshots DROP COLUMN payload_sha256")
    raw.commit()
    raw.close()

    store = Store(path)  # reopen: _migrate must re-add the dropped column
    stored = store.quotes_for_game("g1")
    assert stored[0].payload_sha256 is None, "the pre-capture row stays NULL, truthfully"
    store.record_quotes([_q(observed_utc="2026-12-14T19:00:00Z", payload_sha256="cd" * 32)], "nhl")
    assert store.quotes_for_game("g1")[1].payload_sha256 == "cd" * 32
    store.close()
    reopened = Store(path)  # and reopening again stays a no-op
    assert len(reopened.quotes_for_game("g1")) == 2
    reopened.close()


def test_the_payload_hash_cannot_change_a_gate_input(tmp_path):
    """Contract proof: two quotes differing ONLY in payload hash gate identically.

    The fence tests forbid producers from naming the field; this test pins the
    consequence on the data itself: identity, price access and wager key are
    invariant under the hash.
    """
    import dataclasses

    plain = _q()
    hashed = dataclasses.replace(plain, payload_sha256="ab" * 32)
    assert plain != hashed, "the dataclass must see the difference"
    for field in (
        "side_prices",
        "line",
        "market",
        "pre_match",
        "main_line",
        "observed_utc",
        "game_id",
        "book",
        "provenance",
    ):
        assert getattr(plain, field) == getattr(hashed, field)
    assert plain.price_for("home") == hashed.price_for("home")
    assert plain.price_for("away") == hashed.price_for("away")
    assert plain.require_pre_tip() is None and hashed.require_pre_tip() is None


# -- close coverage -----------------------------------------------------------


def test_coverage_counts_usable_close_and_excludes_everything_after_the_bound(tmp_path):
    """One usable close; post-tip, single-side, at-bound and <=1.0 prices excluded."""
    store = Store(tmp_path / "db.sqlite")
    _final(store, "g1", "2026-12-14T20:00:00Z")
    store.record_quotes(
        [
            # Usable: two-sided, before 19:00 (kickoff - 60min window).
            _q(book="DraftKings", observed_utc="2026-12-14T18:55:00Z"),
            # Exactly AT the bound: strictly-before excludes it.
            _q(book="DraftKings", observed_utc="2026-12-14T19:00:00Z"),
            # After the bound (stale pre-match flag, provider anomaly): excluded.
            _q(book="DraftKings", observed_utc="2026-12-14T19:30:00Z"),
            # Post-tip: excluded even with pre_match set by a stale payload.
            _q(book="DraftKings", observed_utc="2026-12-14T20:05:00Z"),
            # Single-side: missing evidence, never a close.
            _q(
                book="FanDuel",
                observed_utc="2026-12-14T18:00:00Z",
                side_prices={"home": 1.90},
            ),
        ],
        "nhl",
    )
    rows = {row["book"]: row for row in store.quote_close_coverage(60.0)}
    assert rows["DraftKings"]["fixtures_with_quote"] == 1
    assert rows["DraftKings"]["fixtures_with_usable_close"] == 1
    assert rows["DraftKings"]["fixtures_unjudged"] == 0
    assert rows["FanDuel"]["fixtures_with_quote"] == 1
    assert rows["FanDuel"]["fixtures_with_usable_close"] == 0
    store.close()


def test_coverage_window_zero_means_strictly_before_kickoff(tmp_path):
    """With no window, a quote one second before tip is usable, at tip is not."""
    store = Store(tmp_path / "db.sqlite")
    _final(store, "g1", "2026-12-14T20:00:00Z")
    store.record_quotes(
        [
            _q(book="DraftKings", observed_utc="2026-12-14T19:59:59Z"),
            _q(book="FanDuel", observed_utc="2026-12-14T20:00:00Z"),
        ],
        "nhl",
    )
    rows = {row["book"]: row for row in store.quote_close_coverage(0.0)}
    assert rows["DraftKings"]["fixtures_with_usable_close"] == 1
    assert rows["FanDuel"]["fixtures_with_usable_close"] == 0
    store.close()


def test_coverage_reports_price_at_or_below_one_as_unusable(tmp_path):
    """A price of 1.0 is not a price (the store's own usability rule)."""
    store = Store(tmp_path / "db.sqlite")
    _final(store, "g1", "2026-12-14T20:00:00Z")
    store.record_quotes(
        [_q(book="DraftKings", observed_utc="2026-12-14T18:00:00Z",
            side_prices={"home": 1.02, "away": 1.0})],
        "nhl",
    )
    (row,) = store.quote_close_coverage(0.0)
    assert row["fixtures_with_quote"] == 1
    assert row["fixtures_with_usable_close"] == 0
    store.close()


def test_coverage_flags_a_fixture_without_a_games_row_as_unjudged(tmp_path):
    """No kick-off on record -> cannot be judged; never silently covered."""
    store = Store(tmp_path / "db.sqlite")
    store.record_quotes([_q(game_id="ghost")], "nhl")
    (row,) = store.quote_close_coverage(0.0)
    assert row["fixtures_with_quote"] == 1
    assert row["fixtures_with_usable_close"] == 0
    assert row["fixtures_unjudged"] == 1
    store.close()


def test_coverage_on_an_empty_warehouse_is_empty_and_the_script_prints_zeros(
    tmp_path, capsys
):
    """Zero coverage must print as zero, and an absent db is a real answer."""
    from pathlib import Path

    empty = tmp_path / "empty.sqlite"
    with Store(empty) as store:
        assert store.quote_close_coverage(0.0) == []

    # scripts/ is a loose module directory (the daily script imports the same
    # way), not a package.
    import sys

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "scripts"))
    from price_coverage import main as coverage_main

    rc = coverage_main(["--db", str(empty), "--league", "nhl,cfb", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert {row["league"] for row in payload["rows"]} == {"nhl", "cfb"}
    for row in payload["rows"]:
        assert row["fixtures_with_quote"] == 0
        assert row["fixtures_with_usable_close"] == 0
        assert row["snapshots"] == 0

    # A wholly absent db file: same zeros, no exception.
    rc = coverage_main(["--db", str(tmp_path / "missing.sqlite"), "--league", "nhl", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["rows"][0]["fixtures_with_quote"] == 0


def test_a_zero_close_column_names_its_cause_for_every_fixture(tmp_path):
    """Four fixtures, four different reasons, one lane and one book.

    "No closes" was the state of every lane on the 2026-12-08 warehouse and it
    was not a diagnosis: a lane can hold hundreds of snapshots and still close
    nothing because the rows were never flagged pre-match, because they were all
    observed at/after kick-off, or because the prices fail the store's own
    usability rule. Each fixture below is exactly one of those, plus a real
    close and an unjudged fixture with no kick-off on record.
    """
    store = Store(tmp_path / "db.sqlite")
    _final(store, "closed", "2026-12-14T20:00:00Z")
    _final(store, "nopm", "2026-12-14T20:00:00Z")
    _final(store, "late", "2026-12-14T20:00:00Z")
    _final(store, "cheap", "2026-12-14T20:00:00Z")
    store.record_quotes(
        [
            _q(game_id="closed", observed_utc="2026-12-14T19:30:00Z"),
            _q(game_id="nopm", observed_utc="2026-12-14T19:30:00Z", pre_match=False),
            _q(game_id="late", observed_utc="2026-12-14T20:00:00Z"),
            _q(
                game_id="cheap",
                observed_utc="2026-12-14T19:30:00Z",
                side_prices={"home": 1.02, "away": 1.0},
            ),
            _q(game_id="ghost", observed_utc="2026-12-14T19:30:00Z"),
        ],
        "nhl",
    )

    (row,) = store.quote_close_coverage(0.0)

    assert row["fixtures_with_quote"] == 5
    assert row["fixtures_with_usable_close"] == 1
    assert row["fixtures_unjudged"] == 1
    assert row["fixtures_without_pre_match"] == 1
    assert row["fixtures_all_post_kickoff"] == 1
    assert row["fixtures_unusable_prices"] == 1
    # The counters partition the fixture set exactly once: no fixture is
    # counted twice, and none falls out of the accounting.
    assert (
        row["fixtures_with_usable_close"]
        + row["fixtures_unjudged"]
        + row["fixtures_without_pre_match"]
        + row["fixtures_all_post_kickoff"]
        + row["fixtures_unusable_prices"]
        == row["fixtures_with_quote"]
    )
    store.close()


def test_pre_match_snapshots_are_counted_separately_from_fixtures(tmp_path):
    """Two pre-match snapshots on one fixture is one fixture, two snapshots."""
    store = Store(tmp_path / "db.sqlite")
    _final(store, "g1", "2026-12-14T20:00:00Z")
    store.record_quotes(
        [
            _q(observed_utc="2026-12-14T17:00:00Z"),
            _q(observed_utc="2026-12-14T19:00:00Z"),
            _q(observed_utc="2026-12-14T20:05:00Z", pre_match=False),
        ],
        "nhl",
    )
    (row,) = store.quote_close_coverage(0.0)
    assert row["snapshots"] == 3
    assert row["pre_match_snapshots"] == 2
    assert row["fixtures_with_quote"] == 1
    assert row["fixtures_with_usable_close"] == 1
    store.close()


def test_the_coverage_script_prints_the_why_columns(tmp_path, capsys):
    """The reason columns must reach the run summary, not just the store."""
    from pathlib import Path
    import sys

    db = tmp_path / "db.sqlite"
    store = Store(db)
    _final(store, "g1", "2026-12-14T20:00:00Z")
    store.record_quotes([_q(pre_match=False)], "nhl")
    store.close()

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "scripts"))
    from price_coverage import main as coverage_main

    assert coverage_main(["--db", str(db), "--league", "nhl"]) == 0
    out = capsys.readouterr().out
    assert "why no-pm" in out and "why post" in out and "why prices" in out
    assert "pm snaps" in out
    assert f"{1:>9}" in out  # the single fixture is counted, and it has no close
