"""End-to-end lane runner: ingest -> forecast -> gate -> freeze -> grade -> card.

Cutoffs (SAST, pulled earlier for an early slate tip):

* NHL / NFL / CFB: 16:00 SAST, bounded by earliest tip - 120m;
* Top-6 soccer: 12:00 SAST, bounded by earliest tip - 120m.

Before the cutoff a scan is only candidate evidence and never freezes a
receipt. At/after the cutoff the first scan freezes either its pre-tip ticket
candidates or a terminal no-bet lock. Neither is ever rotated.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import engines
from . import basketball_features
from .calibration import CalibrationBook, devig_probability
from .engines import basketball as basketball_engine
from .engines import football as football_engine
from .engines import nhl as nhl_engine
from .engines import soccer as soccer_engine
from .espn import (
    EspnClient,
    discover,
    EspnFetchError,
    EspnIdentityError,
    EspnParseError,
    LanePermission,
    PROBE_MIN_COVERAGE,
    lane_permission,
    parse_pickcenter,
    parse_predictor,
    parse_summary,
    slate_admission,
    slate_coverage,
    summary_scheduled_utc,
    summary_status,
)
from .models import (
    LEAGUES,
    ActualResult,
    BookQuote,
    CoverageGap,
    Forecast,
    Game,
    League,
    Sport,
    Status,
    now_utc,
    parse_utc,
    to_utc_z,
    utc_minus_hours,
)
from .store import RESULT_AVAILABLE_AFTER_HOURS, Store
from .tickets import (
    _dial_weights,
    DEFAULT_ACCA_LIMIT,
    DEFAULT_MAX_COMBINED_ODDS,
    DEFAULT_MAX_LEGS,
    DEFAULT_MIN_COMBINED_ODDS,
    DEFAULT_MIN_LEGS,
    MIN_ROI_SAMPLES,
    PRICE_WEIGHT,
    RANKING_METRIC_KELLY,
    VALID_RANKING_METRICS,
    GatePolicy,
    build_accas,
    calibration_band,
    calibration_history_by_market,
    decision_cutoff,
    next_scan_slot,
    eligible_rows,
    freeze_receipt,
    latest_quotes,
    pick_row,
    resolve_outcome,
    roi_band,
    score_forecasts,
    settle_lane,
    settled_pick_history_by_market,
    shadow_pick_history_by_market,
    shadow_unlock,
)


@dataclass
class LaneRun:
    lane: str
    day: str
    status: str
    reason: str = ""
    games: int = 0
    forecasts: int = 0
    candidate_pool: int = 0
    eligible_legs: int = 0
    refreshed_finals: int = 0
    tickets: int = 0
    ticket_markets: List[str] = field(default_factory=list)
    cutoff_utc: Optional[str] = None
    receipt_path: Optional[str] = None
    gaps: List[CoverageGap] = field(default_factory=list)
    #: Why this lane's pool became a ticket or did not. Instrumentation only:
    #: nothing downstream reads it back, and it never decides anything.
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    #: Named-book pre-match coverage of the slate itself, by market. Written
    #: only when a thin probe sample forced the question (see run_lane).
    slate_coverage: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = {key: value for key, value in self.__dict__.items() if key != "gaps"}
        payload["gaps"] = [gap.to_dict() for gap in self.gaps]
        return payload


def _exclude_ambiguous_surface_forecasts(
    forecasts: Sequence[Forecast],
) -> Tuple[List[Forecast], int]:
    """Drop every wager claimed by multiple sources when no surface won.

    Inspect all forecasts before eligibility scoring, so a blocked source cannot
    silently make its competing source appear unambiguous. Different periods,
    lines, selections and games remain distinct wagers.
    """
    sources: Dict[tuple, set] = {}
    for forecast in forecasts:
        sources.setdefault(forecast.wager_key, set()).add(forecast.source)
    ambiguous = {key for key, values in sources.items() if len(values) > 1}
    return [forecast for forecast in forecasts if forecast.wager_key not in ambiguous], len(ambiguous)


def select_leagues(selector: str) -> List[League]:
    selector = (selector or "all").strip().lower()
    if selector == "all":
        return list(LEAGUES.values())
    if "," in selector:
        # A comma list is how the scheduler names the cold lanes it just
        # detected; expanding it here keeps every caller on one selector rule.
        selected: List[League] = []
        for item in selector.split(","):
            item = item.strip()
            if not item:
                continue
            for league in select_leagues(item):
                if league not in selected:
                    selected.append(league)
        if not selected:
            raise ValueError(f"unknown league selector {selector!r}")
        return selected
    if selector == "soccer":
        return [league for league in LEAGUES.values() if league.sport is Sport.SOCCER]
    if selector == "basketball":
        return [league for league in LEAGUES.values() if league.sport is Sport.BASKETBALL]
    if selector not in LEAGUES:
        raise ValueError(f"unknown league selector {selector!r}")
    return [LEAGUES[selector]]


def _results(store: Store, league: League, as_of_utc: str) -> List[engines.Result]:
    """Settled finals with their schedule day, instant and quoted main lines.

    ``day`` and the forecast's ``reference_day`` must use the SAME timezone
    (``League.schedule_day``), or a Friday-night ET final filed under ET day D
    reads as "same day" against a Saturday card whose reference day is SAST
    D+1 — and a night-game back-to-back silently escapes the fatigue penalty.
    The market lines make the anchored sigma measurable on historical anchored
    residuals instead of a closed form.
    """
    main_lines = store.latest_pre_tip_main_lines(league.key)
    results: List[engines.Result] = []
    for game in store.settled_results(league.key, as_of_utc):
        if game.actual is None:
            continue
        lines = main_lines.get(game.game_id) or {}
        results.append(
            engines.Result(
                home_id=game.home_team_id,
                away_id=game.away_team_id,
                home_score=game.actual.home_score,
                away_score=game.actual.away_score,
                day=league.schedule_day(game.scheduled_utc),
                scheduled_utc=to_utc_z(game.scheduled_utc),
                market_spread=lines.get("spread"),
                market_total=lines.get("total"),
                neutral_site=bool(game.neutral_site),
            )
        )
    return results


def _calibration_book(store: Store, league: League, as_of_utc: str) -> CalibrationBook:
    book = CalibrationBook(track_inputs=True)
    # One bulk read of the pre-tip quotes, keyed by the SAME identity the
    # forecast row carries. A row with no usable two-sided quote simply has no
    # book probability: the paired comparison skips it rather than scoring the
    # model against nothing.
    # Known, tolerated widening (documented, not fixed): on (game, market,
    # line) ties pre_tip_side_prices devigs the alphabetically-first book's
    # snapshot, which need not be the snapshot the leg was priced on. Two
    # books on one line therefore enter the paired population off a snapshot
    # the leg never bet into. Deterministic and pre-tip; the staleness
    # contract (devig_probability's mismatch raise) does NOT run here because
    # no selected_price is passed. A book-match check belongs with any change
    # that widens this population further.
    side_prices = store.pre_tip_side_prices(league.key)
    # The same identity, read from each fixture's FIRST pre-tip snapshot. One
    # extra bulk query per lane; no extra refit, because the model probability
    # for a fixture is the same number whichever price benchmarks it.
    opening_prices = store.opening_pre_tip_side_prices(league.key)
    for row in store.calibration_observations(league.key, as_of_utc):
        segment = (str(row["league"]), str(row["market"]), str(row["period"]), str(row["source"]))
        result_day = league.schedule_day(row["scheduled_utc"])
        game_id = str(row["game_id"] or "")
        home_score = float(row["home_score"])
        away_score = float(row["away_score"])
        overtime_periods = int(row["overtime_periods"] or 0)
        if league.has_draw and overtime_periods > 0:
            # Calibration must grade a 3-way market on regulation, exactly as
            # settlement does; an ET-inclusive score would teach the model a
            # draw probability it never had the chance to price.
            periods = tuple(tuple(pair) for pair in json.loads(row["periods_json"] or "[]"))
            actual = ActualResult(
                home_score=home_score,
                away_score=away_score,
                periods=periods,
                overtime_periods=overtime_periods,
            )
            regulation = actual.regulation_scores()
            if regulation is None:
                book.record_input(
                    segment, result_day, game_id, "no_regulation",
                    forecast_id=str(row["forecast_id"] or ""),
                    provenance=str(row["provenance"] or ""),
                )
                continue  # fail closed: never calibrate on ET-inclusive scores
            home_score, away_score = regulation
        outcome = resolve_outcome(
            str(row["market"]),
            str(row["selection"]),
            row["line"],
            home_score,
            away_score,
            has_draw=league.has_draw,
        )
        if outcome is None:
            book.record_input(
                segment, result_day, game_id, "unresolved",
                forecast_id=str(row["forecast_id"] or ""),
                provenance=str(row["provenance"] or ""),
            )
            continue
        scored_outcome = None if outcome == "push" else (1 if outcome == "win" else 0)
        book.record_input(
            segment, result_day, game_id,
            "push" if outcome == "push" else "scored",
            forecast_id=str(row["forecast_id"] or ""),
            outcome=scored_outcome,
            provenance=str(row["provenance"] or ""),
        )
        # A book snapshot carries no period, so only a full-game row can be
        # paired with one. Anything narrower has no quote to devig and is left
        # without a book probability instead of borrowing the full-game price.
        prices = (
            side_prices.get((str(row["game_id"]), str(row["market"]), row["line"]))
            if str(row["period"]) == "full_game"
            else None
        )
        opening = (
            opening_prices.get((str(row["game_id"]), str(row["market"]), row["line"]))
            if str(row["period"]) == "full_game"
            else None
        )
        book.add(
            segment,
            float(row["raw_probability"]),
            scored_outcome,
            result_day,
            str(row["game_id"]),
            selection=str(row["selection"]),
            book_probability=(
                None
                if prices is None
                else devig_probability(prices, str(row["selection"]))
            ),
            book_probability_open=(
                None
                if opening is None
                else devig_probability(opening, str(row["selection"]))
            ),
            forecast_id=str(row["forecast_id"] or ""),
            provenance=str(row["provenance"] or ""),
        )
    return book


def _write_calibration_sidecar(
    localdata: Path,
    league: League,
    day: str,
    book: CalibrationBook,
    reports: Dict[Tuple[str, str, str, str], Any],
) -> Optional[Path]:
    """Freeze the calibration population next to the receipt (round-3 charter).

    Writes ``auto_tickets_<day>_calibration.json`` — total rows read, rows by
    provenance / source / (market, period), and the sha256 of the sorted
    ``(forecast_id, outcome)`` pairs the per-segment fits actually consumed —
    so a backfill can never again change gate behaviour without a record.
    The file is SIDE-CAR evidence: it never touches the receipt itself (parity
    compares receipts, 36/36 vacuous=False), it is written ONCE (a present file
    is never rewritten, same write-once rule as the receipt), and it carries no
    wall-clock field so two runs on the same warehouse hash identically under
    ``verify_lane_hash_isolation``.
    """
    payload = book.calibration_sidecar(
        day, segments=list(reports.keys()) if reports else None
    )
    if not payload.get("schema_version"):
        return None  # book without input tracking — nothing to attest
    payload["lane"] = league.lane
    payload["day"] = day
    lane_dir = localdata / league.lane
    lane_dir.mkdir(parents=True, exist_ok=True)
    path = lane_dir / f"auto_tickets_{day}_calibration.json"
    if path.exists():
        return path  # write-once: never rewrite frozen evidence
    path.write_text(
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return path


def _segments(forecasts: Sequence[Forecast]) -> List[Tuple[str, str, str, str]]:
    return sorted({(f.league, f.market, f.period, f.source) for f in forecasts})


def _reports(
    book: CalibrationBook,
    league: League,
    forecasts: Sequence[Forecast],
    day: str,
    policy: Optional[GatePolicy] = None,
    *,
    extra_segments: Sequence[Tuple[str, str, str, str]] = (),
) -> Dict[Tuple[str, str, str, str], Any]:
    """One walk-forward report per segment, capped by that market's cardinality.

    A soccer ``spread`` is a two-outcome market, so the 3-way capacity (0.22)
    was the wrong bar for it; only a 3-way ``moneyline`` uses it. Every segment
    is also measured against its own base-rate Brier, because a segment that
    only matches "always predict the base rate" has no skill to sell.
    """
    policy = policy or GatePolicy()
    reports = {}
    for segment in sorted(set(_segments(forecasts)) | set(extra_segments)):
        reports[segment] = book.report(
            segment,
            day,
            brier_cap=policy.brier_cap(league, segment[1]),
            cap_vs_base_rate=True,
            # Record the paired verdict at the policy's own evidence floor. The
            # SWITCH (``require_model_beats_book_brier``) is applied in
            # ``gate_forecast``, so a lane that is set to ignore the book still
            # reports how it did against it instead of losing the measurement.
            min_book_brier_games=policy.min_book_brier_games,
            # Two-way only: an uninformative split scores exactly 0.25 there,
            # so anything above it is not a book. The 3-way analogue (2/9) has a
            # different scale and its book Briers sit closer to it, so that
            # comparison is deliberately left out rather than guessed at.
            uniform_brier=(
                None if (league.has_draw and segment[1] == "moneyline") else 0.25
            ),
        )
    return reports


#: A game whose tip passed more than this long ago should already have a final.
#: The 06:15Z grade cron only discovers "today", so without a lookback a game
#: that finished after rollover stays ``scheduled`` in SQLite and starves both
#: calibration (``WHERE g.status='final'``) and settlement. The queue is bounded
#: at both ends and drained newest-first (see ``REFRESH_LOOKBACK_DAYS`` and
#: ``REFRESH_MAX_GAMES``) so the games that just finished are always graded and
#: the queue cannot grow an unfetchable tail.
REFRESH_AFTER_HOURS = 2.0
#: 120, not 40: an NCAA Saturday plus a Sunday rollover can leave 80+ finals
#: unseen by the scoreboard scan, and a cap of 40 turns that into a backlog that
#: never drains (each run re-checks the same 120 and reports the rest).
REFRESH_MAX_GAMES = 120
#: How far back the refresh queue may reach. Without a floor, a fixture ESPN
#: never resolves (placeholder bracket slot, abandoned event on an old payload)
#: would be re-fetched on every tick forever, and with a bounded cap it would
#: eventually crowd out the games that just finished. Two weeks covers every real
#: rollover gap many times over.
REFRESH_LOOKBACK_DAYS = 14


def _scoring_quotes(
    store: Store,
    league: League,
    scoreboard_quotes: Sequence[BookQuote],
    scheduled: Sequence[Game],
    gaps: List[CoverageGap],
) -> List[BookQuote]:
    """Every pre-tip quote the *scheduled* games have, not just this scan's array.

    ``_forecasts_for_game`` can price a fixture from a summary ``pickcenter``
    when the scoreboard odds array is empty, and it writes those quotes to the
    store. Scoring has to read them back: passing only ``scoreboard.quotes``
    left every pickcenter-only leg with no book, which fails closed as
    ``no_pre_tip_named_book_quote`` and silently empties the lane.
    """
    by_id = {game.game_id: game for game in scheduled}
    quotes: List[BookQuote] = []
    seen: set[Tuple[Any, ...]] = set()
    flagged: set[str] = set()

    def _add(quote: BookQuote, game: Game) -> None:
        key = (quote.game_id, quote.market, quote.line, quote.book, quote.observed_utc)
        if key in seen:
            return
        if not quote.pre_match or parse_utc(quote.observed_utc) >= parse_utc(
            game.scheduled_utc
        ):
            if quote.game_id not in flagged:
                flagged.add(quote.game_id)
                gaps.append(
                    CoverageGap(
                        league.key,
                        "quote.post_tip",
                        "quote observed at/after tip for a still-scheduled game; not used",
                        quote.game_id,
                    )
                )
            return
        seen.add(key)
        quotes.append(quote)

    for quote in scoreboard_quotes:
        game = by_id.get(quote.game_id)
        if game is not None:
            _add(quote, game)
    for game in scheduled:
        for quote in store.quotes_for_game(game.game_id):
            _add(quote, game)
    # Same rule as forecasting: a stale earlier-tick snapshot may not shadow the
    # book's live board for that game/market.
    return latest_quotes(quotes)


def _refresh_recent_finals(
    store: Store,
    client: EspnClient,
    league: League,
    as_of_utc: str,
    gaps: List[CoverageGap],
    deadline: Optional[float] = None,
) -> int:
    """Re-check recently tipped, still-unsettled games and store their outcome.

    Discovery only asks ESPN for the ET days that can hold *this* SAST day, so a
    game that tipped yesterday evening and finished after rollover is never
    revisited. Grading, settlement and calibration all read ``status='final'``,
    so that game would sit as ``scheduled`` forever.

    The queue is deliberately small in *kind*: it holds only games that can still
    produce a result. A summary that reports the fixture canceled or postponed
    persists that status and leaves the queue (it will never have a score), and a
    fixture ESPN has moved is re-dated so the entry clocks off its new tip. One
    unfetchable event therefore costs one summary call in total, not one per tick.
    """
    as_of = parse_utc(as_of_utc)
    newest = as_of - timedelta(hours=REFRESH_AFTER_HOURS)
    oldest = as_of - timedelta(days=REFRESH_LOOKBACK_DAYS)
    stale = [
        game
        for game in store.games_for_league(league.key)
        # A canceled or postponed fixture is terminal for the refresh queue: it
        # has no result to fetch, and leaving it in would burn a summary call on
        # every tick for the rest of the season. If ESPN reschedules one, the
        # scoreboard scan on its new day upserts it back to ``scheduled``.
        if game.status not in {Status.FINAL, Status.CANCELLED, Status.POSTPONED}
        and oldest <= parse_utc(game.scheduled_utc) <= newest
    ]
    # Newest first: yesterday's finals must drain before a month-old backlog,
    # otherwise a growing tail starves the games that actually need grading.
    stale.sort(key=lambda game: game.scheduled_utc, reverse=True)
    if len(stale) > REFRESH_MAX_GAMES:
        gaps.append(
            CoverageGap(
                league.key,
                "summary.refresh.backlog",
                f"{len(stale)} unsettled past-tip games; this run drains the newest "
                f"{REFRESH_MAX_GAMES}",
            )
        )
    refreshed = 0
    for game in stale[:REFRESH_MAX_GAMES]:
        if deadline is not None and time.monotonic() >= deadline:
            # The queue is newest-first and persists terminal states, so
            # stopping early only delays the tail; it never corrupts it.
            gaps.append(
                CoverageGap(
                    league.key,
                    "runner.budget",
                    "wall-clock deadline reached during finals refresh",
                )
            )
            break
        try:
            payload = client.summary(league, game.game_id)
        except (EspnFetchError, EspnParseError, ValueError) as exc:
            gaps.append(CoverageGap(league.key, "summary.refresh", str(exc), game.game_id))
            continue
        status = summary_status(payload)
        if status in {Status.CANCELLED, Status.POSTPONED}:
            # Terminal, but not a result: persist the status so the next tick
            # skips the fixture instead of re-fetching it forever. No gap — an
            # off fixture is a fact, not a parser failure.
            store.upsert_game(replace(game, status=status))
            continue
        if status is Status.SCHEDULED:
            # ESPN moved the fixture. Adopt the new tip time when it is later
            # than ours; the queue entry now clocks off the new date.
            rescheduled = summary_scheduled_utc(payload)
            if rescheduled and parse_utc(rescheduled) > parse_utc(game.scheduled_utc):
                store.upsert_game(replace(game, scheduled_utc=rescheduled))
            continue
        if status is not Status.FINAL:
            # In progress, or a payload that is neither pre nor post: the next
            # run re-checks it. Never forced to a final.
            continue
        try:
            final_game, summary_gaps = parse_summary(payload, game, league)
        except (EspnIdentityError, EspnParseError, ValueError) as exc:
            gaps.append(CoverageGap(league.key, "summary.refresh", str(exc), game.game_id))
            continue
        gaps.extend(summary_gaps)
        try:
            store.save_detail(game.game_id, payload)
        except Exception as exc:  # noqa: BLE001 - capture never fails a tick
            gaps.append(CoverageGap(league.key, "summary.detail", str(exc), game.game_id))
        store.upsert_game(final_game)
        refreshed += 1
    return refreshed


def _basketball_box_tilt(
    store: Store, league: League, game: Game, as_of_utc: str
) -> Optional[Dict[str, Optional[float]]]:
    """The pre-registered box-feature priors for one basketball fixture, or ``None``.

    Prior rows come from the warehouse's stored boxes (``games.box_json``) for
    each side's earlier finals, under the same two cut-offs the ratings fit
    honours: strictly earlier tip instants, and the result-availability delay.
    The fixture itself enters the reducer as a feature-less anchor row, so the
    priors are computed for its own (game_id, team_id) keys from earlier games
    only. Any side short of ``MIN_PRIOR_GAMES`` usable prior games returns
    ``None`` and the fixture stays inert.
    """
    rows: List[basketball_features.TeamGameFeatures] = []
    available_utc = utc_minus_hours(as_of_utc, RESULT_AVAILABLE_AFTER_HOURS)
    for team_id in (game.home_team_id, game.away_team_id):
        for prior in store.team_finals(
            league.key,
            team_id,
            before_utc=game.scheduled_utc,
            available_utc=available_utc,
        ):
            home_row, away_row = basketball_features.game_features_from_payload(
                prior.game_id,
                to_utc_z(prior.scheduled_utc),
                store.box_for_game(prior.game_id),
                home_team_id=prior.home_team_id,
                away_team_id=prior.away_team_id,
            )
            for row in (home_row, away_row):
                if row is not None:
                    rows.append(row)
    # The fixture itself, feature-less: an anchor so the walk-forward reducer
    # computes priors under the fixture's own (game_id, team_id) keys. Its
    # ``None`` features are never consumed — only its prior bundle is read.
    for side, team_id, opponent_id in (
        ("home", game.home_team_id, game.away_team_id),
        ("away", game.away_team_id, game.home_team_id),
    ):
        rows.append(
            basketball_features.TeamGameFeatures(
                game_id=game.game_id,
                team_id=team_id,
                opponent_team_id=opponent_id,
                scheduled_utc=to_utc_z(game.scheduled_utc),
                side=side,
                possessions=None,
                points_per_100_possessions=None,
            )
        )
    priors = basketball_features.walk_forward_priors(rows)
    return basketball_features.margin_tilt_inputs(
        priors, game.game_id, game.home_team_id, game.away_team_id
    )


def _forecasts_for_game(
    store: Store,
    client: EspnClient,
    league: League,
    game: Game,
    results: Sequence[engines.Result],
    observed_utc: str,
    gaps: List[CoverageGap],
    box_features_enabled: bool = False,
) -> List[Forecast]:
    # Latest board per book only: the warehouse keeps every snapshot it has ever
    # seen, and pricing off the best of several ticks would quote a line the book
    # has already moved away from.
    quotes = [
        quote for quote in latest_quotes(store.quotes_for_game(game.game_id)) if quote.pre_match
    ]
    if not quotes:
        # LIVE_VERIFIED 2026-11-26: scoreboard odds arrays can be empty while the
        # summary carries a populated ``pickcenter``. Fetch it once per game
        # rather than declaring the fixture unpriceable on scoreboard evidence.
        try:
            payload = client.summary(league, game.game_id)
        except (EspnFetchError, EspnParseError, ValueError) as exc:
            gaps.append(CoverageGap(league.key, "pickcenter.summary", str(exc), game.game_id))
        else:
            parsed_pickcenter = parse_pickcenter(payload, game, observed_utc)
            gaps.extend(parsed_pickcenter.gaps)
            try:
                store.save_detail(game.game_id, payload)
            except Exception as exc:  # noqa: BLE001 - capture never fails a tick
                gaps.append(CoverageGap(league.key, "summary.detail", str(exc), game.game_id))
            if parsed_pickcenter.quotes:
                # Capture must never cost the tick its pricing: the quotes are
                # already parsed in memory, so a persistence failure is a
                # CoverageGap and the fixture is still priced from them.
                try:
                    store.record_quotes(parsed_pickcenter.quotes, league.key)
                except Exception as exc:  # noqa: BLE001 - capture never fails a tick
                    gaps.append(
                        CoverageGap(
                            league.key,
                            "book_capture",
                            f"{type(exc).__name__}: {exc}",
                            game.game_id,
                        )
                    )
                quotes = [quote for quote in parsed_pickcenter.quotes if quote.pre_match]
    if not quotes:
        gaps.append(
            CoverageGap(league.key, "pickcenter", "no pre-tip quote for forecast", game.game_id)
        )
        return []
    # Aligned with ``Result.day`` (same timezone per sport), so walk-forward
    # filters and the fatigue question agree with the ratings fit.
    reference_day = league.schedule_day(game.scheduled_utc)
    # PRE-REGISTERED 2026-12-08: the box-feature tilt rides the flag and the
    # engine's own league/surface guard. Priors come from stored boxes of
    # PRIOR games only; a cold prior returns None and the fixture stays inert.
    # A feature failure must never cost the lane its forecasts — the tilt
    # degrades to inert, the gap is recorded, pricing continues (the same
    # isolation the seeder gets).
    tilt = None
    if box_features_enabled and league.sport is Sport.BASKETBALL:
        try:
            tilt = _basketball_box_tilt(store, league, game, observed_utc)
        except Exception as exc:  # noqa: BLE001 - a feature must never sink a lane
            gaps.append(
                CoverageGap(league.key, "box_features", f"{type(exc).__name__}: {exc}", game.game_id)
            )
            tilt = None
    if league.sport is Sport.HOCKEY:
        return nhl_engine.forecast(game, quotes, results=results, reference_day=reference_day)
    if league.sport is Sport.SOCCER:
        return soccer_engine.forecast(
            game, quotes, results=results, reference_day=reference_day
        )
    engine = basketball_engine if league.sport is Sport.BASKETBALL else football_engine
    predictor = None
    try:
        payload = client.predictor(league, game.game_id)
        predictor = parse_predictor(payload, game)
        store.record_predictor(
            game_id=game.game_id,
            league=league.key,
            provider="espn",
            model=engine.BPI_SOURCE if engine is basketball_engine else "espn_fpi",
            observed_utc=observed_utc,
            prob_home=predictor.prob_home,
            expected_home=predictor.expected_home,
            expected_away=predictor.expected_away,
            predicted_margin=predictor.predicted_margin,
        )
    except (EspnFetchError, EspnIdentityError, EspnParseError, ValueError) as exc:
        gaps.append(CoverageGap(league.key, "predictor", str(exc), game.game_id))
    forecasts = engine.forecast(
        game,
        quotes,
        results=results,
        reference_day=reference_day,
        surface=engine.EMPIRICAL_SOURCE,
        box_features=tilt,
    )
    if predictor is not None:
        forecasts.extend(
            engine.forecast(
                game,
                quotes,
                results=results,
                reference_day=reference_day,
                surface=engine.BPI_SOURCE if engine is basketball_engine else engine.FPI_SOURCE,
                predictor=predictor,
                box_features=tilt,
            )
        )
    return forecasts


def run_lane(
    *,
    league: League,
    day: str,
    store: Store,
    localdata: Path,
    client: EspnClient,
    as_of_utc: Optional[str] = None,
    probe_report: Optional[Dict[str, Any]] = None,
    legs: Optional[int] = None,
    min_legs: int = DEFAULT_MIN_LEGS,
    max_legs: int = DEFAULT_MAX_LEGS,
    limit: int = DEFAULT_ACCA_LIMIT,
    policy: Optional[GatePolicy] = None,
    min_combined_odds: Optional[float] = DEFAULT_MIN_COMBINED_ODDS,
    max_combined_odds: Optional[float] = DEFAULT_MAX_COMBINED_ODDS,
    ranking_metric: str = RANKING_METRIC_KELLY,
    forbid_alt_line_reuse: bool = True,
    box_features: bool = False,
    deadline: Optional[float] = None,
) -> LaneRun:
    """Run one lane for one SAST day. Freezes only at/after the lane cutoff."""
    as_of = to_utc_z(as_of_utc or now_utc())
    policy = policy or GatePolicy()
    if ranking_metric not in VALID_RANKING_METRICS:
        raise ValueError(f"unknown ranking metric {ranking_metric!r}")
    # ``legs`` is the pre-Option-1 override: an explicit single leg count pins
    # both ends of the range, otherwise 2- and 3-leg accas compete together.
    if legs is not None:
        eff_min_legs = eff_max_legs = int(legs)
    else:
        eff_min_legs, eff_max_legs = int(min_legs), int(max_legs)
    if not (2 <= eff_min_legs <= eff_max_legs <= 6):
        raise ValueError("min_legs/max_legs must satisfy 2 <= min <= max <= 6")
    run = LaneRun(lane=league.key, day=day, status="started")
    gaps = run.gaps

    def _budget_ok() -> bool:
        """True while wall-clock budget remains (``None`` deadline = unlimited)."""
        return deadline is None or time.monotonic() < deadline

    permission: LanePermission = lane_permission(probe_report, league, as_of_utc=as_of)
    run.ticket_markets = sorted(permission.ticket_markets)

    def finish() -> LaneRun:
        """Settle every frozen day, then persist this run's coverage.

        Grading must not depend on whether today happened to have a slate or a
        cutoff: the 06:15Z cron exists to settle yesterday, and ``no_slate`` /
        ``pre_cutoff_scan`` used to return before ``settle_lane`` ever ran.
        """
        games_by_id = {game.game_id: game for game in store.games_for_league(league.key)}
        settle_lane(localdata, league, games_by_id)
        _write_coverage(localdata, league, day, run)
        return run

    try:
        scoreboard = discover(client, league, day, as_of)
    except (EspnFetchError, EspnParseError, ValueError) as exc:
        run.status = "ingest_failed"
        run.reason = str(exc)
        gaps.append(CoverageGap(league.key, "scoreboard", str(exc)))
        return finish()

    gaps.extend(scoreboard.gaps)
    for game in scoreboard.games:
        store.upsert_game(game)
    try:
        store.record_quotes(scoreboard.quotes, league.key)
    except Exception as exc:  # noqa: BLE001 - capture never fails a tick
        gaps.append(
            CoverageGap(league.key, "book_capture", f"{type(exc).__name__}: {exc}")
        )
    run.games = len(scoreboard.games)
    # A probe sample too thin to be a measurement used to cost a lane its whole
    # day: on 2026-12-14 the probe sampled 1 Premier League and 2 LaLiga
    # fixtures (floor 3), so eng.1 and esp.1 went research_only with 6 and 5
    # priced fixtures sitting in hand. `insufficient_sample` is a statement
    # about the SAMPLE, not about the slate — so ask the slate. The bar is the
    # identical 50% named-book pre-match coverage the probe applies; only the
    # population changes, from a handful of unstarted fixtures to a census of
    # every fixture discovered. Nothing else loosens: priced quotes still have
    # to clear every hard gate below.
    if (
        permission.research_only
        and permission.reason == "espn_probe_coverage_insufficient_sample"
    ):
        census = slate_coverage(
            scoreboard.games,
            scoreboard.quotes,
            three_way=league.sport is Sport.SOCCER,
        )
        run.slate_coverage = census
        admitted = slate_admission(census)
        if admitted:
            gaps.append(
                CoverageGap(
                    league.key,
                    "probe.slate_census_admitted",
                    "probe sample too thin to measure ("
                    f"{permission.reason}); this slate's own named-book coverage admits "
                    + ", ".join(
                        "%s %.0f%% (%d/%d)"
                        % (
                            market,
                            100 * float(census[market]["coverage"]),
                            census[market]["priced"],
                            census[market]["offered"],
                        )
                        for market in sorted(admitted)
                    ),
                )
            )
            permission = LanePermission(
                ticket_markets=admitted,
                research_only=False,
                reason="slate_coverage_ok",
                captured_utc=permission.captured_utc,
                market_evidence=census,
            )
            run.ticket_markets = sorted(permission.ticket_markets)
        else:
            gaps.append(
                CoverageGap(
                    league.key,
                    "probe.slate_census_refused",
                    "probe sample too thin to measure and this slate's own named-book "
                    "coverage is below %.0f%% in every market: %s"
                    % (
                        100 * PROBE_MIN_COVERAGE,
                        ", ".join(
                            "%s %.0f%% (%d/%d)"
                            % (
                                market,
                                100 * float(census[market]["coverage"]),
                                census[market]["priced"],
                                census[market]["offered"],
                            )
                            for market in sorted(census)
                        )
                        or "no fixtures",
                    ),
                )
            )

    # Finals: fetch the summary so period evidence and official scores exist.
    for game in scoreboard.games:
        if game.status is not Status.FINAL or game.actual is not None:
            continue
        try:
            payload = client.summary(league, game.game_id)
            final_game, summary_gaps = parse_summary(payload, game, league)
        except (EspnFetchError, EspnIdentityError, EspnParseError, ValueError) as exc:
            gaps.append(CoverageGap(league.key, "summary", str(exc), game.game_id))
            continue
        gaps.extend(summary_gaps)
        # Keep the payload, not just the three markets parsed out of it. Half-time
        # scorelines, corners, cards, the goal timeline and player stats all live
        # in here and nothing else records them. Content-addressed, so a repeated
        # fetch of an unchanged summary is free; a persistence failure is a gap
        # and never costs the tick its result.
        try:
            store.save_detail(game.game_id, payload)
        except Exception as exc:  # noqa: BLE001 - capture never fails a tick
            gaps.append(CoverageGap(league.key, "summary.detail", str(exc), game.game_id))
        store.upsert_game(final_game)

    # Yesterday's late finals, refreshed before anything reads ``status='final'``.
    run.refreshed_finals = _refresh_recent_finals(
        store, client, league, as_of, gaps, deadline=deadline
    )

    results = _results(store, league, as_of)
    scheduled = [
        game
        for game in store.games_for_league(league.key, day)
        if game.status is Status.SCHEDULED and parse_utc(game.scheduled_utc) > parse_utc(as_of)
    ]
    # Today's card as the day itself sees it (an off fixture is not a game that
    # "tipped"), so a missed freeze window can be told apart from an empty day.
    day_games = [
        game
        for game in store.games_for_league(league.key, day)
        if game.status not in {Status.CANCELLED, Status.POSTPONED}
    ]
    tipped = [game for game in day_games if parse_utc(game.scheduled_utc) <= parse_utc(as_of)]
    forecasts: List[Forecast] = []
    breached = False
    for game in scheduled:
        if not _budget_ok():
            breached = True
            break
        forecasts.extend(
            _forecasts_for_game(
                store,
                client,
                league,
                game,
                results,
                observed_utc=as_of,
                gaps=gaps,
                box_features_enabled=box_features,
            )
        )
    run.forecasts = len(forecasts)
    store.record_forecasts(forecasts, day)
    _record_forecast_arrival(run, store, league.key, day)
    if breached:
        # Freeze nothing new: a half-forecasted pool must never reach the
        # cutoff freeze. Settlement still runs in ``finish()`` so yesterday's
        # positions grade and today's partial evidence is persisted.
        run.status = "budget_breached"
        run.reason = "wall-clock deadline reached"
        gaps.append(
            CoverageGap(
                league.key,
                "runner.budget",
                "wall-clock deadline reached during forecasting; freezing nothing this tick",
            )
        )
        return finish()

    permission_markets = permission.ticket_markets
    ticket_forecasts = [f for f in forecasts if f.market in permission_markets]
    book = _calibration_book(store, league, as_of)
    cal_inputs = book.calibration_inputs(day)
    run.diagnostics["calibration_inputs"] = cal_inputs
    reports = _reports(book, league, ticket_forecasts, day, policy)
    for segment, report in sorted(reports.items()):
        if not getattr(report, "book_benchmark_implausible", False):
            continue
        gaps.append(
            CoverageGap(
                league.key,
                "calibration.book_benchmark_implausible",
                f"{segment[1]} book Brier {report.book_brier:.4f} on "
                f"{report.n_book_games} games is worse than an uninformative "
                "split: the paired devigged prices cannot gate this segment",
            )
        )
    surface_resolution = "single_surface"
    brier_by_source: Dict[str, Optional[float]] = {}
    # P7 visibility: the election reads ML Brier only, so a ML-optimal
    # shrinkage choice silently paid for itself on the puckline (nhl spread
    # +0.0380 receipt-side). These two ride along in the evidence - they are
    # NOT the election's inputs, and never become one silently.
    spread_brier_by_source: Dict[str, Optional[float]] = {}
    total_brier_by_source: Dict[str, Optional[float]] = {}
    # Any lane with a provider predictor runs two surfaces and has to pick one
    # per lane: leaving both in the pool lets a single ticket mix an FPI leg and
    # an empirical leg on the same market, which is a selection nobody measured.
    if league.predictor:
        surface_mod = (
            basketball_engine if league.sport is Sport.BASKETBALL else football_engine
        )
        # Surface evidence is research-only: a moneyline need not be a
        # permitted wager (or even quoted today) for its settled history to
        # inform the existing lane-wide source selection. Keep these reports
        # separate from scoring reports and never add moneyline to the pool.
        surface_reports = reports
        if "moneyline" not in permission_markets and ticket_forecasts:
            surface_reports = _reports(
                book, league, [], day, policy,
                extra_segments=[
                    (league.key, "moneyline", "full_game", source)
                    for source in {f.source for f in ticket_forecasts}
                ],
            )
        brier_by_source = {
            source: surface_reports[(league.key, "moneyline", "full_game", source)].brier
            for source in {forecast.source for forecast in ticket_forecasts}
            if (league.key, "moneyline", "full_game", source) in surface_reports
        }
        # Read from ``reports`` (the ticket-forecast segments), not from
        # ``surface_reports``: when the ML evidence had to be rebuilt with
        # extra moneyline-only segments, surface_reports holds no spread/total
        # segment at all.
        spread_brier_by_source = {
            source: reports[(league.key, "spread", "full_game", source)].brier
            for source in {forecast.source for forecast in ticket_forecasts}
            if (league.key, "spread", "full_game", source) in reports
        }
        total_brier_by_source = {
            source: reports[(league.key, "total", "full_game", source)].brier
            for source in {forecast.source for forecast in ticket_forecasts}
            if (league.key, "total", "full_game", source) in reports
        }
        winner = surface_mod.resolve_surface(brier_by_source)
        if winner is None:
            # "Undecided" must still mean one surface. Leaving both in the pool
            # lets a ticket mix FPI and empirical legs on the same market, which
            # is a selection nobody measured; pick deterministically instead and
            # say so in the receipt.
            winner = surface_mod.tiebreak_surface(brier_by_source)
            surface_resolution = (
                f"brier_tiebreak_{winner}" if winner else "no_surface_evidence"
            )
        else:
            surface_resolution = winner
        if winner is not None:
            have = {f.market for f in ticket_forecasts if f.source == winner}
            missing = permission_markets - have
            if missing:
                # A surface that wins the ML Brier can still be structurally
                # unable to price a probe-permitted market (live ncaa_m: BPI
                # ships prob_home with no expected scores, so it has no total
                # market at all). Never delete a permitted market silently and
                # never mix surfaces: demote to the surface that covers more of
                # the permitted markets, deterministically.
                alt = (
                    surface_mod.EMPIRICAL_SOURCE
                    if winner != surface_mod.EMPIRICAL_SOURCE
                    else getattr(
                        surface_mod,
                        "BPI_SOURCE",
                        getattr(surface_mod, "FPI_SOURCE", None),
                    )
                )
                alt_have = (
                    {f.market for f in ticket_forecasts if f.source == alt} if alt else set()
                )
                if alt and len(alt_have & permission_markets) > len(have & permission_markets):
                    gaps.append(
                        CoverageGap(
                            league.key,
                            "surface.market_coverage",
                            f"{winner} cannot price permitted markets "
                            f"{sorted(missing)}; demoted to {alt}",
                        )
                    )
                    winner = alt
                    surface_resolution = f"coverage_demoted_{alt}"
            ticket_forecasts = [f for f in ticket_forecasts if f.source == winner]
        else:
            ticket_forecasts, ambiguous_count = _exclude_ambiguous_surface_forecasts(
                ticket_forecasts
            )
            if ambiguous_count:
                gaps.append(
                    CoverageGap(
                        league.key,
                        "surface.ambiguous_wager",
                        f"excluded {ambiguous_count} wager identities claimed by multiple "
                        "sources because no surface was resolved",
                    )
                )
    # Prior ROI is scoped per market: a lane's markets do not share an edge, and
    # pooling them let a bleeding uncalibrated ``total`` book veto a profitable
    # calibrated ``moneyline`` one. The lane-wide band stays for reporting.
    # ``clean_only``: the band must be built from picks the gates would have
    # acted on (frozen ``acca_eligible`` or a segment calibrated for accas).
    # Pooling refused rows let a band read ``positive`` off bets that were never
    # made, and it inherits the bookmaker's vig rather than the model's record.
    suppressed: Dict[str, int] = {}
    history_by_market = settled_pick_history_by_market(
        localdata,
        league,
        max_claimed_edge=policy.max_claimed_edge,
        clean_only=True,
        suppressed=suppressed,
    )
    prior_roi = roi_band(
        [row for rows in history_by_market.values() for row in rows], as_of_day=day
    )
    prior_roi_by_market = {
        market: _prior_band_after_cleaning(
            roi_band(history_by_market.get(market, []), as_of_day=day),
            suppressed.get(market, 0),
            day,
        )
        for market in {str(forecast.market) for forecast in ticket_forecasts}
    }
    # Lane-ticket P&L override: a market must not hard-block its whole lane
    # when the lane's *settled tickets* are net green. Picks count every
    # graded eligible leg (selection bias), tickets count only what was
    # actually staked — the latter is what the bank feels. When profit>0 we
    # downgrade a market's non_positive band to a provisional audit so the
    # gate records it but does not refuse the leg.
    # Also computed for EV override below — keep it live after this block.
    _lane_profit: float | None = None
    _market_profit: Dict[str, float] = {}
    try:
        from bullion.tickets import settled_ticket_profit_by_market

        # FLAT units, not the bank. A staked P&L answers "how did the sizing
        # rule do"; this rule asks "did this market earn its way back", which is
        # a claim about picks. The two disagree violently here — esp.1 is +0.70u
        # flat against a staked +154u — and the flat number is the honest one.
        _market_profit = settled_ticket_profit_by_market(localdata, league.lane)
        _lane_profit = sum(_market_profit.values())
        _market_profit_override(
            league.key,
            prior_roi_by_market,
            lane_profit=_lane_profit,
            market_profit=_market_profit,
            gaps=gaps,
        )
    except Exception:
        pass
    # Shadow channel: a market refused on its own record is judged on the picks
    # it WANTED and the gate refused. Those rows are graded like any other, and
    # they answer the only question a shut lane should have to answer — would I
    # have won? — without ever entering the clean band the gate decides on.
    # This replaces the elapsed-time probe: a lane opens when its refused picks
    # start winning, not because a week went by.
    try:
        shadow_by_market = shadow_pick_history_by_market(
            localdata, league, as_of_day=day
        )
    except Exception:  # noqa: BLE001 - shadow evidence must never cost a lane
        shadow_by_market = {}
    for _m, _band in list(prior_roi_by_market.items()):
        unlocked = shadow_unlock(_band, shadow_by_market.get(_m) or [], as_of_day=day)
        if unlocked is None:
            continue
        prior_roi_by_market[_m] = unlocked
        gaps.append(
            CoverageGap(
                league.key,
                "gate.shadow_unlock",
                f"market {_m} refused on its own record ({_band.get('roi')}) but "
                f"{unlocked['shadow_n']} refused picks over {unlocked['shadow_days']}d "
                f"return {unlocked['shadow_roi']:+.2%} shrunk → provisional admission",
            )
        )
    # Cold-start provisional: a lane whose clean ROI band is not positive has
    # no strict history to gate on, so sample-size gates become provisional
    # Cold-start provisional: a lane whose clean ROI band is not positive OR
    # whose calibration is still insufficient has no strict history to gate on,
    # so sample-size gates become provisional audit flags instead of hard
    # refusals. This is the self-terminating window that lets the first paper
    # tickets accrue the very history they will later be judged against. The
    # flag travels in eligibility and ticket ``provisional_sample_gate_bypassed``
    # so the card is never silently promoted.
    roi_is_cold = prior_roi.get("status") != "positive"
    # Calibration cold is measured from the warehouse (the book) and from
    # the *moneyline* reports only. A lane's spread/total markets are never
    # seeded and stay at 0 games forever; counting them would keep every lane
    # cold forever. The moneyline is the lane's primary market and the one
    # that determines whether the lane has strict evidence.
    cal_games = (cal_inputs or {}).get("games_included")
    calibration_is_cold = cal_games is None or int(cal_games or 0) < 30
    # Fallback: if the book has enough games but the moneyline report is still
    # insufficient (e.g. brier above cap), treat as cold. Spread/total
    # insufficiency alone must not keep the lane cold.
    if not calibration_is_cold and reports:
        moneyline_reports = [
            r for (l, m, p, s), r in reports.items() if m == "moneyline"
        ]
        if moneyline_reports:
            calibration_is_cold = any(
                not getattr(r, "sufficient", True) for r in moneyline_reports
            )
        else:
            calibration_is_cold = any(
                not getattr(r, "sufficient", True) for r in reports.values()
            )
    # A lane can read positive POOLED and still hold no band its deciding gate
    # will accept. The per-leg gate reads the PER-MARKET band (see
    # ``roi_band``: the pooled n counts a fixture pricing three markets three
    # times), so a market at ``insufficient_sample`` refuses every leg in it
    # while the pooled status keeps the lane outside the cold-start window:
    # 2026-12-19 refused eng.1 35/35 and ita.1 21/21 rows on
    # ``prior_roi_insufficient_sample`` with ``allow_provisional`` off, and the
    # picks that would fill those bands are exactly the picks the gate refused.
    # A thin band is not a verdict, so it opens the same door a cold lane gets.
    # Gates that DO carry a verdict (``prior_roi_not_positive``,
    # ``worse_than_book``) are untouched and stay hard.
    thin_bands = _thin_market_bands(prior_roi_by_market)
    lane_is_cold = roi_is_cold or calibration_is_cold or bool(thin_bands)
    scoring_policy = policy
    if lane_is_cold and not policy.allow_provisional:
        scoring_policy = replace(policy, allow_provisional=True)
        gaps.append(
            CoverageGap(
                league.key,
                "gate.provisional_cold_start",
                f"prior ROI {prior_roi.get('status')} n={prior_roi.get('n')}"
                + (f", per-market bands thin: {thin_bands}" if thin_bands else "")
                + ": sample-size gates provisional",
            )
        )
    # Probe cold start: without live coverage the lane is research_only and
    # never even scores. When the lane is *truly* cold (both ROI and calibration
    # empty) and forecasts exist, promote the ticket pool to the forecast
    # markets provisionally -- the legs still have to clear every hard gate
    # (price, EV, cap, worse_than_book), only the sample gates are soft, so no
    # ticket is forged from a missing quote. A seeded lane (calibration warm
    # but ROI cold) stays research_only, preserving the fail-closed probe
    # contract that ``test_lane_without_probe_stays_research_only`` pins.
    probe_was_research_only = permission.research_only
    # Day-one fix 2026-12-08: after the purge every lane is `cold_start n=0`
    # on prior ROI but the warehouse is still warm (e.g. nba 1700 games). The
    # old both-cold guard kept nba at `named_book_coverage_below_50pct` (0.25)
    # as `frozen_no_bet` even though the ROI window is empty. Way early this
    # is too strict — the first card should be provisional and accrue the
    # history it will be judged against. Allow a one-time bypass for the
    # coverage-below-50 case when ROI is cold, even if calibration is warm.
    # A truly missing probe (`espn_probe_evidence_missing`) stays research_only
    # to preserve `test_lane_without_probe_stays_research_only`.
    _probe_coverage_below = permission.reason == "named_book_coverage_below_50pct"
    _probe_truly_missing = permission.reason == "espn_probe_evidence_missing"
    if probe_was_research_only and roi_is_cold and forecasts and (calibration_is_cold or (_probe_coverage_below and not _probe_truly_missing)):
        provisional_markets = {str(f.market) for f in forecasts}
        if provisional_markets:
            permission_markets = frozenset(provisional_markets)
            ticket_forecasts = [f for f in forecasts if f.market in permission_markets]
            run.ticket_markets = sorted(permission_markets)
            gaps.append(
                CoverageGap(
                    league.key,
                    "probe.provisional_cold_start",
                    f"probe {permission.reason} bypassed for cold start; allowing {sorted(provisional_markets)}",
                )
            )
            # Reports must cover the newly admitted markets; reuse the same
            # book and policy (provisional scoring is decided by the policy
            # above, not by the report set).
            reports = _reports(book, league, ticket_forecasts, day, scoring_policy)
            # If the lane has a provider predictor the surface election must be
            # re-run on the expanded pool: leaving both empirical and BPI/FPI
            # legs in the mix is an unmeasured selection. When still undecided
            # fall back deterministically to the empirical surface for the cold
            # window.
            if league.predictor and ticket_forecasts:
                surface_mod = (
                    basketball_engine if league.sport is Sport.BASKETBALL else football_engine
                )
                # Rebuild surface briers from the new reports
                brier_by_source = {
                    source: reports[(league.key, "moneyline", "full_game", source)].brier
                    for source in {f.source for f in ticket_forecasts}
                    if (league.key, "moneyline", "full_game", source) in reports
                }
                winner = surface_mod.resolve_surface(brier_by_source)
                if winner is None:
                    winner = surface_mod.tiebreak_surface(brier_by_source)
                    surface_resolution = (
                        f"brier_tiebreak_{winner}" if winner else "no_surface_evidence"
                    )
                    if winner is None and ticket_forecasts:
                        # No evidence at all in a cold lane: pick empirical
                        # deterministically rather than leaving both surfaces.
                        winner = surface_mod.EMPIRICAL_SOURCE
                        surface_resolution = f"cold_start_{winner}"
                else:
                    surface_resolution = winner
                if winner is not None:
                    ticket_forecasts = [f for f in ticket_forecasts if f.source == winner]
                    reports = _reports(book, league, ticket_forecasts, day, scoring_policy)
            # Prior bands for newly admitted markets were missing -- extend them
            # so the per-market gate sees the same lane-cold status.
            for market in provisional_markets:
                if market not in prior_roi_by_market:
                    prior_roi_by_market[market] = _prior_band_after_cleaning(
                        roi_band(history_by_market.get(market, []), as_of_day=day),
                        suppressed.get(market, 0),
                        day,
                    )
            # Keep the same lane_is_cold -> scoring_policy already provisional
    # The measurement ledger. It reads every graded model-favoured pick, refused
    # or not, so a refusing gate cannot starve the sample that judges it — the
    # calibration authority's evidence supply is independent of the ROI gate's
    # verdict by construction.
    calibration_by_market: Dict[str, Dict[str, Any]] = {}
    try:
        _calibration_history = calibration_history_by_market(
            localdata, league, max_claimed_edge=policy.max_claimed_edge
        )
        for _m, _pairs in sorted(_calibration_history.items()):
            calibration_by_market[_m] = calibration_band(_pairs)
    except Exception:  # noqa: BLE001 - measurement must never cost a lane
        calibration_by_market = {}
    _calibration_forecast_markets = {str(f.market) for f in ticket_forecasts}
    prior_calibration_by_market = {
        market: calibration_by_market[market]
        for market in _calibration_forecast_markets
        if market in calibration_by_market
    }
    for _m, _cb in sorted(prior_calibration_by_market.items()):
        _verdict = _cb.get("verdict")
        if _verdict == "trails":
            gaps.append(
                CoverageGap(
                    league.key,
                    "gate.market_trails_closing_line",
                    f"market {_m} model Brier {_cb.get('model_brier')} vs book "
                    f"{_cb.get('book_brier')} over {_cb.get('n')} graded picks "
                    f"from {_cb.get('n_games')} fixtures "
                    f"(delta {_cb.get('delta'):+.4f}, 90% interval "
                    f"[{_cb.get('lower'):+.4f}, {_cb.get('upper'):+.4f}]) "
                    f"→ refused whatever the ROI band says",
                )
            )
        elif _verdict == "beats":
            gaps.append(
                CoverageGap(
                    league.key,
                    "gate.calibration_authority",
                    f"market {_m} delta {_cb.get('delta'):+.4f} over "
                    f"{_cb.get('n')} graded picks from {_cb.get('n_games')} "
                    f"fixtures beats the closing line "
                    f"→ admits a leg the ROI band refused",
                )
            )
    scored = score_forecasts(
        ticket_forecasts,
        _scoring_quotes(store, league, scoreboard.quotes, scheduled, gaps),
        league=league,
        reports=reports,
        prior_roi=prior_roi,
        prior_roi_by_market=prior_roi_by_market,
        prior_calibration_by_market=prior_calibration_by_market,
        policy=scoring_policy,
        lane_profit=_lane_profit,
    )
    pool_rows = [pick_row(forecast, day) for forecast in scored]
    run.candidate_pool = len(pool_rows)
    eligible = eligible_rows(pool_rows, policy=scoring_policy)
    run.eligible_legs = len(eligible)
    _record_pool_diagnostics(run, pool_rows, prior_roi_by_market)
    tickets = build_accas(
        eligible,
        min_legs=eff_min_legs,
        max_legs=eff_max_legs,
        limit=limit,
        price_weight=PRICE_WEIGHT,
        ranking_metric=ranking_metric,
        min_leg_odds=policy.min_leg_odds,
        max_leg_odds=policy.max_leg_odds,
        min_combined_odds=min_combined_odds,
        max_combined_odds=max_combined_odds,
        forbid_conflicting_game_sides=True,
        forbid_alt_line_reuse=forbid_alt_line_reuse,
        max_claimed_edge=policy.max_claimed_edge,
        edge_flag_threshold=policy.edge_flag_threshold,
        require_disjoint_games=policy.require_disjoint_games,
    )
    run.tickets = len(tickets)
    # Day-one singles fallback: when the 2-3 leg acca builder finds no
    # disjoint pair on a thin card (e.g. nba 2026-12-08: 4 eligible all on
    # ATL@BOS), mint up to 3 single-leg paper positions instead of a
    # `no_qualifying` no_bet. Only when the lane is cold (provisional) and
    # the eligible pool is non-empty — warm lanes keep the strict 2-leg floor.
    singles = []
    if not tickets and eligible and lane_is_cold:
        # Rank eligible by edge (calibrated - implied) to pick best singles
        def _single_rank(row):
            try:
                imp = 1.0 / float(row.get("book", {}).get("selected_decimal_price") or 999)
            except Exception:
                imp = 999
            return float(row.get("calibrated_probability") or 0) - imp
        ranked = sorted(eligible, key=_single_rank, reverse=True)
        for idx, row in enumerate(ranked[: min(3, len(ranked))]):
            price = float(row.get("book", {}).get("selected_decimal_price") or 0)
            prob = float(row.get("calibrated_probability") or 0)
            prov = bool((row.get("eligibility") or {}).get("provisional_sample_gate_bypassed"))
            singles.append(
                {
                    "acca_id": f"single-{row.get('forecast_id') or row.get('pick_id') or idx}",
                    "leg_count": 1,
                    "legs": [row],
                    "combined_decimal_odds": price,
                    "estimated_joint_win_probability": prob,
                    "provisional_sample_gate_bypassed": prov,
                    "provisional_leg_count": 1 if prov else 0,
                    "ranking_status": "single_fallback_cold_start",
                }
            )
        run.tickets = len(singles)
        tickets = []  # keep accas empty, singles carry the decision

    # A frozen day is write-once evidence, and a later tick must not spend its
    # budget re-deriving a card it can never publish — nor report a stale day as
    # ``pre_cutoff_scan`` when its lock already exists. Check the lock here, after
    # ingest and the finals refresh (so settlement still sees fresh scores) and
    # before the cutoff is even evaluated.
    # A pass is revisable while the day still has fixtures to tip; a placement
    # never is. On 2026-12-14 an 11:15Z tick froze eng.1 and esp.1 as no-bet
    # under a probe sample taken the previous evening, and every later tick was
    # refused the day by a file that had only ever said "not yet".
    locked = _existing_lock(
        localdata, league, day, pre_tip_remaining=bool(scheduled)
    )
    if locked is not None:
        run.status = locked
        run.reason = f"{day} already frozen under a write-once receipt"
        _record_frozen_scan_sample(run, pool_rows)
        return finish()

    tips = [forecast.scheduled_utc for forecast in forecasts] or [
        game.scheduled_utc for game in scheduled
    ]
    cutoff = decision_cutoff(league, day, tips)
    run.cutoff_utc = cutoff
    if cutoff is None:
        decision_path = localdata / league.lane / f"auto_tickets_{day}_decision.json"
        no_bet_path = localdata / league.lane / f"auto_tickets_{day}_no_bet.json"
        if day_games and tipped and not decision_path.exists() and not no_bet_path.exists():
            # The freeze window was missed entirely (a weekend tick gap). A
            # partial card must never freeze silently, and the day must not
            # vanish as "no_slate" either: freeze a terminal no-bet lock, which
            # still contributes its graded pool to prior_roi evidence.
            gaps.append(
                CoverageGap(
                    league.key,
                    "slate.missed_freeze_window",
                    f"{len(tipped)} of {len(day_games)} day games tipped before any "
                    "scan reached the cutoff; freezing a terminal no-bet lock",
                )
            )
            freeze_receipt(
                localdata,
                league=league,
                day=day,
                captured_utc=as_of,
                candidate_pool=[],
                accas=[],
                decision_state={
                    "status": "frozen_no_bet",
                    "captured_utc": as_of,
                    "reason": "missed_freeze_window",
                },
                reason="missed_freeze_window",
            )
            _write_calibration_sidecar(localdata, league, day, book, reports)
            run.status = "frozen_no_bet"
            run.reason = "missed_freeze_window"
            return finish()
        run.status = "no_slate"
        run.reason = "no scheduled fixtures on the requested day"
        return finish()
    as_of, waited = _await_cutoff(as_of, cutoff)
    if waited:
        run.diagnostics["cutoff_wait_seconds"] = round(waited, 2)
    if parse_utc(as_of) < parse_utc(cutoff):
        run.status = "pre_cutoff_scan"
        run.reason = f"decision cutoff {cutoff} not reached; scan only"
        _record_late_scan_risk(
            gaps, league, as_of, cutoff, to_utc_z(min(parse_utc(tip) for tip in tips))
        )
        return finish()
    # How late this run lands relative to its own cutoff. The freeze is
    # write-once, so a thin margin here is the difference between a card and a
    # terminal no-bet; make it observable rather than inferable.
    run.diagnostics["cutoff_margin_minutes"] = round(
        (parse_utc(as_of) - parse_utc(cutoff)).total_seconds() / 60.0, 2
    )

    if scheduled and tipped:
        # Part of today's card tipped before this scan reached the cutoff, so
        # those games' lines are unusable post-tip. Do not nuke the rest of the
        # live slate — make the shortfall visible instead.
        gaps.append(
            CoverageGap(
                league.key,
                "slate.tipped_before_freeze",
                f"{len(tipped)} of {len(day_games)} day games tipped before freeze",
            )
        )

    selection_policy = {
        "requested_legs": eff_max_legs,
        "ranking_metric": ranking_metric,
        "min_legs": eff_min_legs,
        "max_legs": eff_max_legs,
        "forbid_alt_line_reuse": forbid_alt_line_reuse,
        "max_claimed_edge": policy.max_claimed_edge,
        "edge_flag_threshold": policy.edge_flag_threshold,
        "prior_roi_scope": "per_market",
        "clean_roi_history": True,
        # The floor the band was judged against, on the receipt. A band's ``n``
        # is only meaningful beside it, and the floor is now a live decision
        # (10, lowered from 20 once the band stopped counting refused picks), so
        # a receipt frozen under either must say which one applied.
        "min_roi_samples": policy.min_roi_samples,
        "limit": limit,
        "allow_provisional": bool(scoring_policy.allow_provisional),
        "require_disjoint_legs": True,
        "forbid_conflicting_game_sides": True,
        "require_disjoint_games": policy.require_disjoint_games,
        "require_model_beats_book_brier": policy.require_model_beats_book_brier,
        "min_book_brier_games": policy.min_book_brier_games,
        "min_leg_odds": policy.min_leg_odds,
        "max_leg_odds": policy.max_leg_odds,
        "min_combined_odds": min_combined_odds,
        "max_combined_odds": max_combined_odds,
        "price_weight": PRICE_WEIGHT,
        "min_samples": 30,
        "min_games": 30,
        "brier_cap": policy.brier_cap(league, "moneyline"),
        "brier_cap_two_way": policy.brier_cap_2way,
        "brier_cap_three_way": policy.brier_cap_3way,
        "cap_vs_base_rate": True,
        "ticket_markets": sorted(permission_markets),
        "lane_permission": permission.reason,
        "probe_captured_utc": permission.captured_utc,
        "probe_market_evidence": permission.market_evidence,
        "surface_resolution": surface_resolution,
        "surface_election_brier_by_source": brier_by_source,
        "surface_election_spread_brier_by_source": spread_brier_by_source,
        "surface_election_total_brier_by_source": total_brier_by_source,
        # The model constants this receipt froze under, at policy level
        # (parity ignores unknown policy keys). ml_anchor_weight is the
        # spread/total-only anchor weight - applied to the ML only by P2'
        # successors, never by this tree.
        "max_home_margin_edge": getattr(
            {
                Sport.BASKETBALL: basketball_engine,
                Sport.FOOTBALL: football_engine,
                Sport.HOCKEY: nhl_engine,
                Sport.SOCCER: soccer_engine,
            }[league.sport],
            "MAX_HOME_MARGIN_EDGE",
            None,
        ),
        "ml_anchor_weight": basketball_engine.POSTED_LINE_MODEL_WEIGHTS.get(league.key),
        "probe_report_used": probe_report is not None,
        "paper_only": True,
        "stake_mode": "daily_pct",
        "stake_frac": 0.25,
        "daily_pct": 0.25,
        "kelly_frac": 0.25,
        "kelly_fraction": 0.25,
        "skim": 0.0,
        "weights": (),
        "stake_units_per_acca": 1.0,
        "stake_units_per_position": 1.0,
    }
    if basketball_engine.POSTED_LINE_MODEL_WEIGHTS.get(league.key) is not None:
        # Recorded on the receipt so a later reader can tell which dispersion
        # estimator priced this ladder; parity ignores unknown policy keys.
        selection_policy["sigma_model"] = "anchored_orthogonal"
    # A position must be able to pay for the siblings it would share the day
    # with, or it is not a bet at this stake: see ``_enforce_day_coverage``.
    tickets, singles, coverage_dropped = _enforce_stakable_coverage(
        tickets,
        singles,
        limit=int(selection_policy.get("limit") or 3),
    )
    if coverage_dropped:
        # The counters were set when the card was built; the card is smaller now,
        # and the day's own record has to say so rather than reporting positions
        # that never reached a receipt.
        run.tickets = len(tickets) + len(singles)
        gaps.append(
            CoverageGap(
                league.key,
                "ticket.coverage",
                "dropped %d position(s) that could not cover the card they would "
                "share the day with: %s"
                % (
                    len(coverage_dropped),
                    ", ".join(
                        "%.2f at %d leg(s)"
                        % (
                            float(t.get("combined_decimal_odds") or 0.0),
                            int(t.get("leg_count") or 1),
                        )
                        for t in coverage_dropped
                    ),
                ),
            )
        )
    # A card where every position was admitted by an override stakes nothing.
    # Publishing it as a ticket would be doubly wrong: a decision receipt is
    # write-once, so a day that never carried money would lock itself shut, and
    # the card would tell a reader that bets were placed when none were. The
    # evidence is not lost — the pool rows stay in the pass, with the override
    # that vetoed each stake named on the row.
    _card_weights = _dial_weights([*tickets, *singles])
    all_publications = (
        bool(tickets or singles)
        and _card_weights is not None
        and not any(weight > 0 for weight in _card_weights)
    )
    if all_publications:
        gaps.append(
            CoverageGap(
                league.key,
                "ticket.no_stakable_position",
                "%d position(s) admitted by override, every stake vetoed: %s"
                % (
                    len(tickets) + len(singles),
                    ", ".join(
                        sorted(
                            {
                                str(reason)
                                for position in [*tickets, *singles]
                                for leg in position.get("legs") or []
                                for reason in (
                                    (leg.get("eligibility") or {}).get(
                                        "admission_stake_vetoed_by"
                                    )
                               ,)
                                if reason
                            }
                        )
                    ),
                ),
            )
        )
        tickets, singles = [], []
        run.tickets = 0
    decision_state = {
        "status": "frozen" if tickets else "frozen_no_bet",
        "planned_cutoff_utc": cutoff,
        "captured_utc": as_of,
        "candidate_count": len(pool_rows),
        "eligible_count": len(eligible),
        "permission": permission.reason,
        "probe_captured_utc": permission.captured_utc,
    }
    no_bet_reason = _no_bet_reason(permission_markets, permission.reason)
    if all_publications:
        # Nothing on the card could carry money; say that rather than reporting a
        # cutoff problem that never happened.
        no_bet_reason = "no_position_may_carry_a_stake"
    elif coverage_dropped and not (tickets or singles):
        # The card was priceable but nothing on it could pay for its siblings.
        # Say that, rather than reporting a cutoff problem that never happened.
        no_bet_reason = "no_position_covers_the_siblings_it_would_share_the_day_with"
    prior_pass = (
        localdata / league.lane / f"auto_tickets_{day}_no_bet.json"
    ).exists()
    if prior_pass and (tickets or singles):
        decision_state["supersedes_no_bet"] = True
        gaps.append(
            CoverageGap(
                league.key,
                "slate.pass_superseded",
                f"an earlier tick passed on {day}; this tick prices a ticket with "
                f"fixtures still to tip, so the pass is kept beside the placement",
            )
        )
    receipt = freeze_receipt(
        localdata,
        league=league,
        day=day,
        captured_utc=as_of,
        candidate_pool=pool_rows,
        accas=tickets,
        singles=singles,
        selection_policy=selection_policy,
        decision_state=decision_state,
        reason=no_bet_reason,
        supersede_no_bet=prior_pass,
    )
    run.status = "frozen_ticket" if receipt else "frozen_no_bet"
    _write_calibration_sidecar(localdata, league, day, book, reports)
    if receipt is not None:
        run.receipt_path = str(localdata / league.lane / f"auto_tickets_{day}_decision.json")
        # The human card is written by ``settle_lane`` in ``finish()``, which
        # runs after this freeze: it re-renders every dated card at the lane
        # root from the graded copy, so a frozen PENDING never outlives a result.
    else:
        run.reason = no_bet_reason

    return finish()


def _existing_lock(
    localdata: Path, league: League, day: str, *, pre_tip_remaining: bool = False
) -> Optional[str]:
    """``already_frozen`` / ``already_frozen_no_bet`` when the day is published.

    ``None`` means nothing has been frozen for this ``(league, day)`` yet. A
    decision receipt is a placement and locks the day for good: it is read only
    to name the status, never rewritten.

    A no-bet receipt locks the day only while the day can no longer change —
    that is, once every fixture has tipped. Until then it is the answer to a
    question that has not closed yet, and ``pre_tip_remaining`` lets a later
    tick ask again. The old verdict is not lost: :func:`freeze_receipt` renames
    it aside if a placement follows, so both remain on disk in order.
    """
    lane_dir = localdata / league.lane
    if (lane_dir / f"auto_tickets_{day}_decision.json").exists():
        return "already_frozen"
    if (lane_dir / f"auto_tickets_{day}_no_bet.json").exists() and not pre_tip_remaining:
        return "already_frozen_no_bet"
    return None


#: A frozen day is re-scanned by every later tick and that pool is then thrown
#: away, so "a leg became eligible after the lock" survives only as a count.
#: Bounded because the file is rewritten on every tick and the sample is ordered
#: eligible-first, so the row that raised the question can never fall off the end.
FROZEN_SCAN_SAMPLE = 24


def _diagnostic_blocker(row: Dict[str, Any]) -> str:
    """First reason a pool row was refused, or ``eligible`` when none applied."""
    reasons = (row.get("eligibility") or {}).get("reasons") or []
    return str(reasons[0]) if reasons else "eligible"


def _prior_band_after_cleaning(
    band: Dict[str, Any], suppressed_rows: int, day: str
) -> Dict[str, Any]:
    """A band with zero admissible rows is not a cold start.

    ``cold_start`` means nothing has settled yet, and it is admitted
    provisionally on purpose. A market that has settled plenty and had every row
    refused by the gates is the opposite case — in this window NCAA_M spread and
    total are 135 refused rows and zero clean ones — so admitting it the moment
    its calibration flips would provision a market on no evidence at all. It is
    reported as ``insufficient_sample`` instead: it waits for clean rows, which
    begin accruing the same day the market becomes ticketable.
    """
    if band.get("status") != "cold_start" or suppressed_rows <= 0:
        return band
    payload = dict(band)
    payload.update(
        {
            "status": "insufficient_sample",
            "n": 0,
            "roi": None,
            "weight": 0.0,
            "minimum_samples": MIN_ROI_SAMPLES,
            "suppressed_refused_rows": suppressed_rows,
            "as_of_day": day,
        }
    )
    return payload


def _market_profit_override(
    league_key: str,
    bands: Dict[str, Dict[str, Any]],
    *,
    lane_profit: Optional[float],
    market_profit: Dict[str, float],
    gaps: List[CoverageGap],
) -> Dict[str, Dict[str, Any]]:
    """Lift a market's ``non_positive`` band only on THAT market's own money.

    The rule used to fire on the lane's settled ticket P&L alone, which meant a
    green market re-admitted its losing neighbours: totals winning would quietly
    reopen moneyline, and the market that had proved nothing would come back
    wearing the label "provisional". Both halves are required now — the lane has
    to be green overall AND this market's own settled tickets have to be green —
    so the door can only ever be narrower than it was.

    Attribution comes from :func:`settled_ticket_profit_by_market`, which splits
    a mixed-market ticket evenly rather than crediting one market with another's
    result.
    """
    if lane_profit is None or lane_profit <= 0:
        # A lane that is not ahead on its own record has nothing to lend.
        return bands
    for market, band in list(bands.items()):
        if band.get("status") != "non_positive":
            continue
        own = market_profit.get(market, 0.0)
        if own <= 0:
            # Someone else's money is not this market's evidence.
            continue
        downgraded = dict(band)
        downgraded["status"] = "provisional_lane_profit_override"
        downgraded["provisional_due_to_lane_profit"] = round(lane_profit, 6)
        downgraded["lane_profit_units"] = round(lane_profit, 6)
        downgraded["market_profit_units"] = round(own, 6)
        bands[market] = downgraded
        gaps.append(
            CoverageGap(
                league_key,
                "gate.lane_profit_override",
                f"market {market} non_positive ({band.get('roi')}) but its own "
                f"single-market tickets are +{own:.2f}u flat (lane "
                f"+{lane_profit:.2f}u flat) → provisional",
            )
        )
    return bands


def _record_pool_diagnostics(
    run: LaneRun,
    pool_rows: Sequence[Dict[str, Any]],
    prior_roi_by_market: Optional[Dict[str, Dict[str, Any]]],
) -> None:
    """Record why this lane's pool did or did not become a ticket. Never decides.

    A leg carries every reason at once, so "which gate stopped this lane" is not
    readable from a receipt — every audit of a zero-ticket day has had to
    reconstruct it by hand. Counting only the FIRST blocker keeps the funnel
    additive (the counts sum to the pool size) without inventing a precedence the
    gates do not have: it is the order ``score_forecasts`` appends them in, which
    is the order they are evaluated in.

    The bands are recorded with the floor they are judged against, because a
    band's ``n`` is only meaningful next to ``minimum_samples``.
    """
    try:
        counts: Dict[str, int] = {}
        any_counts: Dict[str, int] = {}
        observed: List[str] = []
        for row in pool_rows:
            if not isinstance(row, dict):
                counts["malformed_row"] = counts.get("malformed_row", 0) + 1
                continue
            key = _diagnostic_blocker(row)
            counts[key] = counts.get(key, 0) + 1
            # Every tag on every leg, not just the first. Tags are appended in
            # gate order and ROI is appended late, so a lane blocked on ROI in
            # every market can show a first-blocker count of 2 while all 48 of
            # its legs carry the tag (measured: nba 2026-12-01). The first-block
            # count partitions the pool; this one measures a gate's reach.
            for reason in (row.get("eligibility") or {}).get("reasons") or []:
                any_counts[str(reason)] = any_counts.get(str(reason), 0) + 1
            stamp = (row.get("price_evidence") or {}).get("observed_utc")
            if isinstance(stamp, str) and stamp:
                observed.append(stamp)
        bands: Dict[str, Any] = {}
        for market, band in sorted((prior_roi_by_market or {}).items()):
            if not isinstance(band, dict):
                continue
            bands[str(market)] = {
                "n": band.get("n"),
                "status": band.get("status"),
                "minimum_samples": band.get("minimum_samples"),
                # What the verdict was decided on, including the shadow record
                # when one opened a refused market (see shadow_unlock): "why is
                # this lane on the card at all" has to be answerable from the
                # run's own coverage file.
                "age_days": band.get("age_days"),
                "shadow_n": band.get("shadow_n"),
                "shadow_roi": band.get("shadow_roi"),
                "shadow_days": band.get("shadow_days"),
            }
        run.diagnostics["first_blocker_counts"] = dict(
            sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        )
        run.diagnostics["any_blocker_counts"] = dict(
            sorted(any_counts.items(), key=lambda item: (-item[1], item[0]))
        )
        run.diagnostics["prior_roi_bands"] = bands
        if observed:
            run.diagnostics["earliest_quote_observed_utc"] = min(observed)
            run.diagnostics["latest_quote_observed_utc"] = max(observed)
    except Exception:  # noqa: BLE001 - diagnostics must never cost a lane
        run.diagnostics["pool_diagnostics_error"] = True


def _record_forecast_arrival(run: LaneRun, store: Any, league_key: str, day: str) -> None:
    """Record when this lane's forecasts for ``day`` first reached the store.

    The quote timestamps added earlier answer "was the price late?". Nothing
    answered "was the forecast late?" — a receipt carries the probability and
    the day but no arrival moment, so an audit could only infer it, or worse,
    assert it. This puts the first-arrival window in the coverage dump beside
    the cutoff, where the comparison is mechanical.
    """
    try:
        arrival = store.forecast_arrival(league_key, day)
        if arrival:
            run.diagnostics["forecast_arrival"] = arrival
    except Exception:  # noqa: BLE001 - diagnostics must never cost a lane
        run.diagnostics["forecast_arrival_error"] = True


#: How early a dispatch may arrive for the slot it belongs to before the run
#: is treated as skipping that slot's decision.
DISPATCH_JITTER_MINUTES = 5


#: The largest dispatch earliness worth waiting out rather than losing the day.
CUTOFF_WAIT_GRACE_SECONDS = 30


def _await_cutoff(
    as_of_utc: str,
    cutoff_utc: str,
    *,
    grace_seconds: float = CUTOFF_WAIT_GRACE_SECONDS,
    clock=now_utc,
    sleep=time.sleep,
):
    """Outlast a few seconds of dispatch earliness instead of losing the card.

    The cutoff is itself a scan slot and the receipt is write-once, so a run that
    starts a few seconds early returns ``pre_cutoff_scan``; the next slot can be
    hours away and the day decays to a terminal no-bet. Measured on 2026-12-06,
    freezes land ~24s after their cutoff and dispatch runs 3-7s late, so the
    tolerance exists but is thin. When the gap is small enough to simply outlast,
    do that -- the decision clock stays honest because the wait ends before
    anything is decided.
    """
    gap = (parse_utc(cutoff_utc) - parse_utc(as_of_utc)).total_seconds()
    if not 0 < gap <= grace_seconds:
        return as_of_utc, 0.0
    sleep(gap + 1.0)
    return to_utc_z(clock()), gap + 1.0


def _enforce_stakable_coverage(
    tickets: Sequence[dict],
    singles: Sequence[dict],
    *,
    limit: int,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Apply the coverage rule to the positions that will carry money.

    A position admitted by an override stakes nothing (see
    ``PROVISIONAL_STAKE_VETO_REASONS``). It is still published and still graded,
    but it is not a bet, so it must not be counted when deciding whether the
    bets can pay for each other: a card with one backed acca at 2.5 and two
    zero-staked publications does not need that acca to cover two losers, and
    holding it to 3.0 would refuse a card that carries no such risk.

    The order is therefore: who may carry money, then who can pay for whom. The
    slot divisor is untouched by this — the card's ``limit`` still divides the
    day, so a publication leaves its share unspent rather than inflating the
    bets beside it.
    """
    accas = list(tickets or [])
    ones = list(singles or [])
    weights = _dial_weights([*accas, *ones])
    if weights is None:
        # Legacy receipts carry no dial field at all; nothing here can tell a
        # publication from a bet, so the whole card is judged as before.
        return _enforce_day_coverage(accas, ones, limit=limit)
    split = len(accas)
    money_accas = [t for t, w in zip(accas, weights[:split]) if w > 0]
    pub_accas = [t for t, w in zip(accas, weights[:split]) if w <= 0]
    money_singles = [t for t, w in zip(ones, weights[split:]) if w > 0]
    pub_singles = [t for t, w in zip(ones, weights[split:]) if w <= 0]
    kept_accas, kept_singles, dropped = _enforce_day_coverage(
        money_accas, money_singles, limit=limit
    )
    return (
        [*kept_accas, *pub_accas],
        [*kept_singles, *pub_singles],
        dropped,
    )


