#!/usr/bin/env python3
"""Paired-bootstrap comparator for a discrimination change.

This is the instrument the box-feature pilot was waiting for:
``scripts/discrimination_audit.py`` publishes point estimates, so "did the
change move discrimination?" had no test. This script answers it on the SAME
rows the audit reads, reusing :func:`discrimination_audit.keyed_rows` rather
than re-deriving the population.

PRE-REGISTERED 2026-12-08, written into this docstring and the pilot report
BEFORE any comparison run:

* Population: the settled fixture rows the audit reads, keyed
  ``(game_id, market, line)`` (the deduped fixture unit — a fixture re-frozen
  on two consecutive days contributes once; within one market each game
  contributes exactly one row, verified for the pilot population).
* Both sides must be the SAME fixtures, paired by key. Side B is a JSONL file
  of counterfactual probabilities for the same keys, produced by
  ``scripts/box_counterfactual.py`` under one fixed protocol; each record
  carries BOTH replay probabilities (``p_base_replay`` = tilt off, ``p_after``
  = tilt on).
* Statistic: ``delta = disc_after - disc_base`` where
  ``disc = mean p|win - mean p|loss`` on the paired rows.
* Base column, pre-registered: the PRIMARY comparison pairs
  ``p_base_replay`` against ``p_after`` (``--base-column replay_off``) — both
  sides share every input except the tilt, so the delta is a pure feature
  effect and cannot absorb drift between the capture-time warehouse and the
  rebuilt one. ``--base-column receipt`` pairs the committed
  ``calibrated_probability`` (the flag-off state as shipped) against the
  tilt-on replay; it is reported for continuity and cannot overrule the
  primary.
* Paired bootstrap: resample FIXTURE KEYS with replacement — the fixture, not
  the raw receipt entry — ``N_DRAWS`` times from one seeded RNG; the SAME
  resampled key multiset drives both sides in every draw, which is what makes
  the CI paired. ``N_DRAWS = 10000``, ``SEED = 20261208``.
* CI: percentile 2.5 / 97.5 of the bootstrap delta distribution.
* Decision rule (locked): the change counts only if the CI excludes zero —
    IMPROVED  iff delta > 0 and CI_low > 0
    WORSE     iff delta < 0 and CI_high < 0
    NULL      otherwise — a CI spanning zero is recorded as a null, never as
              "promising", and nothing is re-fit after seeing outcomes.
* Secondary column: the paired change in squared error per row,
  ``mean((p_after - y)^2 - (p_base - y)^2)``, with its own CI. The book term
  of ``brier_delta_vs_book`` is identical on both sides (same fixtures, same
  book snapshots), so this IS the paired change in ``brier_delta_vs_book`` —
  a discrimination win that costs Brier is visible here.
* Power: the bootstrap delta distribution's sd is the realised standard error;
  the minimum detectable effect at 80% power is ``2.80 x se`` (z_0.975 +
  z_0.80), printed beside the verdict. ``--power-only`` prints it and exits
  without issuing a verdict.

Usage::

    python3 scripts/discrimination_delta.py --league ncaa_m --market spread \
        --side-b localdata/_backfill/box_counterfactual_ncaa_m.jsonl
    python3 scripts/discrimination_delta.py --league ncaa_m --market spread \
        --side-b FILE --base-column receipt
    python3 scripts/discrimination_delta.py --league ncaa_m --baseline-check
    python3 scripts/discrimination_delta.py --league ncaa_m --market spread \
        --side-b FILE --power-only
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from discrimination_audit import audit_lane, keyed_rows  # noqa: E402

#: Locked before any run. Changing either is an analysis change, not a knob:
#: the chosen values are printed with the verdict.
N_DRAWS = 10000
SEED = 20261208
#: 80%-power multiplier for the minimum detectable effect: z_{0.975} + z_{0.80}.
MDE80_MULTIPLIER = 2.8025


def _disc(rows: Sequence[Tuple[float, int]]) -> Optional[float]:
    """mean p|win - mean p|loss, or None when one side is empty."""
    winners = [p for p, y in rows if y == 1]
    losers = [p for p, y in rows if y == 0]
    if not winners or not losers:
        return None
    return statistics.fmean(winners) - statistics.fmean(losers)


def _load_side_b(path: Path) -> Dict[Tuple[Any, ...], Dict[str, Any]]:
    """``key -> record`` from the counterfactual JSONL.

    A record carries both replay probabilities under the fixed protocol:
    ``p_base_replay`` (tilt off) and ``p_after`` (tilt on). ``--base-column``
    picks which one the pairing uses; ``receipt`` pairs against the committed
    ``calibrated_probability`` instead.
    """
    side: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        key = (record["game_id"], record["market"], record["line"])
        p = record.get("p_after")
        if isinstance(p, bool) or not isinstance(p, (int, float)):
            continue
        side[key] = record
    return side


def paired_rows(
    base_rows: Sequence[Tuple[Tuple[Any, ...], Tuple[str, float, int], Dict[str, Any]]],
    side_b: Dict[Tuple[Any, ...], Dict[str, Any]],
    market: str,
    *,
    base_column: str = "receipt",
) -> Tuple[List[Tuple[str, float, float, int]], Dict[str, int]]:
    """``(game_id, p_base, p_after, outcome)`` for keys present on both sides.

    Base probabilities are, per ``base_column``: ``receipt`` — the committed
    ``calibrated_probability`` the audit reads (the flag-off state as shipped)
    — or ``replay_off`` — the counterfactual's own tilt-off probability under
    the fixed replay protocol. The PRE-REGISTERED primary comparison is
    ``replay_off``: both sides of that pair share every input except the
    tilt, so the delta is a pure feature effect and cannot absorb drift
    between the capture-time warehouse and the rebuilt one. Rows whose key has
    no side-B entry are excluded and COUNTED — a silent exclusion would make n
    a matter of luck.
    """
    if base_column not in {"receipt", "replay_off"}:
        raise ValueError(f"unknown base column {base_column!r}")
    paired: Dict[Tuple[Any, ...], Tuple[str, float, float, int]] = {}
    counts = {"base": 0, "joined": 0, "missing_side_b": 0}
    for key, (row_market, p_base, outcome), _row in base_rows:
        if row_market != market:
            continue
        counts["base"] += 1
        record = side_b.get(key)
        if record is None:
            counts["missing_side_b"] += 1
            continue
        counts["joined"] += 1
        if base_column == "replay_off":
            p_base = float(record["p_base_replay"])
        paired[key] = (str(key[0]), p_base, float(record["p_after"]), outcome)
    return list(paired.values()), counts


def paired_bootstrap(
    rows: Sequence[Tuple[str, float, float, int]],
    *,
    draws: int = N_DRAWS,
    seed: int = SEED,
) -> Dict[str, Any]:
    """The pre-registered paired bootstrap over fixture keys."""
    n = len(rows)
    if n == 0:
        return {
            "n": 0,
            "n_moved": 0,
            "disc_base": None,
            "disc_after": None,
            "delta": 0.0,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "se_bootstrap": 0.0,
            "mde80": 0.0,
            "d_brier": 0.0,
            "d_brier_ci_low": 0.0,
            "d_brier_ci_high": 0.0,
            "verdict": "NULL",
            "draws": draws,
            "seed": seed,
        }
    base_disc = _disc([(p_base, y) for _g, p_base, _p, y in rows])
    after_disc = _disc([(p_after, y) for _g, _p, p_after, y in rows])
    if base_disc is None or after_disc is None:
        return {
            "n": n,
            "n_moved": sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12),
            "disc_base": base_disc,
            "disc_after": after_disc,
            "delta": 0.0,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "se_bootstrap": 0.0,
            "mde80": 0.0,
            "d_brier": statistics.fmean(
                (p_after - y) ** 2 - (p_base - y) ** 2 for _g, p_base, p_after, y in rows
            ) if n else 0.0,
            "d_brier_ci_low": 0.0,
            "d_brier_ci_high": 0.0,
            "verdict": "NULL",
            "draws": draws,
            "seed": seed,
        }
    d_brier = statistics.fmean(
        (p_after - y) ** 2 - (p_base - y) ** 2 for _g, p_base, p_after, y in rows
    )
    # Computed before the bootstrap loop so the degenerate-draw early return
    # (below) can never reference an undefined name: ruff F821 caught exactly
    # that latent crash on the "every draw degenerate" path.
    delta = after_disc - base_disc
    moved = sum(1 for _g, p_base, p_after, _y in rows if abs(p_after - p_base) > 1e-12)
    rng = random.Random(seed)
    deltas: List[float] = []
    brier_deltas: List[float] = []
    indices = range(n)
    for _draw in range(draws):
        sample = [rows[i] for i in rng.choices(indices, k=n)]
        disc_after = _disc([(p_after, y) for _g, _p, p_after, y in sample])
        disc_base = _disc([(p_base, y) for _g, p_base, _p, y in sample])
        if disc_after is None or disc_base is None:
            continue  # a degenerate draw (no winners or no losers) contributes nothing
        deltas.append(disc_after - disc_base)
        brier_deltas.append(
            statistics.fmean(
                (p_after - y) ** 2 - (p_base - y) ** 2
                for _g, p_base, p_after, y in sample
            )
        )
    if not deltas:
        return {
            "n": n,
            "n_moved": moved,
            "disc_base": base_disc,
            "disc_after": after_disc,
            "delta": delta,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "se_bootstrap": 0.0,
            "mde80": 0.0,
            "d_brier": d_brier,
            "d_brier_ci_low": 0.0,
            "d_brier_ci_high": 0.0,
            "verdict": "NULL",
            "draws": draws,
            "seed": seed,
        }
    deltas.sort()
    low = deltas[int(0.025 * len(deltas))]
    high = deltas[min(len(deltas) - 1, int(0.975 * len(deltas)))]
    brier_deltas.sort()
    b_low = brier_deltas[int(0.025 * len(brier_deltas))] if brier_deltas else 0.0
    b_high = brier_deltas[min(len(brier_deltas) - 1, int(0.975 * len(brier_deltas)))] if brier_deltas else 0.0
    se = statistics.pstdev(deltas)
    if delta > 0 and low > 0:
        verdict = "IMPROVED"
    elif delta < 0 and high < 0:
        verdict = "WORSE"
    else:
        verdict = "NULL"
    return {
        "n": n,
        "n_moved": moved,
        "disc_base": base_disc,
        "disc_after": after_disc,
        "delta": delta,
        "ci_low": low,
        "ci_high": high,
        "se_bootstrap": se,
        "mde80": MDE80_MULTIPLIER * se,
        "d_brier": d_brier,
        "d_brier_ci_low": b_low,
        "d_brier_ci_high": b_high,
        "verdict": verdict,
        "draws": draws,
        "seed": seed,
    }


def _baseline_check(lane_dir: Path, market: str, *, min_games: int) -> Dict[str, Any]:
    """Side A vs side A: the instrument must report zero movement and the
    audit's own numbers unchanged."""
    base_rows = keyed_rows(lane_dir)
    side_b = {
        key: {"game_id": key[0], "market": market, "line": key[2],
              "p_after": stats[1], "p_base_replay": stats[1]}
        for key, stats, _row in base_rows
        if stats[0] == market
    }
    rows, counts = paired_rows(base_rows, side_b, market, base_column="receipt")
    result = paired_bootstrap(rows)
    audit = audit_lane(lane_dir, min_games=min_games).get(market, {})
    return {"paired": result, "counts": counts, "audit_market": audit}


