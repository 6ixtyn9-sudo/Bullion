#!/usr/bin/env python3
"""Daily end-to-end runner: ingest -> forecast -> freeze -> grade -> card.

Examples
--------
    python3 scripts/daily.py --league all --date 2026-11-28
    python3 scripts/daily.py --league nhl --probe-report localdata/_probes/espn_probe_latest.json

Without a commit-ed live probe report every lane stays ``research_only``: the
runner forecasts and grades, but freezes no ticket. That is the anti-
hallucination rule, not an inconvenience.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.espn import EspnClient  # noqa: E402
from bullion.models import sast_day, now_utc  # noqa: E402
from bullion.runner import LaneRun, run_lane, select_leagues  # noqa: E402
from bullion.store import Store  # noqa: E402
from bullion.tick_clock import (  # noqa: E402
    derive_slot,
    normalise_stamp,
    queue_delay_seconds,
)
from bullion.tickets import (  # noqa: E402
    DEFAULT_ACCA_LIMIT,
    DEFAULT_MAX_COMBINED_ODDS,
    DEFAULT_MAX_LEGS,
    DEFAULT_MIN_COMBINED_ODDS,
    DEFAULT_MIN_LEGS,
    EDGE_FLAG_THRESHOLD,
    MAX_CLAIMED_EDGE,
    MAX_LEG_ODDS,
    MIN_LEG_ODDS,
    RANKING_METRIC_KELLY,
    VALID_RANKING_METRICS,
    GatePolicy,
)

from backfill import (  # noqa: E402  (same directory)
    lane_finals_count,
    rehydrate_forecasts,
    seed_walk_forward_ml,
)


def load_probe(path: Optional[str]) -> Optional[Dict[str, Any]]:
    candidate = Path(path) if path else ROOT / "localdata/_probes/espn_probe_latest.json"
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    if not candidate.exists():
        return None
    return json.loads(candidate.read_text(encoding="utf-8"))


def _merge_previous_run(path: Path, summary: Dict[str, Any]) -> Dict[str, Any]:
    """Keep lanes this invocation did not run in ``daily_{day}.json``.

    Two ticks a day with different ``--league`` values (the basketball lanes run
    on a different cadence) must both survive: overwriting the file would erase
    the other lanes' tickets for that day, and the day receipt is the only
    record of what was published. Lanes run now replace their own entry in
    place; untouched lanes keep their previous entry and position.
    """
    if not path.exists():
        return summary
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return summary
    if not isinstance(previous, dict):
        return summary
    previous_runs = [
        run for run in (previous.get("runs") or []) if isinstance(run, dict) and run.get("lane")
    ]
    if not previous_runs:
        return summary
    fresh = {run["lane"]: run for run in summary.get("runs") or [] if run.get("lane")}
    merged_runs = [fresh.get(run["lane"], run) for run in previous_runs]
    seen = {run["lane"] for run in merged_runs}
    merged_runs.extend(run for run in summary.get("runs") or [] if run.get("lane") not in seen)
    carried = sorted({run["lane"] for run in previous_runs} - set(fresh))
    summary["runs"] = merged_runs
    if carried:
        summary["carried_over_lanes"] = carried
        summary["carried_over_generated_utc"] = previous.get("generated_utc")
    return summary


def _print_store_census(store: Store) -> None:
    """Print the pre-tip quote-store census to stderr. Instrumentation only.

    Answers the one question the receipts cannot: a lane reports its paired-game
    count against its WHOLE settled segment, which includes history from before
    the store held quotes at all. ``first_seen`` is the anchor for that ratio —
    a young store explains a low number, a store spanning the same games without
    pairing them does not. ``post_tip`` counts pre_match snapshots observed at
    or after kickoff: the rows the frozen pre-tip rule rejects, and the only
    direct evidence of whether that contamination existed.

    Never raises, and says nothing that reads as a verdict. An instrument that
    can cost the run its lanes is worse than no instrument.
    """
    try:
        census = store.book_snapshot_census()
        if not census:
            print("[census] no pre-tip snapshots recorded", file=sys.stderr)
            return
        for row in census:
            print(
                "[census] league={league} games_with_quotes={games_with_quotes} "
                "snapshots={snapshots} first_seen={first_seen} "
                "last_seen={last_seen} post_tip={post_tip}".format(**row),
                file=sys.stderr,
            )
    except Exception as exc:  # noqa: BLE001 - instrumentation never fails a run
        print(f"[census] unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--league",
        default="all",
        help="lane key (or comma list), 'soccer', 'basketball', or 'all'",
    )
    parser.add_argument("--date", default=None, help="SAST day (YYYY-MM-DD); default today")
    parser.add_argument("--as-of", default=None, help="decision-time UTC override (testing)")
    parser.add_argument("--db", default="localdata/bullion.db")
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--probe-report", default=None)
    parser.add_argument(
        "--legs",
        type=int,
        default=None,
        help="pin both ends of the leg range (legacy override); empty = use --min-legs/--max-legs",
    )
    parser.add_argument("--min-legs", type=int, default=DEFAULT_MIN_LEGS)
    parser.add_argument("--max-legs", type=int, default=DEFAULT_MAX_LEGS)
    parser.add_argument("--limit", type=int, default=DEFAULT_ACCA_LIMIT)
    parser.add_argument("--min-leg-odds", type=float, default=MIN_LEG_ODDS)
    parser.add_argument("--max-leg-odds", type=float, default=MAX_LEG_ODDS)
    parser.add_argument(
        "--min-odds", type=float, default=DEFAULT_MIN_COMBINED_ODDS, help="combined acca band"
    )
    parser.add_argument(
        "--max-odds", type=float, default=DEFAULT_MAX_COMBINED_ODDS, help="combined acca band"
    )
    parser.add_argument(
        "--ranking-metric",
        default=RANKING_METRIC_KELLY,
        choices=list(VALID_RANKING_METRICS),
        help="acca ranking objective",
    )
    parser.add_argument(
        "--max-claimed-edge",
        type=float,
        default=MAX_CLAIMED_EDGE,
        help="hard sanity cap on p*O-1 (0 or negative disables)",
    )
    parser.add_argument(
        "--edge-flag-threshold",
        type=float,
        default=EDGE_FLAG_THRESHOLD,
        help="non-blocking audit tag above this claimed edge (0 or negative disables)",
    )
    parser.add_argument(
        "--forbid-alt-line-reuse",
        dest="forbid_alt_line_reuse",
        action="store_true",
        default=True,
        help="no (game, market, selection) reuse across accas at another line",
    )
    parser.add_argument(
        "--allow-alt-line-reuse",
        dest="forbid_alt_line_reuse",
        action="store_false",
        help="allow the same side at a different line in a second acca",
    )
    parser.add_argument(
        "--no-combined-band", action="store_true", help="accept any combined price"
    )
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=2400.0,
        help="wall-clock budget for the whole run (0 disables)",
    )
    parser.add_argument(
        "--box-features",
        action="store_true",
        help=(
            "Enable the pre-registered ncaa_m box-score margin tilt "
            "(bullion.basketball_features). Every other lane is byte-identical "
            "with the flag on: the engine's league guard and the empirical "
            "surface guard keep the tilt off everywhere else. The name is the "
            "flag scripts/verify_lane_hash_isolation.py passes through "
            "verbatim via --feature-flag."
        ),
    )
    parser.add_argument(
        "--scheduled-for",
        default=None,
        help=(
            "UTC instant the scheduler meant to fire (ISO 8601); defaults to the "
            "SCHEDULED_FOR env the workflow passes from client_payload. Tick "
            "identity derives from this, never from the arrival time."
        ),
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    # The run summary is keyed by the SAST calendar (it is one run of the whole
    # cron tick), while each lane's card is keyed by its own slate day: ET game
    # day for the US sports, SAST for soccer. A 00:15 SAST tick therefore still
    # runs "yesterday's" US card, which is the card whose games have not tipped.
    ref_utc = args.as_of or now_utc()
    day = args.date or sast_day(ref_utc)
    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    localdata.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    deadline = started + args.max_seconds if args.max_seconds > 0 else None
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path

    # Tick identity comes from the event, not from now: a tick that lands late
    # is recorded against the slot it was scheduled for. ``scheduled_for``
    # absent -> null fields plus a note, never a guessed slot (2026-12-07:
    # esp.1's 19:15Z tick produced no run commit and nothing could say so).
    scheduled_for = normalise_stamp(
        args.scheduled_for or os.environ.get("SCHEDULED_FOR") or None
    )
    tick_slot = derive_slot(scheduled_for)
    job_started_utc = now_utc()
    queue_delay = queue_delay_seconds(scheduled_for, job_started_utc)
    telemetry_notes: List[str] = []
    if not scheduled_for:
        telemetry_notes.append(
            "dispatched_utc absent: the event carried no scheduled_for, so "
            "tick_slot_utc and queue_delay_seconds are null"
        )
    lane_timing: Dict[str, Dict[str, Any]] = {}

    probe = load_probe(args.probe_report)
    policy = GatePolicy(
        min_leg_odds=args.min_leg_odds,
        max_leg_odds=args.max_leg_odds,
        max_claimed_edge=args.max_claimed_edge if args.max_claimed_edge > 0 else None,
        edge_flag_threshold=(
            args.edge_flag_threshold if args.edge_flag_threshold > 0 else None
        ),
    )
    runs = []
    with Store(db_path) as store:
        # Repairs a partially lost cache before anything reads it: the workflow
        # only runs the backfill when the warehouse is missing entirely, so a
        # restored-but-stale warehouse would otherwise stay short of history
        # forever. Idempotent (`INSERT OR IGNORE`) and cheap.
        rehydrated = rehydrate_forecasts(store, localdata)
        # Walk-forward moneyline seeding, strictly AFTER the receipt restore so
        # live provenance always claims its wager id first. On a warm cache the
        # per-game_id existence check makes this a no-op costing a handful of
        # indexed queries and zero engine fits; a seeder failure must not cost
        # the run its lanes, so it is isolated like a lane error.
        try:
            seeded = seed_walk_forward_ml(store, deadline=deadline, localdata=localdata)
        except Exception as exc:  # noqa: BLE001 - isolation is the point
            # A failed seeding pass may have left a generation retirement
            # uncommitted (the seeder deletes before it re-seeds, and commits
            # only when the replacement rows arrive). Roll it back here: the
            # tick goes on to write forecasts and receipts, and any later
            # commit would otherwise flush that delete on its own and leave
            # the lane cold — which loosens every sample gate that reads it.
            store.conn.rollback()
            seeded = {"error": f"{type(exc).__name__}: {exc}"}
        for league in select_leagues(args.league):
            lane_started_mono = time.monotonic()
            lane_started_utc = now_utc()
            # An explicit --date is authoritative for every lane (replay and the
            # backfill both rely on that). Otherwise each lane resolves its own
            # slate day from the same instant.
            lane_day = args.date or league.schedule_day(ref_utc)
            if deadline is not None and time.monotonic() >= deadline:
                # Leave the rest of the lanes unscheduled rather than starting a
                # lane that cannot finish: a truncated lane is "no evidence",
                # which is honest, while a half-written one is not.
                runs.append(
                    LaneRun(
                        lane=league.key,
                        day=lane_day,
                        status="budget_breached",
                        reason="wall-clock deadline reached",
                    )
                )
                continue
            # One lane's exception must not cost the other eight. A provider
            # shape change in, say, UCL used to abort the whole run before the
            # summary, the parity gate, and the localdata commit ever happened.
            try:
                run = run_lane(
                    league=league,
                    day=lane_day,
                    store=store,
                    localdata=localdata,
                    client=EspnClient.live(),
                    as_of_utc=args.as_of,
                    probe_report=probe,
                    legs=args.legs,
                    min_legs=args.min_legs,
                    max_legs=args.max_legs,
                    limit=args.limit,
                    policy=policy,
                    min_combined_odds=None if args.no_combined_band else args.min_odds,
                    max_combined_odds=None if args.no_combined_band else args.max_odds,
                    ranking_metric=args.ranking_metric,
                    forbid_alt_line_reuse=args.forbid_alt_line_reuse,
                    box_features=args.box_features,
                    deadline=deadline,
                )
            except Exception as exc:  # noqa: BLE001 - isolation is the point
                run = LaneRun(
                    lane=league.key,
                    day=lane_day,
                    status="lane_error",
                    reason=f"{type(exc).__name__}: {exc}",
                )
            lane_timing[league.key] = {
                "started_utc": lane_started_utc,
                "finished_utc": now_utc(),
                "duration_seconds": round(time.monotonic() - lane_started_mono, 3),
                "lane_wait_seconds": round(lane_started_mono - started, 3),
            }
            runs.append(run)
            print(
                f"[daily] {run.lane} {run.day}: {run.status} "
                f"({run.games} games, {run.forecasts} forecasts, "
                f"{run.candidate_pool} pool, {run.eligible_legs} eligible, "
                f"{run.tickets} tickets){' — ' + run.reason if run.reason else ''}",
                file=sys.stderr,
            )
        _print_store_census(store)
        # Stocks, not just flows. This summary reported what the tick DID
        # (rows seeded, receipts restored) but never what the warehouse HELD,
        # so a warm, already-seeded tick (`seeded_ml rows=0`) was read as "no
        # stored finals" — the exact misreading that cost a day. Per-lane finals
        # and table counts make that question answerable from the committed
        # artifact alone, without the cache or the Actions log.
        warehouse = {
            "counts": store.counts(),
            "lane_finals": {
                league.key: lane_finals_count(store, league.key)
                for league in select_leagues(args.league)
            },
        }

    summary = {
        "schema_version": "bullion.daily_run",
        "generated_utc": now_utc(),
        "sast_day": day,
        "probe_report_used": probe is not None,
        # Which day's evidence this tick actually decided on. A probe captured
        # for another day is visible here rather than inferred from the file.
        "probe_captured_utc": (probe or {}).get("captured_utc"),
        "probe_sast_day": (probe or {}).get("sast_day"),
        "max_seconds": args.max_seconds,
        "box_features_enabled": bool(args.box_features),
        # Tick telemetry (item 1): identity from the event, queue lag from the
        # stamps. Per-lane timing rides the runs[] entries so the sequential
        # --max-seconds budget is measurable per lane.
        "tick_slot_utc": tick_slot,
        "dispatched_utc": scheduled_for,
        "job_started_utc": job_started_utc,
        "queue_delay_seconds": queue_delay,
        "telemetry_notes": telemetry_notes,
        "runs": [
            {**run.to_dict(), **lane_timing.get(run.lane, {})} for run in runs
        ],
        "rehydrated": rehydrated,
        "seeded_ml": seeded,
        "warehouse": warehouse,
    }
    out_dir = localdata / "_runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = _merge_previous_run(out_dir / f"daily_{day}.json", summary)
    (out_dir / f"daily_{day}.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    # Bullion Autobet (cross-league, 4 freezes 10/15/23/24 UTC) — uses existing
    # frozen pools only, no extra API calls. Reuses the daily tick's localdata
    # so a manually-triggered run also produces the autobet. Failures never
    # fail the daily run; they are instrumented.
    try:
        import subprocess

        env = {**os.environ, "ALLOW_BULLION_WRITES": "true"}
        # Use the same localdata the daily run just wrote
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/bullion_autobet.py"), "--localdata", str(localdata), "--write"],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.stdout:
            print(result.stdout, file=sys.stderr)
        if result.stderr:
            print(result.stderr, file=sys.stderr)
        if result.returncode != 0:
            print(f"[autobet] exited {result.returncode}", file=sys.stderr)
        else:
            # Also echo the autobet card for the commit log
            autobet_path = localdata / "bullion" / f"auto_ticket_{day}.txt"
            # Autobet date is the latest frozen date, not necessarily the SAST day
            # — list whatever it just wrote
            for cand in (localdata / "bullion").glob("auto_ticket_*.txt"):
                print(f"[autobet] wrote {cand}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - autobet never fails daily
        print(f"[autobet] failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    failures = [
        run for run in runs if run.status in {"ingest_failed", "lane_error"}
    ]
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
