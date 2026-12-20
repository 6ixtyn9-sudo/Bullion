"""Keyless ESPN client and fail-closed parsers.

Provenance of the patterns here
-------------------------------
The URL shapes, ``homeAway`` side resolution, odds nesting
(``moneyline|pointSpread|total`` -> ``side`` -> ``open|close`` -> ``line|odds``),
American->decimal conversion, and the predictor ``$ref`` orientation rule are
all taken from the LIVE_VERIFIED basketball adapter in
``Ma_Golide_Satellites/ingestion/providers/espn.py`` (NBA/WNBA/NCAA captured
2026-11-06).

What is NOT yet proven
----------------------
No hockey, football, or soccer ESPN response has been captured by this repo.
Extrapolating a proven pattern is not verification:

* hockey ``pointSpread`` puckline nesting (``±1.5``) and NHL ``pickcenter``
  book coverage are unconfirmed;
* football ``/predictor`` statistics keys (``gameProjection`` etc.) are
  unconfirmed for NFL/CFB — they are proven for basketball BPI only;
* soccer three-way ``moneyline.draw`` / ``drawOdds`` paths are unconfirmed;
* pre-kickoff named-book coverage percentages per soccer league are unknown.

``scripts/probe_espn.py`` exists to replace every "unconfirmed" above with a
captured fact. Until it has run and its JSON has been inspected, treat all of
it as an assumption, never as ``LIVE_VERIFIED``.

Fail-closed contract
--------------------
Missing or contradictory fields never cause an imputed value, invented price,
or a swapped home/away. They produce a :class:`CoverageGap` (machine-readable)
or raise :class:`EspnIdentityError`.
"""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import math
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .models import (
    LEAGUES,
    ActualResult,
    BookQuote,
    CoverageGap,
    Game,
    League,
    Sport,
    Status,
    american_to_decimal,
    parse_utc,
    to_utc_z,
)

SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports"
CORE_BASE = "https://sports.core.api.espn.com/v2/sports"

FetchFn = Callable[[str], Any]


class EspnFetchError(RuntimeError):
    """A request failed after retries; never silently substituted."""


class EspnIdentityError(ValueError):
    """A payload contradicted the requested league/game identity."""


class EspnParseError(ValueError):
    """A payload was malformed for the field being read."""


# ---------------------------------------------------------------------------
# URL builders
# ---------------------------------------------------------------------------


def scoreboard_url(league: League, et_date: str) -> str:
    """Scoreboard URL. ``et_date`` is a US Eastern calendar day (YYYYMMDD).

    The scoreboard ``dates=`` parameter selects the US Eastern day of the
    slate while event timestamps are UTC — a ``20261105`` slate contains games
    stamped ``2026-11-06T02:00Z``. Callers must not treat ``dates=`` as UTC.
    """
    sport, slug = league.espn_path.split("/", 1)
    # A Saturday NCAA slate is 100+ fixtures across two ET days; the default
    # 100-event window silently drops the tail, and a dropped fixture is a
    # missed pre-tip price rather than a visible error.
    limit = 500 if league.sport in (Sport.FOOTBALL, Sport.BASKETBALL) else 100
    url = f"{SITE_BASE}/{sport}/{slug}/scoreboard?dates={et_date}&limit={limit}"
    if league.scoreboard_groups is not None:
        # NCAA basketball needs groups=50 (D1); without it the same league id
        # serves every division's games.
        url += f"&groups={int(league.scoreboard_groups)}"
    return url


def summary_url(league: League, event_id: str) -> str:
    sport, slug = league.espn_path.split("/", 1)
    return f"{SITE_BASE}/{sport}/{slug}/summary?event={event_id}"


def predictor_url(league: League, event_id: str) -> str:
    sport, slug = league.espn_path.split("/", 1)
    return (
        f"{CORE_BASE}/{sport}/leagues/{slug}/events/{event_id}"
        f"/competitions/{event_id}/predictor"
    )


def core_odds_url(league: League, event_id: str) -> str:
    """The core ``/odds`` feed for one event.

    Kept beside ``summary_url`` because the two disagree: a final game's
    scoreboard drops its odds array while the core feed keeps the whole
    open/close/current lifecycle. Anything comparing quote sources has to say
    which one it read.
    """
    sport, slug = league.espn_path.split("/", 1)
    return (
        f"{CORE_BASE}/{sport}/leagues/{slug}/events/{event_id}"
        f"/competitions/{event_id}/odds"
    )


def event_state_at(game: Game, observed_utc: str) -> str:
    """``pre_tip`` / ``in_progress`` / ``final`` for a gap observed at a moment.

    A missing quote means different things at 10:00 and at 23:00: before the tip
    it is an unpriced market, after the final horn it is ESPN having cleared the
    board. Recording which one we saw is the difference between a data gap and
    an artifact.
    """
    if game.status is Status.FINAL:
        return "final"
    if game.status is Status.LIVE:
        return "in_progress"
    if game.status is Status.SCHEDULED and game.scheduled_utc:
        try:
            if parse_utc(observed_utc) >= parse_utc(game.scheduled_utc):
                return "started"
        except (TypeError, ValueError):
            return "pre_tip"
    return "pre_tip" if game.status is Status.SCHEDULED else game.status.value


def season_events_url(league: League, season: int, page: int) -> str:
    sport, slug = league.espn_path.split("/", 1)
    return (
        f"{CORE_BASE}/{sport}/leagues/{slug}/events"
        f"?dates={int(season)}&limit=1000&page={int(page)}"
    )


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------


#: Errors that mean "the network or the CDN hiccuped", not "the request was
#: wrong". ``http.client.HTTPException`` is the important addition: a chunked
#: summary response can end mid-stream and raise ``IncompleteRead``, which is a
#: ``HTTPException`` — *not* an ``OSError`` or ``URLError`` — so it used to escape
#: the retry loop entirely and kill the backfill (live 2026-11-26:
#: ``IncompleteRead(397213 bytes read)`` on the first cold run).
RETRYABLE_FETCH_ERRORS = (
    urllib.error.URLError,
    http.client.HTTPException,
    TimeoutError,
    json.JSONDecodeError,
    OSError,
)

#: ESPN summary payloads are several hundred KB. Requesting gzip measurably
#: shortens the transfer, which is the main practical defence against the
#: mid-stream drops above.
FETCH_HEADERS = {
    "User-Agent": "bullion/0.1 (keyless ESPN reader; contact: operator)",
    "Accept": "application/json",
    "Accept-Encoding": "gzip",
}


def _decode_body(raw: bytes, content_encoding: str) -> bytes:
    """Undo ``Content-Encoding: gzip``; tolerate servers that ignore it."""
    if "gzip" in (content_encoding or "").lower() or raw[:2] == b"\x1f\x8b":
        return gzip.decompress(raw)
    return raw


def http_fetch(url: str, *, timeout: float = 20.0, retries: int = 3) -> Any:
    """Fetch JSON with stdlib only. Raises :class:`EspnFetchError` after retries.

    Every attempt is a full retry: a failed download never leaves partial state,
    and a gzip body is decompressed before parsing. ``retries=3`` (four attempts
    with linear backoff) is enough for a CDN blip without turning a genuinely
    dead route into a multi-minute hang.
    """
    last_error: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            request = urllib.request.Request(url, headers=FETCH_HEADERS)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                content_encoding = response.headers.get("Content-Encoding") or ""
            return json.loads(_decode_body(raw, content_encoding).decode("utf-8"))
        except RETRYABLE_FETCH_ERRORS as exc:
            last_error = exc
            if attempt < retries:
                delay = 1.5 * (attempt + 1)
                if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
                    # A 429 carries its own pacing. Honour it (clamped) instead of
                    # blindly sleeping 1.5s and making the throttle worse.
                    try:
                        retry_after = exc.headers.get("Retry-After")
                    except AttributeError:
                        retry_after = None
                    try:
                        delay = min(max(float(retry_after), 1.0), 30.0)
                    except (TypeError, ValueError):
                        delay = 30.0
                    exc.close()
                time.sleep(delay)
    raise EspnFetchError(f"{url}: {last_error}") from last_error


@dataclass
class EspnClient:
    """Thin injectable client. Tests pass a fixture ``fetch``; live passes HTTP."""

    fetch: FetchFn = http_fetch

    def get(self, url: str) -> Any:
        payload = self.fetch(url)
        if not isinstance(payload, dict):
            raise EspnParseError(f"{url}: payload is not a JSON object")
        return payload

    def scoreboard(self, league: League, et_date: str) -> Dict[str, Any]:
        return self.get(scoreboard_url(league, et_date))

    def summary(self, league: League, event_id: str) -> Dict[str, Any]:
        return self.get(summary_url(league, event_id))

    def predictor(self, league: League, event_id: str) -> Dict[str, Any]:
        return self.get(predictor_url(league, event_id))

    @classmethod
    def live(cls, *, timeout: float = 12.0, retries: int = 2) -> "EspnClient":
        """Client for a scheduled tick: a tighter budget than the backfill.

        Worst case per dead call is ``12s*3 + 1.5s + 3s ~= 40s`` (vs ~80s at the
        backfill defaults), which keeps a degraded-ESPN day inside the job's
        wall clock instead of losing the cache save and the commit.
        """

        def fetch(url: str) -> Any:
            return http_fetch(url, timeout=timeout, retries=retries)

        return cls(fetch=fetch)


# ---------------------------------------------------------------------------
# Payload helpers
# ---------------------------------------------------------------------------


def nested(mapping: Any, *path: str) -> Any:
    value = mapping
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def line_number(value: Any) -> Optional[float]:
    """Parse a handicap/total line. ``o6.5``/``u6.5`` prefixes are stripped."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if text[:1].lower() in {"o", "u", "+"} and len(text) > 1:
        text = text[1:] if text[0].lower() in {"o", "u"} else text
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def decimal_price(value: Any) -> Optional[float]:
    """American odds -> decimal. Returns ``None`` for anything unusable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        american = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    try:
        price = american_to_decimal(american)
    except (ValueError, ZeroDivisionError):
        return None
    return price if 1.0 < price <= 1000.0 else None


def _state(competition: Dict[str, Any]) -> str:
    return str(nested(competition, "status", "type", "state") or "")


def _verify_league_identity(payload: Dict[str, Any], league: League) -> None:
    """Refuse a payload whose ``leagues[]`` block names a different league.

    A scoreboard URL can resolve to a payload for another competition (ESPN
    serves ``basketball/womens-college-basketball`` and men's D1 from sibling
    ids, and a mistyped ``groups=`` returns the wrong division). The check is
    deliberately contradiction-only: an absent or empty ``leagues[]`` block is
    not evidence of anything, so it does not raise. Failing on field absence
    would quarantine every payload that omits an optional block.
    """
    expected = league.espn_league_id
    if expected is None:
        return
    identified = {
        str(entry.get("id"))
        for entry in (payload.get("leagues") or [])
        if isinstance(entry, dict) and entry.get("id") is not None
    }
    if identified and expected not in identified:
        raise EspnIdentityError(
            f"{league.key}: scoreboard payload identifies leagues "
            f"{sorted(identified)}, expected {expected!r}"
        )


#: Status names ESPN uses for an event that is finished as a fixture but never
#: played to a result. ``state`` alone cannot separate them from a final: canceled
#: and postponed events arrive as ``state="post"`` and, worse, frequently carry
#: ``completed=false`` with placeholder ``"0"`` scores. Grading those as a 0-0
#: final invents a result; refusing them forever strands the refresh queue.
_CANCELLED_TOKENS = ("CANCEL", "ABANDON", "FORFEIT")
_POSTPONED_TOKENS = ("POSTPON",)


def _competition_status(competition: Dict[str, Any]) -> Status:
    """Map one competition's ``status.type`` block to a :class:`Status`.

    Order matters. The *name* is checked first because ESPN reuses
    ``state="post"`` for a canceled or postponed fixture; ``completed is False``
    is then honoured only as an explicit boolean, because minimal payloads (and
    synthetic tests) omit ``completed`` on genuine finals and ``None`` is not
    evidence that the game was unplayed.
    """
    name = str(nested(competition, "status", "type", "name") or "").upper()
    state = _state(competition)
    if any(token in name for token in _CANCELLED_TOKENS):
        return Status.CANCELLED
    if any(token in name for token in _POSTPONED_TOKENS):
        return Status.POSTPONED
    if state == "post":
        if nested(competition, "status", "type", "completed") is False:
            return Status.UNKNOWN
        return Status.FINAL
    if state == "pre":
        return Status.SCHEDULED
    if state == "in":
        return Status.LIVE
    return Status.UNKNOWN


_TEAM_REF_RE = re.compile(r"/teams/(\d+)")


def team_ref_id(team: Any) -> Optional[str]:
    """Team id from an explicit ``id`` or a core-API ``.../teams/{id}`` ref."""
    if not isinstance(team, dict):
        return None
    if team.get("id") is not None:
        return str(team["id"])
    match = _TEAM_REF_RE.search(str(team.get("$ref") or ""))
    return match.group(1) if match else None


