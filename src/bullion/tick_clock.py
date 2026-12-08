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
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Sequence

from bullion.models import now_utc, parse_utc
from bullion.tickets import SCAN_TICKS_UTC


#: A bare epoch-seconds stamp, 9-11 digits (2001-09-09 .. 2286-11-20). The
#: external scheduler cannot format ISO 8601: cron-job.org substitutes only
#: ``%cjo:unixtime%`` (and a UUID) into a request body, so the one dynamic stamp
#: it can produce is epoch seconds. Accepting that shape here is what lets the
#: dispatch payload carry the real fire time without a workflow change - and the
#: difference matters: on 2026-12-08 every tick was stamped with the literal
#: example string from our own documentation, so the run recorded ``19:15`` for a
#: 10:15Z job and a queue delay of -32383s.
_EPOCH_RE = re.compile(r"^\d{9,11}$")


def normalise_stamp(value: Optional[str]) -> Optional[str]:
    """Return an ISO-8601 UTC stamp, converting bare epoch seconds if given.

    Anything else is passed through untouched: a malformed stamp must still fail
    downstream (and be reported), not be silently rewritten here.
    """
    if not value:
        return value
    text = str(value).strip()
    if _EPOCH_RE.match(text):
        try:
            moment = datetime.fromtimestamp(int(text), tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            return value
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    return value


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
