#!/usr/bin/env python3
"""C2: does the warehouse agree with OT_GOAL_DISTRIBUTION = {1: 1.0}?

The NHL engine (src/bullion/engines/nhl.py:47-52) asserts, from hockey's rules,
that every regulation draw ends 1-0 in the extra period: sudden death plus a
shootout winner credited exactly one goal — final margin +-1, final total =
regulation total + 1. This instrument measures whether the stored finals agree.

Pre-registered decision rule (report §6): support CONFIRMED iff the share of
OT-decided finals with |margin| = 1 is >= 0.995 AND the share with
final_total = regulation_total + 1 is >= 0.995 on the rows whose periods_json
reconstructs a regulation total; otherwise SUPPORT VIOLATED, with every
violating row listed in full. Either way the engine is unchanged in this PR.

Positive control (pre-registered): --positive-control injects one synthetic OT
final with margin 2 into a scratch db copy; the instrument must report the
margin share below the bar on that copy, or the instrument cannot be trusted to
return a non-null.

Usage::

    python3 scripts/nhl_ot_support_audit.py [--db localdata/bullion.db] [--json]
    python3 scripts/nhl_ot_support_audit.py --positive-control
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SUPPORT_BAR = 0.995
#: Detectable violation rate at ~80% power, one-sided, at the observed n:
#: p=0.995, SE = sqrt(p*(1-p)/n), z_0.80 = 0.84.
Z_POWER = 0.84


def load_ot_finals(db: Path) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT game_id, scheduled_utc, home_score, away_score,
                   overtime_periods, periods_json
            FROM games
            WHERE league='nhl' AND status='final'
              AND home_score IS NOT NULL AND away_score IS NOT NULL
              AND overtime_periods > 0
            ORDER BY scheduled_utc, game_id
            """
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def regulation_total(periods_json: str) -> Optional[int]:
    """Sum of the regulation periods' goals, or None when not reconstructable."""
    try:
        periods = json.loads(periods_json or "[]")
    except json.JSONDecodeError:
        return None
    if not periods or overtime_len(periods) == 0:
        return None
    # The last overtime_periods entries are the extra frames.
    ot = periods_json_ot_count(periods_json)
    if ot is None or ot <= 0 or len(periods) <= ot:
        return None
    regulation = periods[:-ot]
    if any(len(pair) != 2 for pair in regulation):
        return None
    return sum(int(pair[0]) + int(pair[1]) for pair in regulation)


def overtime_len(periods: list) -> int:
    return max(0, len(periods) - 3)


def periods_json_ot_count(periods_json: str) -> Optional[int]:
    try:
        periods = json.loads(periods_json or "[]")
    except json.JSONDecodeError:
        return None
    return overtime_len(periods)


def audit(db: Path) -> Dict[str, Any]:
    rows = load_ot_finals(db)
    n = len(rows)
    margin_violations = []
    total_violations = []
    total_not_measurable = 0
    ot_distribution: Dict[str, int] = {}
    margins: Dict[str, int] = {}
    for row in rows:
        margin = int(row["home_score"]) - int(row["away_score"])
        key = str(margin)
        margins[key] = margins.get(key, 0) + 1
        ot_key = f"{int(row['overtime_periods'] or 0)}"
        ot_distribution[ot_key] = ot_distribution.get(ot_key, 0) + 1
        if abs(margin) != 1:
            margin_violations.append({
                "game_id": row["game_id"],
                "scheduled_utc": row["scheduled_utc"],
                "home_score": row["home_score"],
                "away_score": row["away_score"],
                "overtime_periods": row["overtime_periods"],
            })
        reg_total = regulation_total(row["periods_json"] or "")
        if reg_total is None:
            total_not_measurable += 1
        elif reg_total + 1 != int(row["home_score"]) + int(row["away_score"]):
            total_violations.append({
                "game_id": row["game_id"],
                "scheduled_utc": row["scheduled_utc"],
                "home_score": row["home_score"],
                "away_score": row["away_score"],
                "regulation_total_reconstructed": reg_total,
                "overtime_periods": row["overtime_periods"],
            })
    margin_share = (n - len(margin_violations)) / n if n else None
    total_measurable = n - total_not_measurable
    total_share = (
        (total_measurable - len(total_violations)) / total_measurable
        if total_measurable else None
    )
    se = math.sqrt(SUPPORT_BAR * (1.0 - SUPPORT_BAR) / n) if n else None
    confirmed = (
        margin_share is not None and margin_share >= SUPPORT_BAR
        and total_share is not None and total_share >= SUPPORT_BAR
    )
    return {
        "n_ot_finals": n,
        "margin_share_abs1": margin_share,
        "margin_violations": margin_violations,
        "total_share_reg_plus_1": total_share,
        "total_not_measurable": total_not_measurable,
        "total_violations": total_violations,
        "overtime_periods_distribution": ot_distribution,
        "margin_distribution": margins,
        "binomial_se_at_bar": round(se, 6) if se else None,
        "detectable_violation_rate_80pct": (
            round(SUPPORT_BAR - Z_POWER * se, 4) if se else None
        ),
        "decision": "SUPPORT_CONFIRMED" if confirmed else "SUPPORT_VIOLATED",
    }


def positive_control() -> Dict[str, Any]:
    """Plant 10 margin-2 OT finals in a scratch copy; the bar must trip.

    One violation among ~1.3k rows is 0.08% — inside the 0.5% resolution the
    pre-registered rule declares, so the control plants 10 (0.76%), which must
    flip the aggregate decision AND appear verbatim in the violation list.
    """
    planted = [f"ctl-margin2-{i:02d}" for i in range(10)]
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "control.sqlite"
        source = ROOT / "localdata" / "bullion.db"
        source_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        target = sqlite3.connect(scratch)
        with target:
            source_conn.backup(target)
            for index, game_id in enumerate(planted):
                target.execute(
                    """
                    INSERT OR IGNORE INTO games (game_id, league, season,
                        home_team_id, away_team_id, home_name, away_name,
                        scheduled_utc, status, home_score, away_score,
                        overtime_periods, periods_json, updated_utc)
                    VALUES (?, 'nhl', 'control', 'H', 'A', 'CtlH', 'CtlA',
                            '2026-12-14T02:00:00Z', 'final', 5, 3, 1,
                            '[[2,1],[1,1],[0,0]]', '2026-12-14T02:05:00Z')
                    """,
                    (game_id,),
                )
        target.commit()
        target.close()
        source_conn.close()
        result = audit(scratch)
    flagged_ids = {row["game_id"] for row in result["margin_violations"]}
    detected = all(game_id in flagged_ids for game_id in planted)
    ok = result["decision"] == "SUPPORT_VIOLATED" and detected
    return {
        "injected": "10 nhl finals 5-3 after OT (|margin|=2), ids ctl-margin2-00..09",
        "decision": result["decision"],
        "all_planted_rows_listed": detected,
        "instrument_detects_violation": bool(ok),
        "n_ot_finals": result["n_ot_finals"],
    }


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="localdata/bullion.db")
    ap.add_argument("--positive-control", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    control = positive_control()
    print(f"positive control: {control}")
    assert control["instrument_detects_violation"], (
        "positive control failed: the instrument cannot detect an injected "
        "violation; no NULL from this instrument is evidence"
    )
    if not args.positive_control:
        result = audit(Path(args.db))
        print(json.dumps(result, indent=1, sort_keys=True))
        if args.json:
            print(json.dumps(result, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
