"""Lightweight SQLite warehouse (stdlib ``sqlite3``, no ORM, no migrations).

Holds official fixtures/finals, named-book snapshots, and ESPN predictor
snapshots. Everything is upserted by natural identity so a re-run of the same
slate cannot duplicate a quote or rotate a stored price.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .models import (
    LEAGUES,
    ActualResult,
    BookQuote,
    Game,
    Sport,
    Status,
    now_utc,
    to_utc_z,
    utc_minus_hours,
)

#: A final is only visible to a walk-forward step once this delay has passed.
#: Prevents a forecast "as of" tip time from seeing a score that leaked in
#: early (e.g. an abandoned/rescheduled event).
RESULT_AVAILABLE_AFTER_HOURS = 3

#: Calibration population (round-3 governance section — read this first).
#:
#: Live ticks calibrate on EVERY settled row the query below returns: live
#: receipt restores (``provenance='live'`` or NULL) AND the backfill seeder's
#: replay rows (``provenance='walk_forward_seed'``). The seeder's own contract
#: is the leak firewall: for each historical matchday it fits on finals with
#: SAST day strictly before that day, so its rows are out-of-sample forecasts
#: of the same engine source, not look-ahead ``scripts/backfill.py:662,805``.
#: Why this population and not live-only: the round-3 pre-registered holdout
#: trial (``reports/lane_optimisation_round3_2026-12-14.md`` §3) found live-only
#: calibration costs lanes nearly all their evidence (nfl 919 -> 17 games) and
#: ``runner.py``'s cold-start fallback (``allow_provisional``) then widens the
#: card on weaker evidence (nfl eligible legs +29.4%); the trial could not show
#: the seeded rows help (1 of 6 lanes CI-excluded) or hurt (0 lanes), which is
#: INCONCLUSIVE — and inconclusive fails closed to the status quo ``True``.
#: The burden of proof is on the change, not on the status quo.
#: The protection against "a backfill quietly changed the gates" is NOT this
#: constant anymore — it is the per-freeze sidecar
#: (``auto_tickets_<day>_calibration.json``) plus
#: ``tests/test_calibration_backfill_canary.py``, which make any population
#: change visible and attributable at every freeze.
#:
#: FLIPPING EITHER CONSTANT BELOW IS A PRE-REGISTERED EXPERIMENT with a
#: forward-only effective date, never a side effect of running a backfill:
#: write the pre-registration (population, split, statistic, decision table)
#: into a committed report BEFORE the first measurement, apply the table
#: mechanically, and let the fade-date mechanism (or a new one) preserve every
#: committed receipt byte-for-byte.
CALIBRATION_INCLUDES_SEEDED_ROWS = True

#: Forward-only effective date shipped by round 2 for its ``False`` exclusion
#: (``MODEL_FADE_FROM`` style). INERT since the round-3 verdict: with
#: ``CALIBRATION_INCLUDES_SEEDED_ROWS = True`` the exclusion it gated can never
#: fire, so this date now only records decision history. Kept — not deleted —
#: so the round-2 -> round-3 sequence stays readable in the code: round 2 set
#: ``False`` from this date after measuring a material, unannounced gate leak
#: (nfl eligible legs 51->66, +29.4%); round 3's pre-registered trial then
#: returned inconclusive and failed closed back to ``True``, retiring the
#: experiment. A future experiment that flips ``False`` again must re-register
#: (report §3 pattern) and would reactivate this date's mechanism by setting a
#: new forward-only fade date.
CALIBRATION_SEEDED_ROWS_FADE_FROM = "2026-12-14"

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    game_id TEXT PRIMARY KEY,
    league TEXT NOT NULL,
    season TEXT NOT NULL DEFAULT '',
    home_team_id TEXT NOT NULL,
    away_team_id TEXT NOT NULL,
    home_name TEXT NOT NULL,
    away_name TEXT NOT NULL,
    scheduled_utc TEXT NOT NULL,
    status TEXT NOT NULL,
    neutral_site INTEGER NOT NULL DEFAULT 0,
    venue TEXT NOT NULL DEFAULT '',
    home_score REAL,
    away_score REAL,
    overtime_periods INTEGER NOT NULL DEFAULT 0,
    periods_json TEXT NOT NULL DEFAULT '[]',
    -- Team box score in derived form. ``NULL`` means "ESPN published no usable
    -- box for this fixture", which is different from an empty box: a fixture
    -- whose box was never fetched is a coverage gap to count, and silently
    -- storing zeros would make it look like a played game with no statistics.
    box_json TEXT,
    updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS games_league_time ON games (league, scheduled_utc);

CREATE TABLE IF NOT EXISTS book_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL,
    league TEXT NOT NULL,
    market TEXT NOT NULL,
    line REAL,
    book TEXT NOT NULL,
    provider TEXT NOT NULL,
    prices_json TEXT NOT NULL,
    observed_utc TEXT NOT NULL,
    pre_match INTEGER NOT NULL,
    main_line INTEGER NOT NULL DEFAULT 1,
    provenance TEXT NOT NULL DEFAULT 'named_book',
    UNIQUE (game_id, book, market, line, observed_utc)
);
CREATE INDEX IF NOT EXISTS book_game ON book_snapshots (game_id, market);

CREATE TABLE IF NOT EXISTS predictor_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL,
    league TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    observed_utc TEXT NOT NULL,
    prob_home REAL NOT NULL,
    expected_home REAL,
    expected_away REAL,
    predicted_margin REAL,
    UNIQUE (game_id, provider, observed_utc)
);
CREATE INDEX IF NOT EXISTS predictor_game ON predictor_snapshots (game_id);

CREATE TABLE IF NOT EXISTS forecast_snapshots (
    forecast_id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    league TEXT NOT NULL,
    market TEXT NOT NULL,
    period TEXT NOT NULL,
    source TEXT NOT NULL,
    selection TEXT NOT NULL,
    line REAL,
    raw_probability REAL NOT NULL,
    push_probability REAL NOT NULL DEFAULT 0,
    observed_day TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    provenance TEXT NOT NULL DEFAULT 'live'
);
CREATE INDEX IF NOT EXISTS forecast_league ON forecast_snapshots (league, observed_day);

-- Which (lane, ET day) scoreboard sweeps are complete. This lives HERE, not in
-- a committed JSON manifest, because it is resume state for THIS database: the
-- warehouse is gitignored and restored from an Actions cache, so a manifest in
-- Git would outlive the DB it describes. A cache eviction would then leave a
-- fresh empty DB next to a manifest claiming 400 days were already captured,
-- and the backfill would skip all of them forever while the lane sat at 0
-- finals. Keeping the two in one file makes them fail together, recoverably.
-- The raw summary payload, kept because it is the only artefact that carries
-- what the futures markets need: half-time scorelines, corner and card counts,
-- the goal timeline and player-level stats. The pipeline parses three markets
-- out of it and discards the rest, which is why 40-odd quoted market families
-- had no data behind them. Storing the payload costs disk and buys the option;
-- nothing reads it yet, and that is stated rather than implied.
CREATE TABLE IF NOT EXISTS game_details (
    game_id TEXT NOT NULL,
    captured_utc TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (game_id, payload_sha256)
);

CREATE TABLE IF NOT EXISTS scoreboard_backfill_days (
    league TEXT NOT NULL,
    et_date TEXT NOT NULL,
    finals INTEGER NOT NULL DEFAULT 0,
    captured_utc TEXT NOT NULL,
    PRIMARY KEY (league, et_date)
);
"""


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Bring a cached database up to the current schema and arithmetic.

        ``CREATE TABLE IF NOT EXISTS`` never alters an existing table, and the
        workflow restores ``bullion.db`` from a cache that predates any new
        column. Each entry is idempotent: columns are additive only, and the
        arithmetic cleanup is self-terminating (see
        :meth:`_drop_superseded_seed_rows`).
        """
        additions = {
            "predictor_snapshots": {
                "predicted_margin": "REAL",
            },
            "games": {
                # Box scores arrived after the first cached warehouse, so the
                # cache needs the column added in place. Additive and nullable:
                # every existing row keeps ``NULL``, meaning "never captured",
                # exactly the truthful value for rows written before the
                # fetcher existed.
                "box_json": "TEXT",
            },
            "forecast_snapshots": {
                # Provenance of a calibration observation: 'live' (recorded by a
                # scheduled pre-tip tick or restored from a receipt) vs
                # 'walk_forward_seed' (replayed from backfilled finals by
                # scripts/backfill.py). Additive; the calibration reader
                # ignores it, the audit reporting groups by it.
                "provenance": "TEXT NOT NULL DEFAULT 'live'",
                # Engine generation fingerprint (see
                # bullion.source_version.lane_fingerprint): stamped on rows the
                # walk-forward seeder writes, NULL on live rows and legacy seed
                # rows. A model change moves the fingerprint, which is what
                # makes the stale-seed defect (f0f1bec) visible and re-seedable
                # without touching the forecast identity or the gates.
                "source_version": "TEXT",
            },
            "book_snapshots": {
                # sha256 of the raw provider book row (canonical JSON) each
                # snapshot was parsed from, computed at ingest by
                # espn._payload_sha256. Additive and nullable: rows written
                # before the field existed keep NULL, meaning "not derivable",
                # which is the truthful value rather than a fake hash.
                "payload_sha256": "TEXT",
            },
        }
        for table, columns in additions.items():
            existing = {
                row["name"]
                for row in self.conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for column, sql_type in columns.items():
                if column in existing:
                    continue
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")
        self._drop_superseded_seed_rows()

    def _drop_superseded_seed_rows(self) -> int:
        """One-shot: retire basketball seed rows from the pre-F4 arithmetic.

        ``scripts/backfill.py`` writes one moneyline row per side per final under
        the lane's surface tag. When that tag briefly carried a numeric suffix,
        both generations landed in the warehouse, and ``forecast_id`` — the wager
        identity, which deliberately does not include the tag — means a plain
        relabel would collide on the primary key and the reseed would vanish into
        ``INSERT OR IGNORE``. So both generations are *deleted* and replayed.

        The tag in the SQL below is a *stored value*, not a label: those rows
        really were written with it, so it is matched literally and must not be
        renamed. Self-terminating: the guard looks for a **seed** row under the
        suffixed tag, and the
        delete removes every seed row of either generation. Nothing writes the
        suffixed tag again, so the guard can never re-fire — and after the replay
        there is no such row left to find. Live observations are never touched: both
        statements filter ``provenance = 'walk_forward_seed'``, so a tick's own
        pre-tip snapshot survives this and stays authoritative for its game.

        Returns the number of rows dropped (0 on every run after the first).
        """
        lanes = tuple(
            sorted(key for key, league in LEAGUES.items() if league.sport is Sport.BASKETBALL)
        )
        if not lanes:
            return 0
        placeholders = ",".join("?" * len(lanes))
        try:
            superseded = self.conn.execute(
                f"""
                SELECT 1 FROM forecast_snapshots
                WHERE league IN ({placeholders})
                  AND provenance = 'walk_forward_seed'
                  AND source = 'empirical_score_v2'
                LIMIT 1
                """,
                lanes,
            ).fetchone()
        except sqlite3.OperationalError:
            # A warehouse old enough to predate ``provenance`` cannot hold the
            # suffixed rows either; nothing to retire.
            return 0
        if superseded is None:
            return 0
        cursor = self.conn.execute(
            f"""
            DELETE FROM forecast_snapshots
            WHERE league IN ({placeholders})
              AND provenance = 'walk_forward_seed'
              AND source IN ('empirical_score', 'empirical_score_v2')
            """,
            lanes,
        )
        self.conn.commit()
        return max(cursor.rowcount, 0)

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- scoreboard backfill resume state ----------------------------------
    def record_scoreboard_day(self, league: str, et_date: str, finals: int) -> None:
        """Mark one ``(lane, ET day)`` scoreboard sweep complete.

        Captured ET days are immutable (a final does not un-settle), so this is
        only ever written for a day strictly before today; today's slate stays
        refetchable because it is still tipping.
        """
        self.conn.execute(
            """
            INSERT INTO scoreboard_backfill_days (league, et_date, finals, captured_utc)
            VALUES (?,?,?,?)
            ON CONFLICT(league, et_date) DO UPDATE SET
                finals=excluded.finals,
                captured_utc=excluded.captured_utc
            """,
            (league, et_date, int(finals), now_utc()),
        )
        self.conn.commit()

    def scoreboard_day_done(self, league: str, et_date: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM scoreboard_backfill_days WHERE league=? AND et_date=?",
            (league, et_date),
        ).fetchone()
        return row is not None

    def scoreboard_days_captured(self, league: str, *, before: str) -> int:
        """Completed ET days strictly before ``before`` (``YYYYMMDD``)."""
        row = self.conn.execute(
            "SELECT COUNT(*) FROM scoreboard_backfill_days WHERE league=? AND et_date<?",
            (league, before),
        ).fetchone()
        return int(row[0]) if row else 0

    def scoreboard_last_captured_day(self, league: str) -> Optional[str]:
        """Newest recorded ET day for ``league``, or ``None`` if nothing is captured.

        ``scoreboard_days_captured`` only counts, and counts never decrease, so
        it cannot say how RECENT a completed sweep's coverage is. The newest
        recorded day can: a sweep whose last captured day is weeks old has left
        every day since unwalked, which is exactly where any new-season finals
        would appear.
        """
        row = self.conn.execute(
            "SELECT MAX(et_date) FROM scoreboard_backfill_days WHERE league=?",
            (league,),
        ).fetchone()
        return row[0] if row and row[0] else None

    def scoreboard_finals_captured(self, league: str) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(finals), 0) FROM scoreboard_backfill_days WHERE league=?",
            (league,),
        ).fetchone()
        return int(row[0]) if row else 0

    # -- games -------------------------------------------------------------
    def upsert_game(self, game: Game, box: Optional[Any] = None) -> None:
        """Insert or refresh one fixture. ``box`` is an optional parsed box.

        ``box`` is keyword-optional and defaults to ``None`` so every existing
        caller keeps working; the column's ``COALESCE`` keeps a box already
        captured, so a later scoreboard sweep that knows nothing about boxes
        cannot erase one.
        """
        actual = game.actual
        box_json = None if box is None else json.dumps(_box_payload(box))
        self.conn.execute(
            """
            INSERT INTO games (game_id, league, season, home_team_id, away_team_id,
                home_name, away_name, scheduled_utc, status, neutral_site, venue,
                home_score, away_score, overtime_periods, periods_json, box_json,
                updated_utc)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(game_id) DO UPDATE SET
                league=excluded.league,
                season=excluded.season,
                home_team_id=excluded.home_team_id,
                away_team_id=excluded.away_team_id,
                home_name=excluded.home_name,
                away_name=excluded.away_name,
                scheduled_utc=excluded.scheduled_utc,
                status=excluded.status,
                neutral_site=excluded.neutral_site,
                venue=excluded.venue,
                home_score=COALESCE(excluded.home_score, games.home_score),
                away_score=COALESCE(excluded.away_score, games.away_score),
                overtime_periods=excluded.overtime_periods,
                periods_json=excluded.periods_json,
                box_json=COALESCE(excluded.box_json, games.box_json),
                updated_utc=excluded.updated_utc
            """,
            (
                game.game_id,
                game.league,
                game.season,
                game.home_team_id,
                game.away_team_id,
                game.home_name,
                game.away_name,
                to_utc_z(game.scheduled_utc),
                game.status.value,
                int(game.neutral_site),
                game.venue,
                actual.home_score if actual else None,
                actual.away_score if actual else None,
                actual.overtime_periods if actual else 0,
                json.dumps(list(actual.periods)) if actual else "[]",
                box_json,
                now_utc(),
            ),
        )
        self.conn.commit()

    def save_detail(
        self, game_id: str, payload: Any, *, captured_utc: Optional[str] = None
    ) -> str:
        """Persist one summary payload verbatim, keyed by its own hash.

        Content-addressed, so a re-fetch of an unchanged summary costs nothing and
        a payload that changes (a goal, a card, a price move) is kept beside the
        old one instead of overwriting it. Returns the hash.
        """
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()
        self.conn.execute(
            """
            INSERT OR IGNORE INTO game_details
                (game_id, captured_utc, payload_sha256, payload_json)
            VALUES (?, ?, ?, ?)
            """,
            (str(game_id), captured_utc or now_utc(), digest, blob),
        )
        self.conn.commit()
        return digest

    def details_for_game(self, game_id: str) -> List[Dict[str, Any]]:
        """Every stored payload for one fixture, oldest first."""
        rows = self.conn.execute(
            "SELECT captured_utc, payload_sha256, payload_json FROM game_details"
            " WHERE game_id=? ORDER BY captured_utc",
            (str(game_id),),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
            except (TypeError, ValueError):
                continue
            out.append(
                {
                    "captured_utc": row["captured_utc"],
                    "payload_sha256": row["payload_sha256"],
                    "payload": payload,
                }
            )
        return out

    def box_for_game(self, game_id: str) -> Optional[Dict[str, Any]]:
        """The stored box payload for one fixture, or ``None`` if uncaptured."""
        row = self.conn.execute(
            "SELECT box_json FROM games WHERE game_id=?", (game_id,)
        ).fetchone()
        if not row or not row["box_json"]:
            return None
        try:
            payload = json.loads(row["box_json"])
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return None
        return payload if isinstance(payload, dict) else None

    def box_coverage(self, league: Optional[str] = None) -> Dict[str, int]:
        """How many FINAL fixtures carry a box, and how many do not.

        Deliberately reports both numbers: a backfill that has not run yet and a
        backfill that ran and found nothing both leave boxes at zero, and only
        the denominator tells those apart.
        """
        clause = "WHERE status='final'" + (" AND league=?" if league else "")
        params = (league,) if league else ()
        row = self.conn.execute(
            f"""
            SELECT COUNT(*) AS finals,
                   SUM(CASE WHEN box_json IS NOT NULL THEN 1 ELSE 0 END) AS boxed
            FROM games {clause}
            """,
            params,
        ).fetchone()
        finals = int(row["finals"] or 0)
        boxed = int(row["boxed"] or 0)
        return {"finals": finals, "boxed": boxed, "unboxed": finals - boxed}

    def get_game(self, game_id: str) -> Optional[Game]:
        row = self.conn.execute("SELECT * FROM games WHERE game_id=?", (game_id,)).fetchone()
        return _game_from_row(row) if row else None

    def games_for_league(self, league: str, day: Optional[str] = None) -> List[Game]:
        """Games whose SLATE day matches ``day`` (or all games for the league).

        The slate day is :meth:`League.schedule_day` — ET game day for the US
        sports, SAST for soccer. A 02:00 SAST tip is the *previous* ET evening,
        so it belongs to the ET day its card was frozen on, not to the SAST
        date it happens to fall on. An unknown league keeps the SAST calendar so
        a new lane never silently loses every fixture.
        """
        rows = self.conn.execute(
            "SELECT * FROM games WHERE league=? ORDER BY scheduled_utc", (league,)
        ).fetchall()
        games = [_game_from_row(row) for row in rows]
        if day is None:
            return games
        from .models import LEAGUES, sast_day

        known = LEAGUES.get(league)
        schedule_day = known.schedule_day if known is not None else sast_day
        return [game for game in games if schedule_day(game.scheduled_utc) == day]

    def settled_results(self, league: str, as_of_utc: str) -> List[Game]:
        """Finals visible at ``as_of`` under the result-availability delay."""
        cutoff = utc_minus_hours(as_of_utc, RESULT_AVAILABLE_AFTER_HOURS)
        rows = self.conn.execute(
            """
            SELECT * FROM games
            WHERE league=? AND status='final' AND home_score IS NOT NULL
              AND scheduled_utc <= ?
            ORDER BY scheduled_utc
            """,
            (league, cutoff),
        ).fetchall()
        return [_game_from_row(row) for row in rows]

    def team_finals(
        self, league: str, team_id: str, *, before_utc: str, available_utc: str
    ) -> List[Game]:
        """One team's settled finals, under both walk-forward cut-offs.

        ``scheduled_utc < before_utc`` is the strict walk-forward rule (a
        fixture's prior never includes a game at the same instant) and
        ``scheduled_utc <= available_utc`` is the same result-availability
        delay :meth:`settled_results` applies, so a box-feature prior can never
        know a result the ratings fit could not have known at the same instant.
        """
        rows = self.conn.execute(
            """
            SELECT * FROM games
            WHERE league=? AND status='final' AND home_score IS NOT NULL
              AND scheduled_utc <= ? AND scheduled_utc < ?
              AND (home_team_id=? OR away_team_id=?)
            ORDER BY scheduled_utc
            """,
            (league, available_utc, before_utc, team_id, team_id),
        ).fetchall()
        return [_game_from_row(row) for row in rows]

    # -- quotes ------------------------------------------------------------
    def record_quotes(self, quotes: Iterable[BookQuote], league: str) -> int:
        """Persist arriving book quotes. Append-only, idempotent, never partial.

        Idempotence lives on the natural key ``(game_id, book, market, line,
        observed_utc)`` — ``observed_utc`` is the fetch timestamp, so a re-run
        of the same tick cannot duplicate a row. One hole needed closing
        explicitly: SQLite treats NULLs as DISTINCT inside a UNIQUE index, so
        ``INSERT OR IGNORE`` alone does not dedupe NULL-line moneyline rows
        (verified before shipping: two identical calls stored two rows). For
        ``line IS NULL`` quotes an existence check on the same key precedes the
        insert; non-NULL lines keep the plain ``INSERT OR IGNORE``.

        A failure rolls back so the shared connection is never left holding a
        half-written batch, then re-raises: the callers (``runner.py``) convert
        that into a ``CoverageGap`` and keep the tick alive, which is the
        contract — a store write error must never cost the run its lanes.
        """
        written = 0
        try:
            for quote in quotes:
                if quote.line is None:
                    exists = self.conn.execute(
                        """
                        SELECT 1 FROM book_snapshots
                        WHERE game_id=? AND book=? AND market=?
                          AND line IS NULL AND observed_utc=?
                        """,
                        (quote.game_id, quote.book, quote.market, quote.observed_utc),
                    ).fetchone()
                    if exists:
                        continue
                cursor = self.conn.execute(
                    """
                    INSERT OR IGNORE INTO book_snapshots
                        (game_id, league, market, line, book, provider, prices_json,
                         observed_utc, pre_match, main_line, provenance, payload_sha256)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        quote.game_id,
                        league,
                        quote.market,
                        quote.line,
                        quote.book,
                        quote.provider,
                        json.dumps({k: v for k, v in sorted(quote.side_prices.items())}),
                        quote.observed_utc,
                        int(quote.pre_match),
                        int(quote.main_line),
                        quote.provenance,
                        quote.payload_sha256,
                    ),
                )
                written += cursor.rowcount
            self.conn.commit()
            return written
        except Exception:
            self.conn.rollback()
            raise

    def quote_close_coverage(
        self,
        close_window_minutes: float = 0.0,
        league: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Per (league, book): fixtures with a quote, fixtures with a usable close.

        READ ONLY. "Usable close" is the READ-TIME definition and never a
        column: a fixture has one iff that book published at least one
        ``pre_match`` snapshot with >= 2 finite prices > 1.0 (the same
        usability rule :meth:`pre_tip_side_prices` applies), observed STRICTLY
        BEFORE the fixture's kick-off minus ``close_window_minutes``. A
        snapshot observed exactly AT the bound is excluded — "strictly before"
        is the contract, and a post-tip fetch can never become a close no
        matter how the fixture's history looks.

        A fixture with no ``games`` row has no kick-off to bound against and
        CANNOT be judged: it is reported separately as ``unjudged`` rather than
        silently counted as covered or uncovered.

        ``fixtures_without_pre_match`` / ``fixtures_all_post_kickoff`` /
        ``fixtures_unusable_prices`` exist because "zero closes" is not a
        diagnosis: a lane can hold hundreds of snapshots and still close nothing
        for any of three different reasons, and the repair differs for each. The
        three counters plus ``fixtures_with_usable_close`` and
        ``fixtures_unjudged`` partition ``fixtures_with_quote`` exactly once per
        fixture, so a zero in the close column always names its own cause. Zero coverage is a real
        answer here: an empty warehouse returns no rows at all, and the caller
        (``scripts/price_coverage.py``) prints explicit zeros for every lane it
        was asked about.
        """
        rows = self.conn.execute(
            """
            SELECT bs.league AS league, bs.book AS book, bs.game_id AS game_id,
                   bs.pre_match AS pre_match, bs.observed_utc AS observed_utc,
                   bs.prices_json AS prices_json, g.scheduled_utc AS scheduled_utc
            FROM book_snapshots bs
            LEFT JOIN games g
              ON g.game_id = bs.game_id AND g.league = bs.league
            {where}
            ORDER BY bs.league, bs.book, bs.game_id, bs.observed_utc
            """.format(
                where="WHERE bs.league = ?" if league is not None else ""
            ),
            (league,) if league is not None else (),
        ).fetchall()
        from .models import parse_utc

        window = timedelta(minutes=float(close_window_minutes))
        per_book: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for row in rows:
            slot = per_book.setdefault(
                (row["league"], row["book"]),
                {
                    "league": row["league"],
                    "book": row["book"],
                    "fixtures_with_quote": set(),
                    "fixtures_with_usable_close": set(),
                    "fixtures_unjudged": set(),
                    "snapshots": 0,
                    # Per-fixture reason flags, so the close column always says
                    # why it is zero. Populated only for fixtures with a games
                    # row (an unjudged fixture has no kick-off to reason about).
                    "seen_pre_match": set(),
                    "seen_before_bound": set(),
                    "pre_match_snapshots": 0,
                },
            )
            slot["snapshots"] += 1
            slot["fixtures_with_quote"].add(row["game_id"])
            if not row["scheduled_utc"]:
                slot["fixtures_unjudged"].add(row["game_id"])
                continue
            if not row["pre_match"]:
                continue
            slot["pre_match_snapshots"] += 1
            slot["seen_pre_match"].add(row["game_id"])
            bound = parse_utc(row["scheduled_utc"]) - window
            if parse_utc(row["observed_utc"]) >= bound:
                continue
            slot["seen_before_bound"].add(row["game_id"])
            try:
                prices = json.loads(row["prices_json"] or "{}")
            except (TypeError, ValueError):
                continue
            usable = [
                value
                for value in prices.values()
                if isinstance(value, (int, float)) and math.isfinite(value) and value > 1.0
            ]
            if len(usable) >= 2:
                slot["fixtures_with_usable_close"].add(row["game_id"])
        out = []
        for (lg, book), slot in sorted(per_book.items()):
            judged = len(slot["fixtures_with_quote"] - slot["fixtures_unjudged"])
            closed = slot["fixtures_with_usable_close"]
            # Each judged fixture lands in exactly one bucket: closed, never
            # flagged pre-match, pre-match but never before the bound, or
            # before the bound with prices the usability rule rejects.
            no_pre_match = judged - len(slot["seen_pre_match"])
            post_kickoff = len(slot["seen_pre_match"] - slot["seen_before_bound"])
            unusable = len(slot["seen_before_bound"] - closed)
            out.append(
                {
                    "league": lg,
                    "book": book,
                    "fixtures_with_quote": len(slot["fixtures_with_quote"]),
                    "fixtures_with_usable_close": len(closed),
                    "fixtures_unjudged": len(slot["fixtures_unjudged"]),
                    "snapshots": slot["snapshots"],
                    "pre_match_snapshots": slot["pre_match_snapshots"],
                    "fixtures_without_pre_match": no_pre_match,
                    "fixtures_all_post_kickoff": post_kickoff,
                    "fixtures_unusable_prices": max(unusable, 0),
                }
            )
        return out

    def book_snapshot_census(self, league: Optional[str] = None) -> List[Dict[str, Any]]:
        """Row counts for the pre-tip quote store, per league. READ ONLY.

        This exists to answer one question the receipts cannot: *why* only a
        fraction of a segment's settled fixtures carry a paired book
        probability. ``n_book_games`` is reported against the whole segment,
        which includes history from before the store held quotes at all, so the
        ratio says nothing on its own — it needs a denominator showing how much
        history the store actually spans. ``first_seen`` is that denominator's
        anchor: a young store explains a low ratio, a store that spans the same
        games without pairing them does not.

        ``post_tip`` counts pre_match snapshots observed at or after the
        fixture's own kickoff, which the frozen pre-tip rule
        (``pre_tip_side_prices``) rejects. Expect zero, and do not read zero as
        exoneration: both writers refuse to set ``pre_match`` unless the
        observation precedes the tip, so the only way this can go non-zero is a
        fixture whose scheduled time moved earlier after we quoted it. It is a
        reschedule tripwire, not a measure of contamination, and its zero across
        6,509 snapshots says nothing about whether stale prices could ever have
        reached a settled pair. A fixture with no ``games`` row cannot be judged
        and is not counted, which
        is why the join is LEFT and the condition is a CASE rather than a WHERE.

        Deliberately NOT a verdict: no thresholds, no pass/fail wording, and it
        never raises into the caller's path. Instrumentation that can fail a run
        is worse than none.
        """
        sql = """
            SELECT b.league AS league,
                   COUNT(DISTINCT b.game_id) AS games_with_quotes,
                   MIN(b.observed_utc) AS first_seen,
                   MAX(b.observed_utc) AS last_seen,
                   COUNT(*) AS snapshots,
                   SUM(
                       CASE WHEN g.scheduled_utc IS NOT NULL
                                 AND b.observed_utc >= g.scheduled_utc
                            THEN 1 ELSE 0 END
                   ) AS post_tip
            FROM book_snapshots b
            LEFT JOIN games g
              ON g.game_id = b.game_id AND g.league = b.league
            WHERE b.pre_match = 1
        """
        params: Tuple[Any, ...] = ()
        if league is not None:
            sql += " AND b.league = ?"
            params = (league,)
        sql += " GROUP BY b.league ORDER BY b.league"
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def quotes_for_game(self, game_id: str) -> List[BookQuote]:
        rows = self.conn.execute(
            "SELECT * FROM book_snapshots WHERE game_id=? ORDER BY observed_utc",
            (game_id,),
        ).fetchall()
        return [_quote_from_row(row) for row in rows]

    def pre_tip_side_prices(
        self, league: str
    ) -> Dict[Tuple[str, str, Optional[float]], Dict[str, float]]:
        """``(game_id, market, line) -> side_prices`` from one pre-tip snapshot.

        ONE bulk query per league: the calibration book walks every settled
        forecast the league ever emitted, so a per-row quote lookup would be
        thousands of round trips. The newest snapshot observed BEFORE the
        fixture tipped wins, ties resolving to the alphabetically first book, so
        the devigged probability attached to a history row is deterministic.
        Prices at or below 1.0 are dropped: a missing side is missing evidence,
        not a 0% chance.

        ``observed_utc < scheduled_utc`` repeats a bound the writers already
        apply. Both quote writers set ``pre_match`` only when the observation
        precedes the tip — ``parse_scoreboard`` and ``parse_pickcenter`` each
        test ``parse_utc(observed_utc) < parse_utc(game.scheduled_utc)`` — and
        ``record_quotes`` stores that flag verbatim. A stored ``pre_match = 1``
        row was therefore pre-tip when it was written, and this clause can only
        bite when ``games.scheduled_utc`` has MOVED EARLIER than the observation
        since: a reschedule, not a stale provider payload. Treat it as defence
        in depth against a future writer that forgets the bound, not as a repair
        of a defect that was ever observed.

        The nba moneyline segment read 0.3201 at n = 5 and 0.2620 at n = 15.
        That is one statistic recomputed over ten more games, not a benchmark
        drifting under a fixed dataset — a 5-game mean of book Brier scores
        carries a standard error near 0.07, so the earlier figure was never
        stable enough to explain anything.

        A fixture with no ``games`` row keeps the old "newest pre-tip snapshot"
        behaviour: with no tip time there is nothing to bound, and dropping the
        row outright would hide real evidence rather than protect it.
        """
        rows = self.conn.execute(
            """
            SELECT bs.game_id AS game_id, bs.market AS market, bs.line AS line,
                   bs.book AS book, bs.prices_json AS prices_json
            FROM book_snapshots bs
            JOIN (
                SELECT pre.game_id AS game_id, pre.market AS market,
                       pre.line AS line, MAX(pre.observed_utc) AS observed_utc
                FROM book_snapshots pre
                LEFT JOIN games tip
                  ON tip.game_id = pre.game_id AND tip.league = pre.league
                WHERE pre.league = ? AND pre.pre_match = 1
                  AND (tip.scheduled_utc IS NULL OR pre.observed_utc < tip.scheduled_utc)
                GROUP BY pre.game_id, pre.market, pre.line
            ) latest
              ON latest.game_id = bs.game_id AND latest.market = bs.market
             AND latest.line IS bs.line AND latest.observed_utc = bs.observed_utc
            WHERE bs.league = ? AND bs.pre_match = 1
            ORDER BY bs.game_id, bs.market, bs.line, bs.book
            """,
            (league, league),
        ).fetchall()
        out: Dict[Tuple[str, str, Optional[float]], Dict[str, float]] = {}
        for row in rows:
            key = (row["game_id"], row["market"], row["line"])
            if key in out:
                continue  # first book wins
            prices: Dict[str, float] = {}
            try:
                payload = json.loads(row["prices_json"] or "{}")
            except (TypeError, ValueError):  # pragma: no cover - defensive
                continue
            for side, raw in payload.items():
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(value) and value > 1.0:
                    prices[str(side)] = value
            if len(prices) >= 2:
                out[key] = prices
        return out

    def opening_pre_tip_side_prices(
        self, league: str
    ) -> Dict[Tuple[str, str, Optional[float]], Dict[str, float]]:
        """``(game_id, market, line) -> side_prices`` from the OPENING snapshot.

        The mirror of :meth:`pre_tip_side_prices`: that one takes the newest
        pre-tip observation (the close), this takes the oldest (the open). Both
        carry the same tip bound, so a snapshot fetched after the game started
        can never become an "opening" line by being the earliest row in the
        table — the bound is the fixture's own tip time, not the row's age.

        Why this exists at all: the only question the book comparison answers
        with a close is "can the model beat a price it was allowed to see?".
        The honest question is "was the model's edge available at the price the
        market opened at, before it moved?" — a model that only beats the close
        may simply have been fitted on information the close already contains.
        Scoring both is the difference between measuring skill and measuring
        hindsight.

        A fixture whose earliest pre-tip snapshot IS its latest one has one
        snapshot and no measurable movement; it appears in both readers with
        identical prices, which is the true statement (open == close), not a
        gap to be papered over.
        """
        rows = self.conn.execute(
            """
            SELECT bs.game_id AS game_id, bs.market AS market, bs.line AS line,
                   bs.book AS book, bs.prices_json AS prices_json
            FROM book_snapshots bs
            JOIN (
                SELECT pre.game_id AS game_id, pre.market AS market,
                       pre.line AS line, MIN(pre.observed_utc) AS observed_utc
                FROM book_snapshots pre
                LEFT JOIN games tip
                  ON tip.game_id = pre.game_id AND tip.league = pre.league
                WHERE pre.league = ? AND pre.pre_match = 1
                  AND (tip.scheduled_utc IS NULL OR pre.observed_utc < tip.scheduled_utc)
                GROUP BY pre.game_id, pre.market, pre.line
            ) earliest
              ON earliest.game_id = bs.game_id AND earliest.market = bs.market
             AND earliest.line IS bs.line AND earliest.observed_utc = bs.observed_utc
            WHERE bs.league = ? AND bs.pre_match = 1
            ORDER BY bs.game_id, bs.market, bs.line, bs.book
            """,
            (league, league),
        ).fetchall()
        out: Dict[Tuple[str, str, Optional[float]], Dict[str, float]] = {}
        for row in rows:
            key = (row["game_id"], row["market"], row["line"])
            if key in out:
                continue  # first book wins, matching the closing reader
            prices: Dict[str, float] = {}
            try:
                payload = json.loads(row["prices_json"] or "{}")
            except (TypeError, ValueError):  # pragma: no cover - defensive
                continue
            for side, raw in payload.items():
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(value) and value > 1.0:
                    prices[str(side)] = value
            if len(prices) >= 2:
                out[key] = prices
        return out

    def latest_pre_tip_main_lines(self, league: str) -> Dict[str, Dict[str, float]]:
        """``game_id -> {"spread": line, "total": line}`` from the newest pre-tip
        main-line snapshot per (game, market).

        ONE bulk query per league: ``_results`` runs on thousands of settled
        games, so this must never become a per-game quote query. Ties on
        ``observed_utc`` resolve to the alphabetically first book, which is
        deterministic.
        """
        rows = self.conn.execute(
            """
            SELECT bs.game_id AS game_id, bs.market AS market, bs.line AS line, bs.book AS book
            FROM book_snapshots bs
            JOIN (
                SELECT game_id, market, MAX(observed_utc) AS observed_utc
                FROM book_snapshots
                WHERE league = ? AND main_line = 1 AND pre_match = 1
                  AND market IN ('spread', 'total') AND line IS NOT NULL
                GROUP BY game_id, market
            ) latest
              ON latest.game_id = bs.game_id AND latest.market = bs.market
             AND latest.observed_utc = bs.observed_utc
            WHERE bs.league = ? AND bs.main_line = 1 AND bs.pre_match = 1
            ORDER BY bs.game_id, bs.market, bs.book
            """,
            (league, league),
        ).fetchall()
        lines: Dict[str, Dict[str, float]] = {}
        for row in rows:  # first book per (game, market) in book-ascending order wins
            slot = lines.setdefault(row["game_id"], {})
            slot.setdefault(row["market"], float(row["line"]))
        return lines

    # -- predictor ---------------------------------------------------------
    def record_predictor(
        self,
        *,
        game_id: str,
        league: str,
        provider: str,
        model: str,
        observed_utc: str,
        prob_home: float,
        expected_home: Optional[float],
        expected_away: Optional[float],
        predicted_margin: Optional[float] = None,
    ) -> None:
        self.conn.execute(
            """
            INSERT OR IGNORE INTO predictor_snapshots
                (game_id, league, provider, model, observed_utc, prob_home,
                 expected_home, expected_away, predicted_margin)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                game_id,
                league,
                provider,
                model,
                observed_utc,
                float(prob_home),
                expected_home,
                expected_away,
                predicted_margin,
            ),
        )
        self.conn.commit()

    # -- forecasts (walk-forward calibration evidence) ---------------------
    def record_forecasts(self, forecasts: Iterable[Any], observed_day: str) -> int:
        """Persist pre-tip model probabilities for later prequential scoring."""
        written = 0
        for forecast in forecasts:
            cursor = self.conn.execute(
                """
                INSERT OR IGNORE INTO forecast_snapshots
                    (forecast_id, game_id, league, market, period, source, selection,
                     line, raw_probability, push_probability, observed_day, created_utc,
                     provenance)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    forecast.forecast_id,
                    forecast.game_id,
                    forecast.league,
                    forecast.market,
                    forecast.period,
                    forecast.source,
                    forecast.selection,
                    forecast.line,
                    float(forecast.raw_probability),
                    float(forecast.push_probability),
                    observed_day,
                    now_utc(),
                    "live",
                ),
            )
            written += cursor.rowcount
        self.conn.commit()
        return written

    def forecast_arrival(
        self, league: str, observed_day: str
    ) -> Optional[Dict[str, Any]]:
        """When this lane's forecasts for one day first arrived, and how many.

        Quotes carry ``observed_utc`` on every row, so a late *price* was already
        auditable from a receipt. A forecast carried no timestamp at all: the
        receipt records the probability and the day, never the moment the
        snapshot was written. ``created_utc`` is stamped once per row and
        ``INSERT OR IGNORE`` never moves it, so this window is first arrival —
        which is what "was the forecast late for the cutoff?" actually asks.
        """
        row = self.conn.execute(
            """
            SELECT COUNT(*), MIN(created_utc), MAX(created_utc)
              FROM forecast_snapshots
             WHERE league = ? AND observed_day = ?
            """,
            (league, observed_day),
        ).fetchone()
        if row is None or not row[0]:
            return None
        return {
            "n": int(row[0]),
            "observed_day": observed_day,
            "earliest_created_utc": row[1],
            "latest_created_utc": row[2],
        }

    def retire_superseded_seed_generations(
        self, league: str, family: str, current_version: str, *, commit: bool = True
    ) -> Dict[str, Any]:
        """Delete the lane's seed rows from superseded engine generations.

        Same-family generations must not coexist: the family IS the calibration
        segment key, so two generations in one segment would calibrate on a
        patchwork neither measured (the f0f1bec defect shape). This retires
        every ``provenance='walk_forward_seed'`` row of the family whose
        ``source_version`` differs from ``current_version`` — including NULL
        (legacy) rows — and reports what it removed. Different FAMILY names
        coexist untouched (the pinned ``test_source_bump_reseeds`` behaviour);
        live rows of any kind are never touched.

        Callers re-seed immediately after, so the lane never loses its
        evidence: the retirement is one step of an explicit, recorded
        migration, not a standalone delete.

        ``commit=False`` leaves the DELETE inside the caller's open transaction
        so it can land in the SAME commit as the re-seed that replaces it. That
        is the only ordering that cannot lose evidence: a caller that retires
        with its own commit and then dies before re-seeding leaves a lane with
        zero seed rows, which recalibrates to nothing and loosens the gates.
        A caller that cannot replace the rows must roll back instead.
        """
        cursor = self.conn.execute(
            """
            DELETE FROM forecast_snapshots
            WHERE league = ? AND source = ? AND provenance = 'walk_forward_seed'
              AND (source_version IS NULL OR source_version != ?)
            """,
            (league, family, current_version),
        )
        removed = max(cursor.rowcount, 0)
        if commit:
            self.conn.commit()
        versions = [
            row["v"]
            for row in self.conn.execute(
                "SELECT DISTINCT source_version AS v FROM forecast_snapshots"
                " WHERE league=? AND source=? AND provenance='walk_forward_seed'",
                (league, family),
            ).fetchall()
        ]
        return {"retired": removed, "surviving_versions": sorted(v or "(legacy)" for v in versions)}

    def restore_forecasts(
        self, rows: Iterable[Dict[str, Any]], *, provenance: str = "live",
        commit: bool = True,
    ) -> int:
        """Re-insert frozen pre-tip forecasts from committed receipts.

        ``forecast_snapshots`` lives only in the gitignored SQLite cache, so one
        cache eviction reset every lane's walk-forward history to zero. The
        receipts in ``localdata/`` are the durable copy: they are write-once and
        carry the frozen probability and day. The id is *recomputed* by the
        caller (:func:`bullion.models.forecast_id_for`) rather than copied,
        because a receipt's id was frozen after a book was attached and the
        warehouse records the forecast before; copying it inserted a second row
        for an observation the cache already held. ``INSERT OR IGNORE`` keeps
        this idempotent next to live recording. ``provenance`` is ``'live'``
        for receipt restores; the walk-forward seeder passes
        ``'walk_forward_seed'`` so replayed history stays auditable. An
        optional ``source_version`` key stamps the engine generation on seeder
        rows; receipt restores pass no key and keep NULL (they are not
        generated by any engine generation).

        ``commit=False`` leaves the inserts in the caller's open transaction —
        the seeder uses it so the retirement of the previous engine generation
        and the rows that replace it land in one commit (see
        :meth:`retire_superseded_seed_generations`).
        """
        restored = 0
        for row in rows:
            cursor = self.conn.execute(
                """
                INSERT OR IGNORE INTO forecast_snapshots
                    (forecast_id, game_id, league, market, period, source, selection,
                     line, raw_probability, push_probability, observed_day, created_utc,
                     provenance, source_version)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    row["forecast_id"],
                    row["game_id"],
                    row["league"],
                    row["market"],
                    row["period"],
                    row["source"],
                    row["selection"],
                    row.get("line"),
                    float(row["raw_probability"]),
                    float(row.get("push_probability") or 0.0),
                    row["observed_day"],
                    row["created_utc"],
                    provenance,
                    row.get("source_version"),
                ),
            )
            restored += cursor.rowcount
        if commit:
            self.conn.commit()
        return restored

    def calibration_observations(
        self, league: str, as_of_utc: str
    ) -> List[Dict[str, Any]]:
        """Settled forecast rows visible at ``as_of`` (result delay respected).

        The provenance filter is driven by the two constants at the top of this
        file (see the calibration-population paragraph there):
        ``CALIBRATION_INCLUDES_SEEDED_ROWS = True`` returns live and
        ``walk_forward_seed`` rows alike — the round-3 pre-registered trial was
        inconclusive and failed closed to the status quo. The
        ``CALIBRATION_SEEDED_ROWS_FADE_FROM`` date and the exclusion it gated
        are inert under ``True`` but still function: a future pre-registered
        experiment that sets ``False`` excludes seeded rows from its fade date
        onward, and days before the fade date keep the historical behaviour so
        committed receipts replay byte-for-byte.

        Every freeze writes a sidecar next to its receipt
        (``auto_tickets_<day>_calibration.json``) recording this population —
        total rows read, rows by provenance / source / (market, period) and the
        sha256 of the sorted ``(forecast_id, outcome)`` pairs the per-segment
        fits actually consumed — so a backfill can never again change gate
        behaviour without a record (round-3 governance fix).
        """
        cutoff = utc_minus_hours(as_of_utc, RESULT_AVAILABLE_AFTER_HOURS)
        include_seeded = CALIBRATION_INCLUDES_SEEDED_ROWS or str(
            as_of_utc)[:10] < CALIBRATION_SEEDED_ROWS_FADE_FROM
        provenance_filter = "" if include_seeded else (
            " AND (f.provenance IS NULL OR f.provenance = 'live')"
        )
        rows = self.conn.execute(
            f"""
            SELECT f.*, g.scheduled_utc, g.home_score, g.away_score, g.status,
                   g.overtime_periods, g.periods_json
            FROM forecast_snapshots f JOIN games g ON g.game_id = f.game_id
            WHERE f.league = ? AND g.status = 'final' AND g.home_score IS NOT NULL
              AND g.scheduled_utc <= ?{provenance_filter}
            """,
            (league, cutoff),
        ).fetchall()
        return [dict(row) for row in rows]

    def counts(self) -> Dict[str, int]:
        return {
            table: int(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in (
                "games",
                "book_snapshots",
                "predictor_snapshots",
                "forecast_snapshots",
            )
        }


def _box_payload(box: Any) -> Dict[str, Any]:
    """JSON-safe form of a parsed :class:`~bullion.espn.GameBox`.

    Kept here rather than importing the dataclass so the store stays free of a
    parser dependency in the other direction (``espn`` imports the store's
    types, not the reverse).
    """
    return {
        "game_id": getattr(box, "game_id", ""),
        "possessions": getattr(box, "possessions", None),
        "home_offensive_rating": getattr(box, "home_offensive_rating", None),
        "away_offensive_rating": getattr(box, "away_offensive_rating", None),
        "missing": list(getattr(box, "missing", ()) or ()),
        "home": {
            "team_id": getattr(getattr(box, "home", None), "team_id", ""),
            "stats": dict(getattr(getattr(box, "home", None), "stats", {}) or {}),
        },
        "away": {
            "team_id": getattr(getattr(box, "away", None), "team_id", ""),
            "stats": dict(getattr(getattr(box, "away", None), "stats", {}) or {}),
        },
    }


def _game_from_row(row: sqlite3.Row) -> Game:
    actual = None
    if row["home_score"] is not None and row["away_score"] is not None:
        periods = tuple(tuple(pair) for pair in json.loads(row["periods_json"] or "[]"))
        actual = ActualResult(
            home_score=float(row["home_score"]),
            away_score=float(row["away_score"]),
            periods=periods,
            overtime_periods=int(row["overtime_periods"]),
        )
    return Game(
        game_id=row["game_id"],
        league=row["league"],
        season=row["season"],
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        home_name=row["home_name"],
        away_name=row["away_name"],
        scheduled_utc=row["scheduled_utc"],
        status=Status(row["status"]),
        neutral_site=bool(row["neutral_site"]),
        venue=row["venue"],
        actual=actual,
    )


def _quote_from_row(row: sqlite3.Row) -> BookQuote:
    return BookQuote(
        game_id=row["game_id"],
        book=row["book"],
        market=row["market"],
        observed_utc=row["observed_utc"],
        side_prices={k: float(v) for k, v in json.loads(row["prices_json"]).items()},
        line=row["line"],
        provider=row["provider"],
        pre_match=bool(row["pre_match"]),
        main_line=bool(row["main_line"]),
        provenance=row["provenance"],
        payload_sha256=row["payload_sha256"],
    )
