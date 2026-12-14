#!/usr/bin/env python3
"""Round-2 reproduction pack: re-derive round 1's db-side numbers on this warehouse.

Read-only against the warehouse (SQLite ``mode=ro`` everywhere); writes one
compact JSON (the pack) plus a stdout drift block. Everything a reviewer needs
to compare their own warehouse against this run: per-lane fixture counts, the
walk-forward ML audit, the NHL OT audit, the OT train-split home-win share, and
per-population fixture-key hashes + paired-bootstrap point estimates for the
four walk-forward counterfactual populations of round-1 §6.

Usage::

    python3 scripts/round2_repro_pack.py [--db localdata/bullion.db] \
        [--out localdata/_backfill/repro_pack_round2.json] [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from discrimination_delta import paired_bootstrap  # noqa: E402
from walk_forward_ml_audit import split_days  # noqa: E402

#: Round-1 reference values (reports/lane_optimisation_2026-12-14.md §3/§12.17).
ROUND1 = {
    "finals": {"nhl": 5892, "ncaa_m": 8169, "ncaa_w": 7864, "cfb": 3802},
    "ot_share_pct": 22.28,
    "ot_home_win_share_train": 0.5129,
    "seeded_ml_rows": 55864,
}
DB_LANES = ("nba", "ncaa_m", "ncaa_w", "wnba", "cfb", "nfl", "nhl")
CF_FILES = {
    "cf_nhl_ot_share": "OT_GOAL_DISTRIBUTION share variant (round-1 §6 row 1)",
    "cf_ncaa_m_bound": "home-margin bound removed, ncaa_m (round-1 §6 row 2)",
    "cf_ncaa_w_bound": "home-margin bound removed, ncaa_w (round-1 §6 row 3)",
    "cf_cfb_prior4": "cfb PRIOR_WEIGHTS 2.0→4.0 (round-1 §6 row 4)",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def db_counts(db: Path) -> dict:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        lanes = {}
        rows = conn.execute(
            """
            SELECT league,
                   SUM(CASE WHEN status='final' AND home_score IS NOT NULL
                             AND away_score IS NOT NULL THEN 1 ELSE 0 END) AS finals,
                   SUM(CASE WHEN status='final' AND home_score IS NOT NULL
                             AND away_score IS NOT NULL
                             AND overtime_periods > 0 THEN 1 ELSE 0 END) AS ot_finals,
                   COUNT(DISTINCT CASE WHEN status='final' THEN scheduled_utc END) AS final_instants
            FROM games GROUP BY league
            """
        ).fetchall()
        by_league = {row["league"]: dict(row) for row in rows}
        seed_rows = conn.execute(
            """
            SELECT league, COUNT(*) AS total,
                   SUM(CASE WHEN selection='home' THEN 1 ELSE 0 END) AS home_rows
            FROM forecast_snapshots
            WHERE provenance='walk_forward_seed' AND market='moneyline'
            GROUP BY league
            """
        ).fetchall()
        live_rows = conn.execute(
            """
            SELECT league, COUNT(*) AS total FROM forecast_snapshots
            WHERE provenance='live' GROUP BY league
            """
        ).fetchall()
        seed_by = {row["league"]: dict(row) for row in seed_rows}
        live_by = {row["league"]: dict(row) for row in live_rows}
        for lane in sorted(set(by_league) | set(seed_by) | set(live_by)):
            lanes[lane] = {
                "finals": by_league.get(lane, {}).get("finals", 0),
                "ot_finals": by_league.get(lane, {}).get("ot_finals", 0),
                "final_instants": by_league.get(lane, {}).get("final_instants", 0),
                "seeded_ml_rows": seed_by.get(lane, {}).get("total", 0),
                "seeded_ml_home_rows": seed_by.get(lane, {}).get("home_rows", 0),
                "live_rows": live_by.get(lane, {}).get("total", 0),
            }
        total_seeded_ml = sum(v["seeded_ml_rows"] for v in lanes.values())
        return {"lanes": lanes, "seeded_ml_rows_total": total_seeded_ml}
    finally:
        conn.close()


def run_json(script: str, *args: str) -> dict:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        capture_output=True, text=True, check=True,
    )
    return json.loads(proc.stdout)


def ot_train_home_win_share(db: Path) -> dict:
    """OT-decided NHL finals, 80/20 day split, home-win share on the train days."""
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT scheduled_utc, home_score, away_score FROM games
            WHERE league='nhl' AND status='final' AND home_score IS NOT NULL
              AND away_score IS NOT NULL AND overtime_periods > 0
            ORDER BY scheduled_utc
            """
        ).fetchall()
    finally:
        conn.close()
    from bullion.models import LEAGUES  # noqa: E402  (import inside: path set above)
    league = LEAGUES["nhl"]
    by_day = {}
    for scheduled_utc, home, away in rows:
        day = league.schedule_day(scheduled_utc)
        entry = by_day.setdefault(day, [0, 0])
        entry[0] += 1
        entry[1] += 1 if home > away else 0
    days = sorted(by_day)
    if not days:
        return {"n": 0}
    cutoff, holdout_from = split_days([(day, 0.0, 0) for day in days])
    train_days = days[:cutoff]
    train_n = sum(by_day[d][0] for d in train_days)
    train_w = sum(by_day[d][1] for d in train_days)
    all_n = sum(v[0] for v in by_day.values())
    all_w = sum(v[1] for v in by_day.values())
    return {
        "n": all_n,
        "home_win_share_all": round(all_w / all_n, 6) if all_n else None,
        "holdout_from_day": holdout_from,
        "train_n": train_n,
        "train_home_win_share": round(train_w / train_n, 6) if train_n else None,
    }


