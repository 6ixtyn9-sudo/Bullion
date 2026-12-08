#!/usr/bin/env python3
"""Prove the cfb box-feature flag touches no other lane's receipts.

Protocol (needs the warehouse and ESPN — GitHub Actions or the user's machine;
the sandbox cannot run it):

1. copy ``bullion.db`` to two scratch warehouses;
2. run ``scripts/daily.py --league all --date <D>`` once per warehouse — once
   with the cfb feature flag and once without. The flag is passed through
   verbatim (--feature-flag), because the runner-side wiring lands with the
   run step; the harness does not own the flag's name.
3. sha256 every receipt file per lane in each run's localdata and diff.

PASS = every lane outside ``--expected-moving`` has identical hashes across
the two runs (byte-identical receipt files). A lane named in
``--expected-moving`` (default ``cfb``, the lane whose feature the harness
was built for) is ALLOWED to move — and a pilot lane that does NOT move
under its flag is reported as a finding, because a flag wired to nothing
passes every byte-identity check. Print the per-lane hash table either way.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]


def _hash_tree(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for file in sorted(path.rglob("auto_tickets_*.json")):
        lane = file.parent.name
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        out[f"{lane}/{file.name}"] = digest
    return out


def _run(db_copy: Path, localdata: Path, day: str, flag: str, as_of: str) -> None:
    args = [
        sys.executable, str(ROOT / "scripts" / "daily.py"),
        "--league", "all", "--date", day,
        "--db", str(db_copy), "--localdata", str(localdata),
    ]
    if as_of:
        args.extend(["--as-of", as_of])
    if flag:
        args.append(flag)
    subprocess.run(args, check=True, cwd=str(ROOT),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "localdata" / "bullion.db"))
    parser.add_argument("--day", required=True, help="settled slate day (YYYY-MM-DD)")
    parser.add_argument("--scratch", default="/tmp/bullion-hash-isolation")
    parser.add_argument(
        "--as-of",
        default=None,
        help=(
            "decision-time UTC override passed to daily.py. Without it a run "
            "before a lane's cutoff freezes NO receipts (pre_cutoff_scan), the "
            "hashed set is empty, and the PASS is vacuous — measured "
            "2026-12-08. Pick an instant at/after the lanes' cutoffs with "
            "pre-tip games still scheduled."
        ),
    )
    parser.add_argument(
        "--feature-flag",
        default="",
        help="the daily.py flag that enables cfb box features; empty = baseline only",
    )
    parser.add_argument(
        "--expected-moving",
        default="cfb",
        help=(
            "comma list of lanes the flag is ALLOWED to move (their receipts "
            "may differ). A listed lane that does NOT move is reported as a "
            "finding. Default: cfb."
        ),
    )
    args = parser.parse_args(argv)

    db_source = Path(args.db)
    if not db_source.exists():
        print(f"warehouse missing: {db_source}", file=sys.stderr)
        return 2
    scratch = Path(args.scratch)
    if scratch.exists():
        shutil.rmtree(scratch)
    verdicts: List[Tuple[str, str, str]] = []
    for label, flag in (("baseline", ""), ("features", args.feature_flag)):
        run_dir = scratch / label
        run_dir.mkdir(parents=True)
        db_copy = run_dir / "bullion.db"
        shutil.copy(db_source, db_copy)
        # Each leg runs its OWN flag: passing args.feature_flag here gave the
        # baseline the feature too, and the harness compared two identical
        # runs (measured 2026-12-08: both scratch runs reported
        # box_features_enabled true and every lane byte-identical).
        _run(db_copy, run_dir / "localdata", args.day, flag, args.as_of)
        hashes = _hash_tree(run_dir / "localdata")
        for receipt, digest in hashes.items():
            verdicts.append((label, receipt, digest))

    by_receipt: Dict[str, Dict[str, str]] = {}
    for label, receipt, digest in verdicts:
        by_receipt.setdefault(receipt, {})[label] = digest

    failures = 0
    expected_moving = {lane.strip() for lane in args.expected_moving.split(",") if lane.strip()}
    moved_lanes = set()
    print(f"{'receipt':70s}  baseline == features")
    for receipt in sorted(by_receipt):
        row = by_receipt[receipt]
        lane = receipt.split("/", 1)[0]
        same = row.get("baseline") == row.get("features")
        mark = "==" if same else "!="
        if not same:
            moved_lanes.add(lane)
        if lane not in expected_moving and not same:
            failures += 1
        print(f"{receipt:70s}  {mark}")
    # A pilot lane listed as allowed-to-move that did NOT move is a finding:
    # the flag is wired to nothing.
    lanes_seen = {receipt.split("/", 1)[0] for receipt in by_receipt}
    did_not_move = sorted(expected_moving & lanes_seen - moved_lanes)
    if failures:
        print(f"FAIL: {failures} receipt(s) moved outside --expected-moving {sorted(expected_moving)}",
              file=sys.stderr)
        return 1
    if did_not_move and args.feature_flag:
        print(f"FINDING: expected-moving lanes {did_not_move} did not move under the flag "
              f"{args.feature_flag!r} — the flag may be wired to nothing", file=sys.stderr)
    print(f"PASS: every lane outside --expected-moving is byte-identical across the two runs; "
          f"moved lanes: {sorted(moved_lanes) or 'none'}",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
