#!/usr/bin/env python3
"""Write the tick heartbeat: the file that says a dispatch landed.

Run by ``bullion_daily.yml`` immediately after setup, before any lane work, so
a job that dies later still leaves its slot on the tree. Identity comes from
``client_payload.scheduled_for`` (env ``SCHEDULED_FOR``), never from ``now``:
a tick that lands late belongs to the slot it was scheduled for.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.models import now_utc  # noqa: E402
from bullion.tick_clock import (  # noqa: E402
    derive_slot,
    implausible_scheduled_for,
    write_heartbeat,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument(
        "--scheduled-for",
        default=None,
        help="UTC dispatch instant; defaults to the SCHEDULED_FOR env",
    )
    args = parser.parse_args(argv)
    scheduled_for = args.scheduled_for or os.environ.get("SCHEDULED_FOR") or None
    job_started = now_utc()
    rejected = implausible_scheduled_for(scheduled_for, job_started)
    slot = None if rejected else derive_slot(scheduled_for)
    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    path = write_heartbeat(localdata, slot, scheduled_for, job_started)
    print(
        json.dumps(
            {
                "heartbeat": str(path),
                "tick_slot_utc": slot,
                "dispatched_utc": scheduled_for,
                "scheduled_for_rejected": rejected,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