def sides(competition: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Home/away competitors via ``homeAway`` markers — never array order."""
    competitors = competition.get("competitors") or []
    home = next((c for c in competitors if c.get("homeAway") == "home"), None)
    away = next((c for c in competitors if c.get("homeAway") == "away"), None)
    if home is None or away is None:
        raise EspnIdentityError(
            "competitors lack homeAway markers; refusing to infer sides from array order"
        )
    return home, away


def _competition(event: Dict[str, Any]) -> Dict[str, Any]:
    competitions = event.get("competitions") or []
    if not competitions:
        raise EspnParseError(f"event {event.get('id')} carries no competitions")
    return competitions[0]


def is_placeholder(competition: Dict[str, Any]) -> bool:
    for competitor in competition.get("competitors") or []:
        name = str(nested(competitor, "team", "displayName") or "").strip()
        team_id = team_ref_id(competitor.get("team") or {})
        if team_id and team_id.startswith("-"):
            return True
        if re.match(r"^(?:tbd|tba)(?:\s+#?\d+)?$|^(?:winner|loser)\s+of\b", name, re.I):
            return True
    return False


# ---------------------------------------------------------------------------
# Scoreboard parsing
# ---------------------------------------------------------------------------


@dataclass
class Scoreboard:
    games: List[Game] = field(default_factory=list)
    quotes: List[BookQuote] = field(default_factory=list)
    gaps: List[CoverageGap] = field(default_factory=list)


def parse_scoreboard(
    payload: Dict[str, Any], league: League, observed_utc: str
) -> Scoreboard:
    """Parse one scoreboard payload into games plus pre-tip named-book quotes."""
    _verify_league_identity(payload, league)
    observed = to_utc_z(observed_utc)
    result = Scoreboard()
    seen_events: set[str] = set()
    for event in payload.get("events") or []:
        if not isinstance(event, dict) or not event.get("id"):
            continue
        event_id = str(event["id"])
        if event_id in seen_events:
            continue
        try:
            competition = _competition(event)
        except EspnParseError as exc:
            result.gaps.append(CoverageGap(league.key, "competition", str(exc), event_id))
            continue
        if is_placeholder(competition):
            result.gaps.append(
                CoverageGap(league.key, "competitor", "unresolved bracket placeholder", event_id)
            )
            continue
        try:
            game = _game_from_event(event, competition, league)
        except (EspnIdentityError, EspnParseError, ValueError) as exc:
            result.gaps.append(CoverageGap(league.key, "game", str(exc), event_id))
            continue
        seen_events.add(event_id)
        result.games.append(game)
        quotes, gaps = _quotes_from_event(event, competition, game, observed)
        result.quotes.extend(quotes)
        result.gaps.extend(gaps)
    return result


def scoreboard_finals(
    payload: Dict[str, Any], league: League
) -> Tuple[List[Game], List[CoverageGap]]:
    """Official finals straight off a scoreboard payload — nothing else.

    The summary route costs one request per game; a 130-fixture NCAA Saturday
    needs ~130 of them to learn scores the scoreboard already published. This
    parser reads the same payload the live scan already fetched and returns
    **only** ``post`` events: a ``pre``/``in`` event is skipped silently, never
    returned as a scheduled game, so a caller cannot mistake a fixture for a
    final.

    Missing ``linescores`` do not disqualify a final. Plenty of ESPN mid-major
    and small-conference scoreboards publish an official final score with no
    period breakdown, and discarding those would throw away most of the
    history the rating fit needs. Period *contradictions* are different: if a
    non-empty breakdown does not add up to the final, the periods are dropped
    and a gap is recorded so ``/summary`` can repair it later.
    """
    _verify_league_identity(payload, league)
    games: List[Game] = []
    gaps: List[CoverageGap] = []
    seen_events: set[str] = set()
    for event in payload.get("events") or []:
        if not isinstance(event, dict) or not event.get("id"):
            continue
        event_id = str(event["id"])
        if event_id in seen_events:
            continue
        try:
            competition = _competition(event)
        except EspnParseError as exc:
            gaps.append(CoverageGap(league.key, "competition", str(exc), event_id))
            continue
        if _competition_status(competition) is not Status.FINAL:
            # Pre-tip, in-progress, or terminal-but-unplayed: this function's
            # contract is finals only, so a canceled 0-0 placeholder is skipped.
            continue
        if is_placeholder(competition):
            gaps.append(
                CoverageGap(league.key, "competitor", "unresolved bracket placeholder", event_id)
            )
            continue
        try:
            game = _game_from_event(event, competition, league)
            home, away = sides(competition)
            home_score = _score(home, event_id)
            away_score = _score(away, event_id)
        except (EspnIdentityError, EspnParseError, ValueError) as exc:
            gaps.append(CoverageGap(league.key, "game", str(exc), event_id))
            continue
        periods, period_gap = _periods(home, away, league, event_id)
        if period_gap:
            gaps.append(period_gap)
        if periods and (
            abs(sum(home_period for home_period, _ in periods) - home_score) > 0.5
            or abs(sum(away_period for _, away_period in periods) - away_score) > 0.5
        ):
            gaps.append(
                CoverageGap(
                    league.key,
                    "scoreboard_finals.linescore_mismatch",
                    "period sum contradicts final score; periods dropped",
                    event_id,
                )
            )
            periods = ()
        overtime = max(len(periods) - league.regulation_periods, 0) if periods else 0
        seen_events.add(event_id)
        game.status = Status.FINAL
        game.actual = ActualResult(
            home_score=home_score,
            away_score=away_score,
            periods=periods,
            overtime_periods=overtime,
        )
        games.append(game)
    return games, gaps


def _game_from_event(
    event: Dict[str, Any], competition: Dict[str, Any], league: League
) -> Game:
    home, away = sides(competition)
    home_id = team_ref_id(home.get("team") or {})
    away_id = team_ref_id(away.get("team") or {})
    if not home_id or not away_id:
        raise EspnIdentityError("competitor team reference cannot be resolved")
    raw_date = competition.get("date") or event.get("date")
    if not raw_date:
        raise EspnParseError("event carries no date")
    season = str(nested(event, "season", "year") or "")
    return Game(
        game_id=str(event["id"]),
        league=league.key,
        season=season,
        home_team_id=home_id,
        away_team_id=away_id,
        home_name=str(nested(home, "team", "displayName") or "").strip(),
        away_name=str(nested(away, "team", "displayName") or "").strip(),
        scheduled_utc=to_utc_z(raw_date),
        status=_competition_status(competition),
        neutral_site=bool(competition.get("neutralSite")),
        venue=str(nested(competition, "venue", "fullName") or ""),
    )


def _quotes_from_event(
    event: Dict[str, Any],
    competition: Dict[str, Any],
    game: Game,
    observed_utc: str,
) -> Tuple[List[BookQuote], List[CoverageGap]]:
    quotes: List[BookQuote] = []
    gaps: List[CoverageGap] = []
    offers = [offer for offer in (competition.get("odds") or []) if isinstance(offer, dict)]
    if not offers:
        gaps.append(
            CoverageGap(
                game.league,
                "pickcenter",
                "no odds offers on event",
                game.game_id,
                event_state_at(game, observed_utc),
            )
        )
        return quotes, gaps
    pre_match = game.status is Status.SCHEDULED and (
        parse_utc(observed_utc) < parse_utc(game.scheduled_utc)
    )
    declared_flags: List[Optional[bool]] = []
    for offer in offers:
        provider = offer.get("provider") or {}
        book = canonical_book(
            provider.get("displayName") or provider.get("name") or provider.get("id") or ""
        )
        if not book:
            gaps.append(
                CoverageGap(game.league, "pickcenter.provider", "offer without book", game.game_id)
            )
            continue
        common = {
            "game_id": game.game_id,
            "book": book,
            "observed_utc": observed_utc,
            "provider": "espn",
            "pre_match": pre_match,
        }
        market_quotes, market_gaps, market_declared = _book_market_quotes(
            offer, common, game.league
        )
        quotes.extend(market_quotes)
        gaps.extend(market_gaps)
        declared_flags.extend(market_declared)
    _normalize_main_lines(quotes, declared_flags)
    return quotes, gaps


#: Tokens that name both-teams-to-score in any of the provider's spellings.
BTTS_TOKENS = ("both teams to score", "bothteamstoscore", "both_teams", "btts")


def odds_item_census(items: Any) -> Dict[str, Any]:
    """Every key the core ``/odds`` feed puts on an item, and what that implies.

    The probe used to record only ``offers``/``providers``/``has_open`` and so
    could not show a market family it was not already looking for — which is how
    "ESPN does not quote both-teams-to-score" survived as a belief while
    ``propBets`` sat in the payload. This enumerates instead of assuming: full
    key set, the sub-keys of any price-surface reference, and any string that
    names both-teams-to-score in the payload as fetched.

    Prop *type* names live behind a second URL, so they are reported as refs for
    a later fetch rather than resolved here.
    """
    families: set = set()
    betting_odds_keys: set = set()
    refs: List[str] = []
    tokens: set = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        families.update(str(key) for key in item)
        betting = item.get("bettingOdds")
        if isinstance(betting, dict):
            betting_odds_keys.update(str(key) for key in betting)
        for key in MARKET_REF_KEYS:
            value = item.get(key)
            if isinstance(value, dict):
                ref = value.get("$ref") or value.get("ref") or value.get("href")
                if isinstance(ref, str):
                    refs.append(ref)
            elif isinstance(value, str):
                refs.append(value)
        for name, value in _string_leaves(item):
            haystack = f"{name} {value}".lower()
            if any(token in haystack for token in BTTS_TOKENS):
                tokens.add(name)
    return {
        "item_keys": sorted(families),
        "betting_odds_keys": sorted(betting_odds_keys),
        "market_refs": sorted(set(refs))[:8],
        "btts_tokens": sorted(tokens),
        "btts_quoted": bool(tokens),
    }


def _string_leaves(node: Any, depth: int = 4, name: str = "") -> List[Tuple[str, str]]:
    """``(key, string)`` pairs at or below ``node``, bounded by ``depth``."""
    if depth <= 0:
        return []
    found: List[Tuple[str, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str):
                found.append((str(key), value))
            else:
                found.extend(_string_leaves(value, depth - 1, str(key)))
    elif isinstance(node, list):
        for value in node:
            found.extend(_string_leaves(value, depth - 1, name))
    return found


#: The markets this pipeline tracks end to end: parsed, covered by the probe,
#: admitted by lane permission, and carried on a receipt. One tuple so a new
#: market cannot be added to three lists out of four — which is exactly how the
#: surface stayed at three while the book quoted 101 types.
#:
#: ``moneyline_draw`` is a *measurement* of the draw price, not a market: soccer
#: moneyline is refused without it, and ``lane_permission`` discards it before
#: granting anything.
TRACKED_MARKETS: Tuple[str, ...] = (
    "moneyline",
    "moneyline_draw",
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

#: DraftKings prop-board type ids seen in the live feed (2026-12-19 census).
#: Only the ones this file can name unambiguously are listed; everything else is
#: reported by name as observed, never mapped to a market we do not grade.
PROP_TYPE_IDS = {
    "152": "both_teams_to_score",
    "262": "both_teams_to_score_2h",
    "284": "correct_score",
    "72": "total_1h",
    "73": "moneyline_1h",
}


def fractional_price(text: Any) -> Optional[float]:
    """Decimal odds from a fractional display string: ``"2/5"`` -> ``1.40``.

    ESPN publishes prop-board and Bet 365 prices as fractions (``"16/1"``,
    ``"13/10"``) with the decimal alongside only sometimes. A fraction that does
    not parse is ``None`` — never a guess, never 1.0.
    """
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    if raw.upper() in ("EVS", "EVENS"):
        return 2.0
    match = re.fullmatch(r"\s*(\d+)\s*[/:]\s*(\d+)\s*", raw)
    if not match:
        return None
    num, den = int(match.group(1)), int(match.group(2))
    if den == 0:
        return None
    return round(1.0 + num / den, 6)


def _prop_entry_type(entry: Dict[str, Any]) -> Tuple[str, str]:
    """``(type_id, type_name)`` for one prop-board entry, or ``("","")``."""
    kind = entry.get("type")
    if isinstance(kind, dict):
        return str(kind.get("id") or ""), str(kind.get("name") or "")
    if isinstance(kind, str):
        return "", kind
    return "", str(entry.get("name") or "")


#: Side labels a prop row may carry. Only these are read; anything else is "no
#: label", never a guess. ``over``/``under`` name a two-sided line, ``yes``/``no``
#: a proposition.
PROP_SIDES = {"over": "over", "o": "over", "under": "under", "u": "under",
              "yes": "yes", "y": "yes", "no": "no", "n": "no"}

#: Which labels a family must use for its rows to mean anything. BTTS is quoted
#: as yes/no; a row labelled ``over`` on a BTTS market is the anonymous prop-board
#: shape, and recording it as "over" would put a price in the book that is not a
#: bet anyone can place. Those rows are dropped, not renamed.
FAMILY_SIDE_LABELS = {
    "btts": {"yes", "no"},
    "btts_1h": {"yes", "no"},
    "btts_2h": {"yes", "no"},
    "double_chance": {"home", "draw", "away", "1x", "x2", "12"},
}
LINE_SIDE_LABELS = {"over", "under"}


def prop_row_side(entry: Dict[str, Any]) -> Optional[str]:
    """The row's own side label, normalised, or ``None`` when it names none."""
    side = entry.get("side")
    if not isinstance(side, str):
        return None
    return PROP_SIDES.get(side.strip().lower())


def labelled_prop_quotes(entries: Any, *, limit: int = 40) -> List[Dict[str, Any]]:
    """Group prop rows into quotes using only the labels the page supplies.

    A row is usable when it says which side it prices and how much it costs. Two
    rows that name the same type and line from opposite sides become one
    two-sided quote — which is what a market is, and what a price comparison
    needs. A row with no side label is dropped: the board's BTTS rows all say
    ``over``, so they can never pair up, and that is the honest outcome rather
    than a coin flip about which one is Yes.

    The price is taken from the phase the page publishes (``current`` preferred,
    then ``close``, then ``open``), decimal if numeric, otherwise the fractional
    display converted. Nothing is averaged across phases.
    """
    if not isinstance(entries, (list, tuple)):
        return []
    groups: Dict[tuple, Dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        side = prop_row_side(entry)
        if side is None:
            continue
        type_id, type_name = _prop_entry_type(entry)
        if not type_name and not type_id:
            continue
        price = None
        for phase in ("current", "close", "open"):
            block = entry.get(phase)
            if not isinstance(block, dict):
                continue
            value = block.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if value > 1:
                    price = float(value)
                    break
                continue
            converted = fractional_price(block.get("displayValue") or block.get("summary"))
            if converted is not None:
                price = converted
                break
        if price is None:
            continue
        target = entry.get("target")
        line = float(target) if isinstance(target, (int, float)) and not isinstance(target, bool) else None
        family = classify_market_family(type_name, type_id)
        allowed = FAMILY_SIDE_LABELS.get(family, LINE_SIDE_LABELS)
        if side not in allowed:
            continue
        key = (family, type_id, line)
        row = groups.setdefault(
            key,
            {"family": family, "type_id": type_id, "type_name": type_name, "line": line, "sides": {}},
        )
        # Opposite sides of the same line are the point; a repeat of the same side
        # keeps the first price rather than silently overwriting it.
        row["sides"].setdefault(side, price)
    out = []
    for row in groups.values():
        out.append({**row, "two_sided": len(row["sides"]) >= 2})
    out.sort(key=lambda row: (row["family"], row["type_id"], -1.0 if row["line"] is None else row["line"]))
    return out[:limit]


def entry_shapes(items: Any, *, limit: int = 3) -> List[Dict[str, Any]]:
    """Up to ``limit`` distinct row shapes from one page, each bounded."""
    if not isinstance(items, (list, tuple)):
        return []
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for entry in items:
        if len(out) >= limit or not isinstance(entry, dict):
            continue
        type_id, type_name = _prop_entry_type(entry)
        if not type_name and not type_id:
            continue
        paths = _entry_shape(entry)
        signature = (type_id, type_name, tuple(paths))
        if signature in seen:
            continue
        seen.add(signature)
        out.append({"type_id": type_id, "type": type_name, "paths": paths})
    return out


def _entry_shape(entry: Dict[str, Any], *, limit: int = 24, depth: int = 3) -> List[str]:
    """Dotted ``path:type`` names inside one board row, bounded.

    The rows are the reason this exists. On 2026-12-20 every sampled BTTS row
    came back as ``{"type_id": "152", "side": null, "prices": []}`` — the type was
    there and the price was nowhere we looked, so a deeper sweep bought more rows
    and still no price. The path names say where the price *is* without needing
    another guess or another day: a shape with ``current.value:float`` is one the
    parser already reads, and a shape with ``current.odds:str`` is one it does not.
    """
    out: List[str] = []

    def walk(node: Any, prefix: str, level: int) -> None:
        if len(out) >= limit or level > depth:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                child = f"{prefix}.{key}" if prefix else str(key)
                if isinstance(value, (dict, list)):
                    if child.split(".")[-1] not in ("type", "provider", "team", "athlete"):
                        out.append(f"{child}:{type(value).__name__}")
                    walk(value, child, level + 1)
                else:
                    out.append(f"{child}:{type(value).__name__}")
                if len(out) >= limit:
                    return
        elif isinstance(node, list) and node and isinstance(node[0], dict):
            walk(node[0], f"{prefix}[]", level + 1)

    walk(entry, "", 0)
    return out


def prop_page_census(payload: Any) -> Dict[str, Any]:
    """What one prop-board page contains, counted rather than assumed.

    The board is the only place ESPN quotes both-teams-to-score, and it arrives
    through a ``$ref`` this repo never followed. Paths are not assumed: an entry
    counts as a prop when it names a type, and prices are read wherever the page
    puts them (``value`` beside ``displayValue``/``summary``), so a shape change
    reduces to a lower count instead of a silent zero.

    Two facts the live board forces on any consumer: BTTS arrives as **two
    entries with the same type and side ``over``** (2026-12-19 census), so Yes and
    No are distinguished by position, not by a label — a parser that invents a
    side would be inventing a bet. ``side_labelled`` records whether the page
    actually told us, and it is ``False`` on every page seen so far.
    """
    items: List[Any] = []
    if isinstance(payload, dict):
        for key in ("items", "propBets", "entries"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                items = candidate
                break
        if not items and isinstance(payload.get("props"), list):
            items = payload["props"]
    elif isinstance(payload, list):
        items = payload

    types: Dict[str, int] = {}
    type_ids: Dict[str, str] = {}
    btts_entries: List[Dict[str, Any]] = []
    # At most two priced rows per type, which is exactly the shape of a Yes/No or
    # Over/Under pair. A census that keeps only counts cannot answer "what did the
    # board quote" once the response is gone, and the board is the only place
    # some markets are ever quoted. Bounded by type count, so a 36-page board
    # costs kilobytes rather than megabytes.
    type_samples: Dict[str, List[Dict[str, Any]]] = {}
    sides_seen: set = set()
    btts_sides: List[str] = []
    priced = 0
    for entry in items:
        if not isinstance(entry, dict):
            continue
        type_id, type_name = _prop_entry_type(entry)
        if not type_name and not type_id:
            continue
        name = type_name or f"type:{type_id}"
        types[name] = types.get(name, 0) + 1
        if type_id:
            type_ids[name] = type_id
        prices: List[Dict[str, Any]] = []
        for key, value in entry.items():
            if not isinstance(value, dict):
                continue
            fraction = value.get("displayValue") or value.get("summary")
            decimal = value.get("value")
            if fraction is None and decimal is None:
                continue
            prices.append(
                {
                    "phase": key,
                    "decimal": decimal if isinstance(decimal, (int, float)) else None,
                    "display": fraction,
                    "from_fraction": fractional_price(fraction),
                }
            )
        if prices:
            priced += 1
        side = entry.get("side")
        samples = type_samples.setdefault(name, [])
        if prices and len(samples) < 2:
            target = entry.get("target")
            samples.append(
                {
                    "side": side if isinstance(side, str) else None,
                    "target": target if isinstance(target, (int, float)) else None,
                    "prices": prices,
                }
            )
        if isinstance(side, str) and side.strip():
            sides_seen.add(side.strip())
        haystack = f"{type_name} {type_id}".lower()
        if any(token in haystack for token in BTTS_TOKENS) or type_id in ("152", "262"):
            if isinstance(side, str) and side.strip():
                btts_sides.append(side.strip())
            btts_entries.append(
                {
                    "type_id": type_id,
                    "type": type_name,
                    "side": side if isinstance(side, str) else None,
                    "prices": prices,
                }
            )

    page_count = None
    page_index = None
    if isinstance(payload, dict):
        for key, target in (("pageCount", "page_count"), ("pageIndex", "page_index")):
            value = payload.get(key)
            if isinstance(value, int):
                if target == "page_count":
                    page_count = value
                else:
                    page_index = value
    return {
        "entries": len(items),
        "priced_entries": priced,
        "types": dict(sorted(types.items())),
        "type_ids": type_ids,
        "type_samples": {key: rows for key, rows in sorted(type_samples.items()) if rows},
        "labelled_quotes": labelled_prop_quotes(items),
        # Where the price lives, not what it is: a bounded sample of row shapes so
        # a capture can be read after the fact instead of re-fetched on a hunch.
        "entry_shapes": entry_shapes(items),
        "btts_present": bool(btts_entries),
        "btts_entries": btts_entries[:4],
        "btts_count": len(btts_entries),
        # Yes/No arrive as two entries with the SAME side ("over"), so a page is
        # only side-labelled when its BTTS entries disagree — which none has yet.
        "btts_sides": sorted(set(btts_sides)),
        "side_labelled": len(set(btts_sides)) > 1,
        "page_count": page_count,
        "page_index": page_index,
    }


def prop_board_sweep(
    fetch: Any,
    ref: str,
    *,
    max_pages: int = 3,
) -> Dict[str, Any]:
    """Follow a ``propBets`` ``$ref`` for at most ``max_pages`` pages.

    Honest by construction: the board runs to 50-63 pages on a single top-flight
    fixture, so a capped sweep is a *sample*, and BTTS sitting deep in it means a
    short sweep can miss a market that exists. Coverage is reported as the
    fraction actually read, so the next reader can tell "not there" from "not
    looked at" — the distinction this whole thread turned on.
    """
    census: Dict[str, Any] = {
        "ref": ref,
        "pages_fetched": 0,
        "pages_total": None,
        "coverage": None,
        "entries": 0,
        "types": {},
        "type_ids": {},
        "type_samples": {},
        "labelled_quotes": [],
        "entry_shapes": [],
        "btts_present": False,
        "btts_count": 0,
        "btts_entries": [],
        "btts_sides": [],
        "side_labelled": False,
        "errors": [],
    }
    if not ref:
        return census
    seen_types: Dict[str, int] = {}
    seen_ids: Dict[str, str] = {}
    merged_samples: Dict[str, List[Dict[str, Any]]] = {}
    seen_quotes: set = set()
    # Shapes and quotes merge ACROSS pages, not per page: with 200 pages the
    # last page read is not the page a market lives on, and a per-page variable
    # carried out of the loop describes only the final page. Measured on the
    # 2026-12-20 capture: esp.1 surfaces BTTS inside page 3 of 8-10, so a sweep
    # that kept the last page's rows would have reported another market's shape.
    shapes: List[Dict[str, Any]] = []
    quotes: List[Dict[str, Any]] = []
    btts: List[Dict[str, Any]] = []
    # The board's own paging key, read from the ref rather than assumed: the live
    # feed answers ``page=N`` and ignores ``pageSize``/``limit`` (25 per page,
    # fixed), while an internal caller may hand us a ``pageIndex=`` ref.
    if "pageIndex=" in ref:
        param = "pageIndex"
    elif re.search(r"[?&]page=", ref):
        param = "page"
    else:
        param = "page"
    base = re.sub(rf"([?&]){param}=\d+", "", ref)
    joiner = "&" if "?" in base else "?"
    for page in range(max(int(max_pages), 0)):
        url = f"{base}{joiner}{param}={page}"
        try:
            payload = fetch(url)
        except Exception as exc:  # a probe never fails a lane
            census["errors"].append(f"page {page}: {exc}")
            break
        page_census = prop_page_census(payload)
        census["pages_fetched"] += 1
        if page_census["page_count"] is not None:
            census["pages_total"] = page_census["page_count"]
        census["entries"] += page_census["entries"]
        for name, count in page_census["types"].items():
            seen_types[name] = seen_types.get(name, 0) + count
        seen_ids.update(page_census["type_ids"])
        # Keep the prices, not only the counts: two rows per type is the shape of
        # a Yes/No pair, and the response is gone the moment this returns.
        shapes.extend(page_census.get("entry_shapes") or [])
        quotes.extend(page_census.get("labelled_quotes") or [])
        for name, rows in (page_census.get("type_samples") or {}).items():
            kept = merged_samples.setdefault(name, [])
            for row in rows:
                if len(kept) < 2 and row not in kept:
                    kept.append(row)
        if page_census["btts_count"]:
            census["btts_present"] = True
            census["btts_count"] += page_census["btts_count"]
            btts.extend(page_census["btts_entries"])
            census["side_labelled"] = census["side_labelled"] or page_census["side_labelled"]
        if page_census["page_count"] is not None and page + 1 >= page_census["page_count"]:
            break
        if page_census["entries"] == 0:
            break
    census["types"] = dict(sorted(seen_types.items()))
    census["type_ids"] = seen_ids
    census["type_samples"] = {k: v for k, v in sorted(merged_samples.items()) if v}
    for shape in shapes:
        if len(census["entry_shapes"]) >= 6:
            break
        if shape not in census["entry_shapes"]:
            census["entry_shapes"].append(shape)
    # Quotes merged across pages, keyed by (family, type, line, side-set) so a
    # page that repeats a row does not inflate the count.
    for quote in quotes:
        key = (quote["family"], quote["type_id"], quote["line"], tuple(sorted(quote["sides"])))
        if key not in seen_quotes and len(census["labelled_quotes"]) < 60:
            seen_quotes.add(key)
            census["labelled_quotes"].append(quote)
    census["btts_entries"] = btts[:4]
    census["btts_sides"] = sorted({side for entry in btts for side in [entry.get("side")] if isinstance(side, str)})
    if census["pages_total"]:
        census["coverage"] = round(census["pages_fetched"] / census["pages_total"], 4)
    return census


#: Every market family the provider has been observed to quote, and the three
#: gates that stand between "quoted" and "traded". Built from the 2026-12-19
#: census: 24 prop types on one EPL fixture, Bet 365's own market block, and the
#: three markets the parser reads. ``needs`` is the specific thing missing, so a
#: family is never dismissed as "not supported" without saying what support means.
#:
#: ``parsed``   the parser produces quotes for it today
#: ``graded``   resolve_outcome can settle it from data we already keep
#: ``priced``   an engine in this repo can produce a probability for it
MARKET_GATES: Dict[str, Dict[str, Any]] = {
    "moneyline": {"parsed": True, "graded": True, "priced": True, "needs": ""},
    "moneyline_draw": {"parsed": True, "graded": True, "priced": True, "needs": ""},
    "spread": {"parsed": True, "graded": True, "priced": True, "needs": ""},
    "total": {"parsed": True, "graded": True, "priced": True, "needs": ""},
    "btts": {
        # Bet 365 keys its own sides (``preMatchBothTeamsToScoreYes/No``), so a
        # keyed block is priced. The DraftKings prop board ships two rows with no
        # side label and that shape still refuses: "the shorter decimal is Yes"
        # inverts whenever No is the favourite.
        "parsed": True,
        "graded": True,
        "priced": True,
        "needs": "a side label on the prop board, or a keyed block; type 152's two anonymous rows still refuse",
    },
    "btts_2h": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "half-time scorelines are captured in game_details now; no parser or grader reads them",
    },
    "double_chance": {
        "parsed": False,
        "graded": True,
        "priced": True,
        "needs": "a parser for the doubleChance block or the prop type, and a market entry",
    },
    "draw_no_bet": {"parsed": False, "graded": True, "priced": True, "needs": "parser + market entry"},
    "correct_score": {
        "parsed": False,
        "graded": True,
        "priced": True,
        "needs": "parser; the score matrix already carries the whole distribution",
    },
    "team_total": {
        "parsed": False,
        "graded": True,
        "priced": True,
        "needs": "parser (lines ride in current.target) + market entry",
    },
    "odd_even": {"parsed": False, "graded": True, "priced": True, "needs": "parser + market entry"},
    "asian_handicap": {
        "parsed": False,
        "graded": True,
        "priced": True,
        "needs": "the goal line is captured but booked as a total; the asian_handicap label is unused and quarter lines stay pending by rule",
    },
    "first_half_total": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "half-time scorelines are captured in game_details now; no parser or grader reads them",
    },
    "first_half_moneyline": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "half-time scorelines are captured in game_details now; no parser or grader reads them",
    },
    "corners": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "corner counts are captured in game_details now; no parser, grader or model reads them",
    },
    "cards": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "card counts are captured in game_details now; no parser, grader or model reads them",
    },
    "goalscorer": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "player-level box score is captured in game_details now; no parser or per-player model exists",
    },
    "player_prop": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "a per-player model; the basketball box score is stored, the model does not exist",
    },
    "clean_sheet": {
        "parsed": False,
        "graded": True,
        "priced": True,
        "needs": "parser; derivable from the same score matrix",
    },
    "ht_ft": {
        "parsed": False,
        "graded": False,
        "priced": False,
        "needs": "half-time scorelines are captured in game_details now; no parser or grader reads them",
    },
}

