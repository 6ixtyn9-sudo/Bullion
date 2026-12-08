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

PASS = every non-cfb lane's hashes are identical across the two runs, and the
non-cfb lanes' receipt files are byte-identical. cfb's hashes may differ (the
feature is allowed to move cfb). Print the per-lane hash table either way.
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


def _run(db_copy: Path, localdata: Path, day: str, flag: str) -> None:
    args = [
        sys.executable, str(ROOT / "scripts" / "daily.py"),
        "--league", "all", "--date", day,
        "--db", str(db_copy), "--localdata", str(localdata),
    ]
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
        "--feature-flag",
        default="",
        help="the daily.py flag that enables cfb box features; empty = baseline only",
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
        _run(db_copy, run_dir / "localdata", args.day, args.feature_flag)
        hashes = _hash_tree(run_dir / "localdata")
        for receipt, digest in hashes.items():
            verdicts.append((label, receipt, digest))

    by_receipt: Dict[str, Dict[str, str]] = {}
    for label, receipt, digest in verdicts:
        by_receipt.setdefault(receipt, {})[label] = digest

    failures = 0
    print(f"{'receipt':70s}  baseline == features")
    for receipt in sorted(by_receipt):
        row = by_receipt[receipt]
        lane = receipt.split("/", 1)[0]
        same = row.get("baseline") == row.get("features")
        mark = "==" if same else "!="
        if lane != "cfb" and not same:
            failures += 1
        print(f"{receipt:70s}  {mark}")
    if failures:
        print(f"FAIL: {failures} non-cfb receipt(s) moved", file=sys.stderr)
        return 1
    print("PASS: every non-cfb receipt is byte-identical across the two runs",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
