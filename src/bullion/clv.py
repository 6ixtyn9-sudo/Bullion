"""Closing-line value on our own settled picks — a reader, not a capture path.

Why this module is small: the prices are already being captured. Every lane run
calls ``Store.record_quotes`` (``runner.py:787`` on the scoreboard, and the
``pickcenter`` fallback at ``runner.py:638``), so ``book_snapshots`` accumulates
one timestamped, ``pre_match``-flagged row per fixture per tick, and nothing
prunes it. What was missing was not evidence — it was the join between that
evidence and the picks we actually froze.

Nothing here defines a new notion of "the close". ``tickets.latest_quotes`` is
the authority the live path already uses to reduce a fixture's snapshots to one
price per ``(book, market)``; this module applies that same reduction to the
snapshots that predate the tip, and reads the open as the *first* such
snapshot. Frozen price comes from the receipt (``price_evidence``), never from
the warehouse: a re-fetch must not be able to rewrite what we claim we took.

Definitions, fixed here so the n>=30 read means one thing:

``frozen``  ``price_evidence.selected_decimal_price`` on the settled leg.
``open``    earliest ``pre_match`` snapshot strictly before the tip that quotes
            the selection at ``leg.line`` (same book preferred).
``close``   ``latest_quotes`` over those same pre-tip snapshots — the newest
            quote we hold from before the tip (same book preferred).
``clv``     ``frozen / close - 1`` — positive means we took a better number
            than the market was holding when the window shut.
``late``    ``frozen / open - 1``, the raw sign. Not direction-corrected: a
            correction here would be a convention smuggled into a measurement.

Coverage is counted, not inferred. Every leg lands in exactly one of
``no_frozen`` / ``no_game`` / ``no_market`` / ``no_line`` / ``no_close_price``
or ``with_close``, and the lane summary prints those counts beside the medians.
That is deliberate: a zero can mean "no cover yet" or "the join is broken", and
the two are indistinguishable unless the reader says which one it is. (A
proposed version of this reader shipped the counters to a variable and never
printed them; it reported zero closes forever and looked healthy.)

There is no peeking rule inside the code. ``gate_met`` is reported per lane at
``CLOSE_GATE_N`` legs; quoting a verdict before that is a decision about the
number, not something a reader should enforce by hiding it.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .models import BookQuote, parse_utc
from .store import Store
from .tickets import latest_quotes

#: Legs with a real pre-tip close before a lane's medians are worth quoting.
CLOSE_GATE_N = 30

#: Receipt market strings, as frozen. ``BookQuote.market`` uses the same three.
#: Markets a receipt may carry and CLV may score. Extended with the markets the
#: grader can settle, so a captured price is not silently unscorable later.
RECEIPT_MARKETS = (
    "moneyline",
    "spread",
    "total",
    "btts",
    "double_chance",
    "draw_no_bet",
    "odd_even",
    "correct_score",
    "team_total",
    "asian_handicap",
)

#: ESPN spells it ``pointSpread``; the store stores receipt vocabulary.
_MARKET_ALIASES = {"pointspread": "spread"}


def normalise_market(value: Any) -> str:
    """Receipt/store market vocabulary from either spelling."""
    text = str(value or "").strip()
    return _MARKET_ALIASES.get(text.lower(), text.lower())


def _line_matches(quote_line: Optional[float], leg_line: Optional[float]) -> Optional[str]:
    """How a snapshot's line relates to the frozen leg's line.

    ``exact`` is the expected case (both are home-oriented handicaps or totals).
    ``flipped`` is returned when the snapshot matches the mirrored handicap,
    which would mean the two sides of the warehouse disagree about orientation
    — surfaced rather than silently matched, so the first real run can tell us
    which convention the frozen legs actually use.
    """
    if leg_line is None:
        return "none" if quote_line is None else "extra"
    if quote_line is None:
        return None
    if abs(float(quote_line) - float(leg_line)) < 1e-9:
        return "exact"
    if abs(float(quote_line) + float(leg_line)) < 1e-9:
        return "flipped"
    return None


def _price(quote: BookQuote, selection: str) -> Optional[float]:
    price = quote.price_for(selection)
    return None if price is None else float(price)


def _reduce(
    quotes: Sequence[BookQuote], leg_line: Optional[float]
) -> Tuple[List[BookQuote], Dict[str, int]]:
    """Pre-tip snapshots of one market, reduced to the leg's line."""
    counts = {"exact": 0, "flipped": 0, "extra": 0, "none": 0, "dropped": 0}
    kept: List[BookQuote] = []
    for quote in quotes:
        verdict = _line_matches(quote.line, leg_line)
        if verdict is None:
            counts["dropped"] += 1
            continue
        counts[verdict] += 1
        kept.append(quote)
    return kept, counts