#: Tokens that map an observed provider string onto a ``MARKET_GATES`` family.
MARKET_FAMILY_TOKENS: Tuple[Tuple[str, str], ...] = (
    # Order matters: the first token that matches wins, and "both teams to score"
    # alone would swallow both halves. A 1st-half BTTS price classified as
    # full-game btts is a quote that could be graded against a different market.
    ("both teams to score - 1st half", "btts_1h"),
    ("both teams to score 1st half", "btts_1h"),
    ("both teams to score - 2nd", "btts_2h"),
    ("both teams to score 2nd", "btts_2h"),
    ("both teams to score", "btts"),
    ("bothteamstoscore", "btts"),
    ("btts", "btts"),
    ("double chance", "double_chance"),
    ("doublechance", "double_chance"),
    ("draw no bet", "draw_no_bet"),
    ("correct score", "correct_score"),
    ("team total", "team_total"),
    ("odd/even", "odd_even"),
    ("odd-even", "odd_even"),
    ("oddoreven", "odd_even"),
    ("clean sheet", "clean_sheet"),
    ("goalscorer", "goalscorer"),
    ("to score", "goalscorer"),
    ("assists", "player_prop"),
    ("tackles", "player_prop"),
    ("saves", "player_prop"),
    ("corner", "corners"),
    ("cards", "cards"),
    ("goal line", "asian_handicap"),
    ("goalline", "asian_handicap"),
    ("1st half", "first_half_total"),
    ("1sthalf", "first_half_total"),
    ("first half", "first_half_total"),
    ("half time/full time", "ht_ft"),
    # ESPN prints "Half Time or Full Time"; the slash-only token left it unclassified
    # while the ``ht_ft`` gate sat in the registry waiting for it.
    ("half time or full time", "ht_ft"),
    ("ht/ft", "ht_ft"),
)


def classify_market_family(name: str, type_id: str = "") -> str:
    """Map an observed market or prop-type name onto a gate family."""
    token = f"{name} {type_id}".strip().lower()
    if type_id and str(type_id) in PROP_TYPE_FAMILIES:
        return PROP_TYPE_FAMILIES[str(type_id)]
    for needle, family in MARKET_FAMILY_TOKENS:
        if needle in token:
            return family
    return "unclassified"


