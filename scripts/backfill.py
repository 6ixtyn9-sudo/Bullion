#!/usr/bin/env python3
"""ESPN historical backfill for settled finals (2024-25 onward, bounded).

What this does: stores official finals and their native period linescores so
the NHL/Soccer/Football rating fits start warm on day one.

What this deliberately does NOT do: fabricate pre-tip quotes for old games.
Historical scoreboards are served today, so their prices are closing/after-the-
fact numbers. Using them as ticket evidence would be a look-ahead fantasy, and
using them to "warm calibration" would smuggle post-game information into a
signal. Spread, total, and provider:espn_predictor calibration therefore starts
cold and must earn 30 settled observations per segment exactly like the live
lane does — they need a book quote or a provider snapshot no honest history
can supply.

The one deliberate exception is the model's own moneyline surface:
``seed_walk_forward_ml`` replays ``empirical_score`` / ``nhl_poisson`` /
``dixon_coles`` over the backfilled finals, fitting strictly on finals whose
SAST day precedes the forecast day, and persists those out-of-sample
probabilities as ``provenance='walk_forward_seed'`` rows. They carry no price,
no book, and no provider information — and every honesty gate
(``DEFAULT_MIN_SAMPLES``, the Brier caps, ``cap_vs_base_rate``, the ROI band)
re-measures over them exactly as over live rows and fails closed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import (
    FIRST_COMPLETED,
    ThreadPoolExecutor,
    as_completed,
    wait,
)
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.espn import (  # noqa: E402
    EspnClient,
    EspnFetchError,
    event_id_from_ref,
    game_from_summary,
    parse_box_score,
    parse_summary,
    scoreboard_finals,
    scoreboard_url,
    season_events_url,
)
from bullion.engines import basketball as basketball_engine  # noqa: E402
from bullion.engines import (  # noqa: E402
    DEFAULT_PRIOR_WEIGHT,
    Result,
    fit_ratings,
    normal_cdf,
    rates_for,
    rest_adjustment,
)
from bullion.engines import nhl as nhl_engine  # noqa: E402
from bullion.engines import soccer as soccer_engine  # noqa: E402
from bullion.engines import football as football_engine  # noqa: E402
from bullion.models import (  # noqa: E402
    LEAGUES,
    Sport,
    forecast_id_for,
    now_utc,
    to_utc_z,
)
from bullion.store import Store  # noqa: E402
from bullion import source_version  # noqa: E402

REINDEX_PAGES = 25
#: Committed receipts are the durable copy of every frozen pre-tip forecast.
RECEIPT_GLOBS = ("auto_tickets_*_decision.json", "auto_tickets_*_no_bet.json")
#: A 45-minute job that spends its last seconds backfilling loses the cache save
#: and the receipt commit. Warn well before a budget can crowd those steps out.
JOB_TIMEOUT_WARNING_SECONDS = 2400.0


def select_leagues(selector: str):
    selector = (selector or "all").strip().lower()
    if selector == "all":
        return list(LEAGUES.values())
    if "," in selector:
        # Cold-lane detection emits a comma list; expand it rather than making
        # the scheduler run one process per lane.
        selected = []
        for item in selector.split(","):
            item = item.strip()
            if not item:
                continue
            for league in select_leagues(item):
                if league not in selected:
                    selected.append(league)
        if not selected:
            raise ValueError(f"unknown league {selector!r}")
        return selected
    if selector == "soccer":
        return [league for league in LEAGUES.values() if league.sport is Sport.SOCCER]
    if selector == "basketball":
        return [league for league in LEAGUES.values() if league.sport is Sport.BASKETBALL]
    if selector not in LEAGUES:
        raise ValueError(f"unknown league {selector!r}")
    return [LEAGUES[selector]]


# The season-key rule lives in ``bullion.models`` so the probe cannot ask ESPN
# for a different season than the backfill does.
from bullion.models import espn_season_keys  # noqa: E402,F401


def season_event_ids(client: EspnClient, league, season: int) -> List[str]:
    ids: List[str] = []
    for page in range(1, REINDEX_PAGES + 1):
        payload = client.get(season_events_url(league, season, page))
        for item in payload.get("items") or []:
            # LIVE_VERIFIED 2026-11-26: refs arrive as
            # ``.../events/401856879?lang=en&region=us`` — the query suffix must
            # be stripped, otherwise every ref fails ``isdigit()`` and the
            # backfill silently stores nothing.
            event_id = event_id_from_ref(item.get("$ref"))
            if event_id and event_id not in ids:
                ids.append(event_id)
        page_count = int(payload.get("pageCount") or 1)
        if page >= page_count:
            break
    return ids


def _fetch_final(
    client: EspnClient, league, event_id: str
) -> Tuple[str, Optional[Any], Optional[Any], Optional[str]]:
    """Fetch and parse one final, with its box score. Thread-safe: no store here.

    The box is parsed from the SAME summary payload the final came from, so
    capturing it costs no extra request. A payload with no usable box yields
    ``None`` for the box and still returns the final: a missing box is a
    coverage gap to count, never a reason to discard a settled result.
    """
    try:
        payload = client.summary(league, event_id)
        game = game_from_summary(payload, league, event_id)
        final_game, _gaps = parse_summary(payload, game, league)
        box, _box_gaps = parse_box_score(payload, final_game, league)
        return event_id, final_game, box, None
    except (EspnFetchError, ValueError) as exc:
        # A scheduled future event, a non-post summary, or a dead request is a
        # skipped row, never a reason to abandon the other 6,000.
        return event_id, None, str(exc)


def _handle(
    result: Tuple[str, Optional[Any], Optional[Any], Optional[str]],
    store: Store,
    counters: Dict[str, int],
    sample_errors: List[Dict[str, str]],
) -> None:
    # Tolerate a 3-tuple: `_fetch_final` grew a box element, and a caller (a
    # test double, or a plugin) that still returns the old shape must lose its
    # box, not crash the whole sweep.
    if len(result) == 4:
        event_id, final_game, box, error = result
    else:  # pragma: no cover - legacy 3-tuple shape
        event_id, final_game, error = result
        box = None
    if final_game is None:
        counters["failed"] += 1
        if len(sample_errors) < 3:
            sample_errors.append({"event_id": event_id, "error": str(error)})
        return
    store.upsert_game(final_game, box=box)
    counters["stored"] += 1
    if box is None:
        counters["box_absent"] = counters.get("box_absent", 0) + 1
    elif getattr(box, "missing", ()):
        counters["box_partial"] = counters.get("box_partial", 0) + 1
    else:
        counters["box_complete"] = counters.get("box_complete", 0) + 1


def _sequential(
    client: EspnClient,
    league,
    pending: List[str],
    store: Store,
    counters: Dict[str, int],
    sample_errors: List[Dict[str, str]],
    delay_seconds: float,
    deadline: Optional[float],
) -> bool:
    """Fetch one at a time (keeps ``--delay`` meaningful). Returns stopped_early."""
    for event_id in pending:
        if deadline is not None and time.monotonic() >= deadline:
            return True
        _handle(_fetch_final(client, league, event_id), store, counters, sample_errors)
        if delay_seconds:
            time.sleep(delay_seconds)
    return False


def _concurrent(
    client: EspnClient,
    league,
    pending: List[str],
    store: Store,
    counters: Dict[str, int],
    sample_errors: List[Dict[str, str]],
    workers: int,
    deadline: Optional[float],
) -> bool:
    """Fetch with a bounded pool; every SQLite write stays on this thread.

    Returns ``True`` when the wall-clock budget stopped the run early. Outstanding
    requests are cancelled rather than waited on, so a hung request cannot push
    the job past its budget.
    """
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="backfill")
    futures = {}
    submitted_all = True
    try:
        for event_id in pending:
            if deadline is not None and time.monotonic() >= deadline:
                submitted_all = False
                break
            futures[pool.submit(_fetch_final, client, league, event_id)] = event_id
        remaining = set(futures)
        while remaining:
            wait_timeout = 5.0
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                wait_timeout = min(wait_timeout, left)
            done, remaining = wait(
                remaining, timeout=wait_timeout, return_when=FIRST_COMPLETED
            )
            for future in done:
                _handle(future.result(), store, counters, sample_errors)
        stopped_early = bool(remaining) or not submitted_all
    finally:
        for future in futures:
            future.cancel()
        pool.shutdown(wait=not (deadline is not None and time.monotonic() >= deadline))
    return stopped_early



#: One scoreboard request per ET day per lane. A past ET day's finals are
#: immutable, so a completed sweep can be skipped on resume instead of being
#: paid for on every tick; ``today_ET`` never can be, because games are still
#: tipping.
SCOREBOARD_BACKFILL_DAYS = 400
#: Finals a lane needs before it is considered warm for live ticketing.
COLD_LANE_MIN_FINALS = 50
#: A sweep counts as complete once this many past ET days are recorded as done.
SWEEP_COMPLETE_DAYS = 365
#: How many ET days a completed sweep's coverage may lag ``today_ET`` before the
#: lane becomes selectable again. ``--days-back 400`` records 400 past days per
#: completed sweep, so any completed sweep crosses ``SWEEP_COMPLETE_DAYS`` (365)
#: immediately and the count never decreases — without a staleness bound, one
#: off-season sweep would exclude a short lane from warming until its next
#: season accumulates ``min_finals`` finals through the daily card path alone.
#: Resume keeps the retry cheap: re-selecting such a lane re-fetches only the
#: days recorded since its last capture (a 30-day-old sweep leaves ~30 pending
#: days, not 400), so the budget-burn the exclusion fears cannot recur.
SWEEP_STALE_DAYS = 7


def _today_et() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d")


def _et_day_gap(from_day: str, to_day: str) -> int:
    """Calendar days between two ``YYYYMMDD`` ET days (``to_day`` - ``from_day``)."""
    from datetime import datetime

    return (datetime.strptime(to_day, "%Y%m%d") - datetime.strptime(from_day, "%Y%m%d")).days


def et_days_back(today_et: str, days_back: int) -> List[str]:
    """``today_et`` and the ``days_back`` ET days before it, newest first."""
    from datetime import datetime, timedelta

    anchor_day = datetime.strptime(today_et, "%Y%m%d")
    return [
        (anchor_day - timedelta(days=offset)).strftime("%Y%m%d")
        for offset in range(days_back + 1)
    ]


def backfill_scoreboard_days(
    store: Store,
    client: EspnClient,
    league,
    *,
    days_back: int = SCOREBOARD_BACKFILL_DAYS,
    deadline: Optional[float] = None,
    workers: int = 6,
) -> Dict[str, Any]:
    """Store finals from scoreboards, one request per ET day instead of per game.

    A 130-fixture NCAA Saturday costs one request here and 130 through
    ``/summary``. Only finals are stored: no scheduled games, no odds, no
    predictor rows — the same "finals only" rule the season-event path follows,
    for the same reason (a historical scoreboard's prices are closing prices).

    Resumable through the warehouse itself: completed ``(lane, ET day)`` pairs
    live in ``scoreboard_backfill_days``, so the resume state is evicted exactly
    when the data it describes is evicted. A committed manifest would survive a
    cache eviction and then claim an empty database was already fully swept.
    """
    today_et = _today_et()
    days = et_days_back(today_et, days_back)
    pending = [
        day
        for day in days
        if day >= today_et or not store.scoreboard_day_done(league.key, day)
    ]
    counters = {"days": len(days), "skipped": len(days) - len(pending), "stored": 0, "failed": 0}
    sample_errors: List[Dict[str, str]] = []
    stopped_early = False

    def _fetch(et_date: str):
        try:
            payload = client.get(scoreboard_url(league, et_date))
            games, gaps = scoreboard_finals(payload, league)
            return et_date, games, gaps, None
        except (EspnFetchError, ValueError) as exc:
            return et_date, [], [], str(exc)

    def _record(et_date: str, games: List[Any], error: Optional[str]) -> None:
        for game in games:
            store.upsert_game(game)
            counters["stored"] += 1
        if error:
            counters["failed"] += 1
            if len(sample_errors) < 3:
                sample_errors.append({"et_date": et_date, "error": str(error)})
        elif et_date < today_et:
            store.record_scoreboard_day(league.key, et_date, len(games))

    if workers > 1 and pending:
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="scoreboard")
        futures = {}
        try:
            for et_date in pending:
                if deadline is not None and time.monotonic() >= deadline:
                    stopped_early = True
                    break
                futures[pool.submit(_fetch, et_date)] = et_date
            remaining = set(futures)
            while remaining:
                wait_timeout = 5.0
                if deadline is not None:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        stopped_early = True
                        break
                    wait_timeout = min(wait_timeout, left)
                done, remaining = wait(remaining, timeout=wait_timeout, return_when=FIRST_COMPLETED)
                for future in done:
                    et_date, games, _gaps, error = future.result()
                    # Every SQLite write stays on this thread.
                    _record(et_date, games, error)
        finally:
            for future in futures:
                future.cancel()
            pool.shutdown(wait=True)
    else:
        for et_date in pending:
            if deadline is not None and time.monotonic() >= deadline:
                stopped_early = True
                break
            et_date, games, _gaps, error = _fetch(et_date)
            _record(et_date, games, error)
    counters.update(
        {
            "lane": league.key,
            "today_et": today_et,
            "stopped_early": stopped_early,
            "sample_errors": sample_errors,
        }
    )
    print(
        f"[backfill] {league.key} scoreboard: days={counters['days']} "
        f"skipped={counters['skipped']} finals={counters['stored']} "
        f"failed={counters['failed']}",
        file=sys.stderr,
    )
    return counters


def lane_finals_count(store: Store, lane: str) -> int:
    row = store.conn.execute(
        "SELECT COUNT(*) FROM games WHERE league=? AND status='final' AND home_score IS NOT NULL",
        (lane,),
    ).fetchone()
    return int(row[0]) if row else 0


def cold_lanes(store: Store, *, min_finals: int = COLD_LANE_MIN_FINALS) -> List[str]:
    """Lanes short of ``min_finals`` settled finals, newest-registered first.

    A lane whose full scoreboard sweep has already completed and still has too
    few finals is genuinely sparse (off-season, or a competition with a short
    schedule): re-walking its 400 empty days on every tick would burn the whole
    job budget to relearn the same nothing. It is reported as cold but excluded
    from the retry list.

    The sweep state comes from ``scoreboard_backfill_days`` in this same
    database, so "already swept" can never outlive the finals it was about.
    """
    today_et = _today_et()
    cold: List[str] = []
    for lane in LEAGUES:
        if lane_finals_count(store, lane) >= min_finals:
            continue
        if store.scoreboard_days_captured(lane, before=today_et) >= SWEEP_COMPLETE_DAYS:
            last_day = store.scoreboard_last_captured_day(lane)
            if last_day is not None and _et_day_gap(last_day, today_et) <= SWEEP_STALE_DAYS:
                print(
                    f"[backfill] {lane} is sparse: full sweep complete within the last "
                    f"{SWEEP_STALE_DAYS} days, still under {min_finals} finals "
                    "(off-season or short schedule)",
                    file=sys.stderr,
                )
                continue
            # The completed sweep's coverage has gone stale: every day since it
            # ran was never walked, and that is exactly where new-season finals
            # appear. Resume re-fetches only those uncovered days, so the lane
            # is selectable again instead of being locked out until warm.
        cold.append(lane)
    return cold


LANE_SELECTION_SCHEMA = "bullion.lane_selection"


def select_cold_lanes(
    store: Store,
    *,
    selector: str = "all",
    min_finals: int = COLD_LANE_MIN_FINALS,
    receipt_path: Optional[Path] = None,
) -> Tuple[List[str], Dict[str, Any]]:
    """Per-lane verdicts plus the ordered cold-lane retry list, as a receipt.

    The workflow's selector used to live in an inline heredoc whose only output
    was the comma-joined lane list: a decision with no evidence trail, where
    "nothing cold" and "never checked" were indistinguishable from git. This is
    the same decision moved into the module and written to a committed receipt
    so a run that backfilled nothing is reviewable without Actions log access.
    Ordering is unchanged: emptiest lane first, so a budget stop leaves short
    lanes finished instead of the same long lane half-swept on every tick.
    """
    today_et = _today_et()
    requested = [league.key for league in select_leagues(selector)]
    cold = set(cold_lanes(store, min_finals=min_finals))
    lanes: Dict[str, Dict[str, Any]] = {}
    for lane in requested:
        finals = lane_finals_count(store, lane)
        lanes[lane] = {
            "finals": finals,
            "swept_days": store.scoreboard_days_captured(lane, before=today_et),
            # The staleness verdict is decided by this day, so the receipt has
            # to carry it: without it a reader can see "swept_sparse" but not
            # why, which is the same blindness the receipt exists to remove.
            "last_swept_day": store.scoreboard_last_captured_day(lane),
            "verdict": (
                "warm"
                if finals >= min_finals
                else "cold"
                if lane in cold
                else "swept_sparse"
            ),
        }
    ordered = sorted(
        (lane for lane in requested if lane in cold),
        key=lambda lane: lanes[lane]["finals"],
    )
    receipt: Dict[str, Any] = {
        "schema_version": LANE_SELECTION_SCHEMA,
        "generated_utc": now_utc(),
        "selector": selector,
        "min_finals": min_finals,
        "sweep_complete_days": SWEEP_COMPLETE_DAYS,
        "sweep_stale_days": SWEEP_STALE_DAYS,
        "scoreboard_days_back": SCOREBOARD_BACKFILL_DAYS,
        "selected": ordered,
        "lanes": lanes,
    }
    if receipt_path is not None:
        path = Path(receipt_path)
        if not path.is_absolute():
            path = ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return ordered, receipt


def rehydrate_forecasts(store: Store, localdata: Path) -> Dict[str, int]:
    """Restore ``forecast_snapshots`` from the receipts committed in ``localdata``.

    The warehouse is a gitignored cache; the receipts are not. Without this, a
    single cache miss silently resets every lane's walk-forward calibration to
    ``n = 0`` and the gate fails closed forever instead of reopening. Only the
    frozen fields are restored — no probability is recomputed and no historical
    price is introduced — so the restored rows are exactly the evidence that was
    recorded before each tip.
    """
    counters = {"files": 0, "rows": 0, "skipped": 0}
    if not localdata.exists():
        return counters
    rows = []
    for pattern in RECEIPT_GLOBS:
        for path in sorted(localdata.glob(f"*/{pattern}")):
            try:
                receipt = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                counters["skipped"] += 1
                continue
            if not isinstance(receipt, dict):
                counters["skipped"] += 1
                continue
            day = receipt.get("date") or receipt.get("target_date") or ""
            created = str(receipt.get("frozen_at") or receipt.get("captured_at") or "")
            pool = receipt.get("candidate_pool") or []
            if not day or not pool:
                # A pre-fix receipt that never stored its pool: nothing to restore.
                counters["files"] += 1
                continue
            counters["files"] += 1
            for row in pool:
                if not isinstance(row, dict):
                    counters["skipped"] += 1
                    continue
                source = row.get("source") or row.get("model")
                required = (
                    row.get("forecast_id"),
                    row.get("game_id"),
                    row.get("league"),
                    row.get("market"),
                    row.get("period"),
                    source,
                    row.get("selection"),
                    row.get("raw_probability"),
                )
                if any(value in (None, "") for value in required):
                    counters["skipped"] += 1
                    continue
                try:
                    float(row["raw_probability"])
                except (TypeError, ValueError):
                    counters["skipped"] += 1
                    continue
                # The receipt's id was frozen *after* a book was attached; the
                # warehouse records the same forecast before attachment with an
                # older id that included the book. Recompute the price-free
                # identity so a restore is a true no-op on a warm database.
                identity = forecast_id_for(
                    league=str(row["league"]),
                    game_id=str(row["game_id"]),
                    market=str(row["market"]),
                    period=str(row["period"]),
                    selection=str(row["selection"]),
                    line=row.get("line"),
                    source=str(source),
                )
                rows.append(
                    {
                        "forecast_id": identity,
                        "game_id": str(row["game_id"]),
                        "league": str(row["league"]),
                        "market": str(row["market"]),
                        "period": str(row["period"]),
                        "source": str(source),
                        "selection": str(row["selection"]),
                        "line": row.get("line"),
                        "raw_probability": float(row["raw_probability"]),
                        "push_probability": row.get("push_probability"),
                        "observed_day": str(day),
                        "created_utc": created,
                    }
                )
    counters["rows"] = len(rows)
    counters["restored"] = store.restore_forecasts(rows) if rows else 0
    return counters


# -- walk-forward moneyline seeding -------------------------------------------
# The module docstring above used to end at "calibration must earn 30 settled
# observations per segment exactly like the live lane does". That stays true for
# every market that needs a book quote or a provider snapshot — spread, total,
# and provider:espn_predictor remain 100% live-only, because no honest historical
# price for them exists. The model's own moneyline probabilities are different:
# empirical_score, nhl_poisson and dixon_coles need nothing but official
# final scores, so the seeder can replay them leak-proof (fit strictly on finals
# with SAST day < the forecast day) and persist the result as calibration
# evidence marked provenance='walk_forward_seed'. The honesty gates are NOT
# relaxed by a single constant: DEFAULT_MIN_SAMPLES, the Brier caps,
# cap_vs_base_rate and the ROI band all re-measure over the seeded rows exactly
# as they measure over live rows, fail closed, and re-lock a lane whose engine
# loses its edge (the 2026-11-27 study caught the previous NHL fit doing
# exactly that: transient pass on small-n noise, Brier 0.2507 > 0.25 at n=734).

SEED_LANES = (
    "nhl",
    "nfl",
    "cfb",
    "eng.1",
    "esp.1",
    "ger.1",
    "ita.1",
    "fra.1",
    "uefa.champions",
    "nba",
    "ncaa_m",
    "ncaa_w",
    "wnba",
)
# These two sets are the engine dispatch, not a preference: a lane in SEED_LANES
# that is in NEITHER of them falls through to the hockey/football model, so a
# soccer lane added to one list and forgotten in the other would seed history
# under an engine that never priced it. uefa.champions was in that hole — none
# of the twelve seeded lanes was UCL, so the one lane the backfill never warmed
# was also the one lane the seeder never measured. tests/test_basketball_lanes.py
# pins the three lists to ``LEAGUES[lane].sport`` so it cannot reopen silently.
SOCCER_SEED_LANES = frozenset({"eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions"})
BASKETBALL_SEED_LANES = frozenset({"nba", "ncaa_m", "ncaa_w", "wnba"})
#: Minimum settled finals a matchday must have behind it before the seeder
#: scores it. Mirrors the study's warmup floor; the production gates stay the
#: ones that actually decide when a lane unlocks.
MIN_SEED_HISTORY = 15


def _score_matchday_moneyline(
    lane: str,
    day: str,
    results: List[Result],
    games: List[Dict[str, Any]],
    *,
    ratings: Optional[dict] = None,
    refit_day: Optional[str] = None,
    sigmas: Optional[tuple] = None,
    prior_days: Optional[Dict[str, List[str]]] = None,
    prior_times: Optional[Dict[str, List[str]]] = None,
) -> List[Tuple[str, str, float]]:
    """Production-exact moneyline probabilities for one SAST matchday.

    Mirrors the daily runner's engine calls line for line (same fit, same rate
    lookup, same rest adjustment, same distribution code). No book quotes exist
    for these finals, so only ``market='moneyline'`` rows come out. The caller
    guarantees ``results`` holds only finals with SAST day strictly before
    ``day`` — that is the leak firewall.
    """
    scored: List[Tuple[str, str, float]] = []
    fit_day = refit_day or day
    if lane in BASKETBALL_SEED_LANES:
        # Same fit and the same expectation function the live engine uses; a
        # frozen ``ratings`` (weekly refit) is passed in by the caller.
        ratings = ratings or basketball_engine.fit_lane_ratings(
            lane, results, reference_day=fit_day
        )
        if not ratings.get("n"):
            return scored
        # Residual sigmas are O(len(results)); computing them inside the game
        # loop made a full NCAA backfill quadratic. The caller computes them
        # once per refit window and passes them here.
        if sigmas is None:
            sigmas = basketball_engine.lane_sigmas(lane, results, ratings, fit_day)
        if prior_days is None:
            prior_days = basketball_engine.prior_days_index(results)
        for game in games:
            _margin, _total, _sigma_margin, _sigma_total, prob_home = (
                basketball_engine.empirical_expectations(
                    lane,
                    results,
                    ratings,
                    home_id=game["home_team_id"],
                    away_id=game["away_team_id"],
                    reference_day=fit_day,
                    neutral_site=bool(game["neutral_site"]),
                    sigmas=sigmas,
                    prior_days=prior_days,
                    # Fatigue is a question about THIS matchday, not about the
                    # frozen fit's reference day: a team that played on D-1 is
                    # on a back-to-back on D even when the window opened on D-6.
                    fatigue_day=day,
                    # Exact UTC-hour rest, so the seeder and a live tick agree
                    # on the number for a night game (a 19:30 ET tip is the next
                    # SAST day, which the calendar path reads as gap 2).
                    game_scheduled_utc=game["scheduled_utc"],
                    prior_times=prior_times,
                )
            )
            scored.append((game["game_id"], "home", prob_home))
            scored.append((game["game_id"], "away", 1.0 - prob_home))
        return scored

    if lane in SOCCER_SEED_LANES:
        ratings = soccer_engine.fit_ratings(
            results, reference_day=day, half_life_days=240.0
        )
        if not ratings.get("n"):
            return scored
        rho = soccer_engine.fit_rho(
            results, ratings, reference_day=day, half_life_days=240.0
        )
        for game in games:
            home_rate, away_rate = rates_for(
                ratings,
                game["home_team_id"],
                game["away_team_id"],
                neutral=bool(game["neutral_site"]),
            )
            matrix = soccer_engine.score_matrix(home_rate, away_rate, rho)
            home, draw, away = soccer_engine._one_x_two(matrix)
            for selection, probability in (("home", home), ("draw", draw), ("away", away)):
                scored.append((game["game_id"], selection, probability))
        return scored

    if lane == "nhl":
        ratings = fit_ratings(
            results, reference_day=day, prior_weight=nhl_engine.PRIOR_WEIGHT
        )
        if not ratings.get("n"):
            return scored
        for game in games:
            home_rate, away_rate = rates_for(
                ratings,
                game["home_team_id"],
                game["away_team_id"],
                neutral=bool(game["neutral_site"]),
            )
            home_rate *= rest_adjustment(
                results,
                game["home_team_id"],
                day,
                game_scheduled_utc=game["scheduled_utc"],
            )
            away_rate *= rest_adjustment(
                results,
                game["away_team_id"],
                day,
                game_scheduled_utc=game["scheduled_utc"],
            )
            margin, _total, _draw = nhl_engine._final_distributions(home_rate, away_rate)
            prob_home = sum(p for m, p in margin.items() if m > 0)
            prob_away = sum(p for m, p in margin.items() if m < 0)
            scored.append((game["game_id"], "home", prob_home))
            scored.append((game["game_id"], "away", prob_away))
        return scored

    # nfl / cfb: empirical_score (the FPI surface needs a live predictor
    # snapshot, which a historical final can never have — it stays live-only).
    ratings = fit_ratings(
        results,
        reference_day=day,
        prior_weight=football_engine.PRIOR_WEIGHTS.get(lane, DEFAULT_PRIOR_WEIGHT),
    )
    if not ratings.get("n"):
        return scored
    from bullion.engines.football import SIGMA_PRIORS, residual_sigmas

    prior_margin, prior_total = SIGMA_PRIORS.get(lane, (14.0, 14.0))
    sigma_margin, _sigma_total = residual_sigmas(results, ratings, reference_day=day)
    sigma_margin = sigma_margin or prior_margin
    for game in games:
        home_rate, away_rate = rates_for(
            ratings,
            game["home_team_id"],
            game["away_team_id"],
            neutral=bool(game["neutral_site"]),
        )
        home_rate *= rest_adjustment(
            results,
            game["home_team_id"],
            day,
            penalty=0.99,
            game_scheduled_utc=game["scheduled_utc"],
        )
        away_rate *= rest_adjustment(
            results,
            game["away_team_id"],
            day,
            penalty=0.99,
            game_scheduled_utc=game["scheduled_utc"],
        )
        expected_margin = home_rate - away_rate
        prob_home = 1.0 - normal_cdf((0.0 - expected_margin) / max(sigma_margin, 0.5))
        scored.append((game["game_id"], "home", prob_home))
        scored.append((game["game_id"], "away", 1.0 - prob_home))
    return scored


def _record_reseed(
    localdata: Optional[Path],
    lane: str,
    family: str,
    retirement: Dict[str, Any],
    generation: str,
) -> None:
    """Append one explicit re-seed event next to the lane's receipts.

    A retirement changes the calibration population, so it must be VISIBLE at
    the tick that performs it — this record is that visibility on disk, and the
    next freeze's calibration sidecar captures the resulting population.
    Recording must never cost the tick its seeding: any failure here is a
    printed warning, not an exception.
    """
    if localdata is None:
        return
    try:
        path = Path(localdata) / lane / "seed_reseed_record.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: Dict[str, Any] = {
            "schema_version": "bullion.seed_reseed_record",
            "lane": lane,
            "events": [],
        }
        if path.exists():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("events"), list):
                payload = existing
        payload["events"].append(
            {
                "retired_rows": retirement["retired"],
                "family": family,
                "to_generation": generation,
                "recorded_utc": now_utc(),
            }
        )
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except Exception as exc:  # noqa: BLE001 - recording never fails a tick
        print(f"[seed] reseed record unavailable: {type(exc).__name__}: {exc}",
              file=sys.stderr)


def seed_walk_forward_ml(
    store: Store,
    *,
    leagues: Tuple[str, ...] = SEED_LANES,
    deadline: Optional[float] = None,
    localdata: Optional[Path] = None,
) -> Dict[str, Any]:
    """Replay each lane's moneyline model over its backfilled finals.

    For every historical SAST matchday ``D`` the production engine is fitted on
    finals with SAST day strictly before ``D`` and scores that day's finals;
    rows are persisted through :meth:`Store.restore_forecasts` with
    ``provenance='walk_forward_seed'`` and the same wager-only
    :func:`bullion.models.forecast_id` a live tick uses. ``INSERT OR IGNORE``
    therefore makes the whole pass idempotent and guarantees a live pre-tip
    snapshot (recorded first, in :meth:`daily` and :meth:`rehydrate_forecasts`)
    can never be displaced by a seeded row.

    Idempotence is checked per ``(game_id, source)``, not per day: warm ticks
    run one ``SELECT DISTINCT`` per lane, find every historical matchday the
    current source already covered, and pay for zero fits. A SOURCE version
    bump re-seeds history under the new tag instead of silently seeding zero
    rows. No gate constant is read or modified here —
    the seeder only supplies observations; calibration and the ticket gates
    re-measure them every run and fail closed.

    Engine generations (``bullion.source_version``): every seeded row is
    stamped with the lane's current engine fingerprint, and seed rows of the
    SAME family carrying a different (or legacy NULL) generation are retired
    and re-seeded in the same pass — so a model change can never leave stale
    rows invisible under an unchanged tag (the f0f1bec defect). The retirement
    is explicit and recorded: the summary reports it and, when ``localdata``
    is given, an append-only ``seed_reseed_record.json`` lands next to the
    lane's receipts. The next freeze's calibration sidecar then captures the
    new population. Different families still coexist; live rows are never
    touched.
    """
    summary: Dict[str, Any] = {"lanes": {}, "fit_seconds": 0.0}
    started = time.monotonic()
    for lane in leagues:
        if deadline is not None and time.monotonic() >= deadline:
            # Wall-clock budget spent: commit what is already scored (the
            # restore below runs outside the lane loop) and let the next tick
            # resume, which INSERT OR IGNORE makes free.
            summary["budget_stopped"] = True
            break
        lane_stats = {
            "matchdays_scored": 0,
            "rows": 0,
            "inserted": 0,
            "matchdays_below_min_history": 0,
            "refits": 0,
            "refit_days_sample": [],
            "refit_cadence_days": (
                basketball_engine.SEED_REFIT_EVERY_DAYS
                if lane in BASKETBALL_SEED_LANES
                else 1
            ),
        }
        summary["lanes"][lane] = lane_stats
        if lane not in LEAGUES:
            continue
        finals = store.conn.execute(
            """
            SELECT * FROM games
            WHERE league=? AND status='final' AND home_score IS NOT NULL
            ORDER BY scheduled_utc
            """,
            (lane,),
        ).fetchall()
        if not finals:
            continue
        # The lane's moneyline model tag: matches what the daily engines emit.
        source = (
            soccer_engine.SOURCE
            if lane in SOCCER_SEED_LANES
            else basketball_engine.EMPIRICAL_SOURCE
            if lane in BASKETBALL_SEED_LANES
            else nhl_engine.SOURCE
            if lane == "nhl"
            else football_engine.EMPIRICAL_SOURCE
        )
        # The engine generation this pass represents. Seed rows carry it in
        # source_version; a change here is what forces the re-seed below.
        generation = source_version.lane_fingerprint(lane)
        # Retire superseded generations of the SAME family first, so the
        # existence check below can never read stale rows as "covered". The
        # record makes the calibration-population change explicit at the tick
        # that performs it. The DELETE does NOT commit on its own: the re-seed
        # at the bottom of this lane body commits it, so the lane can never end
        # up with the old rows gone and no new rows to replace them.
        retirement = store.retire_superseded_seed_generations(
            lane, source, generation, commit=False
        )
        if retirement["retired"]:
            lane_stats["reseed"] = {
                "retired": retirement["retired"],
                "to_generation": generation,
            }
        # Idempotence is per (game_id, source): a SOURCE version bump must be
        # able to seed its own rows for history the old source already covered,
        # while a live row for the CURRENT source still excludes the whole game
        # (INSERT OR IGNORE keeps the live row authoritative either way).
        have = {
            (row[0], row[1])
            for row in store.conn.execute(
                """
                SELECT DISTINCT game_id, source_version FROM forecast_snapshots
                WHERE league=? AND market='moneyline' AND source=?
                """,
                (lane, source),
            )
        }
        covered = {gid for gid, version in have if version == generation or version is None}
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for row in finals:
            # The SAME schedule day the live engine uses (ET for US sports), so
            # a seeded night-game back-to-back sees the same rest the live tick
            # does instead of a SAST-day gap of 2.
            by_day.setdefault(
                LEAGUES[lane].schedule_day(row["scheduled_utc"]), []
            ).append(dict(row))
        prior_results: List[Result] = []
        seeded_rows: List[Dict[str, Any]] = []
        created = now_utc()
        # Only basketball refits on a cadence: its ratings fit ~600 D1 teams, so
        # a per-day fit across a 400-day backfill is the single most expensive
        # thing the seeder does. Every other lane keeps the exact per-day
        # cadence that produced its current numbers (and its byte-identical
        # cold-cache DB).
        refit_every = (
            basketball_engine.SEED_REFIT_EVERY_DAYS if lane in BASKETBALL_SEED_LANES else 1
        )
        lane_days = sorted(by_day)
        batch_day: Optional[str] = None
        batch_results: List[Result] = prior_results
        batch_ratings: Optional[dict] = None
        batch_sigmas: Optional[tuple] = None
        batch_fit_done = False
        # Fatigue is schedule context, not a model parameter: it may read every
        # final strictly before the matchday, including ones that settled INSIDE
        # the refit window (a team on D-1 is on a back-to-back on D even when the
        # window opened on D-6). Ratings and sigmas stay frozen per window.
        # Maintained incrementally so a full backfill stays O(results) overall.
        fatigue_index: Dict[str, List[str]] = {}
        #: Parallel UTC-instant index: the exact-hour fatigue path reads this so
        #: a seeder and a live tick cannot disagree about a night game's rest.
        fatigue_times_index: Dict[str, List[str]] = {}

        def _batch_fit(day: str) -> Optional[dict]:
            """Fit once per refit window, and only when a day actually needs scoring.

            Lazy on purpose: a warm tick finds every day already seeded, and it
            must pay for zero fits exactly like every other lane.
            """
            nonlocal batch_fit_done, batch_ratings
            if batch_fit_done:
                return batch_ratings
            batch_fit_done = True
            fit_started = time.monotonic()
            candidate = basketball_engine.fit_lane_ratings(
                lane, batch_results, reference_day=day
            )
            summary["fit_seconds"] += time.monotonic() - fit_started
            if candidate.get("n"):
                batch_ratings = candidate
                lane_stats["refits"] += 1
                if len(lane_stats["refit_days_sample"]) < 8:
                    lane_stats["refit_days_sample"].append(day)
            return batch_ratings

        def _batch_sigmas(day_for_window: str) -> Optional[tuple]:
            """Residual sigmas, once per refit window.

            ``residual_sigmas`` is ``O(len(results))``. Computing it per fixture
            is what made an NCAA backfill quadratic (~5,500 finals x ~1,200
            matchdays); per window it is ~40 scans for a whole season.
            """
            nonlocal batch_sigmas
            if batch_sigmas is None and batch_ratings is not None:
                started = time.monotonic()
                batch_sigmas = basketball_engine.lane_sigmas(
                    lane, batch_results, batch_ratings, day_for_window
                )
                summary["fit_seconds"] += time.monotonic() - started
            return batch_sigmas

        for position, day in enumerate(lane_days):
            if deadline is not None and time.monotonic() >= deadline:
                summary["budget_stopped"] = True
                break
            games = by_day[day]
            if refit_every > 1 and (
                batch_day is None
                # A window opened while the lane was still below
                # MIN_SEED_HISTORY holds an empty snapshot. Without this the
                # first matchdays after history crosses the floor are scored
                # from nothing (or silently skipped) until the next boundary.
                or len(batch_results) < MIN_SEED_HISTORY
                or position % refit_every == 0
            ):
                # Snapshot, do not alias: the window must not see finals that
                # settle inside it, or its last day would be priced with results
                # that post-date the fit.
                batch_day = day
                batch_results = list(prior_results)
                batch_ratings = None
                batch_sigmas = None
                batch_fit_done = False
            if len(prior_results) < MIN_SEED_HISTORY:
                lane_stats["matchdays_below_min_history"] += 1
            else:
                missing = [game for game in games if game["game_id"] not in covered]
                if missing:
                    if refit_every > 1:
                        _batch_fit(batch_day or day)
                    batched = refit_every > 1 and batch_ratings is not None
                    sigmas = _batch_sigmas(batch_day or day) if batched else None
                    fit_started = time.monotonic()
                    scored = _score_matchday_moneyline(
                        lane,
                        day,
                        batch_results if refit_every > 1 else prior_results,
                        missing,
                        ratings=batch_ratings if refit_every > 1 else None,
                        refit_day=batch_day if refit_every > 1 else None,
                        sigmas=sigmas if batched else None,
                        # Only finals strictly before ``day`` are in the index;
                        # fatigue_multiplier re-checks that per fixture.
                        prior_days=fatigue_index if lane in BASKETBALL_SEED_LANES else None,
                        prior_times=(
                            fatigue_times_index if lane in BASKETBALL_SEED_LANES else None
                        ),
                    )
                    summary["fit_seconds"] += time.monotonic() - fit_started
                    lane_stats["matchdays_scored"] += 1
                    for game_id, selection, probability in scored:
                        market = "moneyline"
                        period = "full_game"
                        seeded_rows.append(
                            {
                                "forecast_id": forecast_id_for(
                                    league=lane,
                                    game_id=game_id,
                                    market=market,
                                    period=period,
                                    selection=selection,
                                    line=None,
                                    source=source,
                                ),
                                "game_id": game_id,
                                "league": lane,
                                "market": market,
                                "period": period,
                                "source": source,
                                "selection": selection,
                                "line": None,
                                "raw_probability": probability,
                                "push_probability": 0.0,
                                "observed_day": day,
                                "created_utc": created,
                                "source_version": generation,
                            }
                        )
                    lane_stats["rows"] = len(seeded_rows)
            for row in games:
                settled = Result(
                    home_id=row["home_team_id"],
                    away_id=row["away_team_id"],
                    home_score=float(row["home_score"]),
                    away_score=float(row["away_score"]),
                    day=day,  # already the schedule day (ET for US sports)
                    scheduled_utc=to_utc_z(row["scheduled_utc"]),
                    neutral_site=bool(row["neutral_site"]),
                )
                prior_results.append(settled)
                if lane in BASKETBALL_SEED_LANES:
                    # Added only AFTER this day is scored: the index for day D
                    # holds D-1 and earlier, never D itself.
                    fatigue_index.setdefault(settled.home_id, []).append(day)
                    fatigue_index.setdefault(settled.away_id, []).append(day)
                    fatigue_times_index.setdefault(settled.home_id, []).append(
                        settled.scheduled_utc
                    )
                    fatigue_times_index.setdefault(settled.away_id, []).append(
                        settled.scheduled_utc
                    )
        # The retirement above is still uncommitted. Commit it only together
        # with the rows that replace it; if this pass scored nothing, roll it
        # back and keep the stale evidence. A cold lane is worse than a stale
        # one: calibration fits nothing, the sample gates loosen, and the lane
        # publishes probabilities nothing measured.
        try:
            inserted = (
                store.restore_forecasts(
                    seeded_rows, provenance="walk_forward_seed", commit=False
                )
                if seeded_rows
                else 0
            )
        except BaseException:
            store.conn.rollback()
            raise
        if retirement["retired"]:
            if inserted:
                store.conn.commit()
                # Recorded only once the replacement rows are durable: a record
                # of a retirement that was rolled back would be the same lie a
                # stray delete tells.
                _record_reseed(localdata, lane, source, retirement, generation)
            else:
                store.conn.rollback()
                lane_stats["reseed"]["rolled_back"] = True
        elif inserted:
            store.conn.commit()
        lane_stats["inserted"] = inserted
    summary["seconds"] = round(time.monotonic() - started, 2)
    summary["fit_seconds"] = round(summary["fit_seconds"], 2)
    return summary


def run(
    *,
    store: Store,
    client: EspnClient,
    leagues: Iterable,
    seasons: Iterable[int],
    max_events: int,
    delay_seconds: float = 0.15,
    workers: int = 6,
    max_seconds: Optional[float] = 1800.0,
    scoreboard_days: int = SCOREBOARD_BACKFILL_DAYS,
) -> dict:
    """Backfill finals inside a wall-clock budget, newest season first.

    The budget exists because the cold-cache path used to be a 30-minute job
    timeout waiting to happen: 9 leagues x 3 seasons x 250 events, sequential,
    0.15s apart. Stopping early is a normal outcome, not an error: whatever was
    stored stays stored, the manifest records the remainder, and the next run
    resumes from the same event index.
    """
    ordered_seasons = sorted({int(season) for season in seasons}, reverse=True)
    run_started = time.monotonic()
    deadline = (
        time.monotonic() + float(max_seconds)
        if isinstance(max_seconds, (int, float)) and max_seconds and max_seconds > 0
        else None
    )
    manifest: Dict[str, Any] = {
        "schema_version": "bullion.backfill_manifest",
        "generated_utc": now_utc(),
        "seasons": ordered_seasons,
        "season_order": "newest_first",
        "max_events_per_season": max_events,
        "workers": workers,
        "max_seconds": max_seconds,
        "stopped_early": False,
        "leagues": {},
        "note": (
            "Finals only. No historical prices are used as ticket or calibration "
            "evidence; calibration must accrue from live pre-tip forecasts."
        ),
    }
    for league in leagues:
        if manifest["stopped_early"]:
            manifest["leagues"][league.key] = {"status": "skipped_budget_exhausted"}
            continue
        # A cold lane is swept from scoreboards whatever its sport, because that
        # is the cheap route to a warm lane: one request per ET day returns every
        # final on the slate, where the season index costs one summary per game.
        # Only basketball used to do this, so every other cold lane fell straight
        # through to the expensive path and stayed cold — CFB in particular has
        # four thin matchdays in the warehouse and 0 seeded rows, months after it
        # was the best-scoring lane in the audit. The scoreboard parser is
        # sport-agnostic (the live scan already uses it for all thirteen lanes),
        # and an empty ``leagues[]`` block is not an identity contradiction, so
        # this cannot refuse a payload it should have accepted.
        entry: Dict[str, Any] = {}
        counters = backfill_scoreboard_days(
            store,
            client,
            league,
            days_back=scoreboard_days,
            deadline=deadline,
            workers=workers,
        )
        counters["espn_season_keys"] = espn_season_keys(league, ordered_seasons)
        entry["scoreboard"] = counters
        if counters["stopped_early"]:
            manifest["stopped_early"] = True
        if league.sport is Sport.BASKETBALL:
            # Basketball has no season index worth walking; the sweep IS the
            # history. Everything else keeps the deep path below for seasons the
            # scoreboard window cannot reach.
            manifest["leagues"][league.key] = entry
            continue
        league_manifest: Dict[str, Any] = entry
        for season in ordered_seasons:
            counters = {"stored": 0, "failed": 0}
            season_started = time.monotonic()
            sample_errors: List[Dict[str, str]] = []
            already_stopped = manifest["stopped_early"]
            if already_stopped:
                league_manifest[str(season)] = {"status": "skipped_budget_exhausted"}
                continue
            try:
                ids = season_event_ids(client, league, season)[:max_events]
            except (EspnFetchError, ValueError) as exc:
                league_manifest[str(season)] = {"error": str(exc)}
                continue
            pending = [event_id for event_id in ids if store.get_game(event_id) is None]
            skipped = len(ids) - len(pending)
            if workers > 1:
                stopped = _concurrent(
                    client,
                    league,
                    pending,
                    store,
                    counters,
                    sample_errors,
                    workers,
                    deadline,
                )
            else:
                stopped = _sequential(
                    client,
                    league,
                    pending,
                    store,
                    counters,
                    sample_errors,
                    delay_seconds,
                    deadline,
                )
            processed = counters["stored"] + counters["failed"]
            elapsed = max(time.monotonic() - season_started, 1e-9)
            entry: Dict[str, Any] = {
                "indexed": len(ids),
                "pending_at_start": len(pending),
                "stored": counters["stored"],
                "skipped_existing": skipped,
                "failed": counters["failed"],
                "unprocessed": len(pending) - processed,
                "elapsed_seconds": round(elapsed, 3),
                "processed_per_second": round(processed / elapsed, 3),
                "stopped_early": stopped,
            }
            if sample_errors:
                entry["sample_errors"] = sample_errors
            league_manifest[str(season)] = entry
            print(
                f"[backfill] {league.key} {season}: stored={entry['stored']} "
                f"skipped={entry['skipped_existing']} failed={entry['failed']} "
                f"unprocessed={entry['unprocessed']} "
                f"in {entry['elapsed_seconds']:.1f}s "
                f"({entry['processed_per_second']:.2f}/s)",
                file=sys.stderr,
            )
            if stopped:
                manifest["stopped_early"] = True
        manifest["leagues"][league.key] = league_manifest
    total_processed = sum(
        item.get("stored", 0) + item.get("failed", 0)
        for league_manifest in manifest["leagues"].values()
        for item in league_manifest.values()
        if isinstance(item, dict)
    )
    total_unprocessed = sum(
        item.get("unprocessed", 0)
        for league_manifest in manifest["leagues"].values()
        for item in league_manifest.values()
        if isinstance(item, dict)
    )
    elapsed_total = max(time.monotonic() - run_started, 1e-9)
    rate = total_processed / elapsed_total
    manifest["elapsed_seconds"] = round(elapsed_total, 3)
    manifest["processed_per_second"] = round(rate, 3)
    # Evidence for the next budget decision instead of a guess: the observed rate
    # plus what is left says whether 30 minutes, more workers, or fewer events is
    # the right lever.
    manifest["projected_remaining_seconds"] = (
        round(total_unprocessed / rate, 1) if rate > 0 and total_unprocessed else 0.0
    )
    manifest["counts"] = store.counts()
    return manifest


def _parse_box_limits(raw: str) -> Dict[str, int]:
    """``"ncaa_m=500,nba=200"`` -> ``{"ncaa_m": 500, "nba": 200}``.

    A malformed entry is an error, not a silently ignored cap: a typo that
    quietly removed a limit would let one lane's history consume the budget.
    """
    limits: Dict[str, int] = {}
    for chunk in (raw or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        key, _, value = chunk.partition("=")
        key = key.strip()
        if not key or not value.strip().isdigit():
            raise SystemExit(f"bad --box-limits entry {chunk!r}; expected lane=N")
        limits[key] = int(value)

    return limits


def _fetch_box(
    client: EspnClient, league, event_id: str
) -> Tuple[str, Optional[Any], Optional[str]]:
    """Fetch one fixture's box. Thread-safe: no store access here."""
    try:
        payload = client.summary(league, event_id)
        game = game_from_summary(payload, league, event_id)
        final_game, _gaps = parse_summary(payload, game, league)
        box, _box_gaps = parse_box_score(payload, final_game, league)
        return event_id, (final_game, box), None
    except (EspnFetchError, ValueError) as exc:
        return event_id, None, str(exc)