def _prefer_book(
    candidates: Iterable[BookQuote], selection: str, book: Optional[str]
) -> Optional[BookQuote]:
    """Same-book quote first; otherwise the first priced quote in input order."""
    priced = [q for q in candidates if _price(q, selection) is not None]
    if book:
        same = [q for q in priced if q.book == book]
        if same:
            return same[0]
    return priced[0] if priced else None


@dataclass
class LegCLV:
    """One settled leg's price history. Every ``None`` has a reason beside it."""

    league: str
    game_id: str
    market: str
    selection: str
    line: Optional[float]
    book: Optional[str]
    tip_utc: Optional[str]
    frozen: Optional[float] = None
    open_price: Optional[float] = None
    open_utc: Optional[str] = None
    close_price: Optional[float] = None
    close_utc: Optional[str] = None
    close_minutes_before_tip: Optional[float] = None
    frozen_utc: Optional[str] = None
    snapshots: int = 0
    line_verdict: Optional[str] = None
    book_matched: Optional[bool] = None
    status: str = "no_close_price"  # or with_close | no_frozen | no_game | ...

    #: Derived on demand so a leg with no close simply has no CLV.
    @property
    def clv(self) -> Optional[float]:
        if self.frozen is None or not self.close_price:
            return None
        return self.frozen / self.close_price - 1.0

    @property
    def late(self) -> Optional[float]:
        if self.frozen is None or not self.open_price:
            return None
        return self.frozen / self.open_price - 1.0

    @property
    def observable(self) -> Optional[bool]:
        """True when a quote exists strictly between the freeze and the tip.

        ``None`` when the freeze time is unknown, which is the honest answer for
        rows captured before ``frozen_utc`` was carried: those cannot be sorted
        into the two populations, and pretending otherwise is how 86 legs with
        no in-window observation become 86 observed zeros.
        """
        if self.frozen_utc is None or self.close_utc is None:
            return None
        return str(self.close_utc) > str(self.frozen_utc)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "league": self.league,
            "game_id": self.game_id,
            "market": self.market,
            "selection": self.selection,
            "line": self.line,
            "book": self.book,
            "tip_utc": self.tip_utc,
            "frozen": self.frozen,
            "open_price": self.open_price,
            "open_utc": self.open_utc,
            "close_price": self.close_price,
            "close_utc": self.close_utc,
            "close_minutes_before_tip": self.close_minutes_before_tip,
            "frozen_utc": self.frozen_utc,
            "observable": self.observable,
            "snapshots": self.snapshots,
            "line_verdict": self.line_verdict,
            "book_matched": self.book_matched,
            "clv": None if self.clv is None else round(self.clv, 6),
            "late": None if self.late is None else round(self.late, 6),
            "status": self.status,
        }