def market_surface_census(
    items: Any,
    *,
    prop_types: Optional[Dict[str, int]] = None,
    betting_odds: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Every market family on offer, and the gate that stands in the way of each.

    Counting only what the parser reads is how a three-market system reports
    three markets forever. This walks what the payload *offers* — the item's own
    keys, Bet 365's ``bettingOdds`` block, and prop types from a board sweep —
    then classifies each against ``MARKET_GATES``. A family is reported with the
    specific missing piece, so "unrestricted" becomes a list of work rather than
    a slogan.
    """
    families: Dict[str, Dict[str, Any]] = {}

    def _note(family: str, source: str, label: str) -> None:
        row = families.setdefault(
            family,
            {
                "family": family,
                "labels": [],
                "sources": [],
                "gate": MARKET_GATES.get(
                    family,
                    {"parsed": False, "graded": False, "priced": False,
                     "needs": "not yet classified — no gate rule exists for this family"},
                ),
            },
        )
        if source not in row["sources"]:
            row["sources"].append(source)
        if label and label not in row["labels"]:
            row["labels"].append(label)

    board_refs = 0
    for item in items or []:
        if not isinstance(item, dict):
            continue
        for key, value in item.items():
            if not isinstance(value, dict):
                continue
            if key == "bettingOdds":
                # One book's own market block: enumerate its children, not the key.
                for sub in value:
                    _note(classify_market_family(str(sub)), "betting_odds", str(sub))
                continue
            if key in MARKET_REF_KEYS:
                if isinstance(value.get("$ref"), str) or isinstance(value.get("ref"), str):
                    board_refs += 1
                continue
            if key in ("provider", "details", "link", "links", "current", "odds", "hasOdds",
                       "homeTeamOdds", "awayTeamOdds", "drawOdds", "spread", "overUnder"):
                continue
            family = classify_market_family(key)
            if family != "unclassified" or key in KNOWN_MARKET_KEYS:
                _note(family if family != "unclassified" else key, "core_odds", key)
    for key in betting_odds or {}:
        family = classify_market_family(str(key))
        _note(family, "betting_odds", str(key))
    if board_refs:
        for row in families.values():
            row.setdefault("sources", [])
        # the board is a source, not a family: recorded separately so it cannot
        # masquerade as a market nobody priced
    for name, count in (prop_types or {}).items():
        # A page that carries a type id but no type name (``type:<id>``) is still
        # classifiable: the id is the more reliable half of the pair, and a name
        # is what the board sometimes omits. Reading the name alone reported an
        # id-only board as "unclassified".
        match = re.fullmatch(r"type:(\w+)", str(name))
        family = classify_market_family(
            "" if match else str(name), match.group(1) if match else ""
        )
        row = families.get(family)
        _note(family, "prop_board", str(name))
        families[family]["count"] = families[family].get("count", 0) + int(count)

    rows = sorted(families.values(), key=lambda row: row["family"])
    for row in rows:
        gate = row["gate"]
        row["ready"] = bool(gate.get("parsed") and gate.get("graded") and gate.get("priced"))
        row["blockers"] = [
            label
            for label, key in (("parser", "parsed"), ("grader", "graded"), ("model", "priced"))
            if not gate.get(key)
        ]
    return {
        "mode": "market_surface",
        "families": rows,
        "totals": {
            "families": len(rows),
            "ready": sum(1 for row in rows if row["ready"]),
            "blocked": sum(1 for row in rows if not row["ready"]),
            "prop_board_refs": board_refs,
        },
        "note": (
            "a family is 'ready' only when a parser produces its quotes, the grader settles it "
            "from data we keep, and an engine can price it; everything else names the gate"
        ),
    }



#: Type ids observed in the live prop board, mapped to a gate family. Kept as
#: data because the board grows: a new id must either be listed here or fall to
#: ``unclassified`` and be reported, never silently dropped.
PROP_TYPE_FAMILIES: Dict[str, str] = {
    "37": "goalscorer", "38": "goalscorer", "230": "goalscorer", "279": "goalscorer",
    "39": "to_score_multi", "40": "to_score_multi",
    "72": "first_half_total", "73": "first_half_moneyline", "74": "first_half_spread",
    "75": "quarter_market", "76": "quarter_market", "77": "quarter_market",
    "78": "quarter_market", "79": "quarter_market", "80": "quarter_market",
    "81": "quarter_market", "82": "quarter_market", "83": "quarter_market",
    "84": "quarter_market", "85": "quarter_market", "86": "quarter_market",
    "1": "player_milestone", "2": "player_milestone", "3": "player_milestone",
    "4": "player_milestone", "6": "player_milestone", "218": "player_milestone",
    "219": "player_milestone", "220": "player_milestone", "221": "player_milestone",
    "222": "player_milestone", "223": "player_milestone", "224": "player_milestone",
    "87": "player_combo", "88": "player_combo", "89": "player_combo",
    "90": "player_combo", "225": "player_combo", "226": "player_combo",
    "227": "player_combo", "92": "double_double", "93": "double_double",
    "94": "first_basket", "96": "first_fg_scorer", "97": "first_fg_scorer",
    "98": "team_total_points", "99": "team_total_points", "101": "team_threes",
    "150": "first_goal_team", "152": "btts", "153": "overtime",
    "154": "odd_even", "261": "btts_1h", "262": "btts_2h",
    "253": "team_total", "255": "team_total_1h", "300": "exact_team_total",
    "256": "clean_sheet", "282": "double_chance", "283": "ht_ft", "284": "correct_score",
    "285": "first_goal_method", "286": "second_half_moneyline", "287": "to_score_half",
    "288": "to_score_half", "289": "to_win_both_halves", "290": "win_by_two",
    "297": "exact_goals", "298": "total_goals_bands", "301": "win_from_behind",
    "272": "to_score_both_halves", "273": "outscore_opposition", "311": "team_odd_even",
    "208": "player_tackles", "264": "player_cards", "265": "player_cards",
    "281": "player_cards", "266": "player_shots", "267": "player_shots",
    "275": "player_shots", "276": "player_shots", "277": "player_shots",
    "278": "player_shots", "268": "player_offsides", "269": "player_fouls",
    "270": "player_fouls", "271": "gk_saves",
    "254": "first_corner", "257": "corners_total", "259": "last_corner",
    "260": "team_corners", "258": "corner_handicap", "302": "corners_total",
    "303": "corners_total", "304": "team_corners", "305": "team_corners",
    "293": "corner_race", "294": "corner_race", "295": "corner_race", "296": "corner_race",
    "308": "first_goal_team",
}

_HALF_NEED = "half-time scorelines are captured in game_details now; no parser or grader reads them"
_BOX_NEED = "corner and card counts are captured in game_details now; no parser, grader or model reads them"
_PLAYER_NEED = "player-level box score and a per-player model"

MARKET_GATES.update(
    {
        "btts_1h": {"parsed": False, "graded": False, "priced": False, "needs": _HALF_NEED},
        "to_score_multi": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "first_half_spread": {"parsed": False, "graded": False, "priced": False, "needs": _HALF_NEED},
        "second_half_moneyline": {"parsed": False, "graded": False, "priced": False, "needs": _HALF_NEED},
        "to_score_half": {"parsed": False, "graded": False, "priced": False, "needs": _HALF_NEED},
        "to_score_both_halves": {"parsed": False, "graded": False, "priced": False, "needs": _HALF_NEED},
        "to_win_both_halves": {"parsed": False, "graded": False, "priced": False, "needs": _HALF_NEED},
        "team_total_1h": {"parsed": False, "graded": False, "priced": False, "needs": _HALF_NEED},
        "exact_team_total": {"parsed": False, "graded": True, "priced": True, "needs": "parser + market entry; the score matrix carries the distribution"},
        "exact_goals": {"parsed": False, "graded": True, "priced": True, "needs": "parser + market entry; the matrix carries it"},
        "total_goals_bands": {"parsed": False, "graded": True, "priced": True, "needs": "parser + market entry; the matrix carries it"},
        "win_by_two": {"parsed": False, "graded": True, "priced": True, "needs": "parser + market entry"},
        "win_from_behind": {"parsed": False, "graded": False, "priced": False, "needs": "the goal timeline is captured in game_details now; no parser reads it"},
        "outscore_opposition": {"parsed": False, "graded": False, "priced": False, "needs": "a settlement definition — 'outscore' is not one margin"},
        "team_odd_even": {"parsed": False, "graded": True, "priced": True, "needs": "parser + market entry"},
        "first_goal_team": {"parsed": False, "graded": False, "priced": False, "needs": "the goal timeline is captured in game_details now; no parser reads it"},
        "first_goal_method": {"parsed": False, "graded": False, "priced": False, "needs": "the timeline is captured in game_details now; how each goal was scored is not"},
        "first_corner": {"parsed": False, "graded": False, "priced": False, "needs": _BOX_NEED},
        "last_corner": {"parsed": False, "graded": False, "priced": False, "needs": _BOX_NEED},
        "corners_total": {"parsed": False, "graded": False, "priced": False, "needs": _BOX_NEED},
        "team_corners": {"parsed": False, "graded": False, "priced": False, "needs": _BOX_NEED},
        "corner_handicap": {"parsed": False, "graded": False, "priced": False, "needs": _BOX_NEED},
        "corner_race": {"parsed": False, "graded": False, "priced": False, "needs": _BOX_NEED + ", in order"},
        "player_cards": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "player_shots": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "player_tackles": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "player_fouls": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "player_offsides": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "gk_saves": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "quarter_market": {"parsed": False, "graded": False, "priced": False, "needs": "a period-level settlement rule and a quarter model (period scores are stored)"},
        "team_total_points": {"parsed": False, "graded": False, "priced": False, "needs": "a parser and a market entry; team scores are stored"},
        "team_threes": {"parsed": False, "graded": False, "priced": False, "needs": "3-point makes are in game_details now; no parser and no model"},
        "first_basket": {"parsed": False, "graded": False, "priced": False, "needs": "the scoring timeline is captured in game_details now; no parser reads it"},
        "first_fg_scorer": {"parsed": False, "graded": False, "priced": False, "needs": "the scoring timeline is captured in game_details now; no parser reads it"},
        "overtime": {"parsed": False, "graded": False, "priced": False, "needs": "a settlement rule over overtime_periods, which is stored"},
        "player_milestone": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "player_combo": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
        "double_double": {"parsed": False, "graded": False, "priced": False, "needs": _PLAYER_NEED},
    }
)


def btts_side_labels(rows: Any) -> Dict[str, Any]:
    """Which of the two both-teams-to-score rows is Yes — and refuse to guess.

    The live board publishes two rows per fixture with the same type (152), the
    same side ("over") and no label; the 2026-12-20 census recorded "shorter
    decimal = yes" as an *assumption*, which is the dangerous kind of knowledge:
    it is right whenever Yes is favoured and inverts the moment No is (a low-total
    fixture, or a game already 1-0 in play). An inverted leg is not a bad bet, it
    is a bet on the other side of the book.

    So this returns ``labelled: False`` with the reason, and only names a side
    when the payload itself distinguishes the rows.
    """
    labelled: List[Dict[str, Any]] = []
    unlabelled = 0
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        label = ""
        for field_name in ("side", "label", "name", "shortName", "abbreviation", "displayName"):
            value = row.get(field_name)
            if isinstance(value, str) and value.strip() and value.strip().lower() not in ("over", "under"):
                label = value.strip()
                break
        if label:
            labelled.append({"label": label, "row": row})
        else:
            unlabelled += 1
    if len(labelled) >= 2:
        return {"labelled": True, "sides": labelled, "unlabelled": unlabelled, "reason": ""}
    # A price-keyed block needs no label guess: ``preMatchBothTeamsToScoreYes``
    # names its own side.
    keyed = btts_sides_from_keys(rows)
    if keyed is not None:
        return {"labelled": True, "sides": keyed, "unlabelled": unlabelled, "reason": "keyed"}
    return {
        "labelled": False,
        "sides": [],
        "unlabelled": unlabelled,
        "reason": (
            "both rows carry the same type and side and no label; 'shorter decimal = yes' is an "
            "assumption that inverts whenever No is favoured, so no side is named"
        ),
    }


_BTTS_KEY = re.compile(r"both_?teams_?to_?score_?(?P<side>yes|no)", re.IGNORECASE)


def btts_sides_from_keys(node: Any) -> Optional[List[Dict[str, Any]]]:
    """Both-teams-to-score sides read from key names, which cannot be ambiguous.

    Bet 365 keys its markets (``preMatchBothTeamsToScoreYes``); a key that says
    ``yes`` or ``no`` is a label, unlike the prop board's two anonymous rows. This
    is the only path that may name a side without a payload label, and it works
    because the *provider* named it.
    """
    if not isinstance(node, dict):
        return None
    found: Dict[str, Any] = {}
    for key, value in node.items():
        match = _BTTS_KEY.search(str(key))
        if not match:
            continue
        side = match.group("side").lower()
        price = _betting_odds_value(value)
        if price is not None:
            found[side] = price
    if {"yes", "no"} <= set(found):
        return [
            {"label": "yes", "price": found["yes"]},
            {"label": "no", "price": found["no"]},
        ]
    return None


def _is_soccer(league_key: str) -> bool:
    return league_key in LEAGUES and LEAGUES[league_key].sport is Sport.SOCCER


#: Canonical book names keyed by a punctuation/space-insensitive token.
#: LIVE_VERIFIED 2026-11-26: the same book arrives as ``"Draft Kings"`` on
#: NFL/CFB and ``"DraftKings"`` on soccer, and Bundesliga adds ``"Bet 365"``.
#: Without this the same price source would look like two different books in
#: coverage accounting, calibration segmentation, and receipts.
BOOK_ALIASES = {
    "draftkings": "DraftKings",
    "draftkingssportsbook": "DraftKings",
    "bet365": "Bet365",
    "betmgm": "BetMGM",
    "caesars": "Caesars",
    "caesarsportsbook": "Caesars",
    "fanduel": "FanDuel",
    "espnbet": "ESPN BET",
    "pointsbet": "PointsBet",
    "betrivers": "BetRivers",
    "williamhill": "William Hill",
}


def canonical_book(raw: Any) -> str:
    """Canonical book name for an ESPN provider label; unknown names pass through.

    The raw label is preserved elsewhere (the probe records every provider
    string it saw), so normalisation here never destroys the audit trail.
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    return BOOK_ALIASES.get(re.sub(r"[^a-z0-9]", "", text.lower()), text)


def _phased_prices(
    offer: Dict[str, Any], market: str, sides: Tuple[str, ...]
) -> Tuple[Dict[str, float], Optional[str]]:
    """Side prices for one market, all taken from the **same** phase.

    Reading each side independently (``close`` else ``open``, per side) let an
    offer with only an away ``close`` and a home ``open`` produce a quote that
    mixed two snapshots — a book that never existed. A phase is used only when
    it prices every side the market needs; otherwise the market is not quoted.
    """
    for phase in ("close", "open"):
        prices: Dict[str, float] = {}
        for side in sides:
            price = decimal_price(nested(offer, market, side, phase, "odds"))
            if price is None:
                break
            prices[side] = price
        else:
            return prices, phase
    return {}, None


def _fraction_decimal(raw: Any) -> Optional[float]:
    """Bet 365 fractional price ``"39/40"`` -> decimal 1.975; numeric passes through.

    Bet 365 prices arrive two ways — a numeric decimal under ``odds.value``
    (``{"summary": "3/10", "value": 1.3}``) and a fractional *string* under
    ``value`` in the ``bettingOdds`` rows (``"19/4"``). ``decimal_price`` reads
    American scalars, so it returned None on every one of them and the entire
    book was invisible. Anything outside the sane decimal window is unusable,
    the same rule ``decimal_price`` applies.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        price = float(raw)
        return price if 1.0 < price <= 1000.0 else None
    text = str(raw).strip()
    match = re.fullmatch(r"(\d+)\s*/\s*(\d+)", text)
    if match:
        denominator = float(match.group(2))
        if denominator <= 0:
            return None
        price = 1.0 + float(match.group(1)) / denominator
        return price if 1.0 < price <= 1000.0 else None
    try:
        price = float(text)
    except (TypeError, ValueError):
        return None
    return price if 1.0 < price <= 1000.0 else None


def _betting_odds_value(node: Any) -> Optional[float]:
    """Decimal price from a Bet 365 price object (``odds`` row or ``teamOdds`` row).

    LIVE_VERIFIED 2026-12-19 (eng.1 401878739): Bet 365 keys every price
    ``value`` — ``homeTeamOdds.odds.value`` 1.3, ``drawOdds.value`` 5.75,
    ``bettingOdds.teamOdds.preMatchGoalLineOver.value`` ``"7/8"`` — and none is
    an American number, so this reads the decimal the book actually published.
    """
    if not isinstance(node, dict):
        return _fraction_decimal(node)
    return _fraction_decimal(node.get("value"))


def _moneyline_prices(
    offer: Dict[str, Any],
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    prices, phase = _phased_prices(offer, "moneyline", ("home", "away"))
    home = prices.get("home")
    away = prices.get("away")
    if home is None or away is None:
        # Flat variant: one value per side, so there is no phase to mix.
        home = decimal_price(nested(offer, "homeTeamOdds", "moneyLine"))
        away = decimal_price(nested(offer, "awayTeamOdds", "moneyLine"))
        phase = None
    if home is None or away is None:
        # Bet 365 variant: decimal prices under ``odds.value`` per side. Taken
        # only when the American flat variant found nothing, so a book that
        # publishes both shapes keeps its American path.
        home_b365 = _betting_odds_value(nested(offer, "homeTeamOdds", "odds"))
        away_b365 = _betting_odds_value(nested(offer, "awayTeamOdds", "odds"))
        if home_b365 is not None and away_b365 is not None:
            home, away, phase = home_b365, away_b365, None
    draw = None
    if phase is not None:
        draw = decimal_price(nested(offer, "moneyline", "draw", phase, "odds"))
    # Draw paths: proven for no sport yet. Candidate shapes are tried in a
    # fixed order and any single hit is used; absence stays absence. These are
    # single values, so they cannot mix a line phase either.
    if draw is None:
        draw = decimal_price(nested(offer, "drawOdds", "moneyLine"))
    if draw is None:
        # Bet 365 drawOdds is a price object (``{"summary": "19/4", "value": 5.75}``),
        # not an American scalar.
        draw = _betting_odds_value(offer.get("drawOdds"))
    if draw is None:
        draw = decimal_price(offer.get("drawOdds"))
    if draw is None:
        draw = decimal_price(nested(offer, "moneyline", "drawOdds"))
    return home, away, draw


def _phase_line(
    offer: Dict[str, Any], market: str, sides: Tuple[str, ...], phase: Optional[str]
) -> Optional[float]:
    if phase is None:
        return None
    for side in sides:
        line = line_number(nested(offer, market, side, phase, "line"))
        if line is not None:
            return line
    return None


def _spread_line(offer: Dict[str, Any], phase: Optional[str]) -> Optional[float]:
    """Home-oriented handicap taken from the phase the prices came from."""
    home = _phase_line(offer, "pointSpread", ("home",), phase)
    if home is not None:
        return home
    away = _phase_line(offer, "pointSpread", ("away",), phase)
    if away is not None:
        return -away
    return line_number(offer.get("spread"))


def _total_line(offer: Dict[str, Any], phase: Optional[str]) -> Optional[float]:
    line = _phase_line(offer, "total", ("over", "under"), phase)
    if line is not None:
        return line
    return line_number(offer.get("overUnder"))


def _is_split_line(line: Optional[float]) -> bool:
    """True for .25/.75 Asian split lines: two half-stakes, not a binary bet.

    A quarter line is half-pushed/half-won by construction, so grading it with
    the binary :func:`resolve_outcome` is wrong by design. Pricing it as binary
    is equally wrong. Skipping it with a gap is the only honest option until a
    split-stake settlement rule exists.
    """
    if line is None:
        return False
    try:
        value = float(line)
    except (TypeError, ValueError):
        return False
    return round(value * 4) % 2 != 0


def _declared_main(entry: Dict[str, Any], market: str, sides_wanted: Tuple[str, ...]) -> Optional[bool]:
    """A provider's own "this is the main line" flag, if it published one.

    ESPN has carried ``main``/``mainLine`` at both the market and the side/phase
    level across sports. Every shape is read defensively; an absent flag stays
    absent (``None``) so :func:`_normalize_main_lines` can choose deterministically
    instead of guessing which of two published lines the provider meant.
    """
    if market == "moneyline":
        return True
    containers = [entry.get(market)]
    for container in list(containers):
        if not isinstance(container, dict):
            continue
        for side in sides_wanted:
            side_block = container.get(side)
            if not isinstance(side_block, dict):
                continue
            containers.append(side_block)
            for phase in ("close", "open"):
                phase_block = side_block.get(phase)
                if isinstance(phase_block, dict):
                    containers.append(phase_block)
    for container in containers:
        if not isinstance(container, dict):
            continue
        for key in ("main", "mainLine", "isMain"):
            if key in container:
                return bool(container.get(key))
    return None


def _normalize_main_lines(
    quotes: List["BookQuote"], offers_main_flags: Optional[List[Optional[bool]]] = None
) -> None:
    """Exactly one ``main_line=True`` per ``(game, market, book)``.

    Downstream, ``main_line`` decides which single line a college spread/total
    mean is anchored to, and which line a card shows as the headline price. Two
    main lines in one group would make that choice depend on payload order.

    Order of preference inside a group: the provider's own declaration, else a
    deterministic rule (closest handicap to zero for spreads, the middle line
    for totals). Moneyline quotes carry no line, so every one of them is main.
    """
    flags = offers_main_flags or [None] * len(quotes)
    groups: Dict[Tuple[str, str, str], List[int]] = {}
    for index, quote in enumerate(quotes):
        groups.setdefault((quote.game_id, quote.market, quote.book), []).append(index)
    for (_game_id, market, _book), indexes in groups.items():
        if market == "moneyline":
            for index in indexes:
                quotes[index].main_line = True
            continue
        declared = [
            index
            for index in indexes
            if index < len(flags) and flags[index]
        ]
        if declared:
            chosen = declared[0]
        else:
            with_lines = [index for index in indexes if quotes[index].line is not None]
            if not with_lines:
                for index in indexes:
                    quotes[index].main_line = False
                continue
            if market == "spread":
                chosen = min(
                    with_lines,
                    key=lambda index: (abs(float(quotes[index].line)), float(quotes[index].line)),
                )
            else:
                ordered = sorted(float(quotes[i].line) for i in with_lines)
                middle = ordered[len(ordered) // 2]
                chosen = min(
                    with_lines,
                    key=lambda index: (abs(float(quotes[index].line) - middle), float(quotes[index].line)),
                )
        for index in indexes:
            quotes[index].main_line = index == chosen


def _payload_sha256(entry: Dict[str, Any]) -> str:
    """Canonical hash of one raw provider book row.

    ``entry`` is the odds/pickcenter object exactly as the provider published
    it. Serialising it canonically (sorted keys, tight separators) makes the
    hash stable across dict ordering and re-parse, so a stored snapshot can be
    re-derived against the payload that produced it later. One hash per book
    row: every market quote derived from the same entry shares it.
    """
    return hashlib.sha256(
        json.dumps(entry, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


#: Market containers this parser knows how to price. A provider that starts
#: quoting something else (both teams to score, draw no bet, team totals) puts
#: it in the payload under a new key, and silence is the one failure mode a
#: coverage report cannot show: the market would simply never become a leg.
KNOWN_MARKET_KEYS = frozenset(
    {"moneyline", "pointSpread", "total", "overUnder", "drawOdds"}
)
#: Keys whose value is a *reference* to a price surface this parser never reads.
#: The core ``/odds`` feed hangs both of these off an event: ``propBets`` points
#: at DraftKings' prop board (1,006 entries on one EPL fixture) and ``bettingOdds``
#: is the Bet 365 item's own market block (Double Chance, Goal Line O/U, First
#: Goalscorer). Neither is a market the three-market parser can price, and
#: neither name looks like a price field, so silence about them was an artefact
#: of the instrument rather than a fact about the feed.
#: ``bettingOdds`` deliberately absent: since the Bet 365 block is priced for 1X2
#: and the goal line, the blanket "referenced but not read" gap would now be
#: false. The sub-markets that remain unread are named individually where they
#: are parsed, and any ``preMatch*`` key this file does not recognise is reported
#: as one bounded gap rather than per key.
MARKET_REF_KEYS = frozenset({"propBets", "propBetsRef"})
#: Keys under ``pickcenter``/``odds`` that are not markets.
NON_MARKET_KEYS = frozenset(
    {
        "provider",
        "details",
        "link",
        "links",
        "current",
        "hasOdds",
        "spread",
        "overUnder",
        "moneyline",
        "pointSpread",
        "total",
        "drawOdds",
        "odds",
        "providerId",
        "providerName",
        "homeTeamOdds",
        "awayTeamOdds",
        "drawOdds",
    }
)


def _unparsed_market_gaps(
    entry: Dict[str, Any], league_key: str, game_id: str
) -> List["CoverageGap"]:
    """Name any market container in the payload that this parser cannot price.

    ``pickcenter.shape_unrecognised`` already fires when an entry yields no
    recognised price at all. It cannot fire on a *partial* addition: the day
    ESPN quotes both-teams-to-score alongside the moneyline and total, both of
    those still parse, the entry looks healthy, and the new market is dropped in
    silence. Only dicts that carry price fields deeper down are treated as
    markets, so ``details``/``link``/``provider`` stay quiet.
    """
    def _priced(node: Any, depth: int = 4) -> bool:
        """True when a price field sits at or below ``node`` within ``depth``.

        Bet 365 prices arrive as ``{"summary": "19/4", "value": 5.75}`` — no
        ``odds`` key anywhere — so a ``summary``/``value`` pair counts as a price
        too. ``value`` on its own does not: plenty of non-price dicts carry one.
        """
        if not isinstance(node, dict):
            return False
        if "value" in node and "summary" in node:
            return True
        if depth <= 0:
            return False
        for name, child in node.items():
            if name in ("odds", "moneyLine", "moneyline", "line") and not isinstance(child, dict):
                return True
            if isinstance(child, dict) and _priced(child, depth - 1):
                return True
        return False

    gaps: List["CoverageGap"] = []
    for key, value in entry.items():
        if key in MARKET_REF_KEYS:
            gaps.append(
                CoverageGap(
                    league_key,
                    f"pickcenter.market.{key}",
                    f"price surface referenced but not read ({key})",
                    game_id,
                )
            )
            continue
        if not isinstance(value, dict) or key in NON_MARKET_KEYS:
            continue
        if key in KNOWN_MARKET_KEYS:
            continue
        if not _priced(value):
            continue
        gaps.append(
            CoverageGap(
                league_key,
                f"pickcenter.market.{key}",
                f"market present in payload but not parsed ({key})",
                game_id,
            )
        )
    return gaps


def _book_market_quotes(
    entry: Dict[str, Any],
    common: Dict[str, Any],
    league_key: str,
) -> Tuple[List["BookQuote"], List["CoverageGap"], List[Optional[bool]]]:
    """Every recognised market in one book entry, under the fail-closed rules.

    Shared by the scoreboard ``odds`` path and the summary ``pickcenter`` path
    so a rule cannot hold on one and silently not on the other. The third
    element is the provider's own main-line declaration per emitted quote
    (``None`` when it published none); callers pass it to
    :func:`_normalize_main_lines` once the whole payload is parsed.
    """
    common = {**common, "payload_sha256": _payload_sha256(entry)}
    quotes: List["BookQuote"] = []
    gaps: List["CoverageGap"] = []
    declared: List[Optional[bool]] = []
    game_id = str(common.get("game_id") or "")
    three_way = _is_soccer(league_key)
    gaps.extend(_unparsed_market_gaps(entry, league_key, game_id))

    home_price, away_price, draw_price = _moneyline_prices(entry)
    prices = {
        key: price
        for key, price in (("home", home_price), ("away", away_price), ("draw", draw_price))
        if price is not None
    }
    if three_way and home_price is not None and draw_price is None:
        gaps.append(
            CoverageGap(
                league_key,
                "pickcenter.moneyline.draw",
                f"{common.get('book')}: three-way moneyline quote without a draw price",
                game_id,
            )
        )
    # A soccer moneyline without its draw price is a 2-way (draw-no-bet) price.
    # Grading it as 1X2 would settle level games as losses, so it is not quoted.
    if {"home", "away"} <= set(prices) and not (three_way and "draw" not in prices):
        quotes.append(
            BookQuote(
                **common,
                market="moneyline",
                side_prices=prices,
                main_line=True,
            )
        )
        declared.append(_declared_main(entry, "moneyline", ("home", "away")))

    spread_prices, spread_phase = _phased_prices(entry, "pointSpread", ("home", "away"))
    spread_line = _spread_line(entry, spread_phase)
    if spread_line is not None and {"home", "away"} <= set(spread_prices):
        # Every league, not just soccer: a quarter line splits the stake no
        # matter which sport quoted it, and a binary grader settles it wrong.
        if _is_split_line(spread_line):
            gaps.append(
                CoverageGap(
                    league_key,
                    "pickcenter.line.split",
                    f"{common.get('book')}: quarter spread line {spread_line} is a split stake",
                    game_id,
                )
            )
        else:
            quotes.append(
                BookQuote(**common, market="spread", line=spread_line, side_prices=spread_prices)
            )
            declared.append(_declared_main(entry, "pointSpread", ("home", "away")))

    total_prices, total_phase = _phased_prices(entry, "total", ("over", "under"))
    total_line = _total_line(entry, total_phase)
    if total_line is not None and {"over", "under"} <= set(total_prices):
        if _is_split_line(total_line):
            gaps.append(
                CoverageGap(
                    league_key,
                    "pickcenter.line.split",
                    f"{common.get('book')}: quarter total line {total_line} is a split stake",
                    game_id,
                )
            )
        else:
            quotes.append(
                BookQuote(**common, market="total", line=total_line, side_prices=total_prices)
            )
            declared.append(_declared_main(entry, "total", ("over", "under")))

    # Bet 365's block. LIVE_VERIFIED 2026-12-19: ``bettingOdds.teamOdds`` keys are
    # prefixed ``preMatch``/``live``; only ``preMatch`` is priced — an in-play
    # price stamped pre-match would be a quote the book never offered. The goal
    # line is the book's own total (line under ``preMatchOverUnderHandicap``,
    # sides under ``preMatchGoalLineOver/Under``), so it is quoted as a ``total``:
    # the grader already settles a whole-number line push and ``_is_split_line``
    # keeps quarter lines out, exactly as for every other book.
    betting_odds = entry.get("bettingOdds")
    if isinstance(betting_odds, dict):
        team_odds = betting_odds.get("teamOdds")
        if isinstance(team_odds, dict):
            goal_line = line_number(nested(team_odds, "preMatchOverUnderHandicap", "value"))
            goal_over = _fraction_decimal(nested(team_odds, "preMatchGoalLineOver", "value"))
            goal_under = _fraction_decimal(nested(team_odds, "preMatchGoalLineUnder", "value"))
            if goal_line is not None and goal_over is not None and goal_under is not None:
                if _is_split_line(goal_line):
                    gaps.append(
                        CoverageGap(
                            league_key,
                            "pickcenter.line.split",
                            f"{common.get('book')}: quarter goal line {goal_line} is a split stake",
                            game_id,
                        )
                    )
                else:
                    quotes.append(
                        BookQuote(
                            **common,
                            market="total",
                            line=goal_line,
                            side_prices={"over": goal_over, "under": goal_under},
                        )
                    )
                    declared.append(_declared_main(entry, "total", ("over", "under")))
            btts_sides = btts_sides_from_keys(team_odds)
            if btts_sides is not None:
                quotes.append(
                    BookQuote(
                        **common,
                        market="btts",
                        side_prices={
                            side["label"]: float(side["price"]) for side in btts_sides
                        },
                    )
                )
                declared.append(False)
            double_chance_sides = sorted(
                key for key in team_odds if "doublechance" in str(key).lower()
            )
            if double_chance_sides:
                gaps.append(
                    CoverageGap(
                        league_key,
                        "pickcenter.market.doubleChance",
                        f"{common.get('book')}: double chance quoted "
                        f"({len(double_chance_sides)} sides) but no pool path -- named, not priced",
                        game_id,
                    )
                )
        if isinstance(team_odds, dict):
            known = (
                "preMatchFullTimeResult",
                "preMatchOverUnderHandicap",
                "preMatchGoalLine",
                "preMatchDoubleChance",
                "preMatchBothTeamsToScore",
                "preMatchHandicap",
            )
            unknown = sorted(
                str(key)
                for key in team_odds
                if str(key).lower().startswith("prematch")
                and not any(str(key).lower().startswith(prefix.lower()) for prefix in known)
            )
            if unknown:
                gaps.append(
                    CoverageGap(
                        league_key,
                        "pickcenter.market.bettingOdds.unclassified",
                        f"{common.get('book')}: preMatch markets this file cannot name: "
                        + ", ".join(unknown[:8]),
                        game_id,
                    )
                )
        if betting_odds.get("playerOdds"):
            gaps.append(
                CoverageGap(
                    league_key,
                    "pickcenter.market.playerOdds",
                    f"{common.get('book')}: scorer props quoted but no user of them -- named, not priced",
                    game_id,
                )
            )
    return quotes, gaps, declared


def quote_market_presence(quotes: Any) -> set:
    """Markets a quote set actually prices, judged by priced *sides*.

    A soccer moneyline quote can carry ``home``/``away``/``draw``; reading only
    ``quote.market`` reports the draw as unmeasured even when every book quotes
    it. LIVE_VERIFIED 2026-11-26: ``pickcenter[0].moneyline.draw.close.odds`` and
    ``pickcenter[0].drawOdds.moneyLine`` were present on 100% of sampled EPL,
    La Liga, Ligue 1 and Serie A fixtures while the probe reported 0% draw
    coverage, because it counted market names instead of prices.
    """
    presence: set = set()
    for quote in quotes or ():
        sides = set(getattr(quote, "side_prices", {}) or {})
        market = getattr(quote, "market", "")
        if market == "moneyline":
            if {"home", "away"} <= sides:
                presence.add("moneyline")
            if "draw" in sides:
                presence.add("moneyline_draw")
        elif market == "spread" and {"home", "away"} <= sides:
            presence.add("spread")
        elif market == "total" and {"over", "under"} <= sides:
            presence.add("total")
    return presence


# ---------------------------------------------------------------------------
# Summary / results parsing
# ---------------------------------------------------------------------------


def parse_summary(
    payload: Dict[str, Any], game: Game, league: League
) -> Tuple[Game, List[CoverageGap]]:
    """Return a copy of ``game`` with its official final, or raise.

    Raises :class:`EspnIdentityError` unless the summary is ``post``, carries
    two resolvable competitors that match the scoreboard game, and has numeric
    final scores. Missing linescores keep the final score but record a gap.
    """
    header = payload.get("header") or {}
    competitions = header.get("competitions") or []
    if not competitions:
        raise EspnParseError(f"event {game.game_id}: summary carries no competition")
    competition = competitions[0]
    status = _competition_status(competition)
    if status is not Status.FINAL:
        raise EspnIdentityError(
            f"event {game.game_id}: summary status={status.value!r}; result quarantined"
        )
    home, away = sides(competition)
    ids = {team_ref_id(home.get("team") or {}), team_ref_id(away.get("team") or {})}
    if ids != {game.home_team_id, game.away_team_id}:
        raise EspnIdentityError(
            f"event {game.game_id}: summary competitors {sorted(ids)} contradict "
            f"scoreboard teams {game.home_team_id}/{game.away_team_id}"
        )
    gaps: List[CoverageGap] = []
    home_score = _score(home, game.game_id)
    away_score = _score(away, game.game_id)
    periods, period_gap = _periods(home, away, league, game.game_id)
    if period_gap:
        gaps.append(period_gap)
    overtime = max(len(periods) - league.regulation_periods, 0) if periods else 0
    actual = ActualResult(
        home_score=home_score,
        away_score=away_score,
        periods=periods,
        overtime_periods=overtime,
    )
    return (
        Game(
            game_id=game.game_id,
            league=game.league,
            season=game.season,
            home_team_id=game.home_team_id,
            away_team_id=game.away_team_id,
            home_name=game.home_name or str(nested(home, "team", "displayName") or "").strip(),
            away_name=game.away_name or str(nested(away, "team", "displayName") or "").strip(),
            scheduled_utc=game.scheduled_utc,
            status=Status.FINAL,
            neutral_site=game.neutral_site,
            venue=game.venue,
            actual=actual,
        ),
        gaps,
    )


def _score(competitor: Dict[str, Any], event_id: str) -> float:
    raw = competitor.get("score")
    if isinstance(raw, dict):  # some payloads nest {"value": ..., "displayValue": ...}
        raw = raw.get("value")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise EspnParseError(
            f"event {event_id}: competitor has no numeric final score"
        ) from None
    if not math.isfinite(value):
        raise EspnParseError(f"event {event_id}: non-finite final score")
    return value


def _linescores(competitor: Dict[str, Any]) -> List[Optional[float]]:
    values: List[Optional[float]] = []
    for element in competitor.get("linescores") or []:
        raw = element.get("value") if isinstance(element, dict) else element
        if raw is None and isinstance(element, dict):
            raw = element.get("displayValue")
        try:
            values.append(float(raw))
        except (TypeError, ValueError):
            values.append(None)
    return values


def _periods(
    home: Dict[str, Any], away: Dict[str, Any], league: League, event_id: str
) -> Tuple[tuple[tuple[float, float], ...], Optional[CoverageGap]]:
    home_values = _linescores(home)
    away_values = _linescores(away)
    if not home_values and not away_values:
        return (), CoverageGap(league.key, "boxscore.linescores", "no period data", event_id)
    if len(home_values) != len(away_values):
        return (), CoverageGap(
            league.key,
            "boxscore.linescores",
            f"mismatched period counts home {len(home_values)} vs away {len(away_values)}",
            event_id,
        )
    if any(value is None for value in (*home_values, *away_values)):
        return (), CoverageGap(
            league.key, "boxscore.linescores", "unparseable period value", event_id
        )
    return (
        tuple((float(h), float(a)) for h, a in zip(home_values, away_values)),
        None,
    )


# ---------------------------------------------------------------------------
# Box score team statistics
# ---------------------------------------------------------------------------

#: Statistic names a box score must carry before possession efficiency is
#: computed. ``_stats_by_name`` normalises to ``snake_case``, so these are the
#: names ESPN's ``abbreviation``/``name`` fields collapse to, not display names.
#: A payload that does not carry every one of them is a *shape* gap, not a
#: zero: inventing possessions from a partial box would publish a pace number
#: that no provider measured.
BOX_SCORE_REQUIRED = {
    "basketball": ("field_goals_made", "field_goals_attempted", "turnovers"),
    "football": ("total_yards", "turnovers"),
    "hockey": ("shots_on_goal",),
    "soccer": ("shots_on_goal", "possession_pct"),
}


@dataclass(frozen=True)
class TeamBox:
    """One team's box-score line, in the raw units the provider published.

    Nothing here is derived. ``possessions``/``offensive_rating`` live on
    :class:`GameBox` and are computed, so an audit can always tell which numbers
    came from ESPN and which came from this repository.
    """

    team_id: str
    side: str  # "home" | "away"
    stats: Dict[str, float]

    def stat(self, name: str) -> Optional[float]:
        value = self.stats.get(name)
        return None if value is None else float(value)


@dataclass(frozen=True)
class GameBox:
    """Both teams' box lines for one fixture, plus the derived pace numbers."""

    game_id: str
    home: TeamBox
    away: TeamBox
    #: ``None`` when the payload lacked a required statistic — never 0.0.
    possessions: Optional[float] = None
    #: Points per 100 possessions, one per side: ``None`` unless ``possessions``
    #: is known AND the fixture's final score is available on the rows.
    home_offensive_rating: Optional[float] = None
    away_offensive_rating: Optional[float] = None
    #: Which required statistics were missing, so a coverage report can count
    #: shape gaps separately from "ESPN had no box".
    missing: Tuple[str, ...] = ()
    #: Canonical statistics recovered from ``displayValue`` because the raw
    #: ``value`` field was a dash placeholder. Football-scoped (ESPN's cfb feed
    #: ships ``totalYards: value="-", displayValue="327"``), so an audit can
    #: always tell which numbers came from the measured field and which came
    #: from the provider's rendering of the same measured quantity.
    display_parsed: Tuple[str, ...] = ()


#: Canonical box statistic name -> every raw token ESPN has used for it.
#:
#: The box route is only partly verified (see the module note above
#: ``BOX_SCORE_REQUIRED``): a teammate captured that ``boxscore`` is a summary
#: top-level key, but not which spelling each sport's team block carries. So the
#: parser accepts a SET of spellings per statistic and reports the ones it could
#: not resolve, which is the difference between a parser that works on the real
#: payload and one that confidently returns zero.
#:
#: Keys are compared case- and punctuation-insensitively against the payload's
#: ``name``, ``abbreviation`` and ``label`` fields, so ``FG%`` and ``fg_pct`` and
#: ``fieldGoalPct`` all resolve to the same canonical key.
BOX_STAT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "field_goals_made": ("fieldgoalsmade", "fgm", "fg", "fgmade"),
    "field_goals_attempted": (
        "fieldgoalsattempted", "fgattempted", "fieldgoalattempts", "fga",
    ),
    "field_goals_pct": ("fieldgoalpct", "fgpct", "fg%"),
    "three_point_made": ("threepointfieldgoalsmade", "3pm", "tpm"),
    "three_point_attempted": ("threepointfieldgoalsattempted", "3pa", "tpa"),
    "free_throws_made": ("freethrowsmade", "ftm"),
    "free_throws_attempted": ("freethrowsattempted", "fta"),
    "offensive_rebounds": ("offensiverebounds", "oreb", "or"),
    "defensive_rebounds": ("defensiverebounds", "dreb", "dr"),
    "rebounds": ("rebounds", "reb", "tr"),
    "turnovers": ("turnovers", "tov", "to"),
    "steals": ("steals", "stl"),
    "blocks": ("blocks", "blk"),
    "assists": ("assists", "ast"),
    "total_yards": ("totalyards", "yds", "toyal"),
    "first_downs": ("firstdowns",),
    "net_passing_yards": ("netpassingyards",),
    "rushing_attempts": ("rushingattempts", "rushatt"),
    "third_down_efficiency": ("thirddowneff", "thirddownefficiency"),
    "fourth_down_efficiency": ("fourthdowneff", "fourthdownefficiency"),
    "possession_seconds": ("possessiontime",),
    "shots_on_goal": ("shotsongoal", "sog", "shots"),
    "possession_pct": ("possessionpct", "possession", "poss%"),
    "faceoffs_won": ("faceoffswon", "fow"),
    "penalty_minutes": ("penaltyminutes", "pim"),
}


