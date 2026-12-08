#!/usr/bin/env python3
"""Audit scheduled tick landings over a window.

Expected slots come from ``SCAN_TICKS_UTC`` for each UTC date in the window.
Evidence of a landing is the union of three sources:

* heartbeat files  ``localdata/_runs/heartbeat_<slot>.json`` whose
  ``slot_date_utc`` falls in the window (current tree only);
* run files        ``localdata/_runs/daily_<sast_day>.json`` carrying a
  ``tick_slot_utc`` plus a ``dispatched_utc`` date in the window;
* git history      commit subjects ``localdata: daily paper run <ts>``, mapped
  to the latest grid tick at-or-before ``ts`` on ``ts``'s own UTC date — the
  historical fallback, because run files written before this instrumentation
  carry no tick identity.

Verdict per slot: ``landed`` or ``missing``. Evidence that exists but cannot be
parsed (a corrupt heartbeat, an unscheduled one in a cron window) is reported
as ``unparseable`` and exits 2; any missing slot exits 1; a clean audit exits
0. Slots after the audit instant are never expected, so an intraday audit does
not fail on slots that have not come due yet.

2026-12-07 acceptance: ``--since 2026-12-07 --until 2026-12-07`` must report
19:15Z ``missing`` (no run commit exists between the 17:16Z and 21:16Z ones)
and every other slot ``landed``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.models import now_utc, parse_utc  # noqa: E402
from bullion.tickets import SCAN_TICKS_UTC  # noqa: E402

RUN_SUBJECT_RE = re.compile(
    r"^localdata: daily paper run (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?)Z?$"
)


def _tick_minutes(tick: str) -> int:
    return int(tick[:2]) * 60 + int(tick[3:5])


def expected_slots(since: str, until: str) -> List[Tuple[str, str]]:
    """Full UTC stamps ``(date, 'HH:MM')`` for every grid tick in the window."""
    out: List[Tuple[str, str]] = []
    day = datetime.strptime(since, "%Y-%m-%d").date()
    last = datetime.strptime(until, "%Y-%m-%d").date()
    while day <= last:
        for tick in SCAN_TICKS_UTC:
            out.append((day.isoformat(), tick))
        day += timedelta(days=1)
    return out


def _slot_for_instant(instant: datetime) -> Tuple[str, str]:
    """Latest grid tick at-or-before ``instant`` on ``instant``'s UTC date."""
    day_start = instant.replace(hour=0, minute=0, second=0, microsecond=0)
    best_tick: Optional[str] = None
    best: Optional[datetime] = None
    for tick in SCAN_TICKS_UTC:
        hours, minutes = tick.split(":")
        candidate = day_start + timedelta(hours=int(hours), minutes=int(minutes))
        if candidate <= instant and (best is None or candidate > best):
            best = candidate
            best_tick = tick
    return (best_tick, best.date().isoformat()) if best else (None, instant.date().isoformat())


def _git_subjects(repo: Path, since: str, until: str) -> Tuple[List[Tuple[str, str]], List[str]]:
    """(parsed (date, tick) landings, unparseable subject lines) from git log."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "log", "--format=%s", "--since",
             f"{since}T00:00:00Z", "--until", f"{until}T23:59:59Z"],
            capture_output=True, text=True, check=True,
        ).stdout
    except subprocess.CalledProcessError:
        return [], []
    landed: List[Tuple[str, str]] = []
    unparseable: List[str] = []
    for subject in out.splitlines():
        match = RUN_SUBJECT_RE.match(subject.strip())
        if not match:
            continue
        raw = match.group(1)
        if len(raw) == 16:  # minute resolution: "YYYY-MM-DDTHH:MM"
            raw += ":00"
        try:
            instant = parse_utc(raw + "Z")
        except (ValueError, TypeError, OverflowError):
            unparseable.append(subject)
            continue
        tick, day = _slot_for_instant(instant)
        if tick and day in {d for d, _ in expected_slots(since, until)}:
            landed.append((day, tick))
    return landed, unparseable


def _heartbeat_evidence(
    localdata: Path, window_dates: set
) -> Tuple[List[Tuple[str, str]], List[str]]:
    landed: List[Tuple[str, str]] = []
    unparseable: List[str] = []
    runs_dir = localdata / "_runs"
    if not runs_dir.is_dir():
        return landed, unparseable
    for path in sorted(runs_dir.glob("heartbeat_*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            unparseable.append(str(path))
            continue
        slot = payload.get("tick_slot_utc")
        day = payload.get("slot_date_utc")
        if slot and day in window_dates:
            landed.append((day, slot))
        elif slot is None and path.name == "heartbeat_unscheduled.json":
            unparseable.append(f"{path} (no slot derivable)")
    return landed, unparseable


def _run_file_evidence(
    localdata: Path, window_dates: set
) -> Tuple[List[Tuple[str, str]], List[str]]:
    landed: List[Tuple[str, str]] = []
    unparseable: List[str] = []
    runs_dir = localdata / "_runs"
    if not runs_dir.is_dir():
        return landed, unparseable
    for path in sorted(runs_dir.glob("daily_*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            unparseable.append(str(path))
            continue
        slot = payload.get("tick_slot_utc")
        dispatched = payload.get("dispatched_utc")
        day = None
        if dispatched:
            try:
                day = parse_utc(dispatched).strftime("%Y-%m-%d")
            except (ValueError, TypeError, OverflowError):
                day = None
        if slot and day in window_dates:
            landed.append((day, slot))
    return landed, unparseable


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", required=True, help="UTC date (YYYY-MM-DD), inclusive")
    parser.add_argument("--until", required=True, help="UTC date (YYYY-MM-DD), inclusive")
    parser.add_argument("--repo", default=str(ROOT))
    parser.add_argument("--localdata", default=str(ROOT / "localdata"))
    args = parser.parse_args(argv)

    now = parse_utc(now_utc())
    window_dates = {day for day, _ in expected_slots(args.since, args.until)}
    expected = [
        (day, tick)
        for day, tick in expected_slots(args.since, args.until)
        if parse_utc(f"{day}T{tick}:00Z") <= now
    ]

    landed: set = set()
    unparseable: List[str] = []
    for source in (
        _heartbeat_evidence(Path(args.localdata), window_dates),
        _run_file_evidence(Path(args.localdata), window_dates),
        _git_subjects(Path(args.repo), args.since, args.until),
    ):
        found, bad = source
        landed.update(found)
        unparseable.extend(bad)

    missing = [slot for slot in expected if slot not in landed]
    verdicts: List[Tuple[str, str, str]] = []
    for day, tick in expected:
        stamp = f"{day}T{tick}:00Z"
        verdicts.append((stamp, "landed", "") if (day, tick) in landed else (stamp, "missing", ""))
    for stamp in sorted(set(unparseable)):
        verdicts.append((stamp, "unparseable", ""))

    for stamp, verdict, _ in verdicts:
        print(f"{stamp}  {verdict}")
    # Exit precedence: unparseable evidence wins over missing, because a
    # corrupt heartbeat means the audit's own inputs are unreliable and every
    # "missing" verdict may be a false one. Fix the file and re-run.
    if unparseable:
        print(
            f"unparseable evidence: {len(set(unparseable))}; "
            f"missing slots: {len(missing)}",
            file=sys.stderr,
        )
        return 2
    if missing:
        print(f"missing slots: {len(missing)}", file=sys.stderr)
        return 1
    print(f"all {len(expected)} expected slots landed", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