def legs_from_receipts(localdata: Path, lanes: Iterable[str]) -> List[Dict[str, Any]]:
    """Settled legs off the performance files: the population CLV is read on.

    Only ``win``/``loss`` positions qualify: an unsettled leg has no outcome,
    and CLV is a statement about the picks we made and graded.
    """
    legs: List[Dict[str, Any]] = []
    for lane in lanes:
        path = Path(localdata) / lane / "auto_tickets_performance.json"
        if not path.exists():
            continue
        try:
            perf = json.loads(path.read_text())
        except ValueError:
            continue
        for day in perf.get("history") or []:
            for position in day.get("positions") or []:
                if position.get("grade_status") not in ("win", "loss"):
                    continue
                for leg in position.get("legs") or []:
                    evidence = leg.get("price_evidence") or {}
                    legs.append(
                        {
                            "league": leg.get("league") or lane,
                            "game_id": str(leg.get("game_id") or ""),
                            "market": normalise_market(leg.get("market")),
                            "selection": str(leg.get("selection") or ""),
                            "line": leg.get("line"),
                            "book": evidence.get("book") or leg.get("book"),
                            "frozen": evidence.get("selected_decimal_price"),
                            # The instant the price was frozen. Without it a reader
                            # cannot tell a leg that had no observation after the
                            # freeze from one that had a quiet one, and a sigma
                            # computed over the two populations together is a
                            # number nobody can reproduce.
                            "frozen_utc": evidence.get("observed_utc"),
                            "tip_utc": leg.get("scheduled_utc"),
                        }
                    )
    return legs


def leg_clv(leg: Dict[str, Any], quotes: Sequence[BookQuote]) -> LegCLV:
    """Attach open/close to one leg. Never raises on thin evidence."""
    row = LegCLV(
        league=str(leg.get("league") or ""),
        game_id=str(leg.get("game_id") or ""),
        market=normalise_market(leg.get("market")),
        selection=str(leg.get("selection") or ""),
        line=leg.get("line"),
        book=leg.get("book"),
        tip_utc=leg.get("tip_utc"),
        frozen=None if leg.get("frozen") is None else float(leg["frozen"]),
        # Carried, not dropped. Without this the field exists on the dataclass
        # and never reaches the row, so every committed file says null and the
        # clarification promising otherwise is a false statement about evidence.
        frozen_utc=leg.get("frozen_utc"),
    )
    if row.frozen is None:
        row.status = "no_frozen"
        return row

    pre_tip = [q for q in quotes if q.pre_match and q.market == row.market]
    if row.tip_utc:
        cutoff = parse_utc(row.tip_utc)
        pre_tip = [q for q in pre_tip if parse_utc(q.observed_utc) < cutoff]
    row.snapshots = len(pre_tip)
    if not pre_tip:
        row.status = "no_game" if not quotes else "no_market"
        return row

    reduced, counts = _reduce(pre_tip, row.line)
    if not reduced:
        row.status = "no_line"
        return row
    row.line_verdict = "exact" if counts["exact"] else "flipped"

    ordered = sorted(reduced, key=lambda q: parse_utc(q.observed_utc))
    close_pool = latest_quotes(ordered)
    close = _prefer_book(close_pool, row.selection, row.book)
    open_quote = _prefer_book(ordered, row.selection, row.book)

    if open_quote is not None:
        row.open_price = _price(open_quote, row.selection)
        row.open_utc = open_quote.observed_utc
    if close is None:
        row.status = "no_close_price"
        return row

    row.close_price = _price(close, row.selection)
    row.close_utc = close.observed_utc
    row.book_matched = bool(row.book) and close.book == row.book
    if row.tip_utc:
        row.close_minutes_before_tip = round(
            (parse_utc(row.tip_utc) - parse_utc(close.observed_utc)).total_seconds()
            / 60.0,
            1,
        )
    row.status = "with_close"
    return row


def _median(values: Sequence[float]) -> Optional[float]:
    return round(statistics.median(values), 6) if values else None


def _summarise(rows: Sequence[LegCLV]) -> Dict[str, Any]:
    """One lane's coverage and medians. Counts first: they explain the zeros."""
    counts: Dict[str, int] = {
        "legs": len(rows),
        "with_close": 0,
        "no_frozen": 0,
        "no_game": 0,
        "no_market": 0,
        "no_line": 0,
        "no_close_price": 0,
    }
    clv: List[float] = []
    late: List[float] = []
    minutes: List[float] = []
    snapshots: List[float] = []
    book_matches = 0
    flipped = 0
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
        snapshots.append(float(row.snapshots))
        if row.line_verdict == "flipped":
            flipped += 1
        if row.status != "with_close":
            continue
        if row.clv is not None:
            clv.append(row.clv)
        if row.late is not None:
            late.append(row.late)
        if row.book_matched:
            book_matches += 1
        if row.close_minutes_before_tip is not None:
            minutes.append(row.close_minutes_before_tip)
    return {
        **counts,
        "with_open": sum(1 for row in rows if row.open_price is not None),
        "median_clv": _median(clv),
        "median_late": _median(late),
        "median_snapshots": _median(snapshots),
        "median_close_minutes_before_tip": _median(minutes),
        "beat_close": sum(1 for v in clv if v > 0),
        "book_matched": book_matches,
        "line_flipped": flipped,
        "gate_n": CLOSE_GATE_N,
        "gate_met": counts["with_close"] >= CLOSE_GATE_N,
    }