def _alias_index() -> Dict[str, str]:
    """Reverse the alias table once: raw token -> canonical name."""
    index: Dict[str, str] = {}
    for canonical, tokens in BOX_STAT_ALIASES.items():
        index[canonical] = canonical
        for token in tokens:
            index[re.sub(r"[^a-z0-9%]", "", token.lower())] = canonical
    return index


_BOX_ALIAS_INDEX = _alias_index()


def _box_stats(team_block: Dict[str, Any]) -> Dict[str, float]:
    """One team's box line, keyed by canonical :data:`BOX_STAT_ALIASES` names.

    Reads ``name``, ``abbreviation`` and ``label`` on every entry and accepts
    the first token the alias table recognises. An entry that matches nothing is
    DROPPED rather than stored under its raw key: a statistic this repo cannot
    name is one it cannot safely consume, and keeping it would make a coverage
    count look healthy while the estimator still had no input. The raw key list
    is available to the caller through :func:`unknown_box_statistics`.

    ``value`` is preferred over ``displayValue``; a ``displayValue`` of ``"45%"``
    or ``"12-27"`` is a rendering, not a number.
    """
    values: Dict[str, float] = {}
    for item in team_block.get("statistics") or []:
        if not isinstance(item, dict):
            continue
        canonical = None
        for key_field in ("name", "abbreviation", "label"):
            raw_name = item.get(key_field)
            if raw_name is None:
                continue
            token = re.sub(r"[^a-z0-9%]", "", str(raw_name).lower())
            canonical = _BOX_ALIAS_INDEX.get(token)
            if canonical:
                break
        if canonical is None:
            continue
        raw = item.get("value")
        if isinstance(raw, bool) or raw is None:
            continue
        try:
            values[canonical] = float(raw)
        except (TypeError, ValueError):
            continue
    return values


