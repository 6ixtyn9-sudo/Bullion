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
committed.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
results = []


def run_test(node_id):
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", node_id, "-q", "--no-header"],
        cwd=ROOT, capture_output=True, text=True, timeout=600,
    )
    return proc.returncode, proc.stdout[-400:]


def mutate(path, old, new, node_id, label, restore_lines=None):
    file = ROOT / path
    original = file.read_text()
    assert old in original, f"mutation anchor missing in {path}"
    try:
        file.write_text(original.replace(old, new, 1))
        rc, tail = run_test(node_id)
        caught = rc != 0 and ("FAILED" in tail or "failed" in tail or "passed" not in tail.splitlines()[-1])
        results.append({
            "mutation": label,
            "file": str(path),
            "test": node_id,
            "suite_rc": rc,
            "caught": bool(caught),
            "tail": tail.strip().splitlines()[-3:],
        })
    finally:
        subprocess.run(["git", "checkout", "--", str(path)], cwd=ROOT, check=True)


# 1. Idempotence fix removed: NULL-line rows flow straight to INSERT OR IGNORE.
mutate(
    "src/bullion/store.py",
    "                if quote.line is None:\n                    exists = self.conn.execute(",
    "                if False and quote.line is None:\n                    exists = self.conn.execute(",
    "tests/test_price_capture.py::test_moneyline_null_line_double_record_dedupes",
    "record_quotes NULL-line existence check disabled (mutation 1)",
)

# 2. An engine module names the price table (mutation 2).
mutate(
    "src/bullion/engines/nhl.py",
    'SOURCE = "nhl_poisson"',
    'SOURCE = "nhl_poisson"\nPRICE_TABLE_NAME = "book_snapshots"  # MUTATION: fence must catch this',
    "tests/test_price_firewall.py::test_no_producer_module_names_the_price_table",
    "engine module references the price table (mutation 2)",
)

# 3. The seeder skips the retirement (mutation 3) -> f0f1bec defect shape.
mutate(
    "scripts/backfill.py",
    '        retirement = store.retire_superseded_seed_generations(lane, source, generation)',
    '        retirement = {"retired": 0, "surviving_versions": []}  # MUTATION: no retirement',
    "tests/test_source_version.py::test_generation_change_retires_replays_and_records",
    "seeder generation retirement disabled (mutation 3)",
)

report = {
    "schema_version": "bullion.mutation_check",
    "round": "engineering 2026-12-14",
    "mutations": results,
    "all_caught": all(r["caught"] for r in results),
    "note": "each mutation was applied to the working tree, tested, and restored from git; none was committed",
}
out = ROOT / "reports" / "mutation_check_2026-12-14.json"
out.write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps({r["mutation"]: r["caught"] for r in results}))
print("all_caught:", report["all_caught"])
