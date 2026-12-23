#!/usr/bin/env python3
"""Live ESPN probe: capture what the endpoints actually return, then stop.

This script is the ONLY place allowed to claim live evidence, and it may only
do so by writing payload facts into a JSON report. It never marks a field
"verified" because a URL was constructible.

Run it in GitHub Actions (``.github/workflows/probe_espn.yml``) and commit
``localdata/_probes/espn_probe_latest.json``. Every parser gap that matters —
NHL puckline nesting, soccer draw paths, NFL/CFB predictor statistics keys,
per-league named-book coverage, and historical backfill routes — is recorded
there so the next change is a measurement, not a guess.

What the 2026-11-26 run taught this script (and why it changed):

* it asked ESPN for ET days ``D-2/D-1`` instead of ``D-1/D``, so every probed
  event was already completed, the scoreboard odds arrays were empty, and no
  predictor could be attempted. The window and the ET dates are now recorded.
* it truncated an alphabetically sorted path list, which lost
  ``pickcenter``/``odds`` paths entirely. Paths are now captured per targeted
  subtree in payload order.
* every sampled summary DID carry ``pickcenter`` (plus ``odds``/``hasOdds`` for
  soccer) while scoreboard odds were empty, so summary quotes are now probed
  and counted as coverage.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.espn import (  # noqa: E402
    PROBE_MIN_SAMPLE,
    lane_permission,
    PROBE_SCHEMA,
    EspnClient,
    et_days_for_sast_day,
    core_odds_url,
    event_id_from_ref,
    line_number,
    nested,
    odds_item_census,
    market_surface_census,
    prop_board_sweep,
    parse_pickcenter,
    canonical_book,
    parse_predictor,
    parse_scoreboard,
    parse_summary,
    predictor_url,
    quote_market_presence,
    scoreboard_url,
    TRACKED_MARKETS,
    season_events_url,
    summary_url,
)
from bullion.models import (  # noqa: E402
    LEAGUES,
    Sport,
    espn_season_keys,
    parse_utc,
    sast_day,
    to_utc_z,
)

MAX_PATHS = 120
#: The probe covers the whole tracked vocabulary, imported so it cannot drift from
#: the parser and the admission gate. A market with no quotes simply reports
#: zero coverage, which is the honest answer and keeps admission closed.
MARKETS = TRACKED_MARKETS


def report_age_hours(path: Path, *, now: Optional[datetime] = None) -> Optional[float]:
    """Age in hours of a committed probe report, or ``None`` when unusable.

    ``None`` covers absent, unparsable and untimestamped alike, because all three
    mean the same thing to a caller: nothing here can certify a lane, so the
    evidence has to be captured again. Returning 0.0 for a missing file would be
    the worst possible answer — it reads as "captured this second".
    """
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    captured = report.get("captured_utc") if isinstance(report, dict) else None
    if not captured:
        return None
    try:
        stamp = parse_utc(str(captured))
    except (TypeError, ValueError):
        return None
    return ((now or datetime.now(timezone.utc)) - stamp).total_seconds() / 3600.0


def report_captured_day(path: Path, *, today: Optional[str] = None) -> Optional[str]:
    """The SAST day a committed report describes, or ``None`` when unusable.

    ``captured_utc`` is authoritative when there is no ``sast_day``; the day is
    read in SAST because that is the calendar every lane and receipt uses.
    """
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(report, dict):
        return None
    day = report.get("sast_day")
    if isinstance(day, str) and day:
        return day
    captured = report.get("captured_utc")
    if not captured:
        return None
    try:
        stamp = parse_utc(str(captured))
    except (TypeError, ValueError):
        return None
    try:
        from zoneinfo import ZoneInfo

        return stamp.astimezone(ZoneInfo("Africa/Johannesburg")).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001 - a missing tzdb must not stop a probe
        return None


#: Reasons a second capture can change, taken from ``lane_permission`` itself.
AWAITING_COVERAGE_REASONS = frozenset(
    {"espn_probe_coverage_insufficient_sample", "named_book_coverage_below_50pct"}
)


def lanes_awaiting_coverage(report: dict, *, as_of_utc: Optional[str] = None) -> list:
    """Lanes the permission gate refused for want of coverage, not of fixtures.

    The gate already answers this question, and answering it a second time here
    was a mistake: two implementations of "is this lane priced" can disagree, and
    the one that decides whether to re-probe would have lost every argument with
    the one that decides whether to bet.

    So the trigger asks ``lane_permission`` itself and reads its reason. Two of
    them say "ask again": ``espn_probe_coverage_insufficient_sample`` (the
    measurement was never taken — too few sampled fixtures) and
    ``named_book_coverage_below_50pct`` (measured, but the books had not posted
    yet, which they routinely do a few hours before kickoff). One says "nothing
    to ask": ``espn_probe_no_pre_match_events`` — an empty board is an answer, and
    a second capture of no fixtures is a wasted one.

    On 2026-12-14 the first case held esp.1 and eng.1 shut from 11:15Z to 19:51Z
    on a census taken before the prices existed.
    """
    short = []
    for key in report.get("probed_lanes") or sorted(report.get("leagues") or {}):
        league = LEAGUES.get(key)
        if league is None:
            continue
        entry = (report.get("leagues") or {}).get(key) or {}
        if _publishes_no_offers(entry):
            # A feed that published no odds anywhere is an answer, not a delay.
            # ``named_book_coverage_below_50pct`` means "the books have not posted
            # yet" for a lane that does carry prices; for a lane whose every
            # fixture came back without an odds array there is nothing to wait
            # for, and re-probing it holds the whole probe open on every tick.
            # 2026-12-20: ncaa_w, 178 pre-match events, 0 with offers, which made
            # the file genuinely new on every dispatch and swept the boards again
            # each tick instead of once a day.
            continue
        permission = lane_permission(report, league, as_of_utc=as_of_utc)
        if permission.reason in AWAITING_COVERAGE_REASONS:
            short.append(key)
    return short


def _publishes_no_offers(entry: Dict[str, Any]) -> bool:
    """True when a lane had fixtures and not one of them carried an odds array."""
    if not isinstance(entry, dict):
        return False
    pre = entry.get("pre_events")
    offers = entry.get("events_with_offers")
    if not isinstance(pre, int) or not isinstance(offers, int):
        return False
    return pre > 0 and offers == 0


def refresh_needed(
    path: Path,
    max_age_hours: float,
    *,
    now: Optional[datetime] = None,
) -> tuple:
    """``(needed, reason)`` for a committed report, judged by AGE and by DAY.

    Age alone was not enough. On 2026-12-14 the committed report was 23.4h old —
    comfortably inside the 30h window — but it had been captured at 19:50Z the
    previous evening, when one Premier League and two LaLiga fixtures were still
    unstarted. The window called it fresh, the sample floor then refused the
    lane, and two leagues holding six and five priced fixtures went
    ``research_only`` for the whole day.

    Coverage evidence carries a date, not only an age: a report captured before
    today's fixtures existed cannot describe today's fixtures. So the report is
    only "nothing to refresh" when it is BOTH young enough and from today.
    """
    instant = now or datetime.now(timezone.utc)
    # Age measured against the caller's instant, not the wall clock. Reading
    # ``datetime.now()`` here made ``refresh_needed(..., now=...)`` disagree with
    # its own argument and turned a two-hour-old report into a thirty-hour one.
    age_hours = report_age_hours(path, now=instant)
    if age_hours is None:
        return True, "absent or unreadable"
    try:
        from zoneinfo import ZoneInfo

        today = instant.astimezone(ZoneInfo("Africa/Johannesburg")).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001 - fall back to UTC rather than refuse
        today = instant.strftime("%Y-%m-%d")
    day = report_captured_day(path, today=today)
    if day is not None and day != today:
        return True, f"captured for {day}, not {today} ({age_hours:.1f}h old)"
    if age_hours >= max_age_hours:
        return True, f"{age_hours:.1f}h old"
    # A census that came back short is not evidence about today; it is evidence
    # that the board was not ready when it was looked at. Ask again on the next
    # tick rather than holding the lane shut until midnight.
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True, "unreadable report"
    short = lanes_awaiting_coverage(
        report if isinstance(report, dict) else {},
        as_of_utc=to_utc_z(instant),
    )
    if short:
        return True, "coverage short on %s while those boards had fixtures" % (
            ", ".join(sorted(short)[:4])
        )
    return False, f"captured {age_hours:.1f}h ago on {day or today}"


def _paths(value: Any, prefix: str = "", limit: int = MAX_PATHS) -> List[str]:
    """Dotted paths of one targeted subtree, in payload order, capped by count."""
    out: List[str] = []

    def walk(node: Any, path: str, depth: int) -> None:
        if len(out) >= limit or depth > 4:
            return
        if isinstance(node, dict):
            for key, item in node.items():
                child = f"{path}.{key}" if path else str(key)
                out.append(child)
                if len(out) >= limit:
                    return
                walk(item, child, depth + 1)
        elif isinstance(node, list) and node and isinstance(node[0], dict):
            walk(node[0], f"{path}[]", depth + 1)

    walk(value, prefix, 0)
    return out


def _offer_shape(offer: Dict[str, Any]) -> Dict[str, Any]:
    moneyline = offer.get("moneyline") or {}
    point_spread = offer.get("pointSpread") or {}
    total = offer.get("total") or {}
    return {
        "provider": nested(offer, "provider", "displayName")
        or nested(offer, "provider", "name")
        or nested(offer, "provider", "id"),
        "moneyline_sides": sorted(moneyline) if isinstance(moneyline, dict) else [],
        "draw_paths": {
            "moneyline.draw.close.odds": nested(moneyline, "draw", "close", "odds") is not None,
            "moneyline.draw.open.odds": nested(moneyline, "draw", "open", "odds") is not None,
            "drawOdds": offer.get("drawOdds") is not None,
            "drawOdds.moneyLine": nested(offer, "drawOdds", "moneyLine") is not None,
            "moneyline.drawOdds": nested(moneyline, "drawOdds") is not None,
        },
        "point_spread_home_line": line_number(nested(point_spread, "home", "close", "line")),
        "point_spread_sides": sorted(point_spread) if isinstance(point_spread, dict) else [],
        "total_over_line": line_number(nested(total, "over", "close", "line")),
        "overUnder": offer.get("overUnder"),
        "spread": offer.get("spread"),
        "flat_moneyline": nested(offer, "homeTeamOdds", "moneyLine") is not None,
        "keys": sorted(str(key) for key in offer)[:24],
    }


def _state(competition: Dict[str, Any]) -> str:
    return str(nested(competition, "status", "type", "state") or "")


def _coverage_block(counts: Dict[str, int], sample: int, denominator: str) -> Dict[str, Any]:
    block: Dict[str, Any] = {
        "denominator": denominator,
        "pre_match_events": sample,
        "sample_size": sample,
        "named_book_pre_tip": {},
    }
    for market in MARKETS:
        if sample <= 0:
            status = "no_pre_match_events"
            coverage = None
        elif sample < PROBE_MIN_SAMPLE:
            status = "insufficient_sample"
            coverage = round(counts[market] / sample, 4)
        else:
            status = "ok"
            coverage = round(counts[market] / sample, 4)
        block["named_book_pre_tip"][market] = {
            "events": counts[market],
            "event_coverage": coverage,
            "sample_size": sample,
            "status": status,
        }
    return block


def summarise_prop_quotes(field_presence: Any) -> Optional[Dict[str, Any]]:
    """Per-lane tally of labelled board quotes, measured and deliberately unused.

    Admission is driven by ``named_book_pre_tip``, which counts parsed core and
    summary quotes. Folding board quotes into it would widen what may be bet, and
    nothing widens while the freeze stands. So the number is recorded where it can
    be read and compared at the 2027-01-03 review, and it changes no ticket today.
    """
    quotes: List[Dict[str, Any]] = []
    boards = 0
    for record in field_presence or []:
        if not isinstance(record, dict):
            continue
        for board in (record.get("core_odds") or {}).get("prop_board") or []:
            boards += 1
            for quote in board.get("labelled_quotes") or []:
                quotes.append({**quote, "game_id": record.get("game_id")})
    if not boards:
        return None
    by_family: Dict[str, int] = {}
    two_sided: Dict[str, int] = {}
    events_with_two_sided: Dict[str, set] = {}
    for quote in quotes:
        family = str(quote.get("family"))
        by_family[family] = by_family.get(family, 0) + 1
        if quote.get("two_sided"):
            two_sided[family] = two_sided.get(family, 0) + 1
            # A board-sourced coverage number has to be comparable to the
            # named-book one, so it is counted the same way: how many of the
            # fixtures we swept this family actually priced, both sides.
            events_with_two_sided.setdefault(family, set()).add(str(quote.get("game_id")))
    family_coverage = {
        family: {
            "events": len(events),
            "of": boards,
            "coverage": round(len(events) / boards, 4) if boards else None,
        }
        for family, events in sorted(events_with_two_sided.items())
    }
    return {
        "boards_swept": boards,
        "quotes": len(quotes),
        "two_sided": sum(1 for quote in quotes if quote.get("two_sided")),
        "by_family": dict(sorted(by_family.items())),
        "two_sided_by_family": dict(sorted(two_sided.items())),
        "family_coverage": family_coverage,
        "admitted": False,
        "note": "measured, not admitted: coverage still counts named-book quotes only",
        "samples": quotes[:40],
    }


def _probe_core_odds(
    client: EspnClient, league, game, captured: str, prop_pages: int = 0
) -> Dict[str, Any]:
    """What the core ``/odds`` feed says about this event, at this moment.

    The scoreboard drops its odds array once a game is final while the core feed
    keeps open/close/current, so the two sources disagree on exactly the events
    that dominate a stale-scan gap list. Recording both, with the fetch stamp and
    the hours to tip, is what lets a later reader tell a starved market from a
    post-final wipe.
    """
    record: Dict[str, Any] = {
        "fetched_utc": captured,
        "scheduled_utc": game.scheduled_utc,
        "hours_to_tip": None,
        "offers": 0,
        "providers": [],
        "has_open": False,
        "has_close": False,
        "has_current": False,
    }
    try:
        record["hours_to_tip"] = round(
            (parse_utc(game.scheduled_utc) - parse_utc(captured)).total_seconds() / 3600.0, 2
        )
    except (TypeError, ValueError):
        pass
    try:
        payload = client.get(core_odds_url(league, game.game_id))
    except Exception as exc:  # the probe must never fail a lane
        record["error"] = str(exc)
        return record
    items = [item for item in (payload.get("items") or []) if isinstance(item, dict)]
    record["offers"] = len(items)
    record["providers"] = sorted(
        {
            str(nested(item, "provider", "name"))
            for item in items
            if nested(item, "provider", "name")
        }
    )
    for item in items:
        record["has_open"] = record["has_open"] or "open" in item
        record["has_close"] = record["has_close"] or "close" in item
        record["has_current"] = record["has_current"] or "current" in item
    # What the feed actually offers, not what the parser already looks for.
    # Without this the probe can only confirm its own assumptions: a market
    # family it has never priced (propBets, bettingOdds) leaves "offers" and
    # "providers" looking exactly the same as a feed that carries nothing.
    census = odds_item_census(items)
    record["item_keys"] = census["item_keys"]
    record["betting_odds_keys"] = census["betting_odds_keys"]
    record["market_refs"] = census["market_refs"]
    record["btts_quoted"] = census["btts_tokens"] and census["btts_quoted"]
    record["btts_tokens"] = census["btts_tokens"]
    # The board is where both-teams-to-score actually lives, and it sits behind a
    # $ref this probe never followed. A capped sweep is a sample, so the coverage
    # fraction is recorded with it: "not there" and "not looked at" are different
    # facts and the earlier census conflated them.
    if prop_pages > 0:
        boards = []
        for item in items:
            ref = nested(item, "propBets", "$ref") or nested(item, "propBets", "ref")
            if not isinstance(ref, str) or not ref:
                continue
            board = prop_board_sweep(client.get, ref, max_pages=prop_pages)
            boards.append(
                {
                    key: board[key]
                    for key in (
                        "pages_fetched",
                        "pages_total",
                        "coverage",
                        "entries",
                        # The type inventory IS the evidence a sweep buys: which
                        # markets the board carries, and how many rows each. It
                        # was filtered out here while the census below read it
                        # back, so a successful sweep reported zero families.
                        "types",
                        "type_ids",
                        # Two priced rows per type: the pair structure a Yes/No
                        # market needs, kept while the response is still here.
                        "type_samples",
                        # The labelled rows, paired into two-sided quotes. This is
                        # what a market looks like; counts only say one exists.
                        "labelled_quotes",
                        # Where the price sits inside a row: path names, not
                        # values. A row that carries no price is the difference
                        # between "not offered" and "offered somewhere else".
                        "entry_shapes",
                        "btts_present",
                        "btts_count",
                        "btts_sides",
                        "side_labelled",
                        "btts_entries",
                        "errors",
                    )
                }
            )
        record["prop_board"] = boards
    # Every family on offer, and which gate blocks it. Counted from what the feed
    # publishes, so a three-market system cannot keep reporting three markets.
    prop_types: Dict[str, int] = {}
    betting_odds: Dict[str, Any] = {}
    for item in items:
        block = item.get("bettingOdds")
        if isinstance(block, dict):
            betting_odds.update(block)
    for board in record.get("prop_board") or []:
        for name, count in (board.get("types") or {}).items():
            prop_types[name] = prop_types.get(name, 0) + int(count)
    record["surface"] = market_surface_census(
        items, prop_types=prop_types, betting_odds=betting_odds
    )
    return record


def _probe_summary(
    client: EspnClient,
    league,
    game,
    captured: str,
    entry: Dict[str, Any],
    prop_pages: int = 0,
) -> Optional[Dict[str, Any]]:
    """Fetch one summary and record parse evidence plus observed paths."""
    entry["summary"]["attempts"] += 1
    try:
        payload = client.get(summary_url(league, game.game_id))
    except Exception as exc:
        entry["summary"]["errors"].append({"game_id": game.game_id, "error": str(exc)})
        return None
    competitions = nested(payload, "header", "competitions") or []
    competition = competitions[0] if competitions else {}
    competitors = competition.get("competitors") or []
    pickcenter_rows = payload.get("pickcenter")
    pickcenter_entry = (
        pickcenter_rows[0]
        if isinstance(pickcenter_rows, list) and pickcenter_rows and isinstance(pickcenter_rows[0], dict)
        else {}
    )
    odds_rows = payload.get("odds")
    odds_entry = (
        odds_rows[0]
        if isinstance(odds_rows, list) and odds_rows and isinstance(odds_rows[0], dict)
        else {}
    )
    record = {
        "game_id": game.game_id,
        "status": _state(competition),
        "scheduled_utc": game.scheduled_utc,
        "top_level_keys": sorted(str(key) for key in payload)[:40],
        "has_pickcenter": isinstance(pickcenter_rows, list),
        "pickcenter_entries": len(pickcenter_rows) if isinstance(pickcenter_rows, list) else 0,
        "has_odds": isinstance(odds_rows, list),
        "has_odds_flag": payload.get("hasOdds"),
        "has_predictor": "predictor" in payload,
        "has_injuries": "injuries" in payload,
        "pickcenter_paths": _paths(pickcenter_entry, "pickcenter[0]"),
        "pickcenter_keys": sorted(str(key) for key in pickcenter_entry)[:24],
        "odds_paths": _paths(odds_entry, "odds[0]") if odds_entry else [],
        "header_paths": _paths(competition, "header.competitions[0]"),
        "competitor_linescores": [
            {
                "homeAway": competitor.get("homeAway"),
                "periods": len(competitor.get("linescores") or []),
            }
            for competitor in competitors
            if isinstance(competitor, dict)
        ],
    }
    parsed_pickcenter = parse_pickcenter(payload, game, captured)
    record["pickcenter_parse"] = {
        "quotes": len(parsed_pickcenter.quotes),
        "markets": sorted({quote.market for quote in parsed_pickcenter.quotes}),
        "markets_priced": sorted(quote_market_presence(parsed_pickcenter.quotes)),
        "side_keys": {
            quote.market: sorted(quote.side_prices) for quote in parsed_pickcenter.quotes
        },
        "pre_match_quotes": sum(1 for quote in parsed_pickcenter.quotes if quote.pre_match),
        "gaps": [gap.field for gap in parsed_pickcenter.gaps],
        "observed_entry_keys": parsed_pickcenter.observed_entry_keys[:24],
    }
    if record["status"] == "post":
        try:
            parse_summary(payload, game, league)
            record["summary_parse"] = "ok"
        except Exception as exc:
            record["summary_parse"] = f"error: {exc}"
    record["core_odds"] = _probe_core_odds(
        client, league, game, captured, prop_pages=prop_pages
    )
    entry["summary"]["field_presence"].append(record)
    return record


def probe_league(
    client: EspnClient,
    league,
    sast_days: List[str],
    *,
    summary_samples: int = 8,
    predictor_samples: int = 3,
    prop_pages: int = 0,
) -> Dict[str, Any]:
    captured = to_utc_z(datetime.now(timezone.utc))
    entry: Dict[str, Any] = {
        "label": league.label,
        "sport": league.sport.value,
        "espn_path": league.espn_path,
        "sast_days_probed": sast_days,
        "et_dates_requested": {},
        "scoreboard_urls": [],
        "events": 0,
        "pre_events": 0,
        "state_histogram": {},
        "events_with_odds_key": 0,
        "events_with_offers": 0,
        "odds_offers": 0,
        "books": [],
        "markets": {market: 0 for market in MARKETS},
        "offer_samples": [],
        "scoreboard_offer_paths": [],
        "coverage": {},
        "parse": {"games": 0, "quotes": 0, "gaps": []},
        "predictor": {"attempts": 0, "samples": [], "errors": [], "note": ""},
        "summary": {"attempts": 0, "field_presence": [], "errors": []},
        "errors": [],
    }
    seen: Dict[str, Dict[str, Any]] = {}
    for day in sast_days:
        et_days = et_days_for_sast_day(day)
        entry["et_dates_requested"][day] = et_days
        for et_date in et_days:
            url = scoreboard_url(league, et_date)
            entry["scoreboard_urls"].append(url)
            try:
                payload = client.get(url)
            except Exception as exc:
                entry["errors"].append({"url": url, "error": str(exc)})
                continue
            for event in payload.get("events") or []:
                event_id = str(event.get("id") or "")
                if not event_id or event_id in seen:
                    continue
                competitions = event.get("competitions") or [{}]
                seen[event_id] = {
                    "event": event,
                    "competition": competitions[0],
                    "state": _state(competitions[0]),
                    "sast_day": sast_day(competitions[0].get("date") or event.get("date")),
                }

    events = list(seen.values())
    entry["events"] = len(events)
    entry["et_dates_only"] = sorted(
        {date for dates in entry["et_dates_requested"].values() for date in dates}
    )
    histogram: Dict[str, int] = {}
    market_counts = {market: 0 for market in MARKETS}
    books: set[str] = set()
    raw_books: set[str] = set()
    for item in events:
        competition = item["competition"]
        state = item["state"]
        histogram[state or "unknown"] = histogram.get(state or "unknown", 0) + 1
        if "odds" in competition:
            entry["events_with_odds_key"] += 1
        offers = [offer for offer in (competition.get("odds") or []) if isinstance(offer, dict)]
        if offers:
            entry["events_with_offers"] += 1
        entry["odds_offers"] += len(offers)
        for offer in offers:
            shape = _offer_shape(offer)
            if shape["provider"]:
                books.add(str(shape["provider"]))
                raw_books.add(str(shape["provider"]))
            if len(entry["offer_samples"]) < 3:
                entry["offer_samples"].append(shape)
            if not entry["scoreboard_offer_paths"]:
                entry["scoreboard_offer_paths"] = _paths(offer, "offer")
    entry["state_histogram"] = histogram
    entry["books"] = sorted({canonical_book(name) for name in books})
    entry["book_normalisation"] = {
        name: canonical_book(name) for name in sorted(raw_books) if canonical_book(name) != name
    }
    entry["markets"] = market_counts
    pre_events = [item for item in events if item["state"] == "pre"]
    entry["pre_events"] = len(pre_events)

    parsed = parse_scoreboard(
        {"events": [item["event"] for item in events]}, league, captured
    )
    games_by_id = {game.game_id: game for game in parsed.games}
    # Coverage is judged by priced *sides*, not market labels: a soccer
    # moneyline quote that carries ``draw`` is a three-way quote even though its
    # market is still "moneyline".
    presence_by_game: Dict[str, set] = {}
    for quote in parsed.quotes:
        presence_by_game.setdefault(quote.game_id, set()).update(
            quote_market_presence([quote])
        )
    market_counts = {
        market: sum(
            1
            for item in pre_events
            if market in presence_by_game.get(str(item["event"].get("id")), set())
        )
        for market in MARKETS
    }
    entry["markets"] = market_counts
    entry["coverage"] = _coverage_block(
        market_counts, len(pre_events), "scoreboard_pre_match_events"
    )
    entry["coverage"]["named_book_pre_tip_scoreboard"] = dict(
        entry["coverage"]["named_book_pre_tip"]
    )
    entry["parse"] = {
        "games": len(parsed.games),
        "quotes": len(parsed.quotes),
        "gaps": [gap.to_dict() for gap in parsed.gaps[:20]],
        "quote_markets": sorted({quote.market for quote in parsed.quotes}),
    }

    # Summary sample: upcoming fixtures first (they are the only ones that can
    # prove pre-tip coverage), then recent finals for field/period evidence.
    upcoming = sorted(
        (item for item in pre_events if item["event"]["id"] in games_by_id),
        key=lambda item: str(item["competition"].get("date") or ""),
    )[:summary_samples]
    recent = sorted(
        (
            item
            for item in events
            if item["state"] == "post" and item["event"]["id"] in games_by_id
        ),
        key=lambda item: str(item["competition"].get("date") or ""),
        reverse=True,
    )[: max(summary_samples - len(upcoming), 1)]
    summary_market_counts = {market: 0 for market in MARKETS}
    summary_sample = 0
    for item in [*upcoming, *recent]:
        game = games_by_id[item["event"]["id"]]
        record = _probe_summary(
            client, league, game, captured, entry, prop_pages=prop_pages
        )
        if record is None:
            continue
        if record["status"] == "pre":
            summary_sample += 1
            markets_with_quotes = set(record["pickcenter_parse"]["markets_priced"])
            if record["pickcenter_parse"]["pre_match_quotes"] <= 0:
                markets_with_quotes = set()
            for market in markets_with_quotes:
                summary_market_counts[market] += 1
    # Prop-board quotes, measured and NOT admitted. Admission is driven by
    # ``named_book_pre_tip``, which is counted from parsed core/summary quotes;
    # folding board quotes into it would widen what may be bet, and nothing widens
    # while the freeze stands. So the number is recorded where it can be read and
    # compared at the 2027-01-03 review, and it changes no ticket today.
    tally = summarise_prop_quotes(entry["summary"]["field_presence"])
    if tally is not None:
        entry["prop_quotes"] = tally
        # The board is a named book's own feed, but its prices are counted in a
        # separate block. Folding them into ``named_book_pre_tip`` would let a
        # swept page admit a market, and nothing widens while the freeze stands.
        # Kept apart, the 2027-01-03 review can read both numbers side by side and decide.
        entry["coverage"]["prop_board_pre_tip"] = {
            "by_family": tally["family_coverage"],
            "boards_swept": tally["boards_swept"],
            "admitted": False,
            "note": "counted separately from named_book_pre_tip; admission still reads the named-book block",
        }

    if summary_sample:
        summary_block = _coverage_block(
            summary_market_counts, summary_sample, "summary_pickcenter_pre_match_events"
        )
        entry["coverage"]["named_book_pre_tip"] = summary_block["named_book_pre_tip"]
        entry["coverage"]["denominator"] = summary_block["denominator"]
        entry["coverage"]["summary_sample_size"] = summary_sample

    # Predictor: upcoming fixtures first; if the window has none, one finals
    # sample is still worth capturing to learn the key names (never pre-tip
    # availability — the sample context is recorded).
    if not league.predictor:
        entry["predictor"]["skipped"] = True
        entry["predictor"]["note"] = (
            "no /predictor route for this lane (LIVE_VERIFIED 2026-11-26, re-confirmed "
            "2026-11-28: HTTP 400 for NHL and every soccer league); not requested"
        )
        return entry
    predictor_targets = [
        (games_by_id[item["event"]["id"]], "pre") for item in upcoming[:predictor_samples]
    ]
    if not predictor_targets:
        predictor_targets = [
            (games_by_id[item["event"]["id"]], "post") for item in recent[:1]
        ]
        entry["predictor"]["note"] = (
            "no pre-match events in the probe window; predictor keys sampled on a "
            "completed fixture and do NOT establish pre-tip availability"
        )
    for game, context in predictor_targets:
        entry["predictor"]["attempts"] += 1
        record: Dict[str, Any] = {
            "game_id": game.game_id,
            "sample_context": context,
            "home_team_id": game.home_team_id,
            "away_team_id": game.away_team_id,
        }
        try:
            payload = client.get(predictor_url(league, game.game_id))
        except Exception as exc:
            entry["predictor"]["errors"].append({**record, "error": f"fetch: {exc}"})
            continue
        # Capture the payload shape BEFORE parsing: if the parser rejects the
        # payload, these keys are the evidence needed to fix it. An error string
        # alone would waste the probe run.
        record["payload_keys"] = sorted(str(key) for key in payload)[:24]
        record["sides"] = {
            side: {
                "team_ref": nested(payload, side, "team", "$ref"),
                "team_id": nested(payload, side, "team", "id"),
                "statistics": [
                    str(item.get("name"))
                    for item in (nested(payload, side, "statistics") or [])
                    if isinstance(item, dict)
                ][:24],
                # Values for the keys that decide two-way/tie handling. The
                # next probe can then check ``teamPredPtDiff`` reconciliation
                # instead of trusting a key name.
                "stat_values": {
                    str(item.get("name")): item.get("value")
                    for item in (nested(payload, side, "statistics") or [])
                    if isinstance(item, dict)
                    and item.get("name")
                    in (
                        "gameProjection",
                        "teamChanceLoss",
                        "teamChanceTie",
                        "teamPredPtDiff",
                    )
                },
            }
            for side in ("homeTeam", "awayTeam")
        }
        record["paths"] = _paths(payload, "predictor")
        try:
            evidence = parse_predictor(payload, game)
        except Exception as exc:
            record["parse_error"] = str(exc)
            entry["predictor"]["errors"].append({**record, "error": str(exc)})
        else:
            record.update(
                {
                    "prob_home": round(evidence.prob_home, 6),
                    "prob_tie": round(evidence.prob_tie, 6),
                    "tie_rule": evidence.tie_rule,
                    "predicted_margin": evidence.predicted_margin,
                    "expected_home": evidence.expected_home,
                    "expected_away": evidence.expected_away,
                    "stats_side": evidence.stats_side,
                }
            )
        entry["predictor"]["samples"].append(record)
    return entry


def probe_backfill(client: EspnClient, league, season: int) -> Dict[str, Any]:
    url = season_events_url(league, season, 1)
    report: Dict[str, Any] = {
        "url": url,
        "season": season,
        "season_key_source": "bullion.models.espn_season_keys",
    }
    try:
        payload = client.get(url)
    except Exception as exc:
        report["error"] = str(exc)
        return report
    refs = [str(item.get("$ref")) for item in payload.get("items") or [] if isinstance(item, dict)]
    ids = [event_id_from_ref(ref) for ref in refs[:5]]
    report.update(
        {
            "count": payload.get("count"),
            "page_count": payload.get("pageCount"),
            "first_refs": refs[:3],
            "ref_ids_parsed": ids,
            "refs_parse_ok": bool(ids) and all(ids),
            "keys": sorted(str(key) for key in payload),
        }
    )
    return report


def _merge_previous_report(
    path: Path, report: Dict[str, Any], *, probed: List[str]
) -> Dict[str, Any]:
    """Fold this run's lanes into the previous report instead of replacing it.

    Probing a subset (``--leagues basketball``) used to overwrite the file and
    erase every other lane's captured coverage, which would silently drop those
    lanes back to ``research_only`` on the next daily run — a coverage file that
    forgets evidence is worse than no coverage file. Lanes probed now win; every
    other lane keeps its last captured block verbatim, and the receipt says
    which lanes came from when.
    """
    if not path.exists():
        report["probed_lanes"] = probed
        return report
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        report["probed_lanes"] = probed
        return report
    if not isinstance(previous, dict):
        report["probed_lanes"] = probed
        return report
    merged = dict(previous)
    merged.update(report)
    merged_leagues = dict(previous.get("leagues") or {})
    merged_leagues.update(report.get("leagues") or {})
    merged["leagues"] = merged_leagues
    merged_backfill = dict(previous.get("backfill") or {})
    merged_backfill.update(report.get("backfill") or {})
    merged["backfill"] = merged_backfill
    merged["probed_lanes"] = probed
    carried = sorted(set(merged_leagues) - set(probed))
    prev_ts = previous.get("captured_utc") or previous.get("generated_utc")
    for lane in carried:
        # Shallow copy: the carried lane must keep its own dict, never a
        # reference into ``previous`` that a later mutation could rewrite.
        entry = dict(merged_leagues[lane]) if isinstance(merged_leagues[lane], dict) else None
        if entry is None:
            continue
        # A report written before per-lane stamps existed (e.g. cca6bfb) has no
        # per-lane ``captured_utc``. Backfill it from the previous FILE stamp —
        # never from this run's, which would date old evidence as new. An
        # existing per-lane stamp always wins.
        if not entry.get("captured_utc") and prev_ts:
            entry["captured_utc"] = prev_ts
        merged_leagues[lane] = entry
    merged["leagues"] = merged_leagues
    if carried:
        merged["carried_over_lanes"] = carried
        merged["carried_over_from_utc"] = prev_ts
    else:
        # A full probe supersedes every earlier subset merge; leaving the
        # metadata behind would misreport the file as partly carried over.
        merged.pop("carried_over_lanes", None)
        merged.pop("carried_over_from_utc", None)
    return merged


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="localdata/_probes/espn_probe_latest.json")
    parser.add_argument("--date", default=None, help="first SAST day (YYYY-MM-DD); default today")
    parser.add_argument("--days-ahead", type=int, default=2, help="probe this many extra SAST days")
    parser.add_argument(
        "--leagues",
        default="all",
        help="comma list of lane keys, 'soccer', 'basketball', or 'all'",
    )
    parser.add_argument("--season", type=int, default=None, help="season year for backfill probe")
    parser.add_argument(
        "--prop-pages",
        type=int,
        default=0,
        help="pages of each prop board to sweep for both-teams-to-score (0 = skip)",
    )
    parser.add_argument("--predictor-samples", type=int, default=3)
    parser.add_argument("--summary-samples", type=int, default=8)
    parser.add_argument(
        "--refresh-if-stale",
        type=float,
        metavar="HOURS",
        default=None,
        help=(
            "Exit without touching the network when the report at --out was "
            "captured less than HOURS ago; capture when it is older, absent or "
            "unreadable. The scheduled capture is a GitHub cron, which this repo "
            "distrusts everywhere else, so the daily run asks for a refresh "
            "instead of assuming one landed."
        ),
    )
    args = parser.parse_args(argv)

    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    if args.refresh_if_stale is not None:
        needed, detail = refresh_needed(out_path, args.refresh_if_stale)
        if not needed:
            print(f"[probe] {out_path} {detail}: nothing to refresh")
            return 0
        print(f"[probe] committed report is {detail}: capturing fresh evidence")

    if args.date:
        first_day = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        from zoneinfo import ZoneInfo

        first_day = datetime.now(ZoneInfo("Africa/Johannesburg")).date()
    sast_days = [(first_day + timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(args.days_ahead + 1)]

    selector = args.leagues.strip().lower()
    if selector == "all":
        leagues = list(LEAGUES.values())
    elif selector == "soccer":
        leagues = [league for league in LEAGUES.values() if league.sport is Sport.SOCCER]
    elif selector == "basketball":
        leagues = [league for league in LEAGUES.values() if league.sport is Sport.BASKETBALL]
    else:
        leagues = [LEAGUES[key.strip()] for key in selector.split(",") if key.strip()]

    client = EspnClient()
    report: Dict[str, Any] = {
        "schema_version": PROBE_SCHEMA,
        "mode": "live",
        "captured_utc": to_utc_z(datetime.now(timezone.utc)),
        "sast_days": sast_days,
        "sast_day": sast_days[0],
        "note": (
            "Captured payload facts only. Coverage below 0.5 keeps a market/lane in "
            "research_only; a coverage number without status='ok' and a sample of at "
            "least 3 pre-match events is not a measurement and cannot gate tickets."
        ),
        "leagues": {},
    }
    season = args.season or datetime.now(timezone.utc).year
    for league in leagues:
        print(f"[probe] {league.key} {sast_days}", file=sys.stderr)
        entry = probe_league(
            client,
            league,
            sast_days,
            summary_samples=args.summary_samples,
            predictor_samples=args.predictor_samples,
            prop_pages=args.prop_pages,
        )
        # Per-lane measurement time. The report's top-level ``captured_utc``
        # only describes the lanes probed NOW; a carried-over lane keeps its
        # own, older stamp, so a subset run can never make stale coverage look
        # fresh (lane_permission reads the lane, not the file).
        entry["captured_utc"] = report["captured_utc"]
        report["leagues"][league.key] = entry
    # Ask for the season a lane is actually playing: ESPN numbers a straddling
    # basketball season by the year it ends in, so a raw 2026 in November 2026
    # probes the finished 2025-26 season and reports on history no lane prices.
    report["backfill"] = {
        league.key: probe_backfill(
            client, league, espn_season_keys(league, [season])[0]
        )
        for league in leagues
    }
    report["warnings"] = [
        "A scoreboard route that resolves does not imply a predictor or pickcenter contract.",
        "Coverage is measured over the probed SAST window only; re-run before enabling a lane.",
        "Predictor samples taken on completed fixtures do not establish pre-tip availability.",
    ]

    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    report = _merge_previous_report(out, report, probed=[league.key for league in leagues])
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
