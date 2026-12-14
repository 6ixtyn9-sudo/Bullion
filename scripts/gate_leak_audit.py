#!/usr/bin/env python3
"""Phase-B gate-leak audit: does seeded calibration move ticket eligibility?

Measures, per lane, what happens to the gates in ``src/bullion/tickets.py`` when
``provenance='walk_forward_seed'`` rows are excluded from
``Store.calibration_observations()`` — the exact effect the round-1 backfill had
on live calibration without any engine edit.

Protocol (pre-registered in reports/lane_optimisation_round2_2026-12-14.md §4,
committed before this command ran):

* Warehouse: SQLite backup COPY (the original is never written).
* Arms: A = production query (unfiltered); B = the fix's exact filter
  ``AND (f.provenance IS NULL OR f.provenance = 'live')``.
* Legs: every ``candidate_pool`` row of every ``auto_tickets_*_decision.json`` /
  ``*_no_bet.json`` under ``localdata/<lane>/``, deduped by ``(day, forecast_id)``.
* Reports: per receipt day, production machinery only —
  ``runner._calibration_book`` (as_of = the receipt's captured_utc),
  ``runner._reports`` conventions, ``gate_forecast`` with per-arm
  ``allow_provisional`` mirroring runner's ``lane_is_cold`` determination.
* prior-ROI bands and lane profit are computed once per (lane, day) from settled
  receipts — identical across arms by construction.
* Transitions: per gate, legs where the reason fires in A only (blocked→eligible
  under the fix) vs B only (eligible→blocked under the fix).
* Materiality rule (pre-registered): material iff any lane's eligible-leg count
  changes by more than 10% OR any lane flips between research_only and
  priceable on any measured day.
* Baseline check (forking guard): rebuilt-A calibrated probabilities are
  compared with the values stored on the receipts; the mismatch rate is leak
  evidence (receipts were frozen from an earlier warehouse state), not a verdict.

Usage::

    python3 scripts/gate_leak_audit.py \
        [--db localdata/bullion.db] [--localdata localdata] \
        [--out localdata/_backfill/gate_leak_audit.json] [--json]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bullion.models import BookQuote, Forecast, LEAGUES  # noqa: E402
from bullion import runner  # noqa: E402
from bullion.store import (  # noqa: E402
    RESULT_AVAILABLE_AFTER_HOURS,
    Store,
    utc_minus_hours,
)
from bullion.tickets import (  # noqa: E402
    PAPER_BANK_UNITS,
    GatePolicy,
    _current_paper_bank,
    _market_normalised_probabilities,
    _market_prior_roi,
    gate_forecast,
    roi_band,
    settled_pick_history_by_market,
)

#: The 13 lanes, in registry order.
LANES: Tuple[str, ...] = tuple(LEAGUES)

#: Gate reason strings tabulated for the report. ``non_positive_expected_value``
#: and its provisional variant are tabulated separately and summed into the
#: charter's ``non_positive_expected_value*`` row.
GATES: Tuple[str, ...] = (
    "brier_above_lane_cap",
    "calibration_not_sufficient_for_accas",
    "prior_roi_not_positive",
    "prior_roi_insufficient_sample",
    "non_positive_expected_value",
    "non_positive_expected_value_but_model_uncertain",
    "worse_than_book",
    "edge_above_sanity_cap",
    "price_outside_ticket_band",
)
EV_VARIANTS = ("non_positive_expected_value", "non_positive_expected_value_but_model_uncertain")


class LiveOnlyStore(Store):
    """Arm B: the fix's exact filter, applied to ``calibration_observations``.

    Mirrors the pre-registered fix (report §5): seeded rows leave calibration;
    every other reader of this store is untouched.
    """

    def calibration_observations(self, league: str, as_of_utc: str) -> List[Dict[str, Any]]:
        cutoff = utc_minus_hours(as_of_utc, RESULT_AVAILABLE_AFTER_HOURS)
        rows = self.conn.execute(
            """
            SELECT f.*, g.scheduled_utc, g.home_score, g.away_score, g.status,
                   g.overtime_periods, g.periods_json
            FROM forecast_snapshots f JOIN games g ON g.game_id = f.game_id
            WHERE f.league = ? AND g.status = 'final' AND g.home_score IS NOT NULL
              AND g.scheduled_utc <= ?
              AND (f.provenance IS NULL OR f.provenance = 'live')
            """,
            (league, cutoff),
        ).fetchall()
        return [dict(row) for row in rows]


def copy_db(src: Path, dst: Path) -> None:
    if dst.exists():
        dst.unlink()
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    target = sqlite3.connect(dst)
    with target:
        source.backup(target)
    target.close()
    source.close()


def load_receipts(localdata: Path, lane: str) -> List[Dict[str, Any]]:
    """Every receipt's candidate pool, deduped by (day, forecast_id)."""
    lane_dir = localdata / lane
    if not lane_dir.exists():
        return []
    seen: set = set()
    legs: List[Dict[str, Any]] = []
    no_id = 0
    files = sorted(lane_dir.glob("auto_tickets_*.json"))
    files = [f for f in files if not f.name.endswith("performance.json")]
    for path in files:
        try:
            receipt = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        day = str(receipt.get("date") or "")
        decision = receipt.get("ticket_decision") or {}
        as_of = (
            decision.get("captured_utc")
            or receipt.get("captured_at")
            or receipt.get("frozen_at")
            or ""
        )
        for row in receipt.get("candidate_pool") or []:
            fid = row.get("forecast_id")
            if not fid:
                no_id += 1
                continue
            key = (day, str(fid))
            if key in seen:
                continue
            seen.add(key)
            legs.append({"day": day, "as_of": as_of, "row": row, "file": path.name})
    return legs


