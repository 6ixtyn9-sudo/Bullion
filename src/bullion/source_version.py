"""Engine generation fingerprints: a model change must be visible, not silent.

The walk-forward seeder is idempotent per ``(game_id, source)`` where
``source`` is a hand-set family constant (``empirical_score``, ``nhl_poisson``,
``dixon_coles``). That is exactly how commit f0f1bec left 3,254 stale rows
behind: the engine's code changed, the tag did not, and the seeder saw the
history as already covered. This module derives the generation fingerprint from
the engine module's own syntax tree — constants, branches, calls — with comments
and docstrings stripped, so the tag moves when — and only when — the model does.

The fingerprint is stored in the ADDITIVE ``forecast_snapshots.source_version``
column and lives nowhere near ``Forecast.source``: the source family stays the
lane's calibration segment key and the forecast identity stays byte-identical,
so a model change can be retired-and-reseeded without touching a receipt,
a gate, or parity. See scripts/backfill.py::seed_walk_forward_ml for the
re-seed path and Store.retire_superseded_seed_generations for the retirement.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
from typing import Dict, List, Tuple

from .engines import basketball as basketball_engine
from .engines import football as football_engine
from .engines import nhl as nhl_engine
from .engines import soccer as soccer_engine
from .models import LEAGUES, Sport

#: Everything whose change means "the model changed" for a lane's sport: the
#: engine module and its declared feature modules, in fixed order. A feature
#: module drives the probabilities exactly as much as the engine does, so
#: hashing only ``engines/*.py`` would leave a real blind spot (RT1-7).
#: ``engines/__init__.py`` is listed for EVERY sport because it is not glue: it
#: holds the shared fit (``fit_ratings``), the shrinkage prior and the sigma
#: estimators every engine calls. Leaving it out left the f0f1bec blind spot
#: open one door over — the prior could move and no lane's generation would.
_LANE_FILES: Dict[Sport, List[str]] = {
    Sport.BASKETBALL: [
        "engines/__init__.py",
        "engines/basketball.py",
        "basketball_features.py",
    ],
    Sport.FOOTBALL: ["engines/__init__.py", "engines/football.py", "football_features.py"],
    Sport.HOCKEY: ["engines/__init__.py", "engines/nhl.py"],
    Sport.SOCCER: ["engines/__init__.py", "engines/soccer.py"],
}

_LANE_FAMILY_ATTR: Dict[Sport, Tuple[object, str]] = {
    Sport.BASKETBALL: (basketball_engine, "EMPIRICAL_SOURCE"),
    Sport.FOOTBALL: (football_engine, "EMPIRICAL_SOURCE"),
    Sport.HOCKEY: (nhl_engine, "SOURCE"),
    Sport.SOCCER: (soccer_engine, "SOURCE"),
}

_PKG_ROOT = Path(__file__).resolve().parent


def lane_family(league_key: str) -> str:
    """The lane's source family: the exact tag its live forecasts carry."""
    league = LEAGUES.get(league_key)
    if league is None:
        raise ValueError(f"unknown lane: {league_key!r}")
    module, attr = _LANE_FAMILY_ATTR[league.sport]
    return str(getattr(module, attr))