def cf_population(path: Path, draws: int, seed: int) -> dict:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    paired = [(r["game_id"], r["p_base"], r["p_variant"], r["y"]) for r in rows]
    ids = sorted({r["game_id"] for r in rows})
    ids_hash = hashlib.sha256("\n".join(ids).encode()).hexdigest()
    _cut, holdout_from = split_days([(r["day"], r["p_base"], r["y"]) for r in rows])
    holdout_rows = [r for r in rows if r["day"] >= holdout_from]
    full = paired_bootstrap(paired, draws=draws, seed=seed)
    hold = paired_bootstrap(
        [(r["game_id"], r["p_base"], r["p_variant"], r["y"]) for r in holdout_rows],
        draws=draws, seed=seed,
    )
    return {
        "rows": len(rows),
        "unique_fixtures": len(ids),
        "fixture_key_hash": ids_hash,
        "holdout_from_day": holdout_from,
        "holdout_rows": len(holdout_rows),
        "d_brier": full["d_brier"],
        "d_brier_ci": [full["d_brier_ci_low"], full["d_brier_ci_high"]],
        "disc_delta": full["delta"],
        "disc_ci": [full["ci_low"], full["ci_high"]],
        "se_bootstrap": full["se_bootstrap"],
        "mde80": full["mde80"],
        "holdout_d_brier": hold["d_brier"],
        "holdout_d_brier_ci": [hold["d_brier_ci_low"], hold["d_brier_ci_high"]],
    }


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="localdata/bullion.db")
    ap.add_argument("--out", default="localdata/_backfill/repro_pack_round2.json")
    ap.add_argument("--draws", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=20261214)
    ap.add_argument("--json", action="store_true", help="print the pack JSON to stdout")
    args = ap.parse_args(argv)
    db = Path(args.db)

    counts = db_counts(db)
    wf = run_json("walk_forward_ml_audit.py", "--db", str(db), "--league", "all", "--json")
    ot = run_json("nhl_ot_audit.py", "--db", str(db), "--league", "nhl", "--json")
    ot_train = ot_train_home_win_share(db)

    counterfactuals = {}
    for name, description in CF_FILES.items():
        path = Path("localdata/_backfill") / f"{name}.jsonl"
        if path.exists():
            counterfactuals[name] = {"description": description,
                                     **cf_population(path, args.draws, args.seed)}
        else:
            counterfactuals[name] = {"description": description, "missing": True}

    pack = {
        "schema_version": "bullion.repro_pack_round2",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "warehouse": {
            "path": str(db),
            "sha256": sha256_file(db),
            "note": "gitignored; the hash ties every number in the round-2 report to this file",
        },
        "round1_reference": ROUND1,
        "counts": counts,
        "walk_forward_ml_audit": wf,
        "nhl_ot_audit": ot,
        "ot_train_home_win_share": ot_train,
        "counterfactual_populations": counterfactuals,
        "commands": [
            "python3 scripts/round2_repro_pack.py --db localdata/bullion.db "
            "--out localdata/_backfill/repro_pack_round2.json",
            "python3 scripts/walk_forward_ml_audit.py --db localdata/bullion.db --league all --json",
            "python3 scripts/nhl_ot_audit.py --db localdata/bullion.db --league nhl --json",
        ],
        "seeds": {"bootstrap_draws": args.draws, "bootstrap_seed": args.seed},
    }
    out = Path(args.out)
    out.write_text(json.dumps(pack, indent=1, sort_keys=True) + "\n")
    size = out.stat().st_size
    print(f"pack: {out} ({size} bytes)")
    assert size < 100 * 1024, f"pack exceeds the 100 KB budget: {size}"

    # Drift block for report §3.
    print("\n== drift table ==")
    for lane, r1 in ROUND1["finals"].items():
        mine = counts["lanes"].get(lane, {}).get("finals", 0)
        flag = "" if mine == r1 else "  <-- DRIFT"
        print(f"finals {lane:8s} r1={r1:6d} now={mine:6d} delta={mine - r1:+d}{flag}")
    ot_share = None
    for key in ("ot_share_pct", "ot_share", "ot_decided_share_pct"):
        if isinstance(ot, dict) and key in ot:
            ot_share = ot[key]
            break
    print(f"nhl OT share   r1={ROUND1['ot_share_pct']}%  now={ot_share}  (audit keys: "
          f"{sorted(ot)[:12] if isinstance(ot, dict) else type(ot).__name__})")
    print(f"OT home share (train) r1={ROUND1['ot_home_win_share_train']} "
          f"now={ot_train.get('train_home_win_share')} n={ot_train.get('train_n')}")
    print(f"seeded ML rows r1={ROUND1['seeded_ml_rows']} now={counts['seeded_ml_rows_total']} "
          f"delta={counts['seeded_ml_rows_total'] - ROUND1['seeded_ml_rows']:+d}")
    if args.json:
        print(json.dumps(pack, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
