"""The price firewall: nothing in the forecast path may reference the price store.

Enforced by test, not promise. Three fences:

(a) the price TABLE name lives only in the warehouse module (``store.py``);
(b) the payload-hash field is referenced only where it is born (espn ingest),
    declared (models) and persisted (store) — never in engines, calibration,
    tickets, replay or the runner;
(c) the coverage command imports no producer module.

A future edit that leaks a price into a producer must fail one of these before
it can ship.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "bullion"

#: The warehouse module is the only place the price table may be named.
WAREHOUSE_MODULE = "store.py"

#: Where the payload hash may appear: born at ingest (espn), declared on the
#: quote dataclass (models), persisted and read back (store).
HASH_ALLOWED = {"store.py", "models.py", "espn.py"}

#: The forecast path's producers: modules that turn inputs into probabilities,
#: gates or tickets. None of them may touch price storage.
PRODUCERS = [
    "runner.py",
    "calibration.py",
    "tickets.py",
    "replay.py",
    "models.py",
    "tick_clock.py",
    *(f"engines/{p.name}" for p in (SRC / "engines").glob("*.py")),
]

#: The coverage command may read the store and the lane registry, nothing else
#: from the bullion package.
COVERAGE_ALLOWED_IMPORTS = {"bullion.store", "bullion.models"}


def _module_source(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def _imported_bullion_modules(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("bullion"):
                    found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.startswith("bullion"):
                found.add(node.module)
    return found


def test_no_producer_module_names_the_price_table():
    """Fence (a): 'book_snapshots' exists only inside the warehouse module."""
    offenders = []
    for name in PRODUCERS:
        if "book_snapshots" in _module_source(name):
            offenders.append(name)
    assert offenders == [], (
        f"price table referenced outside the warehouse module: {offenders}"
    )


def test_no_producer_module_reads_the_payload_hash():
    """Fence (b): payload_sha256 is ingest/persistence metadata only."""
    offenders = []
    for name in PRODUCERS:
        if name in HASH_ALLOWED:
            continue
        if "payload_sha256" in _module_source(name):
            offenders.append(name)
    assert offenders == [], f"payload hash read outside ingest/persistence: {offenders}"


def test_coverage_command_imports_no_producer():
    """Fence (c): the reporting tool reads the store and the lane registry only."""
    script = ROOT / "scripts" / "price_coverage.py"
    imported = _imported_bullion_modules(script)
    assert imported <= COVERAGE_ALLOWED_IMPORTS, (
        f"coverage command reaches into the forecast path: {imported - COVERAGE_ALLOWED_IMPORTS}"
    )