def unknown_box_statistics(team_block: Dict[str, Any]) -> Tuple[str, ...]:
    """Raw statistic names on one box line that no alias resolved to.

    Reported in coverage so a probe can widen :data:`BOX_STAT_ALIASES` from
    evidence instead of a guess.
    """
    unknown: List[str] = []
    for item in team_block.get("statistics") or []:
        if not isinstance(item, dict):
            continue
        tokens = [
            re.sub(r"[^a-z0-9%]", "", str(item.get(key_field) or "").lower())
            for key_field in ("name", "abbreviation", "label")
        ]
        if not any(token and token in _BOX_ALIAS_INDEX for token in tokens):
            label = item.get("name") or item.get("abbreviation") or item.get("label")
            if label:
                unknown.append(str(label))
    return tuple(unknown)


#: Football display strings that carry TWO numbers in one statistic. ESPN's
#: cfb feed renders completionAttempts as "24/33" while its raw ``value`` is
#: a dash, so the pair is recovered from the rendering — into two canonical
#: statistics, never one ambiguous float.
FOOTBALL_DISPLAY_PAIRS: Dict[str, Tuple[str, str]] = {
    # Team-stat spelling ("completionAttempts") and player-category spelling
    # ("completions/passingAttempts") both normalize to real tokens.
    "completionattempts": ("pass_completions", "pass_attempts"),
    "completionsattempts": ("pass_completions", "pass_attempts"),
}

_PLAIN_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_PAIR_RE = re.compile(r"^(\d+)/(\d+)$")


def _box_stats_display(
    team_block: Dict[str, Any],
) -> Tuple[Dict[str, float], Tuple[str, ...]]:
    """Recover football statistics that exist only in ``displayValue``.

    Fires ONLY on a statistic whose raw ``value`` is absent, non-numeric, or
    the dash placeholder ESPN uses (measured on fixture 401869535: totalYards,
    completionAttempts and turnovers all ship ``value: "-"``). The display
    string must be an exact number (``"327"``, ``"1"``) or an exact
    ``"made/attempts"`` pair (``"24/33"``); renderings like ``"47.2%"`` and
    ``"6-40"`` are refused — a percentage or a two-word summary is not the
    measurement itself. Returns (extra_values, canonical names recovered).
    """
    values: Dict[str, float] = {}
    parsed: List[str] = []
    for item in team_block.get("statistics") or []:
        if not isinstance(item, dict):
            continue
        raw = item.get("value")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            continue  # the strict pass already carried this statistic
        display = str(item.get("displayValue") or "").strip()
        tokens = [
            re.sub(r"[^a-z0-9%]", "", str(item.get(key_field) or "").lower())
            for key_field in ("name", "abbreviation", "label")
        ]
        pair = next(
            (FOOTBALL_DISPLAY_PAIRS[t] for t in tokens if t in FOOTBALL_DISPLAY_PAIRS),
            None,
        )
        pair_match = _PAIR_RE.match(display)
        if pair and pair_match:
            for name, number in zip(pair, pair_match.groups()):
                values.setdefault(name, float(number))
                parsed.append(name)
            continue
        canonical = next((_BOX_ALIAS_INDEX[t] for t in tokens if t in _BOX_ALIAS_INDEX), None)
        plain = _PLAIN_NUMBER_RE.match(display)
        if canonical and plain and canonical not in values:
            values[canonical] = float(display)
            parsed.append(canonical)
    return values, tuple(parsed)


#: Basketball team statistics ship as dash-joined PAIRS with no raw value at
#: all (measured 2026-12-08 on ncaa_m fixture 401909745: ``boxscore.teams[]``
#: carries ``{"name": "fieldGoalsMade-fieldGoalsAttempted",
#: "displayValue": "23-65", "value": null}`` for every one of the 25 team
#: statistics, so the strict pass resolves NOTHING and the possession
#: estimator had no input). The tokens below are the normalised PAIR names —
#: the dash between the two halves is stripped by the same normalisation every
#: alias goes through, so ``fieldGoalsMade-fieldGoalsAttempted`` arrives here
#: as ``fieldgoalsmadefieldgoalsattempted``.
BASKETBALL_DISPLAY_PAIRS: Dict[str, Tuple[str, str]] = {
    "fieldgoalsmadefieldgoalsattempted": ("field_goals_made", "field_goals_attempted"),
    "threepointfieldgoalsmadethreepointfieldgoalsattempted": (
        "three_point_made",
        "three_point_attempted",
    ),
    "freethrowsmadefreethrowsattempted": ("free_throws_made", "free_throws_attempted"),
}

#: Basketball's pair rendering is dash-joined (football's is slash-joined), so
#: it gets its own exact pattern rather than relaxing the football one.
_BASKETBALL_PAIR_RE = re.compile(r"^(\d+)-(\d+)$")


def _box_stats_basketball_display(
    team_block: Dict[str, Any],
) -> Tuple[Dict[str, float], Tuple[str, ...]]:
    """Recover basketball team statistics that exist only in ``displayValue``.

    Same contract as :func:`_box_stats_display`, basketball-shaped: the pair
    form is dash-joined (``"23-65"``) and the plain form is an exact integer
    (``turnovers: "12"``). Percentage renderings are refused outright — ESPN
    ships ``fieldGoalPct`` as the integer ``35``, and storing 35.0 under a
    field-goal-percentage name would publish a probability of 3500%. Strict
    raw values always win (setdefault), and every recovered name is recorded
    so an audit can tell provider numbers from display recoveries.
    """
    values: Dict[str, float] = {}
    parsed: List[str] = []
    for item in team_block.get("statistics") or []:
        if not isinstance(item, dict):
            continue
        raw = item.get("value")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            continue  # the strict pass already carried this statistic
        display = str(item.get("displayValue") or "").strip()
        tokens = [
            re.sub(r"[^a-z0-9%]", "", str(item.get(key_field) or "").lower())
            for key_field in ("name", "abbreviation", "label")
        ]
        pair = next(
            (BASKETBALL_DISPLAY_PAIRS[t] for t in tokens if t in BASKETBALL_DISPLAY_PAIRS),
            None,
        )
        pair_match = _BASKETBALL_PAIR_RE.match(display)
        if pair and pair_match:
            for name, number in zip(pair, pair_match.groups()):
                values.setdefault(name, float(number))
                parsed.append(name)
            continue
        canonical = next((_BOX_ALIAS_INDEX[t] for t in tokens if t in _BOX_ALIAS_INDEX), None)
        if canonical is None or canonical.endswith("_pct"):
            # A percentage rendered as the integer 35 is a rendering, not the
            # measurement; nothing downstream consumes it either.
            continue
        plain = _PLAIN_NUMBER_RE.match(display)
        if plain and canonical not in values:
            values[canonical] = float(display)
            parsed.append(canonical)
    return values, tuple(parsed)


@dataclass(frozen=True)
class DriveSideStats:
    """One team's drive aggregates from a summary's ``drives`` section."""

    drives: int
    scoring_drives: int
    plays: int
    yards: float


@dataclass(frozen=True)
class DriveStats:
    """Both sides' drive aggregates for one fixture, fail-closed."""

    game_id: str
    home: DriveSideStats
    away: DriveSideStats


def parse_drives(
    payload: Dict[str, Any], game: Game, league: League
) -> Tuple[Optional[DriveStats], List[CoverageGap]]:
    """Per-team drive aggregates from a summary payload, failing closed.

    ESPN's cfb ``drives.previous`` is the only route to drive count and
    scoring drives — neither exists in the box statistics. A payload with no
    drives container, a drive belonging to neither competitor, or a drive
    missing a numeric field yields ``None`` plus a gap: half-parsed drive
    data would bias points-per-drive in a known direction, and a biased rate
    is worse than no rate.
    """
    gaps: List[CoverageGap] = []
    container = payload.get("drives")
    if not isinstance(container, dict):
        return None, [
            CoverageGap(league.key, "drives.absent", "no drives container", game.game_id)
        ]
    rows = container.get("previous")
    if not isinstance(rows, list) or not rows:
        return None, [
            CoverageGap(league.key, "drives.absent", "no drive rows", game.game_id)
        ]
    accum = {
        "home": {"drives": 0, "scoring_drives": 0, "plays": 0, "yards": 0.0},
        "away": {"drives": 0, "scoring_drives": 0, "plays": 0, "yards": 0.0},
    }
    for row in rows:
        if not isinstance(row, dict):
            gaps.append(
                CoverageGap(league.key, "drives.shape", "non-object drive row", game.game_id)
            )
            return None, gaps
        team_id = str((row.get("team") or {}).get("id") or "")
        if team_id == str(game.home_team_id):
            side = "home"
        elif team_id == str(game.away_team_id):
            side = "away"
        else:
            gaps.append(
                CoverageGap(
                    league.key,
                    "drives.identity",
                    f"drive team {team_id!r} matches neither competitor",
                    game.game_id,
                )
            )
            return None, gaps
        plays = row.get("offensivePlays")
        yards = row.get("yards")
        scored = row.get("isScore")
        if (
            not isinstance(plays, int)
            or isinstance(plays, bool)
            or not isinstance(yards, (int, float))
            or isinstance(yards, bool)
            or not isinstance(scored, bool)
        ):
            gaps.append(
                CoverageGap(
                    league.key,
                    "drives.shape",
                    "drive row missing numeric offensivePlays/yards or boolean isScore",
                    game.game_id,
                )
            )
            return None, gaps
        accum[side]["drives"] += 1
        accum[side]["scoring_drives"] += 1 if scored else 0
        accum[side]["plays"] += plays
        accum[side]["yards"] += float(yards)
    return (
        DriveStats(
            game_id=game.game_id,
            home=DriveSideStats(**accum["home"]),
            away=DriveSideStats(**accum["away"]),
        ),
        gaps,
    )