def main(argv: List[str] | None = None) -> int:
    # The docstring is the help text, and it talks about percentiles and power:
    # argparse %-formats its description, so the literal % signs must be
    # doubled here to survive --help (the docstring itself stays readable).
    parser = argparse.ArgumentParser(description=__doc__.replace("%", "%%"))
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--league", required=True, help="lane folder name")
    parser.add_argument("--market", default="spread")
    parser.add_argument("--side-b", default=None, help="counterfactual JSONL (box_counterfactual.py)")
    parser.add_argument("--base-column", default="replay_off", choices=("receipt", "replay_off"),
                        help=(
                            "which side-A probability pairs against p_after: the counterfactual's "
                            "own tilt-off replay (default, the pre-registered primary) or the "
                            "committed receipt probability"
                        ))
    parser.add_argument("--baseline-check", action="store_true",
                        help="side A vs side A: zero-delta proof plus the audit table")
    parser.add_argument("--power-only", action="store_true",
                        help="print n, se and the minimum detectable effect at 80 percent power; issue no verdict")
    parser.add_argument("--draws", type=int, default=N_DRAWS)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--min-games", type=int, default=15)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    lane_dir = localdata / args.league

    if args.baseline_check:
        result = _baseline_check(lane_dir, args.market, min_games=args.min_games)
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        paired = result["paired"]
        audit = result["audit_market"]
        print(f"baseline-check lane={args.league} market={args.market}")
        print(
            f"  instrument:  n={paired['n']} disc={paired['disc_base']:+.6f} "
            f"delta={paired['delta']:+.3e} ci=[{paired['ci_low']:+.3e}, {paired['ci_high']:+.3e}]"
        )
        print(
            f"  audit:       n={audit.get('n')} disc={audit.get('discrimination', 0):+.6f} "
            f"z={audit.get('discrimination_z')}"
        )
        ok = paired["delta"] == 0.0 and paired["ci_low"] == 0.0 and paired["ci_high"] == 0.0
        if audit.get("n") != paired["n"] or abs(audit.get("discrimination", 0) - paired["disc_base"]) > 5e-7:
            ok = False
        print(f"  verdict: {'PASS - identical rows, zero delta' if ok else 'FAIL - instrument not wired to the audit rows'}")
        return 0 if ok else 1

    if not args.side_b:
        parser.error("--side-b is required unless --baseline-check")
    side_b = _load_side_b(Path(args.side_b) if Path(args.side_b).is_absolute()
                          else ROOT / args.side_b)
    base_rows = keyed_rows(lane_dir)
    rows, counts = paired_rows(base_rows, side_b, args.market, base_column=args.base_column)
    if not rows:
        print(f"no paired rows for {args.league}/{args.market}", file=sys.stderr)
        return 2
    result = paired_bootstrap(rows, draws=args.draws, seed=args.seed)
    result["counts"] = counts
    result["league"] = args.league
    result["market"] = args.market
    result["base_column"] = args.base_column

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    print(f"league={args.league} market={args.market} base={args.base_column} "
          f"draws={result['draws']} seed={result['seed']}")
    print(f"  rows: base={counts['base']} joined={counts['joined']} "
          f"missing_side_b={counts['missing_side_b']}")
    print(f"  n={result['n']} (tilt moved {result['n_moved']})")
    print(f"  disc_base  = {result['disc_base']:+.6f}")
    print(f"  disc_after = {result['disc_after']:+.6f}")
    print(f"  delta      = {result['delta']:+.6f}  "
          f"95% CI [{result['ci_low']:+.6f}, {result['ci_high']:+.6f}]")
    print(f"  se(bootstrap) = {result['se_bootstrap']:.6f}  "
          f"MDE at 80% power = {result['mde80']:+.6f}")
    print(f"  d(brier_delta_vs_book model side) = {result['d_brier']:+.6f}  "
          f"95% CI [{result['d_brier_ci_low']:+.6f}, {result['d_brier_ci_high']:+.6f}]")
    if args.power_only:
        print("  power-only: no verdict issued by design")
        return 0
    print(f"  VERDICT (pre-registered rule): {result['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