def analyse(
    store: Store,
    localdata: Path,
    lanes: Iterable[str],
    *,
    detail: bool = False,
) -> Dict[str, Any]:
    """CLV per lane over every settled leg in the given lanes."""
    lane_list = list(lanes)
    legs = legs_from_receipts(Path(localdata), lane_list)
    quotes_cache: Dict[str, List[BookQuote]] = {}
    rows: List[LegCLV] = []
    for leg in legs:
        game_id = leg["game_id"]
        if game_id not in quotes_cache:
            quotes_cache[game_id] = store.quotes_for_game(game_id)
        rows.append(leg_clv(leg, quotes_cache[game_id]))

    by_lane: Dict[str, List[LegCLV]] = {}
    for row in rows:
        by_lane.setdefault(row.league, []).append(row)

    report: Dict[str, Any] = {
        "gate_n": CLOSE_GATE_N,
        "legs_total": len(rows),
        "games_queried": len(quotes_cache),
        "lanes": {lane: _summarise(lane_rows) for lane, lane_rows in sorted(by_lane.items())},
        "totals": _summarise(rows),
    }
    if detail:
        report["legs"] = [row.to_dict() for row in rows]
    return report


# --- closing odds for every priced leg ----------------------------------------
#
# ``analyse`` reads the legs that were on settled lane tickets: about one priced leg
# in twenty-five, and hardly any of the Bullion card's. A gate cannot be tuned on
# the legs it let through alone, and closing odds live only in the warehouse, so they
# are written out for every leg a receipt priced. One file per date, written once,
# after the last fixture on it has tipped.

CLOSING_DIR = "_closing"


def closing_path(localdata: Path, date: str) -> Path:
    return Path(localdata) / CLOSING_DIR / f"closing_{date}.json"


def leg_key(league: Any, game_id: Any, market: Any, selection: Any, line: Any) -> Tuple[str, str, str, str, Optional[float]]:
    """How a closing row is matched to a leg: by the bet itself, not by who picked it."""
    return (
        str(league or "").lower(),
        str(game_id or ""),
        normalise_market(market),
        str(selection or "").lower(),
        None if line is None else float(line),
    )


def priced_legs(localdata: Path) -> Dict[str, List[Dict[str, Any]]]:
    """date -> every distinct leg the lane receipts of that date priced."""
    out: Dict[str, Dict[tuple, Dict[str, Any]]] = {}
    paths = sorted(Path(localdata).glob("*/auto_tickets_*_decision.json"))
    paths += sorted(Path(localdata).glob("*/auto_tickets_*_no_bet.json"))
    for path in paths:
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for leg in receipt.get("candidate_pool") or []:
            evidence = leg.get("price_evidence") or {}
            price = evidence.get("selected_decimal_price") or (leg.get("book") or {}).get("selected_decimal_price")
            if price is None or not leg.get("scheduled_utc"):
                continue
            league = str(leg.get("league") or path.parent.name).lower()
            key = leg_key(league, leg.get("game_id"), leg.get("market"), leg.get("selection"), leg.get("line"))
            out.setdefault(str(receipt.get("date")), {}).setdefault(
                key,
                {
                    "league": league,
                    "game_id": key[1],
                    "market": key[2],
                    "selection": str(leg.get("selection") or ""),
                    "line": leg.get("line"),
                    "book": evidence.get("book"),
                    "frozen": price,
                    "tip_utc": leg["scheduled_utc"],
                },
            )
    return {date: list(legs.values()) for date, legs in out.items()}


