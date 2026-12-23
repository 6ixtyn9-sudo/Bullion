#!/usr/bin/env python3
"""Replay frozen decision pools: parity, variants, sizing, paired A/B — thorough.

Thorough mode mirrors Ma_Golide Satellites forecasting/replay + scripts/replay_harness.py:
  inventory, parity, single-variant replay, paired A/B bootstrap, kelly/daily-pct
  deployment sweep, slot + odds-band breakdowns.

Examples
--------
    python3 scripts/replay_harness.py --parity
    python3 scripts/replay_harness.py --mode cross-league --legs 2 --limit 3
    python3 scripts/replay_harness.py --stake-mode daily_pct --daily-pct 0.25
    python3 scripts/replay_harness.py --bank-check
    python3 scripts/replay_harness.py --lane-sweep [--lane nba,nfl]
    python3 scripts/replay_harness.py --stake-mode per_acca_pct --stake-frac 0.25
    python3 scripts/replay_harness.py --variant "stake_mode=daily_pct,stake_frac=0.25"
    python3 scripts/replay_harness.py --variant legs=3 --against legs=2 --ab
    python3 scripts/replay_harness.py --variant "stake_mode=kelly,kelly_frac=0.25,stake_frac=0.25" --kelly-sweep
    python3 scripts/replay_harness.py --variant "markets=moneyline,leagues=nba" --slots-breakdown

Zero settled days prints zeros and a low-sample flag — never a flat curve that
looks like a result.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.replay import (  # noqa: E402
    ReplaySpec,
    VALID_RANKING_METRICS,
    card_freeze_sweep,
    lane_score_census,
    market_capability_audit,
    card_league_split,
    card_opportunity_cost,
    card_permutation_report,
    card_ranking_sweep,
    card_rejection_ledger,
    card_report,
    check_parity,
    dial_census,
    compare_variants,
    kelly_sweep,
    bank_check,
    closing_report,
    lane_barbell_report,
    lane_knob_sweep,
    load_evidence,
    merge_days,
    replay,
    ev_floor_report,
    replay_autobet,
)

from bullion.models import SOCCER_LEAGUES  # noqa: E402

VALID_KEYS = {
    "legs",
    "min_legs",
    "max_legs",
    "limit",
    "min_leg_odds",
    "max_leg_odds",
    "min_leg_prob",
    "price_weight",
    "min_odds",
    "max_odds",
    "ranking_metric",
    "max_claimed_edge",
    "min_claimed_edge",
    "edge_flag_threshold",
    "forbid_alt_line_reuse",
    "forbid_opposing",
    "allow_provisional",
    "admit_trailing_book",
    "allow_single_fallback",
    "include_derived",
    "stake_mode",
    "stake_frac",
    "daily_pct",
    "kelly_frac",
    "kelly_fraction",
    "weights",
    "skim",
    "slots",
    "fund_refused",
    "sibling_cover",
    "markets",
    "exclude_markets",
    "leagues",
}

ALIASES = {
    "min_odds": "min_combined_odds",
    "max_odds": "max_combined_odds",
}

BOOL_FIELDS = {"forbid_alt_line_reuse", "forbid_opposing", "allow_provisional", "admit_trailing_book", "allow_single_fallback", "include_derived", "fund_refused", "sibling_cover"}
INT_FIELDS = {"legs", "min_legs", "max_legs", "limit", "slots"}


#: Two names for one number. The spec resolves the second name over the first, so
#: a variant naming only ``stake_frac`` ran at the base's ``daily_pct``: every
#: "4 %" typed that way was measured at 25 %.
PAIRED_KEYS = (("stake_frac", "daily_pct"), ("kelly_frac", "kelly_fraction"))


def _parse_bool(raw: str) -> bool:
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise SystemExit(f"expected a boolean (true/false), got {raw!r}")


def parse_variant(raw: Optional[str], base: ReplaySpec) -> ReplaySpec:
    if not raw:
        return base
    overrides: Dict[str, Any] = {}
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise SystemExit(f"variant entry must be key=value (got {chunk!r})")
        key, value = (part.strip() for part in chunk.split("=", 1))
        if key not in VALID_KEYS:
            raise SystemExit(f"unknown variant key {key!r}; known: {sorted(VALID_KEYS)}")
        field = ALIASES.get(key, key)
        if field in {"stake_mode", "ranking_metric"}:
            overrides[field] = value.lower() if field == "stake_mode" else value
        elif field in BOOL_FIELDS:
            overrides[field] = _parse_bool(value)
        elif field in INT_FIELDS:
            overrides[field] = int(value)
        elif field in {"weights"}:
            parts = [float(x) for x in value.split(":") if x.strip()]
            if not parts or any(x <= 0 for x in parts):
                raise SystemExit(f"weights must be positive colon-separated numbers: {value!r}")
            overrides[field] = tuple(parts)
        elif field in {"markets", "exclude_markets", "leagues"}:
            # colon or pipe separated, ! prefix for exclude in markets syntax compat
            if field == "markets" and "|" in value:
                inc, exc = [], []
                for item in value.split("|"):
                    item = item.strip().lower()
                    if not item:
                        continue
                    if item.startswith("!"):
                        exc.append(item[1:])
                    else:
                        inc.append(item)
                overrides["markets"] = tuple(inc)
                if exc:
                    overrides["exclude_markets"] = tuple(exc)
            else:
                # leagues or simple markets comma? but variant uses comma as separator, so markets uses | or :
                sep = ":" if ":" in value else "|"
                items = tuple(item.strip().lower() for item in value.split(sep) if item.strip())
                overrides[field] = items
        else:
            # float fields
            overrides[field] = float(value)
    metric = overrides.get("ranking_metric")
    if metric is not None and metric not in VALID_RANKING_METRICS:
        raise SystemExit(
            f"unknown ranking_metric {metric!r}; known: {sorted(VALID_RANKING_METRICS)}"
        )
    if overrides.get("allow_provisional") is True:
        raise SystemExit("allow_provisional=true cannot be replayed: a receipt's refused legs stay refused")
    for first, second in PAIRED_KEYS:
        given = {overrides[key] for key in (first, second) if key in overrides}
        if len(given) > 1:
            raise SystemExit(f"{first} and {second} are the same setting; got {sorted(given)}")
        if given:
            overrides[first] = overrides[second] = given.pop()
    return ReplaySpec(**{**base.__dict__, **overrides})


def _fmt_pct(v: Optional[float]) -> str:
    return "--" if v is None else f"{v*100:+.1f}%"

def _fmt_rate(v: Optional[float]) -> str:
    return "--" if v is None else f"{v*100:.1f}%"


def _print_inventory(days, *, since: Optional[str], lanes: List[str]) -> None:
    by_lane: Dict[str, Counter] = {}
    for d in days:
        c = by_lane.setdefault(d.lane, Counter())
        c["receipts"] += 1
        if d.has_pool:
            c["with_pool"] += 1
        else:
            c["legacy_no_pool"] += 1
        if d.outcomes_by_fid:
            c["with_outcomes"] += 1
    scope = f"since {since}" if since else "all dates"
    lane_scope = ",".join(lanes) if lanes else "all lanes"
    print(f"REPLAY INVENTORY ({scope}, {lane_scope}) — {len(days)} receipt-days across {len(by_lane)} active lane(s)")
    if not by_lane:
        print("  (no immutable auto_tickets_*_decision.json receipts found)")
        return
    for lane in sorted(by_lane):
        c = by_lane[lane]
        print(f"  {lane:18s} receipts={c['receipts']:3d} pool={c['with_pool']:3d} legacy_no_pool={c['legacy_no_pool']:3d} with_outcomes={c['with_outcomes']:3d}")


#: Where the probe leaves the capture of what each book actually quotes. The menu
#: is a fact about the payload, so it is read from the payload and nowhere else.
PROBE_LATEST = Path("localdata") / "_probes" / "espn_probe_latest.json"


def _probe_boards(node: Any) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """(core-odds record, market surface) pairs, wherever the probe nested them."""
    found: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    if isinstance(node, dict):
        surface = node.get("surface")
        if isinstance(surface, dict) and surface.get("mode") == "market_surface":
            found.append((node, surface))
        for value in node.values():
            found.extend(_probe_boards(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_probe_boards(value))
    return found


def _board_pages(node: Dict[str, Any]) -> Tuple[int, int]:
    """(pages fetched, pages the board offered) for the deepest prop board on a record."""
    read = total = 0
    for entry in node.get("prop_board") or []:
        if not isinstance(entry, dict):
            continue
        read = max(read, int(entry.get("pages_fetched") or 0))
        total = max(total, int(entry.get("pages_total") or 0))
    return read, total


def menu_report(probe_path: Path) -> Dict[str, Any]:
    """Per lane: how much of its book was read, and how much of that can be named.

    Four counts per lane, in the order the shortcoming bites: how many pages of
    the book were read, how many market names the book printed, how many of those
    the classifier could place, and how many are payable under ``MARKET_GATES``.
    A lane can fail at any of the four, and naming which one it is turns
    "Bullion needs more markets" into a list of work.
    """
    from bullion.espn import classify_market_family

    probe_path = Path(probe_path)
    if not probe_path.exists():
        return {"captured": None, "lanes": [], "families": {}, "unmapped": {}}
    probe = json.loads(probe_path.read_text(encoding="utf-8"))
    lanes: List[Dict[str, Any]] = []
    families: Dict[str, Dict[str, Any]] = {}
    unmapped: Dict[str, Dict[str, int]] = {}
    for lane, body in sorted((probe.get("leagues") or {}).items()):
        boards = _probe_boards(body)
        quoted: Dict[str, int] = {}
        named: Dict[str, int] = {}
        read = total = short = 0
        for node, surface in boards:
            for family in surface.get("families") or []:
                name = str(family.get("family") or "unclassified")
                quoted[name] = quoted.get(name, 0) + 1
                row = families.setdefault(
                    name, {"lanes": set(), "gate": family.get("gate") or {}, "labels": set()}
                )
                row["lanes"].add(lane)
                row["labels"].update(family.get("labels") or [])
            for entry in node.get("prop_board") or []:
                if isinstance(entry, dict):
                    named.update(entry.get("types") or {})
        lane_read, lane_total = _board_pages(body[0] if isinstance(body, list) and body else body)
        # A lane's boards differ; report the deepest read against the longest book.
        for node, _surface in boards:
            got, offered = _board_pages(node)
            read = max(read, got)
            total = max(total, offered)
            if offered > got:
                short += 1
        for name in named:
            if classify_market_family(name) == "unclassified":
                unmapped.setdefault(lane, {})[name] = named[name]
        lanes.append(
            {
                "lane": lane,
                "boards": len(boards),
                "pages": [read, total],
                "named": named,
                "families": quoted,
                "short": short,
            }
        )
    return {
        "captured": probe.get("captured_utc"),
        "lanes": lanes,
        "families": {
            name: {"lanes": sorted(row["lanes"]), "gate": row["gate"], "labels": sorted(row["labels"])}
            for name, row in sorted(families.items())
        },
        "unmapped": unmapped,
    }


def _print_menu(report: Dict[str, Any]) -> None:
    print(f"\n[MENU] the book's menu per lane · probe {report['captured'] or 'none'}")
    print("  read → named → classified → payable: a lane can fail at any of the four")
    print(
        f"  {'lane':<14}{'boards':>7}{'pages':>9}{'named':>7}{'families':>10}"
        f"{'unmapped':>10}{'payable':>9}"
    )
    for row in report["lanes"]:
        quoted, named = row["families"], row["named"]
        payable = sum(
            1
            for name in quoted
            if all((report["families"][name]["gate"] or {}).get(k) for k in ("parsed", "graded", "priced"))
        )
        unmapped = len(report["unmapped"].get(row["lane"], {}))
        pages = f"{row['pages'][0]}/{row['pages'][1]}" if row["pages"][1] else "-"
        print(
            f"  {row['lane']:<14}{row['boards']:>7}{pages:>9}{len(named):>7}{len(quoted):>10}"
            f"{unmapped:>10}{payable:>9}"
        )
    if report["unmapped"]:
        print("\n[UNMAPPED] market names the classifier cannot place — the first shortcoming")
        for lane, names in sorted(report["unmapped"].items()):
            shown = ", ".join(f"{name}({count})" for name, count in sorted(names.items())[:6])
            more = f" +{len(names) - 6} more" if len(names) > 6 else ""
            print(f"  {lane:<10} {shown}{more}")
    print("\n[FAMILIES] quoted on any lane, against the gate that blocks it")
    print(f"  {'family':<22}{'lanes':>6}{'parsed':>8}{'graded':>8}{'priced':>8}  example label")
    for name, row in report["families"].items():
        gate = row["gate"] or {}
        flags = ["yes" if gate.get(k) else "no" for k in ("parsed", "graded", "priced")]
        labels = ", ".join(row["labels"][:2])
        print(
            f"  {name:<22}{len(row['lanes']):>6}{flags[0]:>8}{flags[1]:>8}{flags[2]:>8}  {labels}"
        )
    ready = [
        name
        for name, row in report["families"].items()
        if all((row["gate"] or {}).get(k) for k in ("parsed", "graded", "priced"))
    ]
    print(
        f"  {len(ready)} of {len(report['families'])} quoted families are payable today "
        f"({', '.join(sorted(ready)) or 'none'})"
    )


def _print_slots_and_bands(res: Dict[str, Any]) -> None:
    if res.get("settled_days", 0) == 0:
        return
    slots = res.get("slots") or {}
    bands = res.get("odds_bands") or {}
    if slots:
        print("\n  BY RANK SLOT (flat 1u):")
        for idx in sorted(slots):
            s = slots[idx]
            dec = s["wins"] + s["losses"]
            roi = s["profit"] / s["staked"] if s["staked"] else None
            hit = s["wins"] / dec if dec else None
            print(f"    Slot #{idx:<2d} {s['wins']:3d}W-{s['losses']:3d}L-{s['pushes']:2d}P ({_fmt_rate(hit):>6s}) flat={s['profit']:+7.2f}u ({_fmt_pct(roi):>7s})")
    if bands:
        print("\n  BY COMBINED ODDS BAND (flat 1u):")
        for label, b in bands.items():
            if b["staked"] == 0:
                continue
            dec = b["wins"] + b["losses"]
            roi = b["profit"] / b["staked"] if b["staked"] else None
            hit = b["wins"] / dec if dec else None
            print(f"    {label:8s} {b['wins']:3d}W-{b['losses']:3d}L-{b['pushes']:2d}P ({_fmt_rate(hit):>6s}) flat={b['profit']:+7.2f}u ({_fmt_pct(roi):>7s})")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument(
        "--lane",
        "--lanes",
        dest="lane",
        default=None,
        help="comma list of lanes to include (e.g. 'nba,ncaa_m,ncaa_w,wnba')",
    )
    parser.add_argument("--since", default=None)
    parser.add_argument("--until", default=None)
    parser.add_argument("--mode", choices=["per-league", "cross-league"], default="per-league")
    parser.add_argument(
        "--parity",
        action="store_true",
        help="rebuild receipts and diff; exits 1 on any mismatch (0 when there is no receipt to check)",
    )
    parser.add_argument(
        "--dial",
        action="store_true",
        help="grade the sizing dial on every leg it saw: refused vs staked, hit rate against break-even",
    )
    parser.add_argument("--legs", type=int, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--min-leg-odds", type=float, default=None)
    parser.add_argument("--max-leg-odds", type=float, default=None)
    parser.add_argument("--price-weight", type=float, default=None)
    parser.add_argument("--stake-mode", choices=["flat", "daily_pct", "per_acca_pct", "kelly", "skim"], default="flat")
    parser.add_argument("--daily-pct", type=float, default=None, help="alias for --stake-frac (default 0.25)")
    parser.add_argument("--stake-frac", type=float, default=None, help="stake fraction of bank (0.25 equals 25 pct)")
    parser.add_argument("--kelly", type=float, default=0.25, help="kelly fraction")
    parser.add_argument("--weights", default=None, help="colon-separated weights e.g. 3:2:1 for daily_pct split")
    parser.add_argument("--skim", type=float, default=0.0, help="profit skim to vault (0.1 equals 10 pct of daily profit)")
    parser.add_argument("--slots", type=int, default=None, help="equal shares the day is cut into for daily_pct (default: the card's own limit, as live); an unclaimed share is not bet")
    parser.add_argument("--variant", default=None, help="A: key=value,key=value (comma sep)")
    parser.add_argument("--against", default=None, help="B for --ab")
    parser.add_argument("--ab", action="store_true", help="paired A/B bootstrap (needs --variant and --against)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--slots-breakdown", action="store_true", help="print rank-slot and odds-band breakdown")
    parser.add_argument("--kelly-sweep", action="store_true", help="sweep daily_pct deployment fractions")
    parser.add_argument("--bootstraps", type=int, default=2000, help="bootstrap resamples for --ab")
    parser.add_argument("--markets", default=None, help="comma or pipe separated markets filter")
    parser.add_argument("--leagues", default=None, help="comma or pipe separated leagues filter")
    parser.add_argument("--autobet", action="store_true", help="replay Bullion Autobet (cross-league 4-freeze 25%% daily_pct) instead of per-lane")
    parser.add_argument("--autobet-card", choices=["edge", "model", "banker", "all"], default="all", help="autobet card to report")
    parser.add_argument("--card", action="store_true", help="measure the Bullion card with the lane metrics and rank it against the lanes")
    parser.add_argument("--split", metavar="soccer|league,...", help="split the Bullion card by whether a bet-day carried these leagues (soccer = the six football lanes)")
    parser.add_argument("--capability", action="store_true", help="per lane: markets priced, markets admitted, markets that can actually be bet")
    parser.add_argument("--menu", action="store_true", help="what each lane's book quotes, read from the probe capture, against the gate blocking it")
    parser.add_argument("--surface", action="store_true", help="every market family the provider is known to quote, with the gate blocking it (static contract, no network)")
    parser.add_argument("--scores", action="store_true", help="final scores and both-teams-to-score rates per soccer lane, read from the graded cards")
    parser.add_argument("--freezes", metavar="H,H", help="measure an optional extra freeze slot (hours UTC, e.g. 16.5,17) against the six-freeze day")
    parser.add_argument("--permutations", type=int, metavar="N", help="every ordering, on every pool the card could be given (including the refused legs), with N seeded permutations per pool")
    parser.add_argument("--barbell", action="store_true", help="every lane under its own ranking and under a barbell (widest admissible price span per ticket), with the banks each would hold")
    parser.add_argument("--sweep", action="store_true", help="is the card's book a result or an artefact of how it was built: named orderings, seeded permutations, and a floor/ceiling ladder")
    parser.add_argument("--sweep-permutations", type=int, default=40, help="seeded permutations of the leg list to sample (default 40)")
    parser.add_argument("--bank-check", action="store_true", help="are the harness's lane stakes and banks the real ones? grades every receipt's own stakes against the published ledger; exits 1 if not")
    parser.add_argument("--lane-sweep", action="store_true", help="per lane, what each setting would have returned per ticket, and what following the best one so far would have returned next")
    parser.add_argument("--closing", action="store_true", help="did the market move toward our picks after we took them? every priced leg, by whether it was bet, and the Bullion cards as placed")
    parser.add_argument("--top", type=int, default=3, help="settings to print per lane for --lane-sweep")
    parser.add_argument("--ev-floors", action="store_true", help="what each minimum leg EV would have done to the lanes, EDGE and MODEL, paired by day; also prices removing legs whose book out-predicts the model")
    parser.add_argument("--rejects", action="store_true", help="every leg the evidence contains, by the gate that stopped it, plus a replay with each rejected stratum admitted")
    parser.add_argument("--oppcost", action="store_true", help="what the Bullion card's own rules cost it: one rule relaxed at a time, capacity used, legs passed")
    args = parser.parse_args(argv)
    if None not in (args.stake_frac, args.daily_pct) and args.stake_frac != args.daily_pct:
        parser.error("--stake-frac and --daily-pct are the same setting; give one")
    # The card is composed across lanes from the whole vault, so these cannot reach
    # it. They used to be accepted and ignored, which printed the full record under
    # a header that said otherwise.
    whole_card = [
        flag
        for flag, on in (
            ("--autobet", args.autobet), ("--card", args.card), ("--oppcost", args.oppcost),
            ("--split", args.split), ("--rejects", args.rejects), ("--sweep", args.sweep),
            ("--freezes", args.freezes), ("--permutations", args.permutations is not None),
            ("--ev-floors", args.ev_floors),
        )
        if on
    ]
    filters = [flag for flag, on in (("--lane", args.lane), ("--since", args.since), ("--until", args.until)) if on]
    if whole_card and filters:
        parser.error(f"{', '.join(whole_card)} always reads the whole vault; {', '.join(filters)} would be ignored")

    localdata = Path(args.localdata)
    if not localdata.is_absolute():
        localdata = ROOT / localdata
    lanes = [item.strip() for item in (args.lane or "").split(",") if item.strip()]
    # also support leagues filter via variant; lanes filter is directory name
    days = load_evidence(localdata, lanes=lanes, since=args.since, until=args.until)
    if args.mode == "cross-league":
        days = merge_days(days)

    # Build base spec from CLI flat args
    weights_tuple = tuple(float(x) for x in args.weights.split(":") if x.strip()) if args.weights else ()
    stake_frac_cli = next((v for v in (args.stake_frac, args.daily_pct) if v is not None), 0.25)
    base = ReplaySpec(
        legs=args.legs,
        limit=args.limit,
        min_leg_odds=args.min_leg_odds,
        max_leg_odds=args.max_leg_odds,
        price_weight=args.price_weight,
        stake_mode=args.stake_mode,
        stake_frac=stake_frac_cli,
        daily_pct=stake_frac_cli,
        kelly_frac=args.kelly,
        kelly_fraction=args.kelly,
        weights=weights_tuple,
        skim=args.skim,
        slots=args.slots,
        markets=tuple(s.strip().lower() for s in args.markets.split(",") if s.strip()) if args.markets else (),
        leagues=tuple(s.strip().lower() for s in args.leagues.split(",") if s.strip()) if args.leagues else (),
    )

    # In non-JSON mode, print inventory header (thorough)
    if not args.json:
        _print_inventory(days, since=args.since, lanes=lanes)

    # --- Autobet 25% path (uses existing walk_forward + daily_pct banks) ---
    if args.autobet:
        # reuse stake_frac from CLI (daily_pct alias) and starting bank
        autobet_res = replay_autobet(localdata, starting_bank=100.0, stake_frac=stake_frac_cli)
        report: Dict[str, Any] = {
            "schema_version": "bullion.replay_report",
            "mode": "autobet",
            "lanes": "autobet",
            "days_with_pool": autobet_res["days_considered"],
            "no_bet_days": autobet_res["no_ticket_days"],
        }
        report["autobet"] = autobet_res
        if args.parity:
            # parity is per-lane only; autobet has no frozen receipt to parity-check
            report["parity"] = {"checked": 0, "matched": 0, "mismatched": 0, "parity": True, "vacuous": True, "note": "autobet parity not applicable (cross-league recomposed view)"}
        if not args.json:
            print(f"\n[AUTOBET] {stake_frac_cli*100:.0f}% daily_pct · {autobet_res['days_considered']} day(s) · settled={autobet_res['settled_days']} pending={autobet_res['pending_days']} profit={autobet_res['profit_units']:+.2f}u {autobet_res['low_sample_flag']}")
            for key in (["edge", "model", "banker"] if args.autobet_card=="all" else [args.autobet_card]):
                c = autobet_res["cards"].get(key)
                if not c:
                    continue
                print(f"  {c['title']:6s} {c['tickets']:2d} tickets · {c['wins']}W-{c['losses']}L-{c['pending']}P profit={c['profit_units']:+.2f}u bank={c['final_bank']:.1f}")
            # also print current autobet card (like bullion_autobet --write preview)
            if autobet_res["record"]:
                try:
                    import importlib.util
                    spec_path = ROOT / "scripts" / "bullion_autobet.py"
                    spec = importlib.util.spec_from_file_location("bullion_autobet_harness", spec_path)
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    if args.autobet_card == "all":
                        card_text = mod.render(autobet_res["record"], mod.Rule())
                    else:
                        # filtered render handled by full render for now
                        card_text = mod.render(autobet_res["record"], mod.Rule())
                    print("\n" + card_text)
                except Exception as exc:
                    print(f"[autobet render failed: {exc}]")
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        if args.parity and report.get("parity", {}).get("mismatched"):
            return 1
        return 0

    report: Dict[str, Any] = {
        "schema_version": "bullion.replay_report",
        "mode": args.mode,
        "lanes": lanes or "all",
        "days_with_pool": len(days),
        "no_bet_days": sum(
            1 for day in days if day.receipt.get("schema_version") == "magolide.no_bet_decision"
        ),
    }
    if args.card or args.oppcost or args.split or args.rejects or args.sweep:
        # The card was the one betting surface with no harness: --parity and
        # --dial replay lane receipts, so the composed card could be quoted but
        # never checked. Measure it on the lane metric (mean log growth per
        # bet-day) and rank it, because "the card is our best lane" is a claim
        # with an n, not a slogan.
        card = card_report(localdata, stake_frac=stake_frac_cli)
        report["card"] = card
        if not args.json:
            print("\n[CARD] Bullion autobet, replayed from the frozen pools it was composed from")
            print(f"  {'card':<8}{'bet-days':>9}{'tickets':>8}{'open':>5}{'W-L':>9}{'flat':>10}{'ROI':>9}{'log g/day':>12}{'maxDD':>8}{'bank':>9}")
            for key in ("model", "banker", "all"):
                cell = (card.get("cards") or {}).get(key)
                if not cell or not cell.get("bet_days"):
                    continue
                print(
                    f"  {key.upper():<8}{cell['bet_days']:>9}{cell['tickets']:>8}{cell['pending']:>5}"
                    f"{str(cell['wins']) + '-' + str(cell['losses']):>9}"
                    f"{cell['flat_profit']:>+10.3f}{cell['flat_roi']:>+9.1%}"
                    f"{cell['mean_log_growth_per_day']:>+12.5f}{cell['max_drawdown']:>+8.1%}"
                    f"{cell['final_bank']:>9.3f}"
                )
            worst = ((card.get("cards") or {}).get("all") or {}).get("worst_drop")
            if worst:
                print(
                    f"\n[CARD] leave-one-day-out: worst drop {worst['date']} -> "
                    f"flat ROI {worst['flat_roi']:+.1%}, log g {worst['mean_log_growth_per_day']:+.5f}"
                    " (a single day that flips the sign or halves the effect is the effect"
                    " living in one day)"
                )
            print(f"[CARD] {card.get('low_sample_flag')}")
            # scoreboard: the card against every lane, same staking, same metric
            rows = []
            all_cell = (card.get("cards") or {}).get("all") or {}
            if all_cell.get("mean_log_growth_per_day") is not None:
                rows.append(("bullion-card", all_cell["bet_days"], all_cell["flat_roi"], all_cell["mean_log_growth_per_day"]))
            lane_names = sorted({day.lane for day in days})
            lane_spec = ReplaySpec(stake_mode="daily_pct", stake_frac=stake_frac_cli)
            for lane in lane_names:
                res = replay(days, replace(lane_spec, leagues=(lane,)))
                if res.get("mean_log_growth_per_day") is None:
                    continue
                rows.append((lane, res["settled_days"], res["flat_roi"], res["mean_log_growth_per_day"]))
            rows.sort(key=lambda row: -(row[3] or 0.0))
            print(f"\n[SCOREBOARD] mean log growth per bet-day, daily_pct {stake_frac_cli:.0%}, n = settled bet-days")
            print(f"  {'surface':<14}{'n':>4}{'flat ROI':>11}{'log g/day':>12}")
            for name, n, roi, growth in rows:
                roi_txt = f"{roi:+.1%}" if roi is not None else "-"
                print(f"  {name:<14}{n:>4}{roi_txt:>11}{growth:>+12.5f}")
        if args.oppcost:
            cost = card_opportunity_cost(localdata, stake_frac=stake_frac_cli)
            report["oppcost"] = cost
            if not args.json:
                print("\n[OPPCOST] what the card's own rules cost it — same pools, same days, same staking, one rule relaxed")
                print(f"  {'rule change':<44}{'tickets':>8}{'d ROI':>9}{'d log g/day':>13}{'95% CI':>22}{'p':>7}{'n':>4}  verdict")
                for row in cost.get("rule_variants") or []:
                    roi = f"{row['delta_flat_roi']:+.1%}" if row["delta_flat_roi"] is not None else "-"
                    ci = row["ci95"]
                    ci_txt = f"[{ci[0]:+.4f},{ci[1]:+.4f}]" if ci else "-"
                    p_txt = f"{row['p_variant_better']:.2f}" if row["p_variant_better"] is not None else "-"
                    print(
                        f"  {row['rule_change']:<44}{row['tickets']:>8}{roi:>9}"
                        f"{row['mean_daily_log_growth_diff']:>+13.5f}{ci_txt:>22}"
                        f"{p_txt:>7}{row['paired_days']:>4}  {row['verdict']}"
                    )
                print(
                    "  reading: positive d log g/day = the rule is costing growth; negative = the rule is"
                    " earning its keep; a CI spanning zero is unmeasured, not free."
                )
                dep = cost.get("deployment") or {}
                if dep.get("freeze_slots"):
                    print(
                        f"\n[OPPCOST] capacity: {dep['tickets']} tickets in {dep['freeze_slots']} freeze slots"
                        f" ({dep['slot_fill']:.0%}); {dep['budget_staked']:.1f}u staked of"
                        f" {dep['budget_offered']:.1f}u offered ({dep['budget_used']:.0%})"
                    )
                legs = cost.get("legs") or {}
                st, pa = legs.get("staked") or {}, legs.get("passed") or {}
                if st.get("legs") and pa.get("legs"):
                    print(
                        f"[OPPCOST] legs: {st['legs']} staked graded legs {st['flat_roi']:+.1%} flat"
                        f" ({st['hit_rate']:.0%} hit) vs {pa['legs']} passed graded legs"
                        f" {pa['flat_roi']:+.1%} flat ({pa['hit_rate']:.0%} hit)"
                    )
                    print(
                        "  the passed legs are not money forgone: 1u on every one is thousands of units"
                        " at risk at once and same-game legs are correlated. It is the drift of the pool"
                        " the card chooses from."
                    )
                print(f"[OPPCOST] {cost.get('low_sample_flag')}")
        if args.split:
            if args.split.strip().lower() == "soccer":
                leagues = list(SOCCER_LEAGUES)
                group_label = f"soccer ({len(leagues)} football lanes)"
            else:
                leagues = [part.strip() for part in args.split.split(",") if part.strip()]
                group_label = ", ".join(leagues)
            split = card_league_split(localdata, leagues, stake_frac=stake_frac_cli)
            report["split"] = split
            if not args.json:
                print(f"\n[SPLIT] does the card do better on days that carry {group_label}?")
                if not split.get("days_with"):
                    print(f"  {split.get('verdict')}")
                else:
                    print(f"  {'arm':<20}{'days':>5}{'tickets':>8}{'W-L':>9}{'staked':>10}{'ROI':>9}{'mean/day':>10}")
                    for label, key in (("day carried it", "with_group"), ("day did not", "without_group")):
                        arm = split["summary"][key]
                        if not arm["days"]:
                            print(f"  {label:<20}{0:>5}   (no settled bet-day)")
                            continue
                        print(
                            f"  {label:<20}{arm['days']:>5}{arm['tickets']:>8}"
                            f"{str(arm['wins']) + '-' + str(arm['losses']):>9}"
                            f"{arm['stake']:>9.2f}u{arm['roi']:>+9.1%}{arm['mean_daily_roi']:>+10.1%}"
                        )
                    within = split["within_day"]
                    car, oth = within["carrying"], within["same_day_other"]
                    print(
                        f"  same {within['days']} day(s): tickets carrying it {car['tickets']} "
                        f"{car['wins']}-{car['losses']} {car['profit']:+.2f}u on {car['stake']:.2f}u "
                        f"({car['roi']:+.1%}) vs the card's other tickets there {oth['tickets']} "
                        f"{oth['wins']}-{oth['losses']} {oth['profit']:+.2f}u ({oth['roi']:+.1%})"
                    )
                    cf = split["counterfactual"]
                    banks = cf["banks"]
                    print(
                        f"  counterfactual: delete it from the pool -> profit {cf['with_group_profit']:+.2f}u"
                        f" becomes {cf['without_group_profit']:+.2f}u (delta {cf['delta_profit']:+.2f}u);"
                        f" model bank {banks['model']['with_group']:.2f} -> {banks['model']['without_group']:.2f};"
                        f" banker {banks['banker']['with_group']:.2f} -> {banks['banker']['without_group']:.2f}"
                    )
                    if cf["per_day"]:
                        worst = max(cf["per_day"], key=lambda row: abs(row["delta"]))
                        if cf["delta_profit"]:
                            share = worst["delta"] / cf["delta_profit"]
                            print(
                                f"  the delta lives on {worst['date']}: {worst['delta']:+.2f}u of"
                                f" {cf['delta_profit']:+.2f}u ({share:.0%})"
                            )
                    legs = split.get("legs") or {}
                    ing, oth_l = legs.get("in_group") or {}, legs.get("other") or {}
                    if ing.get("legs"):
                        print(
                            f"  legs: {ing['legs']} staked legs from it {ing['flat_roi']:+.1%} flat"
                            f" ({ing['hit_rate']:.0%} hit) vs {oth_l['legs']} others"
                            f" {oth_l['flat_roi']:+.1%} flat ({oth_l['hit_rate']:.0%} hit)"
                        )
                    print(
                        "  reading: the day buckets are an observation, not identification — the same"
                        " days can be good for every ticket. The counterfactual is the marginal value."
                    )
                print(f"[SPLIT] {split.get('verdict')} {split.get('low_sample_flag') or ''}".rstrip())
        if args.rejects:
            rejects = card_rejection_ledger(localdata, stake_frac=stake_frac_cli)
            report["rejects"] = rejects
            if not args.json:
                print("\n[REJECTS] every leg the evidence contains, by the gate that stopped it")
                print(
                    f"  {'gate':<22}{'legs':>6}{'graded':>7}{'W-L':>11}{'flat ROI':>10}"
                    f"{'hit':>6}{'mean price':>12}"
                )
                for cell in rejects.get("census") or []:
                    roi = f"{cell['flat_roi']:+.1%}" if cell["flat_roi"] is not None else "-"
                    hit = f"{cell['hit_rate']:.0%}" if cell["hit_rate"] is not None else "-"
                    price = f"{cell['mean_price']:.2f}" if cell["mean_price"] is not None else "-"
                    wl = f"{cell['wins']}-{cell['losses']}" if cell["graded"] else "-"
                    print(
                        f"  {cell['gate']:<22}{cell['legs']:>6}{cell['graded']:>7}{wl:>11}"
                        f"{roi:>10}{hit:>6}{price:>12}"
                    )
                cover = rejects.get("coverage") or {}
                print(
                    f"  balance: {cover.get('unique_legs')} legs seen, {cover.get('accounted')} accounted"
                    f" — {'balanced' if cover.get('balanced') else 'NOT balanced'}"
                )
                # Two different refusals get called "refused" in this repo. Name the
                # layers so the admission number and the sizing number cannot be
                # quoted as if they were the same population.
                admitted_gates = {"ticketed", "admitted_open_passed", "admitted_never_open"}
                census_cells = rejects.get("census") or []
                refused_at_admission = sum(
                    cell["legs"] for cell in census_cells if cell["gate"] not in admitted_gates
                )
                admitted_any = sum(
                    cell["legs"] for cell in census_cells if cell["gate"] in admitted_gates
                )
                dial = dial_census(days)
                print(
                    f"  layers: {cover.get('unique_legs')} legs = {refused_at_admission} refused at"
                    f" admission + {admitted_any} admitted; of the admitted, the sizing dial stamped"
                    f" {dial.get('staked', {}).get('n')} and refused"
                    f" {dial.get('refused', {}).get('n')} (graded legs only, so the two do not sum to"
                    f" the row above)"
                )
                print("  could tune:")
                for cell in rejects.get("census") or []:
                    if cell["legs"]:
                        print(f"    {cell['gate']} ({cell['legs']})  {cell['could_tune']}")
                if rejects.get("admissions"):
                    print("\n[REJECTS] admitting a stratum back into the pool — same days, same staking, one gate relaxed")
                    print(
                        f"  {'stratum':<22}{'tickets':>8}{'d tickets':>10}{'flat ROI':>10}"
                        f"{'d log g/day':>13}{'95% CI':>22}{'p':>6}{'n':>4}  verdict"
                    )
                    for row in rejects["admissions"]:
                        roi = f"{row['flat_roi']:+.1%}" if row["flat_roi"] is not None else "-"
                        ci = row["ci95"]
                        ci_txt = f"[{ci[0]:+.4f},{ci[1]:+.4f}]" if ci else "-"
                        p_txt = f"{row['p_variant_better']:.2f}" if row["p_variant_better"] is not None else "-"
                        print(
                            f"  {row['stratum']:<22}{row['tickets']:>8}{row['delta_tickets']:>+10}"
                            f"{roi:>10}{row['mean_daily_log_growth_diff']:>+13.5f}{ci_txt:>22}"
                            f"{p_txt:>6}{row['paired_days']:>4}  {row['verdict']}"
                        )
                    print(
                        "  reading: the leg census is the unit the gate operates on, so it carries the"
                        " n; the day bootstrap is the same test at ticket level and is underpowered."
                    )
                print(f"[REJECTS] {rejects.get('low_sample_flag')}")
        if args.sweep:
            sweep = card_ranking_sweep(localdata, permutations=args.sweep_permutations, stake_frac=stake_frac_cli)
            report["sweep"] = sweep
            if not args.json:
                base = sweep["baseline"]
                print("\n[SWEEP] is the card's book a result, or an artefact of the order it was built in?")
                print(f"  {'ordering':<20}{'tickets':>8}{'W-L':>9}{'flat ROI':>10}{'log g/day':>12}{'vs production':>15}  same book")
                rows = sorted(
                    sweep["rankings"],
                    key=lambda row: -(row["mean_log_growth_per_day"] or -1e9),
                )
                for row in rows:
                    wl = f"{row['wins']}-{row['losses']}"
                    print(
                        f"  {row['label']:<20}{row['tickets']:>8}{wl:>9}"
                        f"{row['flat_roi']:>+10.1%}{row['mean_log_growth_per_day']:>+12.5f}"
                        f"{row['delta_log_growth']:>+15.5f}  {'yes' if row['identical_to_baseline'] else 'no'}"
                    )
                print(
                    f"  {'card (production)':<20}{base['tickets']:>8}{'':>9}{base['flat_roi']:>+10.1%}"
                    f"{base['mean_log_growth_per_day']:>+12.5f}"
                )
                perms = sweep["permutations"]
                print(
                    f"\n  permutations of the leg list ({perms['requested']} seeded draws, "
                    f"{perms['distinct_books']} distinct books)"
                )
                print(
                    f"    flat ROI  min {perms['flat_roi']['min']:+.1%}  median"
                    f" {perms['flat_roi']['median']:+.1%}  max {perms['flat_roi']['max']:+.1%}"
                    f"   positive in {perms['flat_roi']['positive']}/{perms['flat_roi']['n']}"
                )
                print(
                    f"    log g/day min {perms['log_growth']['min']:+.5f}  median"
                    f" {perms['log_growth']['median']:+.5f}  max {perms['log_growth']['max']:+.5f}"
                    f"   better than production in"
                    f" {sum(1 for row in perms['rows'] if (row['mean_log_growth_per_day'] or -1e9) > (base['mean_log_growth_per_day'] or -1e9))}/{perms['variants']}"
                )
                print("\n  floors and ceilings (production setting is the baseline, marked *)")
                print(f"  {'knob':<20}{'cells':<10}{'prod rank':>10}{'best alt':>10}  ladder (flat ROI)")
                for knob in sweep["grid"]["knobs"]:
                    cells = " ".join(
                        f"{cell['setting']}{'*' if cell['setting'] == knob['production'] else ''}:"
                        f"{('%.1f%%' % (cell['flat_roi'] * 100)) if cell['flat_roi'] is not None else '-'}"
                        for cell in knob["cells"]
                    )
                    rank = f"{knob['production_rank']}/{knob['n_distinct_books']}" if knob["binding"] else "not binding"
                    print(
                        f"  {knob['knob']:<20}{len(knob['cells']):<10}{rank:>10}"
                        f"{str(knob['best_setting']):>10}  {cells}"
                    )
                if sweep.get("leaders"):
                    print("\n  the three best books, drop-one-day")
                    for leader in sweep["leaders"]:
                        worst = leader["worst_drop"] or {}
                        print(
                            f"    {leader['label']:<14}{leader['flat_roi']:>+7.1%}"
                            f"{leader['mean_log_growth_per_day']:>+10.5f}   worst drop"
                            f" {worst.get('date')} -> {worst.get('flat_roi', 0):+.1%} /"
                            f" {worst.get('mean_log_growth_per_day', 0):+.5f}"
                            f"   {'survives' if leader['survives_loo'] else 'does NOT survive'}"
                        )
                totals = sweep["totals"]
                print(
                    f"\n[SWEEP] {totals['variants_run']} variants, {totals['distinct_books']} distinct books,"
                    f" {totals['identical_to_baseline']} identical to production; production ranks"
                    f" {totals['baseline_rank']}/{totals['distinct_books']} by log g/day;"
                    f" {totals['sign_positive']}/{totals['distinct_books']} keep a positive flat ROI"
                )
                print(
                    "  reading: every permutation of a real pool is not enumerable, so this is a"
                    " distribution. A production setting that sits mid-pack is not wrong, it is"
                    " unremarkable — and a best-of-N that dies on drop-one-day found the day, not the edge."
                )
                print(f"[SWEEP] {sweep.get('low_sample_flag')}")
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        return 0

    if args.capability and not (
        args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
        or args.permutations is not None or args.freezes or args.scores or args.surface
    ):
        audit = market_capability_audit(localdata)
        report["capability"] = audit
        if not args.json:
            totals = audit["totals"]
            print("\n[CAPABILITY] three questions that are not the same question")
            print(f"  {'lane':<16}{'legs':>6}  prices in pool → admitted → bettable   [board]")
            for row in audit["rows"]:
                prices = ",".join(row["prices_in_pool"]) or "-"
                admits = ",".join(row["lane_admits"]) or "-"
                bet = ",".join(row["can_bet"]) or "-"
                board = f"{row['prop_board']} {row['prop_board_refs']}/{row['core_odds_records']}"
                print(f"  {row['lane']:<16}{row['legs']:>6}  {prices}  →  {admits}  →  {bet}   [{board}]")
            print(
                f"  pooled prices: {', '.join(totals['prices_in_pool'])}"
                f" · admitted: {', '.join(totals['lane_admits']) or '-'}"
                f" · prop boards captured: {totals['board_records_captured']}"
                f" · lanes advertising a board: {totals['lanes_with_board_ref']}"
                f" · lanes quoting Bet 365's block: {totals['lanes_with_betting_odds']}"
                f" · labelled board quotes: {totals['prop_board_quotes']}"
                f" ({totals['prop_board_two_sided']} two-sided, admitted: no)"
                f" (probe {totals['probe_captured_utc'] or 'none'})"
            )
            print(
                "  a market that is priced but not admitted cannot be bet; a market that is admitted"
                " but never priced cannot be measured. Both must be true, and neither is today for"
                " anything beyond moneyline/spread/total."
            )
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        return 0

    if args.menu and not (
        args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
        or args.permutations is not None or args.freezes or args.scores or args.surface
    ):
        menu = menu_report(localdata / "_probes" / "espn_probe_latest.json" if (localdata / "_probes").exists() else ROOT / PROBE_LATEST)
        report["menu"] = menu
        if not args.json:
            _print_menu(menu)
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    if args.surface and not (
        args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
        or args.permutations is not None or args.freezes or args.scores
    ):
        from bullion.espn import MARKET_GATES

        print("\n[SURFACE] the market menu, with the gate that blocks each family")
        print(f"  {'family':<20}{'parsed':>8}{'graded':>8}{'priced':>8}  needs")
        ready = 0
        for family, gate in sorted(MARKET_GATES.items()):
            is_ready = all(gate.get(key) for key in ("parsed", "graded", "priced"))
            ready += int(is_ready)
            flags = [
                "yes" if gate.get(key) else "no" for key in ("parsed", "graded", "priced")
            ]
            print(
                f"  {family:<20}{flags[0]:>8}{flags[1]:>8}{flags[2]:>8}"
                f"  {gate.get('needs') or '-'}"
            )
        print(
            f"  {ready} of {len(MARKET_GATES)} families can be traded today; the rest name what"
            " is missing (a parser, a grader over data we keep, or a model)"
        )
        return 0

    if args.scores and not (
        args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
        or args.permutations is not None or args.freezes
    ):
        census = lane_score_census(localdata)
        report["scores"] = census
        if not args.json:
            print("\n[SCORES] final scores read off the graded cards (the receipts carry win/loss only)")
            print(f"  {'lane':<16}{'matches':>9}{'BTTS':>7}{'rate':>8}{'goals/g':>9}")
            for row in census["rows"]:
                rate = "-" if row["btts_rate"] is None else f"{row['btts_rate']:.0%}"
                goals = "-" if row["mean_goals"] is None else f"{row['mean_goals']:.2f}"
                print(
                    f"  {row['lane']:<16}{row['matches']:>9}{row['btts']:>7}{rate:>8}{goals:>9}"
                )
            totals = census["totals"]
            rate = "-" if totals["btts_rate"] is None else f"{totals['btts_rate']:.0%}"
            print(f"  {'ALL':<16}{totals['matches']:>9}{totals['btts']:>7}{rate:>8}")
            print(
                "  a lane's rate covers only the matches it ticketed, so it is a sample of that"
                " lane's fixtures, not a league rate; n sits in the matches column"
            )
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        return 0

    if args.freezes and not (
        args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
        or args.permutations is not None
    ):
        hours = [float(part) for part in args.freezes.split(",") if part.strip()]
        sweep = card_freeze_sweep(localdata, hours=hours, stake_frac=stake_frac_cli)
        report["freezes"] = sweep
        if not args.json:
            print("\n[FREEZES] an extra slot between the afternoon and prime freeze, measured as a whole schedule")
            print(f"  {'slot':<8}{'freezes':>8}{'budget/freeze':>14}{'tickets':>8}{'flat ROI':>10}{'log g/day':>12}{'bank':>9}{'d log g':>10}")
            for row in sweep["rows"]:
                slot = "none" if row["pre_evening_hour"] is None else f"{row['pre_evening_hour']:g}"
                delta = row.get("delta_log_growth")
                print(
                    f"  {slot:<8}{row['freezes']:>8}{row['budget_per_freeze']:>13.2%}"
                    f"{row['tickets']:>8}{row['flat_roi']:>+10.1%}"
                    f"{row['mean_log_growth_per_day']:>+12.5f}{row['final_bank']:>9.2f}"
                    f"{('' if delta is None else f'{delta:+.5f}'):>10}"
                )
                if row["tickets_at_new_slot"]:
                    print(
                        f"           {row['tickets_at_new_slot']} of its tickets sit at the new slot"
                        f" ({', '.join(row['leagues_at_new_slot'])})"
                    )
            print(
                "  reading: a seventh slot shrinks every stake (25%/6 -> 25%/7), so this is a schedule"
                " comparison, not a local change. If two plausible slots disagree in sign, the"
                " measurement cannot pick a slot and n is the reason."
            )
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        return 0

    if args.permutations is not None and not (
        args.card or args.oppcost or args.split or args.rejects or args.sweep or args.barbell
    ):
        report["permutations"] = card_permutation_report(
            localdata, permutations=args.permutations, stake_frac=stake_frac_cli
        )
        if not args.json:
            print("\n[PERMUTE] every ordering, on every pool the card could be handed — including the legs the gate refused")
            for arm in report["permutations"]["arms"]:
                base = arm["baseline"]
                print(
                    f"\n  arm: {arm['arm']} — {base['tickets']} tickets, {base['flat_roi']:+.1%} flat,"
                    f" log g/day {base['mean_log_growth_per_day']:+.5f}"
                )
                print(f"    {'ordering':<14}{'tickets':>8}{'W-L':>9}{'flat ROI':>10}{'log g/day':>12}{'rank':>6}")
                ordered = sorted(
                    arm["orderings"],
                    key=lambda row: -(row["mean_log_growth_per_day"] or -1e9),
                )
                for position, row in enumerate(ordered, start=1):
                    print(
                        f"    {row['label']:<14}{row['tickets']:>8}"
                        f"{str(row['wins']) + '-' + str(row['losses']):>9}"
                        f"{row['flat_roi']:>+10.1%}{row['mean_log_growth_per_day']:>+12.5f}"
                        f"{position:>6}/{len(ordered)}"
                    )
                spread = arm["permutations"]["flat_roi"]
                growth = arm["permutations"]["log_growth"]
                print(
                    f"    {arm['permutations']['requested']} seeds: flat ROI median {spread['median']:+.1%}"
                    f" ({spread['positive']}/{spread['n']} positive), log g median"
                    f" {growth['median']:+.5f} — best seed {growth['max']:+.5f}"
                )
                if arm.get("leaders"):
                    print(
                        "    leaders (drop-one-day): "
                        + "; ".join(
                            f"{cell['label']} {cell['mean_log_growth_per_day']:+.5f}"
                            f" {'survives' if cell['survives_loo'] else 'does NOT survive'}"
                            for cell in arm["leaders"]
                        )
                    )
            if report["permutations"].get("comparison"):
                print("\n[PERMUTE] same ordering, wider pool — paired by ordering, top movers")
                for cell in report["permutations"]["comparison"][:6]:
                    print(
                        f"    {cell['ordering']:<14}{cell['arm']:<32}"
                        f" {cell['production_log_growth']:+.5f} -> {cell['arm_log_growth']:+.5f}"
                        f"  ({cell['delta_log_growth']:+.5f})"
                    )
            print(
                "\n  reading: the production pool is itself a selection, so an ordering that wins there"
                " may be winning because the bad prices were never on the board. Every permutation is a"
                " distribution of N seeded shuffles, not an enumeration."
            )
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        return 0

    if args.bank_check:
        check = bank_check(localdata, days)
        if args.json:
            print(json.dumps(check, indent=2, sort_keys=True))
            return 0 if check["ok"] else 1
        print("\n[BANKS] real = the published ledger; settled = the receipts' own stakes graded here; today = today's staking rule on every date")
        print(f"  {'lane':<16}{'bets':>5}{'real':>9}{'bets':>7}{'settled':>9}{'match':>7}{'stake rule':>12}{'bets':>7}{'today':>9}{'worst drop':>12}")
        for row in check["lanes"]:
            wrong = len(row["rule_mismatches"])
            rule = f"{row['rule_checked'] - wrong}/{row['rule_checked']}"
            print(f"  {row['lane']:<16}{row['real_settled']:>5}{row['real_bank']:>9.2f}{row['harness_settled']:>7}{row['harness_bank']:>9.2f}{'yes' if row['settle_ok'] else 'NO':>7}{rule:>12}{row['today_settled']:>7}{row['today_bank']:>9.2f}{row['today_max_drawdown']:>12.1%}")
            for bad in row["rule_mismatches"]:
                print(f"    {bad['date']}: real {bad['real']} harness {bad['harness']}")
        print(f"\n[BANKS] {'every lane matches' if check['ok'] else 'MISMATCH'}")
        return 0 if check["ok"] else 1
    if args.closing:
        closing = closing_report(localdata, days)
        if args.json:
            print(json.dumps(closing, indent=2, sort_keys=True))
            return 0
        if not closing["legs_on_file"]:
            print("\n[CLOSING] no closing odds on file yet: scripts/clv_report.py writes localdata/_closing/ in the daily run")
            return 0
        print(f"\n[CLOSING] {closing['legs_on_file']} legs with closing odds on file; lanes: legs the model prefers, cards: every leg; only where a price was quoted after ours")
        print(f"  {'legs':<22}{'lane':<16}{'legs':>6}{'games':>7}{'for us':>8}{'against':>9}{'same line':>11}{'mean CLV':>10}")
        for row in closing["rows"]:
            clv = "-" if row["mean_clv"] is None else f"{row['mean_clv']:+.2%}"
            print(f"  {row['group']:<22}{row['lane']:<16}{row['legs']:>6}{row['games']:>7}{row['moved_for']:>8}{row['moved_against']:>9}{row['same_line']:>11}{clv:>10}")
        return 0
    if args.lane_sweep:
        sweep = lane_knob_sweep(days)
        if args.json:
            print(json.dumps(sweep, indent=2, sort_keys=True))
            return 0
        print(f"\n[LANE SWEEP] return per 1u ticket, {sweep['settings_tried']} settings tried one at a time in each lane; {sweep['min_tickets']}+ settled tickets to be ranked")

        def _cell(row: Dict[str, Any]) -> str:
            roi = "-" if row["flat_roi"] is None else f"{row['flat_roi']:+.1%}"
            return f"{row['settled']:>4} bets {row['wins']:>3} won {row['flat_profit']:>+8.2f}u {roi:>8}"

        for row in sweep["lanes"]:
            print(f"  {row['lane']:<16}{'as it runs today':<28}{_cell(row)}")
            ranked = [setting for setting in row["settings"] if setting["rankable"]]
            for setting in ranked[: args.top]:
                print(f"  {'':<16}{setting['setting']:<28}{_cell(setting)}")
            if not ranked:
                print(f"  {'':<16}no other setting has {sweep['min_tickets']} settled tickets")
        print("\n  all lanes pooled")
        pooled = sweep["all_lanes"]
        for label in sorted(pooled, key=lambda name: -(pooled[name]["flat_roi"] or -9.0)):
            print(f"  {'':<16}{label:<28}{_cell(pooled[label])}")
        print("\n  does picking each lane's best setting so far work on the next day?")
        print(f"  {'':<16}{'best so far':<28}{_cell(sweep['chosen_on_earlier_days'])}")
        print(f"  {'':<16}{'as it runs today':<28}{_cell(sweep['production_same_days'])}")
        print(f"  {sweep['chosen_on_earlier_days']['days_that_differed']} day(s) differed; {sweep['note']}")
        return 0
    if args.ev_floors:
        floors = ev_floor_report(localdata, days, stake_frac=stake_frac_cli)
        if args.json:
            print(json.dumps(floors, indent=2, sort_keys=True))
            return 0
        print(f"\n[EV FLOORS] every leg must be above the floor; growth per day at {stake_frac_cli:.0%}, paired by day with the surface as it runs today")
        print(f"  {'surface':<32}{'floor':>7}{'tickets':>9}{'won':>5}{'flat':>9}{'ROI':>9}{'d log g':>10}{'95% CI':>22}{'p better':>10}")
        for row in floors["rows"]:
            floor = "none" if row["floor"] is None else f"{row['floor']:.0%}"
            roi = "-" if row["flat_roi"] is None else f"{row['flat_roi']:+.1%}"
            ci = "-" if row["ci95"] is None else f"[{row['ci95'][0]:+.4f}, {row['ci95'][1]:+.4f}]"
            p = "-" if row["p_better"] is None else f"{row['p_better']:.1%}"
            print(f"  {row['surface']:<32}{floor:>7}{row['settled']:>9}{row['wins']:>5}{row['flat_profit']:>+9.2f}{roi:>9}{row['mean']:>+10.5f}{ci:>22}{p:>10}")
        print("  trailing-book legs: admitted although the book out-predicts the model; EDGE is its current rule on every date")
        print(f"  {floors['note']}")
        return 0
    if args.barbell and not (args.card or args.oppcost or args.split or args.rejects or args.sweep):
        report["barbell"] = lane_barbell_report(days, include_admitted=True)
        if not args.json:
            rows = report["barbell"]["lanes"]
            print("\n[BARBELL] every lane under its own ranking and under a barbell — same days, same staking")
            print(f"  {'lane':<16}{'days':>5}{'bank':>10}{'barbell':>10}{'delta':>10}{'tickets':>10}  flat ROI -> barbell")
            for row in rows:
                base_roi = f"{row['base_flat_roi']:+.1%}" if row["base_flat_roi"] is not None else "-"
                alt_roi = f"{row['barbell_flat_roi']:+.1%}" if row["barbell_flat_roi"] is not None else "-"
                print(
                    f"  {row['lane']:<16}{row['settled_days']:>5}{row['base_bank']:>10.2f}"
                    f"{row['barbell_bank']:>10.2f}{row['delta_bank']:>+10.2f}"
                    f"{str(row['base_tickets']) + '->' + str(row['barbell_tickets']):>10}  {base_roi} -> {alt_roi}"
                )
            totals = report["barbell"]["totals"]
            pooled = totals["pooled"]
            print(
                f"\n[BARBELL] banks {totals['base_bank_total']:.2f} -> {totals['barbell_bank_total']:.2f}"
                f" ({totals['delta_bank_total']:+.2f}); {totals['lanes_hurt']} lanes hurt,"
                f" {totals['lanes_helped']} helped, {totals['lanes_identical']} unchanged"
            )
            print(
                f"[BARBELL] pooled flat ROI {pooled['base_flat_roi']:+.1%} -> {pooled['barbell_flat_roi']:+.1%}"
                f" on {pooled['base_flat_staked']:.0f}u -> {pooled['barbell_flat_staked']:.0f}u;"
                f" mean lane log g {pooled['base_mean_log_growth']:+.5f} -> {pooled['barbell_mean_log_growth']:+.5f}"
            )
            admitted = pooled.get("admitted_pooled") or totals.get("admitted_pooled")
            if admitted:
                print(
                    f"[BARBELL] with the refused legs admitted: flat ROI {admitted['flat_roi']:+.1%} ->"
                    f" {admitted['barbell_flat_roi']:+.1%}; banks {admitted['bank_total']:.2f} ->"
                    f" {admitted['barbell_bank_total']:.2f}"
                )
            print(
                "  reading: a bank at 25% daily is a path, not a rate, so the pooled flat ROI is the"
                " comparison. At the card level the barbell looked best and died on drop-one-day; here it"
                " replaces the quality score with a price shape, and the pool's long prices are the ones"
                " that lose."
            )
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        return 0

    if args.dial:
        census = dial_census(days)
        report["dial"] = census
        if not args.json:
            print("\n[DIAL] every leg the sizing authority saw, graded against its own price")
            print(f"  {'group':<10}{'n':>6}{'won':>8}{'break-even':>12}{'gap':>9}{'z':>7}{'flat ROI':>10}")
            for name, cell in (("refused", census["refused"]), ("staked", census["staked"])):
                if not cell.get("n"):
                    print(f"  {name:<10}{'0':>6}   (nothing settled)")
                    continue
                print(
                    f"  {name:<10}{cell['n']:>6}{cell['won']:>8.1%}{cell['break_even']:>12.1%}"
                    f"{cell['gap_pp']:>+8.1f}pp{cell['z']:>+7.1f}{cell['flat_roi']:>+9.1%}"
                )
            print(f"  verdict: {census['verdict']} — a refusal is right when its legs win "
                  f"less than their prices require, not when the ticket would have lost")
    if args.parity:
        parity = check_parity(days)
        report["parity"] = parity
        if not args.json:
            print(f"\n[PARITY] checked={parity['checked']} matched={parity['matched']} mismatched={parity['mismatched']} vacuous={parity['vacuous']}")
            if parity.get("reordered"):
                print(
                    f"  {parity['reordered']} receipt(s) matched only once position order was "
                    "ignored: the writer publishes money-first, the rebuild ranks by edge. "
                    "Same positions, same prices — a presentation difference, not a price one."
                )
            for d in parity.get("declined", []):
                print(f"  DECLINED {d['date']} {d['lane']}: {d['reason']}"
                      f" (a rebuild would have made {d['rebuild_would_have']} position(s);"
                      f" declining is a decision, not a price mismatch)")
            for m in parity.get("mismatches", []):
                print(f"  MISMATCH {m['date']} {m['lane']}: expected={m['expected']} rebuilt={m['rebuilt']}")

    if args.ab:
        spec_a = parse_variant(args.variant, base)
        spec_b = parse_variant(args.against or args.variant, base)
        ab = compare_variants(days, spec_a, spec_b, iterations=args.bootstraps)
        report["ab"] = ab
        report["variant_a"] = {**spec_a.__dict__}
        report["variant_b"] = {**spec_b.__dict__}
        if not args.json:
            # print both replays for context
            for label, spec in [("A", spec_a), ("B", spec_b)]:
                res = replay(days, spec)
                print(f"\n[{label}: {args.variant if label=='A' else args.against}] settled={res['settled_days']} profit={res['profit_units']:+.2f}u bank={res['final_bank']:.1f} wealth={res['total_wealth']:.1f} hit={_fmt_rate(res.get('hit_rate'))} ROI={_fmt_pct(res.get('flat_roi'))} {res['low_sample_flag']}")
                if args.slots_breakdown:
                    _print_slots_and_bands(res)
            status = ab.get("status")
            if status == "no_op":
                print(f"\n[A/B] NO-OP across {ab.get('comparable_days')} day(s) — identical tickets & sizing; bootstrap refused.")
            elif status == "insufficient":
                print(f"\n[A/B] insufficient — {ab.get('reason')}")
            else:
                flag = " [LOW SAMPLE]" if ab.get("low_sample") else ""
                ci = ab.get("ci95") or [0,0]
                print(f"\n[A/B] status={status} days={ab.get('comparable_days')} settled={ab.get('settled_days')}{flag}")
                # The dict stores mean(A - B) and P(A > B); print those, not their
                # mirror images. Both labels were flipped here, which read as
                # "B is worse" whenever B was better.
                print(f"  Δ mean log growth (A-B): {ab.get('mean_daily_log_growth_diff',0):+.4f}/day 95% CI [{ci[0]:+.4f}, {ci[1]:+.4f}] p(A>B)={ab.get('p_a_better',0):.2%}")
    else:
        spec = parse_variant(args.variant, base)
        res = replay(days, spec)
        report["replay"] = res
        # An option that changes nothing must say so: four of them were accepted
        # and dropped, and the output looked like a measurement of the setting.
        plain = replay(days, base) if args.variant and spec != base else None
        no_op = plain is not None and all(
            plain[k] == res[k] for k in ("tickets_settled", "flat_profit", "total_wealth", "max_drawdown")
        )
        if args.variant:
            report["variant_changed_nothing"] = no_op or spec == base
        report["spec"] = {**spec.__dict__}
        if not args.json:
            flag = res["low_sample_flag"]
            # thorough summary
            print(f"\n[REPLAY] {args.variant or 'live'} mode={report['mode']} settled_days={res['settled_days']} pending={res['pending_days']} no_ticket={res['no_ticket_days']} {flag}")
            if res["settled_days"] == 0:
                print("  0 settled replayable days — wait for pool-equipped receipts to settle.")
            else:
                print(f"  Record: {res['wins']}W-{res['losses']}L-{res['pushes']}P ({_fmt_rate(res['hit_rate']):>6s})  Flat: {res['flat_profit']:+.2f}u / {res['flat_staked']:.0f}u ({_fmt_pct(res['flat_roi']):>7s})")
                print(f"  Wealth: bank={res['final_bank']:.1f} vault={res['skimmed_vault']:.1f} total={res['total_wealth']:.1f} peak={res['peak_wealth']:.1f} maxDD={res['max_drawdown']*100:+.1f}%")
                print(f"  Growth: mean_log_g={res['mean_daily_log_growth']:+.4f}/day")
                print(f"  Note: {res['note']}")
                if report.get("variant_changed_nothing"):
                    print(f"  NO EFFECT: {args.variant} gives the same tickets, stakes and bank as the run without it")
                if args.slots_breakdown:
                    _print_slots_and_bands(res)
        if args.kelly_sweep:
            sweep = kelly_sweep(days, spec)
            report["kelly_sweep"] = sweep
            if not args.json:
                print("\n[KELLY / DAILY DEPLOYMENT SWEEP]")
                if not sweep or sweep[0]["settled_days"] == 0:
                    print("  0 settled replayable days.")
                else:
                    print(f"  {'Deploy/day':>10s} | {'Mean log g':>10s} | {'Wealth':>9s} | {'Peak':>9s} | {'MaxDD':>8s}")
                    for row in sweep:
                        print(f"  {row['daily_pct']*100:9.0f}% | {row['mean_log_growth_per_day']:+10.4f} | {row['total_wealth']:8.1f}% | {row['peak_wealth']:8.1f}% | {row['max_drawdown']*100:+7.1f}%")
            else:
                report["kelly_sweep"] = sweep

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for key in ("parity", "replay", "ab"):
            if key in report and args.json:
                print(f"— {key} —")
                print(json.dumps(report[key], indent=2, sort_keys=True))
        if "replay" in report and not args.slots_breakdown and not args.kelly_sweep and not args.ab and not args.parity:
            # minimal already printed
            pass
        if "replay" in report and report["replay"].get("low_sample_flag"):
            print(report["replay"]["low_sample_flag"], "|", report["replay"]["note"])
    if args.parity and report.get("parity", {}).get("mismatched"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