def possessions_from_box(
    league_key: str, home: TeamBox, away: TeamBox
) -> Optional[float]:
    """Estimated possessions for a basketball fixture from its own box score.

    ``FGA + 0.44*FTA - OREB + TOV`` is the standard possession estimator. It
    needs free throws and offensive rebounds as well as the mandatory three;
    when either is absent the estimator returns ``None`` rather than a
    truncated sum, because a missing term biases pace in a KNOWN direction and
    a biased pace is worse than no pace.

    Only basketball is computed here. Football, hockey and soccer have no
    single accepted possession definition, and inventing one per league would
    be four unvalidated formulas wearing the same field name.
    """
    if league_key not in {"nba", "wnba", "ncaa_m", "ncaa_w"}:
        return None
    total = 0.0
    for box in (home, away):
        fga = box.stat("field_goals_attempted")
        fta = box.stat("free_throws_attempted")
        orb = box.stat("offensive_rebounds")
        tov = box.stat("turnovers")
        if None in (fga, fta, orb, tov):
            return None
        total += fga + 0.44 * fta - orb + tov
    return total / 2.0


def parse_box_score(
    payload: Dict[str, Any], game: Game, league: League
) -> Tuple[Optional[GameBox], List[CoverageGap]]:
    """Parse both teams' box lines from a summary payload, failing closed.

    A summary with no ``boxscore`` key, or whose competitors do not match the
    scoreboard's two team ids, yields ``None`` plus a gap. It never yields a
    half-parsed box: an offensive rating computed from one team's numbers is
    not a smaller version of the truth, it is a different quantity.

    ``has_injuries`` and the rest of the summary are deliberately ignored here;
    this function's single job is the box.
    """
    gaps: List[CoverageGap] = []
    boxscore = payload.get("boxscore")
    if not isinstance(boxscore, dict):
        return None, [
            CoverageGap(league.key, "boxscore.absent", "no boxscore container", game.game_id)
        ]
    players = boxscore.get("players") or []
    football = league.sport is Sport.FOOTBALL

    def _collect(blocks: Any) -> Dict[str, Dict[str, Any]]:
        by_side: Dict[str, Dict[str, Any]] = {}
        for team_block in blocks or []:
            if not isinstance(team_block, dict):
                continue
            team = team_block.get("team") or {}
            side = str(team_block.get("homeAway") or "").strip().lower()
            if side not in {"home", "away"}:
                # Older payloads carry no ``homeAway``; resolve by team id against
                # the game rather than by array position, the same rule the
                # scoreboard parser follows.
                resolved = team_ref_id(team)
                if resolved == game.home_team_id:
                    side = "home"
                elif resolved == game.away_team_id:
                    side = "away"
                else:
                    continue
            stats = _box_stats(team_block)
            display_parsed: List[str] = []
            if football:
                # ESPN's football feed ships dash placeholders in the raw ``value``
                # field for statistics it displays perfectly (measured 2026-12-08
                # on fixture 401869535: ``totalYards value="-" displayValue="327"``,
                # same for turnovers and completionAttempts). The strict pass
                # above therefore drops the two stats football REQUIRES. The
                # fallback below recovers a statistic ONLY when the raw value is
                # absent-or-dash and the display string is an exact number — never
                # a rendering like "47.2%" — and records the provenance so an
                # audit can count display-parsed fields separately. Strict values
                # always win on collision (setdefault).
                extra, side_parsed = _box_stats_display(team_block)
                for name, value in extra.items():
                    stats.setdefault(name, value)
                display_parsed = side_parsed
            elif league.sport is Sport.BASKETBALL:
                # ESPN's basketball feed is a different rendering of the same
                # problem (measured 2026-12-08 on ncaa_m fixture 401909745):
                # every team statistic under ``boxscore.teams[]`` ships
                # ``value: null`` with the number only in ``displayValue``,
                # and the attempt counts are dash-joined PAIRS
                # ("fieldGoalsMade-fieldGoalsAttempted": "23-65"). Without
                # this pass the strict parser resolves zero statistics and
                # every basketball box fails closed.
                extra, side_parsed = _box_stats_basketball_display(team_block)
                for name, value in extra.items():
                    stats.setdefault(name, value)
                display_parsed = side_parsed
            if stats:
                by_side[side] = {
                    "team_id": team_ref_id(team) or "",
                    "stats": stats,
                    "display_parsed": display_parsed,
                }
        return by_side

    by_side = _collect(players)
    if set(by_side) != {"home", "away"} and isinstance(boxscore.get("teams"), list):
        # Real football summaries carry TEAM statistics under
        # ``boxscore.teams[]`` while ``players[]`` holds player-category groups
        # the flat parser cannot read (measured on fixture 401869535 — the
        # players pass resolves zero sides). Strictly additive: a lane whose
        # players[] pass resolves both sides is untouched, so basketball,
        # hockey and soccer parsing is unchanged.
        by_side = _collect(boxscore["teams"])
    if set(by_side) != {"home", "away"}:
        gaps.append(
            CoverageGap(
                league.key,
                "boxscore.teams",
                f"box score carries {sorted(by_side)} not both sides",
                game.game_id,
            )
        )
        return None, gaps
    home = TeamBox(str(by_side["home"]["team_id"]), "home", by_side["home"]["stats"])
    away = TeamBox(str(by_side["away"]["team_id"]), "away", by_side["away"]["stats"])
    required = BOX_SCORE_REQUIRED.get(
        "basketball" if league.sport is Sport.BASKETBALL else league.sport.value, ()
    )
    missing = tuple(
        name
        for name in required
        if home.stat(name) is None or away.stat(name) is None
    )
    if missing:
        gaps.append(
            CoverageGap(
                league.key,
                "boxscore.statistics",
                "missing required statistics: " + ", ".join(missing),
                game.game_id,
            )
        )
    possessions = None if missing else possessions_from_box(league.key, home, away)
    home_rating = away_rating = None
    if possessions and possessions > 0.0 and game.actual is not None:
        home_rating = 100.0 * float(game.actual.home_score) / possessions
        away_rating = 100.0 * float(game.actual.away_score) / possessions
    return (
        GameBox(
            game_id=game.game_id,
            home=home,
            away=away,
            possessions=possessions,
            home_offensive_rating=home_rating,
            away_offensive_rating=away_rating,
            missing=missing,
            display_parsed=tuple(
                sorted(
                    set(by_side["home"].get("display_parsed", ()))
                    | set(by_side["away"].get("display_parsed", ()))
                )
            ),
        ),
        gaps,
    )


# ---------------------------------------------------------------------------
# Predictor (FPI/BPI-shaped) parsing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PredictorEvidence:
    """Normalised FPI/BPI evidence for one fixture.

    ``prob_home`` is conditioned on no tie whenever the payload reports a tie
    probability, because a two-way market has no draw selection to absorb that
    mass (LIVE_VERIFIED 2026-11-26: NFL ``pickcenter`` moneyline sides are
    ``home``/``away`` only, whereas every soccer offer carries an explicit
    ``draw`` side). ``prob_tie`` keeps the excluded mass visible so a receipt or
    coverage file never pretends the market was strictly two-outcome.
    """

    prob_home: float
    expected_home: Optional[float]
    expected_away: Optional[float]
    stats_side: str
    prob_tie: float = 0.0
    tie_rule: str = ""
    predicted_margin: Optional[float] = None


PROB_SUM_TOLERANCE = 0.01  # payload percentages
MARGIN_TOLERANCE = 0.25  # points


def _stats_by_name(statistics: Any) -> Dict[str, float]:
    values: Dict[str, float] = {}
    for item in statistics or []:
        if not isinstance(item, dict) or item.get("name") is None:
            continue
        raw = item.get("value")
        if isinstance(raw, bool) or raw is None:
            continue
        try:
            values[str(item["name"])] = float(raw)
        except (TypeError, ValueError):
            continue
    return values


def parse_predictor(payload: Dict[str, Any], game: Game) -> PredictorEvidence:
    """Normalise a predictor payload, reconciling sides by team id.

    ``homeTeam``/``awayTeam`` placement of ``statistics`` is not guaranteed
    (observed on ``awayTeam`` for basketball BPI), so the populated side is
    identified by its team ``$ref``/id and matched against the game's
    competitors. An unreconcilable side raises; home/away are never swapped to
    make data fit.
    """
    home_side = payload.get("homeTeam") or {}
    away_side = payload.get("awayTeam") or {}
    populated = [side for side in (home_side, away_side) if side.get("statistics")]
    if not populated:
        raise EspnParseError(f"event {game.game_id}: predictor carries no statistics")
    home_ref = team_ref_id(home_side.get("team") or {})
    away_ref = team_ref_id(away_side.get("team") or {})
    if home_ref and away_ref and home_ref == away_ref:
        raise EspnIdentityError(
            f"event {game.game_id}: predictor sides both reference team {home_ref}"
        )
    if len(populated) == 2:
        return _dual_sided(game, home_side, away_side, home_ref, away_ref)

    stats_side = populated[0]
    side_id = team_ref_id(stats_side.get("team") or {})
    if side_id is None:
        raise EspnIdentityError(
            f"event {game.game_id}: predictor stats side has no resolvable team ref"
        )
    if side_id == game.home_team_id:
        is_home = True
    elif side_id == game.away_team_id:
        is_home = False
    else:
        raise EspnIdentityError(
            f"event {game.game_id}: predictor stats side team {side_id} matches neither "
            f"competitor (home {game.home_team_id}, away {game.away_team_id})"
        )
    stats = _stats_by_name(stats_side.get("statistics"))
    prob_side, prob_opp, prob_tie = _probabilities(stats, game.game_id)
    expected_side = stats.get("teamExpectedPts")
    expected_opp = stats.get("oppExpectedPts")
    _check_margin(stats, expected_side, expected_opp, game.game_id)
    win_home, win_away = _two_way(
        prob_side if is_home else prob_opp,
        prob_opp if is_home else prob_side,
        prob_tie,
        game.game_id,
    )
    prob_home = win_home
    expected_home = (expected_side if is_home else expected_opp) if (
        expected_side is not None and expected_opp is not None
    ) else None
    expected_away = (expected_opp if is_home else expected_side) if (
        expected_side is not None and expected_opp is not None
    ) else None
    margin_side = stats.get("teamPredPtDiff")
    return PredictorEvidence(
        prob_home=prob_home,
        expected_home=expected_home,
        expected_away=expected_away,
        stats_side="home" if is_home else "away",
        prob_tie=prob_tie,
        tie_rule="push_conditional" if prob_tie else "",
        predicted_margin=None if margin_side is None else round(margin_side if is_home else -margin_side, 4),
    )


def _probabilities(stats: Dict[str, float], event_id: str) -> Tuple[float, float, float]:
    """(win, loss, tie) fractions from a predictor statistics block.

    LIVE_VERIFIED 2026-11-26: NFL payloads carry ``teamChanceTie`` alongside
    ``gameProjection``/``teamChanceLoss`` and sum to 100 only when the tie is
    included (``99.6480`` without it). CFB carries ``teamPctHfa`` instead of a
    tie, so a missing tie key is a genuine zero, not a malformed payload.
    """
    projection = stats.get("gameProjection")
    chance_loss = stats.get("teamChanceLoss")
    if projection is None or chance_loss is None:
        raise EspnParseError(f"event {event_id}: predictor missing win probabilities")
    raw_tie = stats.get("teamChanceTie")
    tie = 0.0 if raw_tie is None else float(raw_tie)
    for name, value in (
        ("gameProjection", projection),
        ("teamChanceLoss", chance_loss),
        ("teamChanceTie", tie),
    ):
        if not 0.0 <= value <= 100.0:
            raise EspnParseError(f"event {event_id}: {name} {value} outside 0-100")
    total = projection + chance_loss + tie
    if abs(total - 100.0) > PROB_SUM_TOLERANCE:
        raise EspnParseError(f"event {event_id}: predictor probabilities sum to {total:.4f}")
    return projection / 100.0, chance_loss / 100.0, tie / 100.0


def _two_way(
    win_side: float, win_opp: float, tie: float, event_id: str
) -> Tuple[float, float]:
    """Condition a three-outcome split onto the two priced sides.

    Only used when the payload reports tie mass. Both returned values are
    probabilities *given the game did not end level*, which is what a two-way
    market pays on; the excluded mass is reported separately as ``prob_tie``.
    """
    if win_side <= 0.0 or win_opp <= 0.0:
        raise EspnParseError(f"event {event_id}: predictor side probability is non-positive")
    denominator = win_side + win_opp
    return win_side / denominator, win_opp / denominator


def _check_margin(
    stats: Dict[str, float],
    expected_side: Optional[float],
    expected_opp: Optional[float],
    event_id: str,
) -> None:
    difference = stats.get("teamPredPtDiff")
    if (
        expected_side is not None
        and expected_opp is not None
        and difference is not None
        and abs((expected_side - expected_opp) - difference) > MARGIN_TOLERANCE
    ):
        raise EspnParseError(
            f"event {event_id}: expected-score margin contradicts teamPredPtDiff"
        )


def _dual_sided(
    game: Game,
    home_side: Dict[str, Any],
    away_side: Dict[str, Any],
    home_ref: Optional[str],
    away_ref: Optional[str],
) -> PredictorEvidence:
    if home_ref != game.home_team_id or away_ref != game.away_team_id:
        raise EspnIdentityError(
            f"event {game.game_id}: dual-sided predictor refs {home_ref}/{away_ref} "
            f"contradict scoreboard home/away {game.home_team_id}/{game.away_team_id}"
        )
    home_stats = _stats_by_name(home_side.get("statistics"))
    away_stats = _stats_by_name(away_side.get("statistics"))
    home_win, home_loss, home_tie = _probabilities(home_stats, game.game_id)
    away_win, away_loss, away_tie = _probabilities(away_stats, game.game_id)
    if abs(home_win + away_win + home_tie - 1.0) > PROB_SUM_TOLERANCE:
        raise EspnParseError(f"event {game.game_id}: home/away projections are not complementary")
    if abs(home_loss - away_win) > PROB_SUM_TOLERANCE:
        raise EspnParseError(f"event {game.game_id}: reciprocal probabilities contradict")
    if abs(home_tie - away_tie) > PROB_SUM_TOLERANCE:
        raise EspnParseError(f"event {game.game_id}: tie probabilities contradict")
    expected_home = home_stats.get("teamExpectedPts")
    expected_away = home_stats.get("oppExpectedPts")
    win_home, win_away = _two_way(home_win, away_win, home_tie, game.game_id)
    # ``teamPredPtDiff`` is the provider's own projected margin per side. It is
    # only exposed when the two sides reconcile (home ≈ -away); otherwise it is
    # dropped rather than guessed.
    predicted_margin = None
    home_margin = home_stats.get("teamPredPtDiff")
    away_margin = away_stats.get("teamPredPtDiff")
    if (
        home_margin is not None
        and away_margin is not None
        and abs(home_margin + away_margin) <= MARGIN_TOLERANCE
    ):
        predicted_margin = round(home_margin, 4)
    return PredictorEvidence(
        prob_home=win_home,
        expected_home=expected_home,
        expected_away=expected_away,
        stats_side="home",
        prob_tie=home_tie,
        tie_rule="push_conditional" if home_tie else "",
        predicted_margin=predicted_margin,
    )


# ---------------------------------------------------------------------------
# High-level discovery
# ---------------------------------------------------------------------------


