#!/usr/bin/env python3
"""RT-2 mutation check: break the shipped fixes, prove the tests catch it.

Three mutations, each reverting one shipped behaviour to its broken form:
1. record_quotes loses the NULL-line existence check (the idempotence fix) ->
   the regression test must fail with duplicated rows;
2. an engine module names the price table -> the firewall test must fail;
3. the seeder skips the generation retirement -> the re-seed test must fail,
   re-manifesting the f0f1bec defect shape.

Each mutation is applied to the working tree, the targeted test is run, the
result recorded, and the file restored from git. The mutated tree is NEVER
committed. Importing this module has no side effects; run it:

    python3 scripts/mutation_check.py [--json-out reports/mutation_check.json]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]

#: (file, anchor, replacement, node_id, label)
MUTATIONS = [
    (
        "src/bullion/store.py",
        "                if quote.line is None:\n                    exists = self.conn.execute(",
        "                if False and quote.line is None:\n                    exists = self.conn.execute(",
        "tests/test_price_capture.py::test_moneyline_null_line_double_record_dedupes",
        "record_quotes NULL-line existence check disabled (mutation 1)",
    ),
    (
        "src/bullion/engines/nhl.py",
        'SOURCE = "nhl_poisson"',
        'SOURCE = "nhl_poisson"\nPRICE_TABLE_NAME = "book_snapshots"  # MUTATION: fence must catch this',
        "tests/test_price_firewall.py::test_no_producer_module_names_the_price_table",
        "engine module references the price table (mutation 2)",
    ),
    (
        "scripts/backfill.py",
        "        retirement = store.retire_superseded_seed_generations(lane, source, generation)",
        '        retirement = {"retired": 0, "surviving_versions": []}  # MUTATION: no retirement',
        "tests/test_source_version.py::test_generation_change_retires_replays_and_records",
        "seeder generation retirement disabled (mutation 3)",
    ),
]


def _run_test(node_id: str) -> "tuple[int, str]":
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", node_id, "-q", "--no-header"],
        cwd=ROOT, capture_output=True, text=True, timeout=600,
    )
    return proc.returncode, proc.stdout[-400:]


def _mutate(path: str, old: str, new: str, node_id: str, label: str) -> dict:
    file = ROOT / path
    original = file.read_text()
    assert old in original, f"mutation anchor missing in {path}"
    try:
        file.write_text(original.replace(old, new, 1))
        rc, tail = _run_test(node_id)
        caught = rc != 0
        return {
            "mutation": label,
            "file": str(path),
            "test": node_id,
            "suite_rc": rc,
            "caught": bool(caught),
            "tail": tail.strip().splitlines()[-3:],
        }
    finally:
        subprocess.run(["git", "checkout", "--", str(path)], cwd=ROOT, check=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json-out",
        default=str(ROOT / "reports" / "mutation_check_2026-12-14.json"),
        help="where to write the evidence artifact",
    )
    args = parser.parse_args(argv)

    results = [_mutate(*spec) for spec in MUTATIONS]
    report = {
        "schema_version": "bullion.mutation_check",
        "round": "engineering 2026-12-14",
        "mutations": results,
        "all_caught": all(r["caught"] for r in results),
        "note": (
            "each mutation was applied to the working tree, tested, and restored "
            "from git; none was committed"
        ),
    }
    out = Path(args.json_out)
    if not out.is_absolute():
        out = ROOT / out
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({r["mutation"]: r["caught"] for r in results}))
    print("all_caught:", report["all_caught"])
    return 0 if report["all_caught"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