def _boxes_only(
    *,
    db_path: Path,
    selector: str,
    workers: int,
    delay_seconds: float,
    max_seconds: float,
    limits: Dict[str, int],
    out: Path,
) -> int:
    """Backfill boxes for finals that predate box capture.

    Deliberately resumable and budget-bounded: it selects only finals whose
    ``box_json`` is NULL, so a re-run after a budget stop picks up exactly where
    it left off, and it never re-fetches a fixture that already has a box. That
    matters because the ncaa_m warehouse alone holds thousands of finals and the
    whole job shares one wall-clock budget with the daily ticks.
    """
    started = time.monotonic()
    deadline = None if not max_seconds else started + max_seconds
    selected = select_leagues(selector)
    report: Dict[str, Any] = {
        "schema_version": "bullion.box_backfill",
        "generated_utc": now_utc(),
        "lanes": {},
        "seconds": 0.0,
        "budget_stopped": False,
    }
    # EspnClient is a plain dataclass, NOT a context manager — wrapping it in
    # `with` would have raised on the first line of the step in CI. Built as a
    # plain local; it holds no resources to release.
    client = EspnClient.live()
    with Store(db_path) as store:
        for league in selected:
            if deadline is not None and time.monotonic() >= deadline:
                report["budget_stopped"] = True
                break
            rows = store.conn.execute(
                """
                SELECT game_id FROM games
                WHERE league=? AND status='final' AND box_json IS NULL
                ORDER BY scheduled_utc DESC
                """,
                (league.key,),
            ).fetchall()
            pending = [str(row["game_id"]) for row in rows]
            cap = limits.get(league.key)
            if cap is not None:
                pending = pending[:cap]
            counters = {"pending": len(pending), "stored": 0, "failed": 0, "no_box": 0}
            sample_errors: List[Dict[str, str]] = []
            if pending:
                if workers > 1:
                    with ThreadPoolExecutor(
                        max_workers=workers, thread_name_prefix="box"
                    ) as pool:
                        futures = {
                            pool.submit(_fetch_box, client, league, event_id): event_id
                            for event_id in pending
                        }
                        for future in as_completed(futures):
                            if deadline is not None and time.monotonic() >= deadline:
                                report["budget_stopped"] = True
                                for item in futures:
                                    item.cancel()
                                break
                            event_id, payload, error = future.result()
                            if payload is None:
                                counters["failed"] += 1
                                if len(sample_errors) < 3:
                                    sample_errors.append(
                                        {"event_id": event_id, "error": str(error)}
                                    )
                                continue
                            final_game, box = payload
                            store.upsert_game(final_game, box=box)
                            if box is None:
                                counters["no_box"] += 1
                            else:
                                counters["stored"] += 1
                else:
                    for event_id in pending:
                        if deadline is not None and time.monotonic() >= deadline:
                            report["budget_stopped"] = True
                            break
                        _event_id, payload, error = _fetch_box(client, league, event_id)
                        if payload is None:
                            counters["failed"] += 1
                            continue
                        final_game, box = payload
                        store.upsert_game(final_game, box=box)
                        counters["stored" if box is not None else "no_box"] += 1
                        if delay_seconds:
                            time.sleep(delay_seconds)
            coverage = store.box_coverage(league.key)
            counters["coverage_after"] = coverage
            counters["sample_errors"] = sample_errors
            report["lanes"][league.key] = counters
    report["seconds"] = round(time.monotonic() - started, 2)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--league", default="all")
    parser.add_argument("--seasons", default="2024,2025,2026")
    parser.add_argument(
        "--scoreboard-only",
        action="store_true",
        help=(
            "Sweep scoreboards and skip the season-index walk. The sweep is one "
            "request per ET day for every final on the slate; the index walk is "
            "one summary per game and only earns its cost for seasons older "
            "than the scoreboard window."
        ),
    )
    parser.add_argument("--max-events", type=int, default=400)
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument(
        "--localdata",
        default="localdata",
        help="directory holding the committed receipts that restore forecast history",
    )
    parser.add_argument("--out", default="localdata/_backfill/manifest.json")
    parser.add_argument(
        "--delay", type=float, default=0.15, help="seconds between requests when --workers 1"
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=6,
        help="bounded parallel summary fetches (1 = sequential, honours --delay)",
    )
    parser.add_argument(
        "--days-back",
        type=int,
        default=SCOREBOARD_BACKFILL_DAYS,
        help="ET days of scoreboards to walk for every lane (default 400)",
    )
    parser.add_argument(
        "--min-finals",
        type=int,
        default=COLD_LANE_MIN_FINALS,
        help="finals a lane needs before --detect-cold considers it warm",
    )
    parser.add_argument(
        "--detect-cold",
        action="store_true",
        help=(
            "print the basketball lanes short of --min-finals settled finals as JSON "
            "and exit; lanes whose full sweep is already complete are excluded"
        ),
    )
    parser.add_argument(
        "--select-cold-lanes",
        action="store_true",
        help=(
            "print the comma-joined cold-lane retry list (exactly one stdout line, "
            "empty when every requested lane is warm) and write the per-lane "
            "decision receipt; any error exits non-zero and records the failure in "
            "the receipt — never as 'no cold lanes'"
        ),
    )
    parser.add_argument(
        "--receipt",
        default="localdata/_backfill/lane_selection.json",
        help="where --select-cold-lanes writes its committed decision receipt",
    )
    parser.add_argument(
        "--boxes-only",
        action="store_true",
        help=(
            "Fetch the box score for every FINAL fixture already in the warehouse "
            "that has none, then exit. Separate from the schedule sweep because the "
            "warehouse already holds thousands of finals captured before boxes were "
            "parsed, and re-sweeping 400 scoreboards to reach them would spend the "
            "whole budget on requests whose results we already have. Costs one "
            "summary per unboxed final, which is the same request the seeder makes."
        ),
    )
    parser.add_argument(
        "--box-limits",
        default="",
        help=(
            "comma-separated lanes to cap during --boxes-only, e.g. "
            "'ncaa_m=500' — the ncaa_m history is thousands of summaries and a "
            "budget stop must not starve every other lane"
        ),
    )
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=1800.0,
        help=(
            "wall-clock budget (default 1800 = 30 min); 0 disables. Must stay below "
            "the workflow's timeout-minutes minus the time daily/parity/commit need"
        ),
    )
    args = parser.parse_args(argv)
    if args.max_seconds and args.max_seconds >= JOB_TIMEOUT_WARNING_SECONDS:
        print(
            f"[backfill] warning: --max-seconds {args.max_seconds:.0f} is at or above "
            f"{JOB_TIMEOUT_WARNING_SECONDS:.0f}s. A budget stop exits 0 and saves the "
            "manifest, but a job timeout does not save the cache or commit the receipts; "
            "keep the budget under the job's timeout-minutes.",
            file=sys.stderr,
        )

    # Newest first: the current season's finals are what the live lanes need
    # ratings from, so a budget stop must never cost us those.
    seasons = sorted(
        {int(item) for item in args.seasons.split(",") if item.strip()}, reverse=True
    )
    if args.scoreboard_only:
        seasons = []
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    if args.select_cold_lanes:
        receipt_path = Path(args.receipt)
        if not receipt_path.is_absolute():
            receipt_path = ROOT / receipt_path
        try:
            with Store(db_path) as store:
                ordered, _ = select_cold_lanes(
                    store,
                    selector=args.league,
                    min_finals=args.min_finals,
                    receipt_path=receipt_path,
                )
        except Exception as exc:  # the receipt must record the failure, not hide it
            receipt_path.parent.mkdir(parents=True, exist_ok=True)
            receipt_path.write_text(
                json.dumps(
                    {
                        "schema_version": LANE_SELECTION_SCHEMA,
                        "generated_utc": now_utc(),
                        "selector": args.league,
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            print(
                f"::error::cold-lane selector failed: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            return 1
        print(",".join(ordered))
        return 0
    if args.boxes_only:
        return _boxes_only(
            db_path=Path(args.db) if Path(args.db).is_absolute() else ROOT / args.db,
            selector=args.league,
            workers=max(args.workers, 1),
            delay_seconds=args.delay,
            max_seconds=args.max_seconds,
            limits=_parse_box_limits(args.box_limits),
            out=Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out,
        )
    if args.detect_cold:
        selected = select_leagues(args.league)
        allowed = {league.key for league in selected}
        with Store(db_path) as store:
            # Only lanes this invocation could act on: naming a lane the caller
            # did not ask for would make the scheduler punch above its selector.
            report = {
                "cold_lanes": [
                    key
                    for key in cold_lanes(store, min_finals=args.min_finals)
                    if key in allowed
                ],
                "finals": {lane.key: lane_finals_count(store, lane.key) for lane in selected},
                "min_finals": args.min_finals,
                "selector": args.league,
            }
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    with Store(db_path) as store:
        manifest = run(
            store=store,
            client=EspnClient(),
            leagues=select_leagues(args.league),
            seasons=seasons,
            max_events=args.max_events,
            delay_seconds=args.delay,
            workers=max(1, args.workers),
            max_seconds=args.max_seconds,
            scoreboard_days=max(1, args.days_back),
        )
        # Runs on every invocation, not just a cold cache: it is idempotent, and
        # a partially lost cache heals the same way a fully lost one does.
        # Order matters: receipts (provenance='live') claim their wager ids
        # before the walk-forward seeder runs, so INSERT OR IGNORE can never
        # displace a real pre-tip snapshot with a replayed one.
        localdata_dir = Path(args.localdata)
        if not localdata_dir.is_absolute():
            localdata_dir = ROOT / localdata_dir
        rehydrated = rehydrate_forecasts(store, localdata_dir)
        manifest["rehydrated"] = rehydrated
        manifest["seeded_ml"] = seed_walk_forward_ml(store)
        manifest["counts"] = store.counts()
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