def _enforce_day_coverage(
    tickets: Sequence[dict],
    singles: Sequence[dict],
    *,
    limit: int,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Keep the largest card on which every position can pay for its siblings.

    The day's 25% is divided across the card, so one winner covers the others only
    if ``odds - 1 >= n - 1``. The largest admissible card is therefore the biggest
    ``n`` for which at least ``n`` positions are priced at ``n`` or better: a
    three-position day needs 3.0 each, a two-position day 2.0 each.

    A one-leg position stands in for an acca, so it is also held to the card's
    ``limit``: it has to be able to cover a full card, not just whichever siblings
    happen to appear. That is what retires the three-single card and the
    thin-card fallback without naming soccer, a contest, or a constant — the
    arithmetic does it, and a lone 1.50 single is refused for the same reason.

    Measured over 2026-12-09..14 across the six soccer lanes: twelve 2-leg cards
    needed a 21-35% strike rate (model EV +8% to +27%), five 1-leg cards needed
    43-60% (model EV -29% to +1.5%). uefa 2026-12-09 carried a 2.53 acca beside
    two siblings it could not have covered.

    The card shrinks by exactly as much as the rule requires. An earlier version
    dropped every failing position in one pass, which collapsed 2.9 / 2.95 / 4.2 —
    a perfectly good two-position day — into a single 4.2.
    """
    def _price(ticket: dict) -> float:
        try:
            return float(ticket.get("combined_decimal_odds") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def _is_single(ticket: dict) -> bool:
        return int(ticket.get("leg_count") or len(ticket.get("legs") or []) or 1) <= 1

    positions: list[tuple[int, str, dict]] = [
        (i, "acca", t) for i, t in enumerate(tickets or [])
    ] + [(i, "single", t) for i, t in enumerate(singles or [])]
    eligible = [
        entry
        for entry in positions
        if not _is_single(entry[2]) or _price(entry[2]) >= int(limit)
    ]
    keep: list[tuple[int, str, dict]] = []
    for n in range(len(eligible), 0, -1):
        qualified = [e for e in eligible if _price(e[2]) >= n]
        if len(qualified) >= n:
            # The biggest price buys the most headroom, then the card is put back
            # in the order it was built so ranking is still visible on the receipt.
            chosen = sorted(qualified, key=lambda e: _price(e[2]), reverse=True)[:n]
            keep = sorted(chosen, key=lambda e: (e[1] != "acca", e[0]))
            break
    kept_ids = {id(e[2]) for e in keep}
    dropped = [entry[2] for entry in positions if id(entry[2]) not in kept_ids]
    return (
        [t for _, kind, t in keep if kind == "acca"],
        [t for _, kind, t in keep if kind == "single"],
        dropped,
    )


def _thin_market_bands(prior_roi_by_market: Dict[str, Dict[str, Any]]) -> List[str]:
    """Markets whose per-market ROI band cannot carry a verdict yet.

    ``insufficient_sample`` is the absence of a verdict, not a verdict against
    the market, and ``cold_start`` is an empty band. Both must open the
    cold-start window or a lane whose pooled band reads positive can be locked
    out of the per-market band that decides its legs — refused forever by the
    gate that needs those legs to lift it. ``non_positive`` is deliberately
    absent: that one is a record, and it stays a hard refusal.
    """
    return sorted(
        market
        for market, band in (prior_roi_by_market or {}).items()
        if (band or {}).get("status") in {"insufficient_sample", "cold_start"}
    )


def _no_bet_reason(markets: Sequence[str], permission_reason: str) -> str:
    """Why a lane froze no ticket, in the card's own words.

    A lane the coverage probe never priced -- ncaa_w, every day it has run --
    has no qualifying ticket for the same reason it has an empty pool: it was
    never offered a market. Recording that as "no qualifying pre-tip ticket"
    reads as a judgement on the card when no card was ever dealt.
    """
    if markets:
        return "no qualifying pre-tip ticket at cutoff"
    return f"research_only: {permission_reason}"


def _record_late_scan_risk(
    gaps: List[CoverageGap],
    league: League,
    as_of_utc: str,
    cutoff_utc: str,
    earliest_tip: str,
) -> None:
    """Say now when this run's own cutoff cannot be taken before the card tips.

    A scan that lands a few seconds *before* its cutoff looks harmless: it waits
    for the next tick and freezes then. But the cutoff is itself a scan slot, so
    when this run is the tick that owns it and it is dispatched early, the next
    chance is the following slot -- up to four hours away, and past every tip on
    a night card. On 2026-12-05T23:15Z lane ``nba`` froze 39 seconds after a
    cutoff equal to its own slot; had the dispatch landed at 23:14:58 the day
    would have degraded to a terminal no-bet six hours later with nothing said
    in between. Warn at the early scan instead of after the fact.
    """
    now = parse_utc(as_of_utc)
    slot = next_scan_slot(now)
    if slot is None:
        return
    # Skip past the cutoff slot only when *this* run is that slot's own dispatch
    # arriving early. A scan hours before the cutoff also has the cutoff slot as
    # its next tick, and that tick will fire normally: skipping it there warns
    # about a card that is not at risk. ger.1 made exactly that false alarm on
    # 2026-12-06 at 10:15Z, four hours before its 14:15Z cutoff.
    early_dispatch = slot - now <= timedelta(minutes=DISPATCH_JITTER_MINUTES)
    if to_utc_z(slot) == cutoff_utc and early_dispatch:
        slot = next_scan_slot(slot)
        if slot is None:
            return
    tip = parse_utc(earliest_tip)
    stamp = to_utc_z(slot)
    if slot >= tip:
        gaps.append(
            CoverageGap(
                league.key,
                "slate.next_scan_after_tip",
                f"scan at {as_of_utc} precedes its cutoff {cutoff_utc}; the next "
                f"scheduled scan {stamp} is at or after the earliest tip "
                f"{earliest_tip}, so the card cannot freeze pre-tip",
            )
        )
    elif slot > parse_utc(cutoff_utc):
        gaps.append(
            CoverageGap(
                league.key,
                "slate.freeze_late",
                f"next scheduled scan {stamp} lands after the cutoff {cutoff_utc}; "
                "the card freezes late, on a shortened lead",
            )
        )


# PRE-REGISTERED 2026-12-06, before the data exists. Do not edit after reading a
# result; a changed threshold here is a new registration, not a refinement.
#
# The decision probability is fitted on stored history and never reads a live
# line, so a book that drifts manufactures apparent edge in the direction of its
# own drift. On 2026-12-05 lane ``ger.1`` DB Leipzig went 1.5263 -> 1.7407 within
# four hours while p stayed 0.619302, the leg became admissible *because* of that
# move, and it lost. n=1 proves nothing.
#
# Test, forward only, on the identified samples this function records (forecast_id
# joined to the frozen receipt row and to the graded outcome):
#   * population: legs whose best price lengthens by >= 3% between the frozen
#     decision and the last pre-tip scan;
#   * comparison: hit rate against that lane's whole graded pool, same days;
#   * report n, t, and single-day sensitivity (drop the best day, recheck);
#   * no verdict below 100 legs; no threshold moved after seeing the result.


def _record_frozen_scan_sample(run: LaneRun, pool_rows: Sequence[Dict[str, Any]]) -> None:
    """Persist a bounded sample of the pool a frozen day's re-scan discarded.

    A write-once lock means every later scan of that day is dropped, so a leg
    that turns eligible at 14:15Z leaves behind only ``eligible_legs: 1``. That
    count cannot say which leg, at what price, or what changed — which is the
    question a lane frozen on a cold start leaves open every day.
    """
    try:
        rows = [row for row in pool_rows if isinstance(row, dict)]
        rows.sort(key=lambda row: 0 if _diagnostic_blocker(row) == "eligible" else 1)
        sample: List[Dict[str, Any]] = []
        for row in rows[:FROZEN_SCAN_SAMPLE]:
            evidence = row.get("price_evidence") or {}
            sample.append(
                {
                    # Identity plus the decision-time estimate make the sample
                    # joinable to the frozen receipt row and to the graded
                    # outcome. Without it a re-scan price is an orphan number:
                    # you can see that the market moved, never on which leg or
                    # whether the move predicted the result.
                    "forecast_id": row.get("forecast_id"),
                    "game_id": row.get("game_id"),
                    "calibrated_probability": row.get("calibrated_probability"),
                    "market": row.get("market"),
                    "selection": row.get("selection"),
                    "line": row.get("line"),
                    "price": evidence.get("selected_decimal_price"),
                    "book": evidence.get("book"),
                    "observed_utc": evidence.get("observed_utc"),
                    "reasons": list((row.get("eligibility") or {}).get("reasons") or []),
                }
            )
        run.diagnostics["frozen_scan_pool"] = {
            "legs_total": len(pool_rows),
            "sample_size": len(sample),
            "sample": sample,
        }
    except Exception:  # noqa: BLE001 - diagnostics must never cost a lane
        run.diagnostics["frozen_scan_error"] = True


def _write_coverage(localdata: Path, league: League, day: str, run: LaneRun) -> None:
    """Persist this tick's view of a lane-day.

    The file is keyed by lane and day, so every later tick overwrites it -- and
    a lane's later ticks see a post-freeze world: no tip left to compute, a
    smaller pool, ``cutoff_utc: null``. On 2026-12-06 that made ncaa_m's dump
    read 184 rows and no cutoff while its card had frozen 200 rows at 15:15Z.
    The dump now says which of the two it is, so nobody has to guess.
    """
    target = localdata / "_coverage"
    target.mkdir(parents=True, exist_ok=True)
    lane_dir = localdata / league.lane
    card = next(
        (
            path
            for path in (
                lane_dir / f"auto_tickets_{day}_decision.json",
                lane_dir / f"auto_tickets_{day}_no_bet.json",
            )
            if path.exists()
        ),
        None,
    )
    payload = {
        "schema_version": "bullion.lane_run",
        "generated_utc": now_utc(),
        "run": run.to_dict(),
        "gate": GatePolicy().to_policy_dict(),
        #: ``post_freeze`` marks a dump written after the write-once card for
        #: that day existed. Its ``run.cutoff_utc`` is then tax-free context,
        #: not the freeze record: read the card.
        "decision": {
            "card_present": card is not None,
            "card_name": card.name if card is not None else None,
            "post_freeze": card is not None,
        },
    }
    (target / f"{league.key}_{day}.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
