"""Tick identity and queue lag, derived from the event rather than from now.

A tick that lands late belongs to the slot it was scheduled for, not to the
moment it finally executed. Every failure to derive returns ``None`` — an
absent measurement, never a guess: a fabricated slot would make a dropped
dispatch look landed, which is the exact failure the tick audit exists to
surface (2026-12-07: esp.1's 19:15Z cutoff passed with no 19:16Z run commit
anywhere in history, and nothing inside the repo could say so).
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Optional, Sequence

from bullion.models import now_utc, parse_utc
from bullion.tickets import SCAN_TICKS_UTC


def derive_slot(
    scheduled_for: Optional[str],
    grid: Sequence[str] = SCAN_TICKS_UTC,
) -> Optional[str]:
    """The grid tick (``HH:MM`` UTC) this dispatch belongs to, or ``None``.

    The slot is the latest grid tick at-or-before the dispatch instant **on the
    dispatch's own UTC date**. A dispatch before that day's first tick has no
    slot on its date and yields ``None`` — reaching into the previous day would
    invent a slot for a dispatch the scheduler never scheduled.
    """
    if not scheduled_for:
        return None
    try:
        moment = parse_utc(scheduled_for)
    except (ValueError, TypeError, OverflowError):
        return None
    day_start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    best: Optional[object] = None
    best_tick: Optional[str] = None
    for tick in grid:
        hours, minutes = tick.split(":")
        instant = day_start + timedelta(hours=int(hours), minutes=int(minutes))
        if instant <= moment and (best is None or instant > best):
            best = instant
            best_tick = tick
    return best_tick


def queue_delay_seconds(
    dispatched_utc: Optional[str],
    job_started_utc: Optional[str],
) -> Optional[float]:
    """Job start minus dispatch, in seconds; ``None`` when either is absent.

    A negative value is a real observation — the runner started before the
    scheduler's stamp (clock skew or an early dispatch) — and is recorded
    rather than clamped, so skew stays auditable.
    """
    if not dispatched_utc or not job_started_utc:
        return None
    try:
        delta = parse_utc(job_started_utc) - parse_utc(dispatched_utc)
    except (ValueError, TypeError, OverflowError):
        return None
    return delta.total_seconds()


#: How far a payload's ``scheduled_for`` may sit AFTER the job started before it
#: cannot be the instant the scheduler meant to fire. Ten minutes: real dispatches
#: arrive seconds late, and a queue delay of hours is a *positive* number (the job
#: started long after its slot). A stamp in the job's own future is the one thing
#: arithmetic can rule out on sight.
FUTURE_TOLERANCE_SECONDS = 600


def implausible_scheduled_for(
    scheduled_for: Optional[str],
    job_started_utc: Optional[str],
    tolerance_seconds: float = FUTURE_TOLERANCE_SECONDS,
) -> Optional[str]:
    """Why this payload stamp cannot be the intended fire time, or ``None``.

    2026-12-08: the external scheduler was POSTing the literal string from the
    workflow's own documentation, so every tick recorded ``19:15`` no matter when
    it landed and the run file carried ``queue_delay_seconds: -32383``. Nothing in
    the repo said so: a negative delay was documented as a legitimate observation
    (clock skew, early dispatch), which is true for seconds and false for nine
    hours. The guard is deliberately narrow - it only rejects a stamp that lies in
    the future of the job that is reading it - so a genuinely late dispatch still
    records its true, large, positive lag.
    """
    if not scheduled_for or not job_started_utc:
        return None
    try:
        ahead = (parse_utc(scheduled_for) - parse_utc(job_started_utc)).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return None
    if ahead > tolerance_seconds:
        return (
            f"scheduled_for is {int(ahead)}s after the job started; "
            "no dispatch can be stamped in its own future"
        )
    return None


def write_heartbeat(
    localdata: Path,
    slot: Optional[str],
    dispatched_utc: Optional[str],
    job_started_utc: str,
    *,
    grid: Sequence[str] = SCAN_TICKS_UTC,
) -> Path:
    """Write ``heartbeat_<slot>.json`` (``heartbeat_unscheduled.json`` if slotless).

    Overwritten per slot, so the tree holds one file per slot, never one per
    day — no pile-up, and no deletions for the receipt-integrity guard to trip
    on. ``slot_date_utc`` pins the file to its own dispatch date: a stale
    heartbeat from a previous day cannot be mistaken for today's evidence by
    :mod:`scripts.tick_audit`.
    """
    out_dir = Path(localdata) / "_runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    slot_date = None
    if dispatched_utc:
        try:
            slot_date = parse_utc(dispatched_utc).strftime("%Y-%m-%d")
        except (ValueError, TypeError, OverflowError):
            slot_date = None
    name = (
        f"heartbeat_{slot.replace(':', '')}.json"
        if slot
        else "heartbeat_unscheduled.json"
    )
    payload = {
        "schema_version": "bullion.heartbeat",
        "tick_slot_utc": slot,
        "slot_date_utc": slot_date,
        "dispatched_utc": dispatched_utc,
        "job_started_utc": job_started_utc,
        "written_utc": now_utc(),
    }
    path = out_dir / name
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