#: Nodes whose first string statement is a docstring, not code.
_DOCSTRING_HOLDERS = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _strip_docstrings(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if not isinstance(node, _DOCSTRING_HOLDERS) or not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            node.body = node.body[1:]


def _semantic_digest(path: Path) -> bytes:
    """The file's MEANING: its AST, with docstrings removed.

    A comment, a docstring, a blank line and a pure reformat cannot change a
    probability, so they must not move the generation. Hashing raw bytes made
    them do exactly that: the comment-only clean-up in #102 retired and re-fitted
    every lane for a non-model reason (2026-12-14: ncaa_m 15,570 rows, ita.1
    2,199, nhl 1,526). Every change that CAN move a probability — a constant, a
    branch, a call, an import — survives in the AST.

    Line numbers are excluded (``include_attributes=False``) so that moving code
    around inside a file does not read as a model change either. A file that no
    longer parses falls back to its bytes: unparseable is not "unchanged", and
    a syntax error should not let a lane keep measuring the old generation.
    """
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return hashlib.sha256(source.encode("utf-8")).digest()
    _strip_docstrings(tree)
    return ast.dump(tree, annotate_fields=True, include_attributes=False).encode("utf-8")


def fingerprint_files(paths: List[Path], family: str) -> str:
    """sha256 over the files' semantic content, in the given order.

    Salted by the family constant (a renamed family is a different segment, so
    it must never share a generation) and by each file's name (a rename inside
    the lane is a model change too). Exposed at this seam so tests can pin
    sensitivity against real files without rewriting repository sources.
    """
    digest = hashlib.sha256()
    digest.update(f"family={family}\n".encode("utf-8"))
    for path in paths:
        digest.update(f"file={path.name}\n".encode("utf-8"))
        digest.update(_semantic_digest(path))
        digest.update(b"\x1e")
    return digest.hexdigest()[:12]


def lane_fingerprint(league_key: str) -> str:
    """The lane's current engine generation: changes when the model's code does.

    Hashes the lane's engine module and feature modules (fixed order) plus the
    family constant. Stable across repeated calls and processes; twelve hex
    characters are enough to make an accidental collision negligible at the
    handful of generations a lane accrues per season.
    """
    league = LEAGUES.get(league_key)
    if league is None:
        raise ValueError(f"unknown lane: {league_key!r}")
    module, attr = _LANE_FAMILY_ATTR[league.sport]
    family = str(getattr(module, attr))
    paths = [_PKG_ROOT / name for name in _LANE_FILES[league.sport]]
    return fingerprint_files(paths, family)


def certify_lane_sources(store, league_key: str) -> Dict[str, object]:
    """One lane's forecast_snapshots generation census.

    Reports, per source family present in the lane: the generations
    (``source_version`` values, NULL = legacy/live) with row counts, how many
    live rows the lane carries, and a verdict:

    - ``single``  seeded rows carry exactly one generation and it is the
      current fingerprint;
    - ``stale``   one generation, but not the current fingerprint — the lane
      is measuring an engine that is no longer deployed;
    - ``mixed``   more than one generation of the same family — the stale-seed
      defect shape (f0f1bec); restrict to one generation before measuring;
    - ``empty``   no seeded rows for the family.

    A different family name is a different segment and is reported as its own
    family, never merged into this verdict (the pinned coexistence behaviour).
    """
    try:
        current = lane_fingerprint(league_key)
        family = lane_family(league_key)
    except ValueError as exc:
        return {"lane": league_key, "verdict": "unknown_lane", "reason": str(exc)}
    rows = store.conn.execute(
        """
        SELECT source, source_version, provenance, COUNT(*) AS n
        FROM forecast_snapshots
        WHERE league = ?
        GROUP BY source, source_version, provenance
        """,
        (league_key,),
    ).fetchall()
    families: Dict[str, Dict[str, object]] = {}
    for row in rows:
        fam = families.setdefault(
            str(row["source"]),
            {"generations": {}, "live_rows": 0},
        )
        provenance = row["provenance"]
        if provenance == "walk_forward_seed":
            version = row["source_version"] if row["source_version"] else "(legacy)"
            fam["generations"][version] = (
                fam["generations"].get(version, 0) + int(row["n"])
            )
        else:
            fam["live_rows"] += int(row["n"])
    family_report = families.get(family, {"generations": {}, "live_rows": 0})
    generations: Dict[str, int] = dict(family_report["generations"])  # type: ignore[arg-type]
    if not generations:
        verdict = "empty"
    elif len(generations) == 1:
        (version,) = tuple(generations)
        verdict = "single" if version == current else "stale"
    else:
        verdict = "mixed"
    return {
        "lane": league_key,
        "family": family,
        "current_fingerprint": current,
        "generations": generations,
        "live_rows": family_report["live_rows"],
        "other_families": sorted(set(families) - {family}),
        "verdict": verdict,
    }