def receipt_days(legs: List[Dict[str, Any]]) -> List[Tuple[str, str]]:
    return sorted({(leg["day"], leg["as_of"]) for leg in legs if leg["day"]})


def build_forecast(lane: str, leg: Dict[str, Any]) -> Forecast:
    row = leg["row"]
    book_row = row.get("book") or {}
    book = None
    if book_row:
        book = BookQuote(
            game_id=str(row.get("game_id") or ""),
            book=str(book_row.get("book") or book_row.get("provider") or "book"),
            market=str(row.get("market")),
            observed_utc=str(book_row.get("observed_utc") or ""),
            side_prices=dict(book_row.get("side_prices") or {}),
            line=book_row.get("line"),
            provider=str(book_row.get("provider") or "espn"),
            pre_match=bool(book_row.get("pre_match", True)),
            main_line=bool(book_row.get("main_line", True)),
            provenance=str(book_row.get("price_provenance") or "named_book"),
        )
    return Forecast(
        game_id=str(row.get("game_id") or ""),
        league=lane,
        scheduled_utc=str(row.get("scheduled_utc") or ""),
        home_name=str(row.get("home") or ""),
        away_name=str(row.get("away") or ""),
        market=str(row.get("market")),
        selection=str(row.get("selection")),
        raw_probability=float(row.get("raw_probability") or 0.0),
        source=str(row.get("source") or ""),
        period=str(row.get("period") or "full_game"),
        line=row.get("line"),
        push_probability=float(row.get("push_probability") or 0.0),
        alternative_probabilities=dict(row.get("alternative_probabilities") or {}),
        book=book,
    )