def et_days_for_sast_day(day: str) -> List[str]:
    """US Eastern ``dates=`` values that a SAST calendar day's slate can occupy.

    SAST is UTC+2, US Eastern is UTC-5/-4, so a SAST day D spans
    ``D-1T22:00Z .. DT21:59Z`` — i.e. ET days **D-1 and D**. An earlier version
    anchored on SAST midnight and then subtracted a day, which requested ET
    days D-2/D-1: the 2026-11-26 live probe captured only completed games for
    exactly that reason, and no pre-match odds existed to measure.

    LIVE_VERIFIED 2026-11-26: the corrected mapping asks for the ET days whose
    events can carry a SAST-day timestamp; the probe now records the ET dates
    it requested so this can be re-checked without guessing.
    """
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    sast = ZoneInfo("Africa/Johannesburg")
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=sast)
    end = start + timedelta(days=1) - timedelta(seconds=1)
    first: date = start.astimezone(et).date()
    last: date = end.astimezone(et).date()
    days: List[str] = []
    cursor = first
    while cursor <= last:
        days.append(cursor.strftime("%Y%m%d"))
        cursor += timedelta(days=1)
    return sorted(set(days))


def event_id_from_ref(ref: Any) -> Optional[str]:
    """Event id from a core-API event ``$ref``.

    LIVE_VERIFIED 2026-11-26: real season-index refs carry a query suffix, e.g.
    ``.../events/401856879?lang=en&region=us``. Splitting on ``/`` and asking
    ``isdigit()`` therefore returned nothing and the backfill would have
    silently stored zero historical games.
    """
    match = re.search(r"/events/(\d+)", str(ref or ""))
    return match.group(1) if match else None


def discover(client: EspnClient, league: League, day: str, observed_utc: str) -> Scoreboard:
    """Discover a SAST day's slate across the ET scoreboard days that can hold it."""
    combined = Scoreboard()
    seen: set[str] = set()
    for et_date in et_days_for_sast_day(day):
        payload = client.scoreboard(league, et_date)
        parsed = parse_scoreboard(payload, league, observed_utc)
        for game in parsed.games:
            if game.game_id in seen:
                continue
            seen.add(game.game_id)
            combined.games.append(game)
        combined.quotes.extend(parsed.quotes)
        combined.gaps.extend(parsed.gaps)
    return combined



# ---------------------------------------------------------------------------
# Summary pickcenter parsing
# ---------------------------------------------------------------------------

#: Containers inside a summary payload that can hold named-book offers. Ranked:
#: ``pickcenter`` is the book-quote list; ``odds`` is the alternate container
#: observed in the same live summaries.
PICKCENTER_CONTAINERS = ("pickcenter", "odds")


@dataclass
class PickcenterParse:
    quotes: List[BookQuote] = field(default_factory=list)
    gaps: List[CoverageGap] = field(default_factory=list)
    observed_entry_keys: List[str] = field(default_factory=list)


def summary_state(payload: Dict[str, Any]) -> str:
    """Status state of a summary's first competition (``pre``/``in``/``post``)."""
    competitions = nested(payload, "header", "competitions") or []
    if not competitions:
        return ""
    return _state(competitions[0])


def summary_status(payload: Dict[str, Any]) -> Status:
    """Full status of a summary's first competition.

    ``summary_state`` answers "is it pre/in/post"; this answers "is there a
    result", which is the only question grading may ask. A payload with no
    competition is ``Status.UNKNOWN`` — an absent header is not a final.
    """
    competitions = nested(payload, "header", "competitions") or []
    if not competitions:
        return Status.UNKNOWN
    return _competition_status(competitions[0])


def summary_scheduled_utc(payload: Dict[str, Any]) -> Optional[str]:
    """The tip time a summary reports, normalised to ``...Z`` (``None`` if absent)."""
    competitions = nested(payload, "header", "competitions") or []
    raw: Any = None
    if competitions:
        raw = competitions[0].get("date") if isinstance(competitions[0], dict) else None
    if not raw:
        raw = nested(payload, "header", "date")
    if not raw:
        return None
    try:
        return to_utc_z(raw)
    except (TypeError, ValueError):
        return None


def _provider_name(offer: Dict[str, Any]) -> str:
    provider = offer.get("provider")
    if isinstance(provider, dict):
        raw = (
            provider.get("displayName")
            or provider.get("name")
            or provider.get("id")
            or ""
        )
    elif isinstance(provider, str):
        raw = provider
    else:
        raw = offer.get("details") or offer.get("providerName") or ""
    return canonical_book(raw)


def parse_pickcenter(
    payload: Dict[str, Any], game: Game, observed_utc: str
) -> PickcenterParse:
    """Parse named-book quotes from a summary payload, failing closed.

    LIVE_VERIFIED 2026-11-26: every sampled summary (NHL, NFL, CFB, UCL) carried
    a ``pickcenter`` container, and the soccer summaries also carried an
    ``odds`` container plus a ``hasOdds`` flag — while the *scoreboard* odds
    arrays for the probed events were empty. So summary ``pickcenter`` is a real
    quote source and not an optional nicety.

    The *internal nesting* of a pickcenter entry is not yet captured, so this
    reads only extraction paths already proven on scoreboard offers
    (``moneyline|pointSpread|total`` -> side -> ``open|close`` -> ``odds``) plus
    the flat ``homeTeamOdds.moneyLine`` variant documented in the reference
    adapter. Anything else yields ``pickcenter.shape_unrecognised`` with the
    observed key list: evidence for the next probe, never a guess.
    """
    result = PickcenterParse()
    state = summary_state(payload)
    entries: List[Any] = []
    container_key = ""
    for key in PICKCENTER_CONTAINERS:
        candidate = payload.get(key)
        if isinstance(candidate, list) and candidate:
            entries = candidate
            container_key = key
            break
    if not entries:
        result.gaps.append(
            CoverageGap(game.league, "pickcenter.absent", "no pickcenter/odds entries", game.game_id)
        )
        return result
    pre_match = state == "pre" and parse_utc(observed_utc) < parse_utc(game.scheduled_utc)
    seen_keys: set[str] = set()
    declared_flags: List[Optional[bool]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        keys = sorted(str(key) for key in entry)[:24]
        seen_keys.update(keys)
        book = _provider_name(entry)
        if not book:
            result.gaps.append(
                CoverageGap(
                    game.league,
                    f"{container_key}.provider",
                    "offer without a book identity",
                    game.game_id,
                )
            )
            continue
        common = {
            "game_id": game.game_id,
            "book": book,
            "observed_utc": to_utc_z(observed_utc),
            "provider": "espn",
            "pre_match": pre_match,
        }
        market_quotes, market_gaps, market_declared = _book_market_quotes(
            entry, common, game.league
        )
        result.quotes.extend(market_quotes)
        result.gaps.extend(market_gaps)
        declared_flags.extend(market_declared)
    # Normalise across the whole payload, not per entry: two entries for the
    # same book and market must not both claim to be the main line.
    _normalize_main_lines(result.quotes, declared_flags)
    result.observed_entry_keys = sorted(seen_keys)
    if not result.quotes:
        result.gaps.append(
            CoverageGap(
                game.league,
                f"{container_key}.shape_unrecognised",
                "no recognised price path in " + ", ".join(sorted(seen_keys)[:16]),
                game.game_id,
            )
        )
    return result


# ---------------------------------------------------------------------------
# Probe report contract (the only evidence that live field coverage exists)
# ---------------------------------------------------------------------------

PROBE_SCHEMA = "bullion.espn_probe"
PROBE_MIN_COVERAGE = 0.5
#: A probe older than this stops granting ticketing permission (fail closed).
#: The probe workflow refreshes it Mon/Thu, so a healthy lane never trips this;
#: a lane whose evidence lapsed stops ticketing instead of quoting week-old books.
PROBE_MAX_AGE_HOURS = 168.0
#: Minimum pre-match events behind a coverage number before it may gate tickets.
PROBE_MIN_SAMPLE = 3


@dataclass(frozen=True)
class LanePermission:
    """Which markets may price a paper ticket, and why (or why not)."""

    ticket_markets: frozenset
    research_only: bool
    reason: str
    captured_utc: str = ""
    market_evidence: Dict[str, Any] = field(default_factory=dict)

    def allows(self, market: str) -> bool:
        return market in self.ticket_markets


def _coverage_status(entry: Dict[str, Any]) -> Tuple[Optional[float], str]:
    """(coverage, status) for one market, defaulting to insufficient evidence."""
    if not isinstance(entry, dict):
        return None, "missing_market_entry"
    status = str(entry.get("status") or "")
    coverage = entry.get("event_coverage")
    sample = entry.get("sample_size")
    if status != "ok":
        return None, status or "unreported_status"
    if not isinstance(coverage, (int, float)) or isinstance(coverage, bool):
        return None, "missing_coverage"
    if not isinstance(sample, int) or sample < PROBE_MIN_SAMPLE:
        return None, "insufficient_sample"
    return float(coverage), "ok"


def lane_permission(
    report: Optional[Dict[str, Any]],
    league: League,
    *,
    as_of_utc: Optional[str] = None,
    max_age_hours: float = PROBE_MAX_AGE_HOURS,
) -> LanePermission:
    """Fail closed unless a real probe report proves named-book coverage.

    A lane with no captured probe is not "probably fine" -- it is unverified,
    so the mission's rule applies: no tickets. Below 50% pre-kickoff named-book
    coverage on a market keeps that market out of tickets; a lane with no market
    above the bar stays in ``research_only``: forecast and grade, never ticket.

    ``status``/``sample_size`` must come with the coverage number. The
    2026-11-26 probe reported ``0.0`` coverage over **zero** pre-match events
    (it had queried the wrong ET days), which is an absent measurement, not a
    measured zero; treating that as "0% covered" would have been a silent
    mislabel, and treating it as "fine" would have been a hallucination.
    """
    if not report:
        return LanePermission(frozenset(), True, "espn_probe_evidence_missing")
    if report.get("schema_version") != PROBE_SCHEMA:
        return LanePermission(frozenset(), True, "espn_probe_schema_mismatch")
    if report.get("mode") != "live":
        return LanePermission(frozenset(), True, "espn_probe_not_live")
    raw_entry = (report.get("leagues") or {}).get(league.key)
    entry = raw_entry if isinstance(raw_entry, dict) else {}
    # Per-league timestamp WINS, with the file stamp only as fallback. Never take
    # max(report, entry): a subset probe for ncaa_w would otherwise mask a stale
    # nhl entry whose own captured_utc is two weeks old.
    captured = str(entry.get("captured_utc") or report.get("captured_utc") or "")
    if as_of_utc is not None:
        stale = True
        if captured:
            try:
                age = parse_utc(as_of_utc) - parse_utc(captured)
                # A future stamp is a corrupt stamp, not fresh evidence.
                stale = age > timedelta(hours=max_age_hours) or age.total_seconds() < 0
            except (ValueError, TypeError, OverflowError):
                stale = True  # unparseable stamp: fail closed
        if stale:
            return LanePermission(
                frozenset(), True, "espn_probe_stale", captured_utc=captured
            )
    # ``as_of_utc is None`` (offline tests and fixtures): no age check, so a
    # committed historical probe never time-bombs in a future month.
    if not isinstance(raw_entry, dict):
        return LanePermission(frozenset(), True, "espn_probe_league_missing")
    coverage = (entry.get("coverage") or {}).get("named_book_pre_tip") or {}
    markets: set[str] = set()
    evidence: Dict[str, Any] = {}
    for market in TRACKED_MARKETS:
        value, status = _coverage_status(coverage.get(market) or {})
        evidence[market] = {
            "event_coverage": value,
            "status": status,
            "sample_size": (coverage.get(market) or {}).get("sample_size"),
        }
        if value is not None and value >= PROBE_MIN_COVERAGE:
            markets.add(market)
    if league.sport is Sport.SOCCER and "moneyline_draw" not in markets:
        markets.discard("moneyline")
    markets.discard("moneyline_draw")
    if not markets:
        statuses = {item["status"] for item in evidence.values()}
        if "ok" in statuses:
            reason = "named_book_coverage_below_50pct"
        elif evidence["moneyline"]["status"] == "no_pre_match_events":
            reason = "espn_probe_no_pre_match_events"
        else:
            reason = "espn_probe_coverage_insufficient_sample"
        return LanePermission(
            frozenset(), True, reason, captured_utc=captured, market_evidence=evidence
        )
    return LanePermission(
        frozenset(markets), False, "probe_covered", captured_utc=captured, market_evidence=evidence
    )


def slate_coverage(
    games: Sequence[Game],
    quotes: Sequence[BookQuote],
    *,
    three_way: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Named-book pre-match coverage of THIS slate, by market. A census.

    The probe measures coverage over a *sample* of fixtures that happen to be
    unstarted when it runs, which is why it needs a sample floor: one fixture at
    100% is not a measurement. This is the same question asked of a different
    population — every fixture discovered for the day — so there is nothing to
    be under-sampled about. Either the named book priced the slate or it did
    not, and the denominator is the slate itself.

    ``offered`` counts fixtures; ``priced`` counts fixtures with at least one
    pre-match named-book quote in that market. A three-way lane's moneyline only
    counts when the quote carries a draw price, mirroring
    :func:`lane_permission`, which refuses to ticket a two-way moneyline for a
    sport that draws.
    """
    # A settled fixture cannot be priced again, so counting it in the
    # denominator would report a slate as half-covered when every priceable
    # game is priced. Only fixtures still to be decided are offered.
    offered = [game.game_id for game in games if game.status is not Status.FINAL]
    if not offered:
        return {}
    seen: Dict[str, set] = {market: set() for market in TRACKED_MARKETS}
    for quote in quotes:
        if not quote.pre_match or quote.provenance != "named_book":
            continue
        if quote.provider != "espn" or quote.market not in seen:
            continue
        if not quote.side_prices:
            continue
        if three_way and quote.market == "moneyline" and "draw" not in quote.side_prices:
            continue
        if quote.game_id in offered:
            seen[quote.market].add(quote.game_id)
    total = len(offered)
    return {
        market: {
            "offered": total,
            "priced": len(priced),
            "coverage": round(len(priced) / total, 4),
        }
        for market, priced in seen.items()
    }


def slate_admission(census: Dict[str, Dict[str, Any]]) -> frozenset:
    """Which markets a :func:`slate_coverage` census admits, if any.

    Two conditions, both borrowed rather than invented: the same 50% coverage
    bar the probe applies, and the same floor of three observations. The floor
    counts (fixture, market) observations rather than fixtures, because a
    census has no sampling error — "the league had one fixture today" is not the
    same statement as "we cannot tell whether the book prices this league", and
    the first must not be read as the second. What the floor still refuses is a
    single parsed row, which is what a feed glitch looks like.
    """
    barred = frozenset(
        market
        for market, evidence in census.items()
        if float(evidence.get("coverage") or 0.0) >= PROBE_MIN_COVERAGE
    )
    observations = sum(int(census[market].get("priced") or 0) for market in barred)
    return barred if observations >= PROBE_MIN_SAMPLE else frozenset()


def game_from_summary(
    payload: Dict[str, Any], league: League, event_id: Optional[str] = None
) -> Game:
    """Build a Game from a summary header (used by historical backfill).

    Requires a ``post`` competition: a result row is never built from a live or
    partial payload. ``event_id`` is the id that was requested, and wins over an
    absent header id: a summary header's id shape is not proven for
    hockey/football/soccer, but the caller always knows which id it fetched.
    """
    competitions = nested(payload, "header", "competitions") or []
    if not competitions:
        raise EspnParseError("summary carries no competition")
    competition = competitions[0]
    status = _competition_status(competition)
    if status is not Status.FINAL:
        raise EspnIdentityError(
            f"summary status={status.value!r}; refusing to build a fixture"
        )
    home, away = sides(competition)
    home_id = team_ref_id(home.get("team") or {})
    away_id = team_ref_id(away.get("team") or {})
    if not home_id or not away_id:
        raise EspnIdentityError("summary competitor team reference cannot be resolved")
    scheduled = competition.get("date") or nested(payload, "header", "date")
    if not scheduled:
        raise EspnParseError("summary carries no date")
    event_id = str(
        event_id or payload.get("header", {}).get("id") or nested(competition, "id") or ""
    )
    if not event_id:
        raise EspnParseError("summary carries no event id")
    return Game(
        game_id=event_id,
        league=league.key,
        season=str(nested(payload, "header", "season", "year") or ""),
        home_team_id=home_id,
        away_team_id=away_id,
        home_name=str(nested(home, "team", "displayName") or "").strip(),
        away_name=str(nested(away, "team", "displayName") or "").strip(),
        scheduled_utc=to_utc_z(scheduled),
        status=Status.FINAL,
        neutral_site=bool(competition.get("neutralSite")),
        venue=str(nested(competition, "venue", "fullName") or ""),
    )
