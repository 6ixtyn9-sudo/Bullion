#!/usr/bin/env python3
"""Closing-line value on the picks we already froze — read-only.

The prices are already in the warehouse: every lane run records a snapshot per
fixture per tick (``runner.py`` -> ``Store.record_quotes``), timestamped and
``pre_match``-flagged. This script only joins them to the settled receipts and
prints what it found, including what it could not find and why.

It never touches a receipt and never writes to the warehouse; it opens read-only
and exits 0 on an empty store. "No cover yet" is the expected answer on the
first run, and it is a different answer from "the join is broken" only because
the counters are printed beside the medians.

It does leave evidence on the tree: one JSON per SAST day under
``localdata/_backfill/clv_<day>.json``, carrying the per-leg rows behind the
table. Printing to a CI log is not evidence anyone can check later — the log
expires and, in some networks, cannot be fetched at all — and this repository's
rule is that a number you cannot hand over the data and the script for is a
number you cannot claim. The file is written by the ordinary
"Commit localdata artifacts" step that already runs after it; no workflow change
is involved. ``--no-out`` suppresses it for a local look.

Definitions live in ``bullion.clv`` (frozen / open / close / clv / late).

Examples
--------
    python3 scripts/clv_report.py                      # US + soccer, summary
    python3 scripts/clv_report.py --lanes nba --detail  # per-leg rows on stdout
    python3 scripts/clv_report.py --json --no-out       # machine-readable, no file
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from bullion.clv import analyse  # noqa: E402
from bullion.models import now_utc, sast_day  # noqa: E402
from bullion.store import Store  # noqa: E402

US_LANES = ("nba", "nfl", "nhl", "ncaa_m", "ncaa_w", "cfb")
SOCCER_LANES = ("eng.1", "esp.1", "fra.1", "ger.1", "ita.1", "uefa.champions")


def _print_summary(report: dict) -> None:
    print(
        f"legs {report['legs_total']}  games queried {report['games_queried']}  "
        f"gate n={report['gate_n']}"
    )
    head = (
        f"{'lane':<16}{'legs':>5}{'close':>7}{'open':>6}"
        f"{'med clv':>10}{'beat':>6}{'med late':>10}"
        f"{'snaps':>7}{'mins<tip':>10}{'book':>6}"
    )
    print(head)
    print("-" * len(head))
    for lane, row in report["lanes"].items():
        print(
            f"{lane:<16}{row['legs']:>5}{row['with_close']:>7}{row['with_open']:>6}"
            f"{_fmt(row['median_clv']):>10}{row['beat_close']:>6}"
            f"{_fmt(row['median_late']):>10}"
            f"{_fmt(row['median_snapshots'], 1):>7}"
            f"{_fmt(row['median_close_minutes_before_tip'], 0):>10}"
            f"{row['book_matched']:>6}"
        )
    print()
    # The zeros, itemised. This block is the point of the script.
    for lane, row in report["lanes"].items():
        missing = {
            key: row[key]
            for key in ("no_frozen", "no_game", "no_market", "no_line", "no_close_price")
            if row.get(key)
        }
        if missing:
            print(f"{lane}: unavailable legs {missing}  gate_met={row['gate_met']}")
        elif not row["gate_met"]:
            print(
                f"{lane}: every leg has a close, but {row['with_close']} < "
                f"{row['gate_n']} — gate not met"
            )


def _fmt(value, digits: int = 4) -> str:
    if value is None:
        return "-"
    return f"{value:.{digits}f}"


def freeze_times(localdata) -> dict:
    """(game, market, selection) -> the instant the price was frozen.

    The receipts carry it as ``price_evidence.observed_utc``; the CLV evidence
    file did not until this change. Joining the two is what makes the
    measurable-population sigma reproducible rather than asserted, and the join
    is only needed for rows captured before ``frozen_utc`` was carried.
    """
    import glob

    out: dict = {}
    for path in sorted(glob.glob(str(Path(localdata) / "*" / "auto_tickets_*.json"))):
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        legs = []
        for single in payload.get("singles") or []:
            legs += single.get("legs") or []
        legs += payload.get("candidate_pool") or []
        for leg in legs:
            evidence = leg.get("price_evidence") or {}
            key = (str(leg.get("game_id")), leg.get("market"), leg.get("selection"))
            if evidence.get("observed_utc") and key not in out:
                out[key] = evidence["observed_utc"]
    return out


def is_observable(leg: dict, freeze: dict | None) -> bool | None:
    """True when the newest recorded quote is later than the freeze row.

    Rows that already carry ``observable`` (the field ``LegCLV.to_dict`` writes)
    are taken as they stand; the receipts join is only needed for evidence files
    captured before ``frozen_utc`` was carried. ``None`` means the leg cannot be
    classified, not that it failed to move.
    """
    if leg.get("observable") is not None:
        return leg["observable"]
    if not freeze or leg.get("close_utc") is None:
        return None
    key = (str(leg.get("game_id")), leg.get("market"), leg.get("selection"))
    frozen = freeze.get(key)
    if frozen is None:
        return None
    return str(leg["close_utc"]) > str(frozen)


def _print_recorded_by_lane(legs: list, freeze: dict, gate_n) -> None:
    """The gate counts recorded observations per lane, not settled legs.

    Without this block the gate figure (ncaa_w 12 against a threshold of 30 on
    the 2026-12-17 capture) is asserted in prose while the command the prose
    names prints no such row -- the exact gap the capacity note fell into. The
    threshold comes from the evidence file's own ``gate_n``, so the gate
    comparison is recomputable from the same command that prints the sigmas.
    """
    counts: dict[str, list[int]] = {}
    for leg in legs:
        lane = str(leg.get("league") or "?")
        slot = counts.setdefault(lane, [0, 0])
        slot[0] += 1
        if is_observable(leg, freeze) is True:
            slot[1] += 1
    print("recorded close after the freeze, by lane -- what the lane gate counts:")
    for lane, (total, recorded) in sorted(counts.items()):
        print(f"    {lane:<16}{recorded:>5} of {total:<4}")
    if gate_n is not None:
        best_lane, best = max(counts.items(), key=lambda item: item[1][1])
        print(
            f"    gate needs {gate_n} recorded per lane; best lane today: "
            f"{best_lane} {best[1]}"
        )


def population_rows(legs: list, freeze: dict | None = None) -> list:
    """sigma over each population a reader might mean, with its n.

    The protocol's sigma row says "from the accruing series" without naming a
    population, and the two readings differ by a factor of two. Printing all of
    them side by side, each with its own n, is the only way that argument ends:
    not a verdict in prose, three numbers a reader can recompute.

    ``observable`` is None for rows captured before the freeze timestamp was
    carried, and those legs cannot be sorted -- so the population that needs it
    reports UNMEASURED rather than silently folding them in.
    """
    import statistics as st

    def sigma(xs):
        return f"{st.stdev(xs):.6f}" if len(xs) > 1 else "n/a"

    def mean(xs):
        return f"{st.fmean(xs):+.6f}" if xs else "n/a"

    allc = [leg["clv"] for leg in legs if leg.get("clv") is not None]
    movers = [x for x in allc if abs(x) > 1e-9]
    flags = [is_observable(leg, freeze) for leg in legs]
    knowable = any(f is not None for f in flags)
    observed = [leg["clv"] for leg, f in zip(legs, flags)
                if f is True and leg.get("clv") is not None]
    unobserved = [leg["clv"] for leg, f in zip(legs, flags)
                  if f is False and leg.get("clv") is not None]

    rows = [
        ("all entries as stored", allc),
        ("movers only", movers),
    ]
    if knowable:
        rows += [("observable (quote after freeze)", observed),
                 ("not observable (close is the freeze row)", unobserved)]

    out = []
    for label, xs in rows:
        row = {"population": label, "n": len(xs), "sigma": sigma(xs), "mean": mean(xs)}
        if len(xs) > 1 and max(xs) - min(xs) == 0:
            row["why"] = ("every leg is exactly the same value: these are structural "
                          "zeros, not a quiet market")
        out.append(row)
    if not knowable:
        out.append({"population": "observable (quote after freeze)", "n": 0,
                    "sigma": "UNMEASURED", "mean": "UNMEASURED",
                    "why": "no frozen_utc in these rows; captured before it was carried"})
    return out


def print_populations(path, localdata=None) -> int:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    legs = payload.get("legs") or []
    freeze = freeze_times(localdata) if localdata else None
    print(f"evidence: {path}  ({len(legs)} legs, captured {payload.get('captured_utc')})")
    print()
    head = f"{'population':<44}{'n':>5}{'sigma':>12}{'mean':>12}"
    print(head)
    print("-" * len(head))
    for row in population_rows(legs, freeze):
        print(f"{row['population']:<44}{row['n']:>5}{row['sigma']:>12}{row['mean']:>12}")
        if row.get("why"):
            print(f"    {row['why']}")
    print()
    if freeze:
        _print_recorded_by_lane(legs, freeze, payload.get("gate_n"))
        print()
    print("sigma is the sample stdev (ddof=1) -- what statistics.stdev returns and")
    print("what the t(G-1) criticals assume. ddof=0, numpy's default, is 0.9 % smaller")
    print("at n=58; a reader who recomputes without the command lands there instead.")
    print()
    print("Refusing to prefer one of these. The protocol names no population for")
    print("sigma, and a number chosen after seeing it is not a pre-registration.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(REPO / "localdata" / "bullion.db"))
    ap.add_argument("--localdata", default=str(REPO / "localdata"))
    ap.add_argument(
        "--lanes",
        default=",".join(US_LANES + SOCCER_LANES),
        help="Comma list. Default: every lane with receipts.",
    )
    ap.add_argument("--json", action="store_true", help="Machine-readable output.")
    ap.add_argument(
        "--receipts",
        default="",
        help="Where to look for the freeze instant when the evidence file lacks it.",
    )
    ap.add_argument(
        "--populations",
        default="",
        help="Read a committed clv_<day>.json and print sigma per population. No warehouse.",
    )
    ap.add_argument("--detail", action="store_true", help="Include per-leg rows on stdout.")
    ap.add_argument(
        "--out",
        default="",
        help="Evidence file. Default: localdata/_backfill/clv_<SAST day>.json",
    )
    ap.add_argument(
        "--no-out",
        action="store_true",
        help="Print only; leave nothing on the tree (a local look).",
    )
    args = ap.parse_args(argv)

    if args.populations:
        return print_populations(args.populations, args.receipts or args.localdata)

    db_path = Path(args.db)
    if not db_path.exists():
        # Not an error: a cold checkout has no warehouse, and the honest answer
        # is "nothing to read", not a traceback.
        payload = {
            "warehouse": str(db_path),
            "exists": False,
            "legs_total": 0,
            "lanes": {},
            "note": "no warehouse: nothing captured to read yet",
        }
        print(json.dumps(payload, indent=1) if args.json else payload["note"])
        return 0

    store = Store(db_path)
    try:
        # One pass, always with the per-leg rows: the table is a summary of the
        # evidence, so the evidence has to be built before the summary is shown.
        report = analyse(store, Path(args.localdata), args.lanes.split(","), detail=True)
    finally:
        store.close()

    if not args.no_out:
        out_path = Path(args.out) if args.out else (
            Path(args.localdata) / "_backfill" / f"clv_{sast_day(now_utc())}.json"
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "captured_utc": now_utc(),
            "warehouse": str(db_path),
            **report,
        }
        out_path.write_text(json.dumps(payload, indent=1, sort_keys=False) + "\n")
        print(f"evidence: {out_path}")

    shown = report if args.detail else {k: v for k, v in report.items() if k != "legs"}
    if args.json:
        print(json.dumps(shown, indent=1, sort_keys=False))
    else:
        _print_summary(shown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