def audit_lane(lane: str, db_copy: Path, localdata: Path) -> Dict[str, Any]:
    league = LEAGUES[lane]
    legs = load_receipts(localdata, lane)
    days = receipt_days(legs)
    out: Dict[str, Any] = {
        "lane": lane,
        "receipt_legs": len(legs),
        "receipt_days": len(days),
    }
    if not legs or not days:
        out["verdict"] = "missing: no receipt candidate pool"
        return out

    store_a = Store(db_copy)
    store_b = LiveOnlyStore(db_copy)
    try:
        latest_as_of = days[-1][1]
        out["calibration_observations"] = {
            "A_with_seeds": len(store_a.calibration_observations(lane, latest_as_of)),
            "B_live_only": len(store_b.calibration_observations(lane, latest_as_of)),
        }
        policy_defaults = GatePolicy()
        suppressed: Dict[str, int] = {}
        history_by_market = settled_pick_history_by_market(
            localdata, league,
            max_claimed_edge=policy_defaults.max_claimed_edge,
            clean_only=True, suppressed=suppressed,
        )
        try:
            lane_bank = _current_paper_bank(localdata, league.lane)
            lane_profit: Optional[float] = lane_bank - PAPER_BANK_UNITS
        except Exception:
            lane_profit = None

        transitions = {gate: {"A_only_blocked_to_eligible": 0, "B_only_eligible_to_blocked": 0}
                       for gate in GATES}
        eligible = {"A": 0, "B": 0}
        research_only_days = {"A": [], "B": []}
        per_segment_brier: Dict[str, Dict[str, Any]] = {}
        baseline = {"n": 0, "within_1e_6": 0, "beyond_0p01": 0, "max_abs_delta": 0.0}
        uncalibrated = 0
        per_day: List[Dict[str, Any]] = []

        for day, as_of in days:
            day_legs = [leg for leg in legs if leg["day"] == day]
            markets_in_pool = {str(leg["row"].get("market")) for leg in day_legs}
            prior_roi = roi_band(
                [row for rows in history_by_market.values() for row in rows], as_of_day=day
            )
            prior_roi_by_market = {
                market: runner._prior_band_after_cleaning(
                    roi_band(history_by_market.get(market, []), as_of_day=day),
                    suppressed.get(market, 0), day,
                )
                for market in markets_in_pool
            }
            arm_state: Dict[str, Dict[str, Any]] = {}
            scored_n_by_arm: Dict[str, int] = {}
            for arm, store in (("A", store_a), ("B", store_b)):
                book = runner._calibration_book(store, league, as_of)
                cal_inputs = book.calibration_inputs(day) or {}
                cal_games = cal_inputs.get("games_included")
                segments = {
                    (lane, str(leg["row"].get("market")), str(leg["row"].get("period") or "full_game"),
                     str(leg["row"].get("source") or ""))
                    for leg in day_legs
                }
                reports = runner._reports(book, league, [], day, policy_defaults,
                                          extra_segments=segments)
                calibration_is_cold = cal_games is None or int(cal_games or 0) < 30
                if not calibration_is_cold:
                    calibration_is_cold = any(
                        not getattr(report, "sufficient", True)
                        for segment, report in reports.items()
                        if segment[1] == "moneyline"
                    )
                roi_is_cold = prior_roi.get("status") != "positive"
                lane_is_cold = roi_is_cold or calibration_is_cold
                policy_arm = (
                    replace(policy_defaults, allow_provisional=True)
                    if lane_is_cold else policy_defaults
                )
                forecasts = [build_forecast(lane, leg) for leg in day_legs]
                normalised = _market_normalised_probabilities(forecasts, reports)
                scored: Dict[str, Dict[str, Any]] = {}
                for forecast in forecasts:
                    segment = (forecast.league, forecast.market, forecast.period, forecast.source)
                    report = reports.get(segment)
                    if report is None:
                        continue
                    eligibility = gate_forecast(
                        forecast, report=report, league=league,
                        prior_roi=_market_prior_roi(forecast, prior_roi, prior_roi_by_market),
                        policy=policy_arm,
                        calibrated_probability=normalised.get(id(forecast)),
                        lane_profit=lane_profit,
                    )
                    scored[forecast.game_id + "|" + str(forecast.market) + "|"
                           + str(forecast.selection) + "|"
                           + str(forecast.line) + "|"
                           + (forecast.book.book if forecast.book else "")] = {
                        "hard": list(eligibility.get("hard_reasons") or []),
                        "eligible": bool(eligibility.get("acca_eligible")),
                        "p_cal": forecast.calibrated_probability,
                    }
                scored_n_by_arm[arm] = len(scored)
                arm_state[arm] = {
                    "scored": scored,
                    "calibration_is_cold": bool(calibration_is_cold),
                    "reports": reports,
                }
                if lane_is_cold:
                    research_only_days[arm].append(day)
                for segment, report in reports.items():
                    key = "|".join(segment)
                    slot = per_segment_brier.setdefault(
                        key, {"A": {}, "B": {}, "segment_days": 0})
                    slot[arm] = {
                        "brier": report.brier,
                        "n_games": report.n_games,
                        "sufficient": bool(report.sufficient),
                        "beats_book": report.beats_book,
                    }

            a_state, b_state = arm_state["A"], arm_state["B"]
            for leg in day_legs:
                row = leg["row"]
                key = (str(row.get("game_id") or "") + "|" + str(row.get("market")) + "|"
                       + str(row.get("selection")) + "|"
                       + str(row.get("line")) + "|"
                       + str((row.get("book") or {}).get("book") or ""))
                a = a_state["scored"].get(key)
                b = b_state["scored"].get(key)
                if a is None or b is None:
                    uncalibrated += 1
                    continue
                if a["eligible"]:
                    eligible["A"] += 1
                if b["eligible"]:
                    eligible["B"] += 1
                a_hard, b_hard = set(a["hard"]), set(b["hard"])
                for gate in GATES:
                    if gate in a_hard and gate not in b_hard:
                        transitions[gate]["A_only_blocked_to_eligible"] += 1
                    if gate in b_hard and gate not in a_hard:
                        transitions[gate]["B_only_eligible_to_blocked"] += 1
                stored_p = row.get("calibrated_probability")
                p_a = a.get("p_cal")
                if isinstance(stored_p, (int, float)) and isinstance(p_a, (int, float)):
                    delta = abs(float(p_a) - float(stored_p))
                    baseline["n"] += 1
                    baseline["max_abs_delta"] = max(baseline["max_abs_delta"], delta)
                    if delta <= 1e-6:
                        baseline["within_1e_6"] += 1
                    if delta > 0.01:
                        baseline["beyond_0p01"] += 1
            per_day.append({
                "day": day,
                "legs_scored": {"A": scored_n_by_arm.get("A", 0),
                                "B": scored_n_by_arm.get("B", 0)},
                "calibration_is_cold": {"A": a_state["calibration_is_cold"],
                                        "B": b_state["calibration_is_cold"]},
            })

        ev_row = {
            "A_only_blocked_to_eligible": sum(transitions[g]["A_only_blocked_to_eligible"]
                                              for g in EV_VARIANTS),
            "B_only_eligible_to_blocked": sum(transitions[g]["B_only_eligible_to_blocked"]
                                              for g in EV_VARIANTS),
        }
        out.update({
            "days": [d for d, _ in days],
            "eligible_legs": eligible,
            "eligible_leg_change_pct": (
                100.0 * (eligible["B"] - eligible["A"]) / eligible["A"]
                if eligible["A"] else None
            ),
            "transitions": transitions,
            "non_positive_expected_value_star": ev_row,
            "research_only_days": research_only_days,
            "research_only_flip": research_only_days["A"] != research_only_days["B"],
            "per_segment_brier": per_segment_brier,
            "baseline_check": baseline,
            "uncalibrated_legs": uncalibrated,
            "per_day": per_day,
        })
        material = (
            (out["eligible_leg_change_pct"] is not None and abs(out["eligible_leg_change_pct"]) > 10.0)
            or out["research_only_flip"]
        )
        out["material_by_preregistered_rule"] = bool(material)
        return out
    finally:
        store_a.close()
        store_b.close()


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="localdata/bullion.db")
    ap.add_argument("--localdata", default="localdata")
    ap.add_argument("--out", default="localdata/_backfill/gate_leak_audit.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    db_copy = Path("/tmp/bullion_gateleak_copy.db")
    copy_db(Path(args.db), db_copy)
    localdata = Path(args.localdata)

    results = {}
    for lane in LANES:
        results[lane] = audit_lane(lane, db_copy, localdata)
        r = results[lane]
        print(f"[{lane}] legs={r.get('receipt_legs', 0):4d} days={r.get('receipt_days', 0):3d} "
              f"obs={r.get('calibration_observations', '-')}")

    material_lanes = [lane for lane, r in results.items() if r.get("material_by_preregistered_rule")]
    summary = {
        "schema_version": "bullion.gate_leak_audit",
        "arms": {
            "A": "production calibration_observations (unfiltered)",
            "B": "AND (provenance IS NULL OR provenance='live')",
        },
        "materiality_rule": "any lane with |eligible-leg change| > 10% OR any research_only flip",
        "material_lanes": material_lanes,
        "material": bool(material_lanes),
        "lanes": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    print(f"\npack: {out} ({out.stat().st_size} bytes)")
    print(f"MATERIALITY (pre-registered rule): {'MATERIAL — ' + str(material_lanes) if material_lanes else 'NOT MATERIAL'}")
    if args.json:
        print(json.dumps(summary, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