def _final_board(leg: Dict[str, Any], quotes: Sequence[BookQuote]) -> Tuple[Optional[float], Optional[float]]:
    """The book's last pre-tip line and price for this side, wherever the line ended.

    A total taken at 221.5 that closed at 218.5 has no close at its own number, and
    that move is the most informative thing about it.
    """
    cutoff = parse_utc(leg["tip_utc"])
    board = [
        q for q in quotes
        if q.pre_match and q.market == leg["market"] and parse_utc(q.observed_utc) < cutoff
    ]
    last = _prefer_book(sorted(latest_quotes(board), key=lambda q: not q.main_line), leg["selection"], leg.get("book"))
    return (None, None) if last is None else (last.line, _price(last, leg["selection"]))


def _odds(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 4)


def closing_rows(store: Store, legs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cache: Dict[str, List[BookQuote]] = {}
    rows: List[Dict[str, Any]] = []
    for leg in legs:
        if leg["game_id"] not in cache:
            cache[leg["game_id"]] = store.quotes_for_game(leg["game_id"])
        quotes = cache[leg["game_id"]]
        row = leg_clv(leg, quotes)
        last_line, last_price = _final_board(leg, quotes)
        rows.append(
            {
                "league": row.league,
                "game_id": row.game_id,
                "market": row.market,
                "selection": row.selection,
                "line": row.line,
                "open": _odds(row.open_price),
                "close": _odds(row.close_price),
                "close_utc": row.close_utc,
                "last_line": last_line,
                "last_price": _odds(last_price),
                "status": row.status,
            }
        )
    return rows


def write_closing(store: Store, localdata: Path, now: str, *, max_dates: int = 5) -> List[str]:
    """Write the dates that are over and not on file. Returns the dates written.

    Over means noon UTC the next day as well as every known fixture tipped: a lane
    that freezes in the evening has no receipt yet when the afternoon's games end.

    ``max_dates`` bounds one tick; a backlog drains over the next few.
    """
    written: List[str] = []
    for date, legs in sorted(priced_legs(localdata).items()):
        path = closing_path(localdata, date)
        if len(written) >= max_dates:
            break
        over = parse_utc(f"{date}T12:00:00Z") + timedelta(days=1)
        if path.exists() or parse_utc(now) < over or any(parse_utc(leg["tip_utc"]) >= parse_utc(now) for leg in legs):
            continue
        rows = closing_rows(store, legs)
        if not any(row["status"] == "with_close" for row in rows):
            continue  # a cold warehouse must not leave a permanent empty file
        path.parent.mkdir(parents=True, exist_ok=True)
        body = ",\n".join(json.dumps(row, separators=(",", ":")) for row in rows)
        path.write_text(f'{{"date":"{date}","captured_utc":"{now}","legs":[\n{body}\n]}}\n', encoding="utf-8")
        written.append(date)
    return written


def market_move(leg_market: str, selection: str, line: Optional[float], price: float, row: Dict[str, Any]) -> Tuple[str, Optional[float]]:
    """Which way the market went after we took a price: (for/against/flat, CLV).

    CLV only exists where the book closed on the same line. Where the line itself
    moved, the direction is read off the line; spread lines are home-oriented.
    """
    last_line = row.get("last_line")
    if line is not None and last_line is not None and abs(float(last_line) - float(line)) > 1e-9:
        up = float(last_line) > float(line)
        wants_up = selection == "over" if leg_market == "total" else selection == "away"
        return ("for" if up == wants_up else "against"), None
    close = row.get("last_price") or row.get("close")
    if not close:
        return "unknown", None
    clv = float(price) / float(close) - 1.0
    return ("for" if clv > 1e-4 else "against" if clv < -1e-4 else "flat"), clv


def read_closing(localdata: Path) -> Dict[tuple, Dict[str, Any]]:
    """(date, *leg_key) -> closing row, over every date on file."""
    out: Dict[tuple, Dict[str, Any]] = {}
    for path in sorted((Path(localdata) / CLOSING_DIR).glob("closing_*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for row in payload.get("legs") or []:
            key = leg_key(row["league"], row["game_id"], row["market"], row["selection"], row["line"])
            out[(payload["date"], *key)] = row
    return out
