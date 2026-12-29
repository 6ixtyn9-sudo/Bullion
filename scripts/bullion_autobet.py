#!/usr/bin/env python3
"""Bullion Autobet: one daily cross-league paper ticket from Bullion's frozen pools.

Port of Ma_Golide_Satellites scripts/magolide_ticket.py, adapted to Bullion's
per-lane auto_tickets candidate_pool (localdata/<lane>/auto_tickets_*.json).
Like Magolide, it is paper, stdlib-only, and recomputed from committed
evidence on every run — no state file.

Pool:
  Every frozen candidate_pool row of the date the lane's own ticket gate
  admitted (``acca_eligible``: no hard reason of any kind) with a two-sided
  named-book price >= --min-leg-odds and claimed value p*price-1 <=
  lane's max_claimed_ev (0.15). Uses calibrated_probability if present
  else raw_probability. Market probability p_market is devigged from
  book.side_prices (fallback to 1/price if needed, rarely).

Selection (dynamic, walk-forward, nothing hard-coded):
  Claimed edge is not used directly. Per (lane, market) class edge
  = mean(outcome - p_market) shrunk by its own SE: believed = mean * tau^2/(tau^2+se^2)
  with tau = EDGE_PRIOR_SD (4.0 pts). Each leg priced as p_adj = p_market + believed/100,
  ev = p_adj*price-1, qualifies when ev >= a*MIN_EV where a = clip(1 - GAIN*recent_ROI) over WINDOW.
  Ranked by ev (EDGE), by edge (MODEL), by p_market (BANKER). One per game,
  combined <= MAX_COMBINED, legs < MAX_LEGS, every leg frozen before earliest tip.

  Three cards so ledger can tell hypotheses apart:
    MODEL  top model confidence after subtracting the cell's realised edge, up to 5 legs
             (raw claimed edge before MODEL_FADE_FROM, so past receipts reproduce)
    BANKER 3 favourites market 60%+
    EDGE   legs whose cell's results so far, taken at face value, clear the bar after
             the vig (EDGE_OBSERVED_FROM onward; before it, on the shrunk edge only)

  Six freezes a day: 10:00, 15:00, 18:00, 23:00, 23:30, 24:00 UTC (24 = 00:00 next day).
  At each freeze, from legs frozen by then and still to tip after it, each
  card places up to --tickets-per-freeze tickets (default 3, matches per-lane limit);
  no game on two tickets in a day. Early date
  like 2026-12-08 with ~9 pending legs re-composes as new freezes arrive.

Usage:
  python3 scripts/bullion_autobet.py --localdata localdata
  python3 scripts/bullion_autobet.py --write --localdata localdata
  python3 scripts/bullion_autobet.py --backfill --localdata localdata
  ALLOW_BULLION_WRITES=true python3 scripts/bullion_autobet.py --write
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import random
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Container, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
# ``bar_sweep`` borrows the repo's clustered bootstrap from the calibration trial;
# a tick never calls it, but the import has to resolve when tests load this file
# by path as well as when the tick runs it as a script.
sys.path.insert(0, str(ROOT / "scripts"))

from bullion.calibration import devig_probability  # noqa: E402
from bullion.placed import append_log, card_totals, placed_tickets, read_log  # noqa: E402
from bullion.replay import load_evidence  # noqa: E402
from bullion.tickets import PAPER_BANK_UNITS, pick_line  # noqa: E402  (existing machinery, no new module)

TICKET_DIR = "bullion"

#: The European boards. Everything else in the vault is North American, so the
#: split is worth counting: a soccer-heavy card means a soccer-heavy slate, and a
#: reader deserves to see which of the two they are looking at.
SOCCER_LEAGUES = frozenset({"eng.1", "esp.1", "ita.1", "ger.1", "fra.1", "uefa.champions", "uefa.europa"})
_VERDICT_Z = 3.0
_OUTCOME_SD_PP = 50.0
_MIN_CELL_LEGS = 10
FREEZES: Tuple[Tuple[str, str], ...] = (
    ("midday", "midday_freeze_hour"),
    ("afternoon", "afternoon_freeze_hour"),
    ("prime", "prime_freeze_hour"),
    ("evening", "evening_freeze_hour"),
    ("night", "night_freeze_hour"),
    ("late", "late_freeze_hour"),
)
#: Optional seventh slot between the afternoon and prime freezes. The gap it
#: fills is real: on 2026-12-19 a Serie A total was observed at 15:55 for a
#: 17:00 kickoff, so it was after the 15:00 freeze and gone by the 18:00 one —
#: the card could not see a leg the lane had already priced and staked at a
#: claimed +14.4%. ``None`` keeps the six-freeze day exactly as it is.
PRE_EVENING: Tuple[str, str] = ("pre_evening", "pre_evening_freeze_hour")


def freezes_for(rule: "Rule") -> Tuple[Tuple[str, str], ...]:
    """The day's freeze schedule, with the optional pre-evening slot if enabled."""
    hour = getattr(rule, "pre_evening_freeze_hour", None)
    if hour is None:
        return FREEZES
    merged = list(FREEZES) + [PRE_EVENING]
    return tuple(sorted(merged, key=lambda item: float(getattr(rule, item[1]))))
BANKER_MIN_P = 0.60
# MODEL used to rank on raw claimed edge (p - p_market), which never looked at
# results: a lane/market that kept losing kept getting picked as long as the
# model stayed confident. From MODEL_FADE_FROM it ranks on the same shrunk
# realised edge EDGE already uses, so a cell that has lost to the market has
# its probability pulled down and its legs sink in the order.
# Forward-only: dates before this keep the old ranking so every committed
# receipt still reproduces and no already-placed ticket is rewritten.
MODEL_FADE_FROM = "2026-12-14"
# MODEL is retired from this date. The fade above tempered model confidence by
# each lane/market's realised edge, and the evidence says the tempering never
# went far enough. Over 2026-12-09..12-28 the card placed 96 tickets for
# -30.532u at card stakes (20W-76L), and ncaa_m -- 41% of its legs -- read
# -7.45% at z=-2.35 over 567 graded games. The paired test behind that is the
# one this repo already runs: the model's calibrated probability against the
# book's devigged two-sided implied, per game. Over 1,055 games the model is
# worse than the market by 0.01257 Brier (se 0.00293, z=-4.30); the sign holds
# in all three model generations and with ncaa_m removed (z=-2.43). Retiring the
# card is the only action that evidence supports. The legs it would have taken
# are freed for EDGE and BANKER, which is why this is forward-only rather than a
# rewrite: dates before this keep placing MODEL so every committed receipt still
# reproduces and no already-placed ticket changes. Within a freeze the legs free
# up for BANKER only -- EDGE composes first, so it has already taken what it wants
# by the time MODEL would have run.
MODEL_RETIRED_FROM = "2026-12-29"
# EDGE held its bar against the SHRUNK cell edge and placed no ticket in fourteen
# dates: the best cell was at +1.44 pp against the ~3.3 pp the bar needs. From
# EDGE_OBSERVED_FROM the same bar is applied to the edge as OBSERVED (unshrunk,
# still _MIN_CELL_LEGS or more), so the card bets where a cell's results would beat
# the vig if they held up. That is a lead, not a proof. Ranking stays on the shrunk
# value, so a better-evidenced cell goes ahead of a small, noisy one.
# Only the side the model prefers is measured, and only that side is bet. Lanes often
# admit both sides of a game; averaged together they cancel (ncaa_m totals read
# exactly 0.00 over 289 games), and the cell then says nothing about which to back.
# Forward-only, like the fade: EDGE picks first, so an earlier date would also
# change MODEL and BANKER tickets that are already placed.
EDGE_OBSERVED_FROM = "2026-12-24"
# Autobet paper bank — mirrors per-lane daily_pct 25% (src/bullion/tickets.py LIVE_STAKE_* )
AUTOBET_STAKE_MODE = "daily_pct"
AUTOBET_STAKE_FRAC = 0.25
AUTOBET_STARTING_BANK = PAPER_BANK_UNITS


class Rule:
    # class-level defaults so argparse can read Rule.min_ev etc without an instance
    min_ev: float = 0.02
    #: MODEL's own EV floor. 0.0 means "no floor": MODEL only orders legs, so a
    #: late freeze with nothing but negative-EV games still produces a ticket.
    #: On 2026-12-19 the night card took a cfb spread the model rated -28%, the
    #: last of twelve games, because ``max_per_league`` left it the only other one.
    #: Off by default so the ledger stays comparable across the freeze; ``--facets``
    #: reports what turning it on would have done to every card.
    model_min_ev: float = 0.0
    edge_prior_sd: float = 4.0
    gain: float = 2.0
    a_min: float = 0.75
    a_max: float = 1.5
    window: int = 200
    feedback_min: int = 30
    max_legs: int = 5
    max_combined: float = 5.0
    min_leg_odds: float = 1.30
    max_claimed_ev: float = 0.15
    max_per_league: int = 1
    #: Ticket ordering. ``None`` keeps each card's own ordering, which is what
    #: production runs; naming one overrides it for every card so the harness can
    #: ask whether a result is an artefact of the ordering it was built with.
    ranking: Optional[str] = None
    ranking_seed: int = 0
    #: A lane whose own realised record has proven it (shrunk cell edge above
    #: zero at the verdict z) may put this many legs in one ticket instead of
    #: ``max_per_league``. Merit, not volume: a lane earns the extra slot with a
    #: record, and a lane with no record or a losing one keeps the flat cap.
    proven_lane_legs: int = 2
    tickets_per_freeze: int = 3
    allow_singles: bool = True
    midday_freeze_hour: int = 10
    afternoon_freeze_hour: int = 15
    prime_freeze_hour: int = 18
    evening_freeze_hour: int = 23
    night_freeze_hour: float = 23.5
    late_freeze_hour: int = 24

    def __init__(self, min_ev: float = 0.02, model_min_ev: float = 0.0, edge_prior_sd: float = 4.0, gain: float = 2.0, a_min: float = 0.75, a_max: float = 1.5, window: int = 200, feedback_min: int = 30, max_legs: int = 5, max_combined: float = 5.0, min_leg_odds: float = 1.30, max_claimed_ev: float = 0.15, max_per_league: int = 1, proven_lane_legs: int = 2, ranking: Optional[str] = None, ranking_seed: int = 0, tickets_per_freeze: int = 3, allow_singles: bool = True, midday_freeze_hour: int = 10, afternoon_freeze_hour: int = 15, prime_freeze_hour: int = 18, evening_freeze_hour: int = 23, night_freeze_hour: float = 23.5, late_freeze_hour: int = 24, pre_evening_freeze_hour: Optional[float] = None, max_legs_per_lane_per_day: Optional[int] = None, edge_observed_from: Optional[str] = None):
        self.min_ev = min_ev
        self.model_min_ev = model_min_ev
        self.edge_prior_sd = edge_prior_sd
        self.gain = gain
        self.a_min = a_min
        self.a_max = a_max
        self.window = window
        self.feedback_min = feedback_min
        self.max_legs = max_legs
        self.max_combined = max_combined
        self.min_leg_odds = min_leg_odds
        self.max_claimed_ev = max_claimed_ev
        self.max_per_league = max_per_league
        self.ranking = ranking
        self.ranking_seed = ranking_seed
        self.proven_lane_legs = proven_lane_legs
        self.tickets_per_freeze = tickets_per_freeze
        self.allow_singles = allow_singles
        self.midday_freeze_hour = midday_freeze_hour
        self.afternoon_freeze_hour = afternoon_freeze_hour
        self.prime_freeze_hour = prime_freeze_hour
        self.evening_freeze_hour = evening_freeze_hour
        self.night_freeze_hour = night_freeze_hour
        self.late_freeze_hour = late_freeze_hour
        self.pre_evening_freeze_hour = pre_evening_freeze_hour
        # Off by default. The card already refuses two legs from one fixture on a
        # day (``used_games``), but nothing stops twelve legs from two lanes: on
        # 2026-12-19, 12 of 14 legs sat on nhl and ncaa_m. A lane cap is the same
        # reasoning one level up, and it costs diversification to buy it.
        self.max_legs_per_lane_per_day = max_legs_per_lane_per_day
        #: First date of EDGE's observed-edge rule; ``None`` is the committed switch.
        #: A replay sets it earlier to rehearse the rule on dates that predate it.
        self.edge_observed_from = edge_observed_from

    def freeze_at(self, name: str, date: str) -> datetime:
        field = dict(freezes_for(self))[name]
        hrs = float(getattr(self, field))
        base = datetime.fromisoformat(date).replace(tzinfo=timezone.utc)
        # support half-hour freezes like 23.5 = 23:30
        whole = int(hrs)
        frac = hrs - whole
        return base + timedelta(hours=whole, minutes=int(round(frac*60)))


class CellStat:
    def __init__(self, n: int, games: int, class_edge_pp: float, raw_class_edge_pp: float, raw_class_edge_se: float, raw_slope: float, market_p: float):
        self.n = n
        self.games = games
        self.class_edge_pp = class_edge_pp
        self.raw_class_edge_pp = raw_class_edge_pp
        self.raw_class_edge_se = raw_class_edge_se
        self.raw_slope = raw_slope
        self.market_p = market_p
        #: The same cell on the model-preferred side only; ``None`` if it has none.
        self.preferred: Optional["CellStat"] = None

    @property
    def lower_bound_pp(self) -> float:
        return self.raw_class_edge_pp - _VERDICT_Z * self.raw_class_edge_se

    @property
    def games_to_verdict(self) -> Optional[int]:
        if self.raw_class_edge_pp <= 0 or self.games < 2:
            return None
        sd_game = self.raw_class_edge_se * math.sqrt(self.games)
        need = (_VERDICT_Z * sd_game / self.raw_class_edge_pp) ** 2
        return max(0, math.ceil(need - 1e-9) - self.games)


def model_prefers(leg: dict) -> bool:
    """The model rates this side above the devigged market price."""
    return leg["p"] > leg["p_market"]


def preferred_stats(stats: Dict[Tuple[str, str], CellStat]) -> Dict[Tuple[str, str], CellStat]:
    """Each cell's record on the model-preferred side: what EDGE reads and bets."""
    return {key: stat.preferred for key, stat in stats.items() if stat.preferred is not None}


def cell_stats(prior_legs: List[dict], prior_sd: float) -> Dict[Tuple[str, str], CellStat]:
    stats = _cell_stats(prior_legs, prior_sd)
    for key, stat in _cell_stats([leg for leg in prior_legs if model_prefers(leg)], prior_sd).items():
        stats[key].preferred = stat
    return stats


def _cell_stats(prior_legs: List[dict], prior_sd: float) -> Dict[Tuple[str, str], CellStat]:
    groups: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
    for leg in prior_legs:
        if leg.get("grade") is not None:
            groups[(leg["league"], leg["market"])].append(leg)
    stats: Dict[Tuple[str, str], CellStat] = {}
    for key, legs in groups.items():
        n = len(legs)
        xs = [leg["edge"] for leg in legs]
        ys = [100.0 * (leg["grade"] - leg["p_market"]) for leg in legs]
        mean = sum(ys) / n
        p_bar = sum(leg["p_market"] for leg in legs) / n
        games = len({leg["game"] for leg in legs})
        se = 100.0 * math.sqrt(max(p_bar * (1 - p_bar), 0.25 * 0.75) / games) if games else 0.0
        mx = sum(xs) / n if n else 0.0
        sxx = sum((x - mx) ** 2 for x in xs) if n >= 3 else 0.0
        slope = sum((x - mx) * (y - mean) for x, y in zip(xs, ys)) / sxx if n >= 3 and sxx > 1e-9 else 0.0
        believed = mean * prior_sd ** 2 / (prior_sd ** 2 + se ** 2) if n >= _MIN_CELL_LEGS else 0.0
        stats[key] = CellStat(n=n, games=games, class_edge_pp=believed, raw_class_edge_pp=mean, raw_class_edge_se=se, raw_slope=slope, market_p=p_bar)
    return stats


def adjusted_value(leg: dict, stat: Optional[CellStat]) -> Tuple[float, float]:
    if stat is None:
        return leg["p_market"], leg["p_market"] * leg["price"] - 1.0
    p_adj = min(0.99, max(0.01, leg["p_market"] + stat.class_edge_pp / 100.0))
    return p_adj, p_adj * leg["price"] - 1.0


def observed_value(leg: dict, stat: Optional[CellStat]) -> Optional[float]:
    """EV if the cell's record so far, unshrunk, were its true edge.

    ``None`` below ``_MIN_CELL_LEGS``: a cell with no record has no lead to follow.
    """
    if stat is None or stat.n < _MIN_CELL_LEGS:
        return None
    p = min(0.99, max(0.01, leg["p_market"] + stat.raw_class_edge_pp / 100.0))
    return p * leg["price"] - 1.0


def model_value(leg: dict, stat: Optional[CellStat]) -> float:
    """Model EV after subtracting how far this lane/market cell has beaten the market.

    The adjustment is the shrunk realised edge (0.0 below _MIN_CELL_LEGS), so a
    cold-start cell keeps its raw model confidence and a cell with a negative
    record has its legs pushed down the MODEL order.
    """
    if stat is None:
        return leg["p"] * leg["price"] - 1.0
    p = min(0.99, max(0.01, leg["p"] + stat.class_edge_pp / 100.0))
    return p * leg["price"] - 1.0


def _pick_line(line: Any, market: str, selection: str) -> Optional[float]:
    """The handicap the picked side carries, from the one place that knows.

    The stored line is home-oriented, so an away spread pick prints its mirror
    (``+7.5``, not ``-7.5``). Delegating keeps the card and the rendered ticket
    from disagreeing about the same convention again.
    """
    return pick_line(line, market, selection)


#: Every reason a leg can fail to reach the card, named at the layer that
#: dropped it. A leg is dropped at the first check it fails, so the reasons are
#: disjoint and the counts add up to every leg the evidence contains.
REJECT_REASONS = {
    "refused_by_lane": "the lane's own ticket gate said no bet",
    "no_price": "the receipt carries no usable selected price",
    "below_odds_floor": "price under rule.min_leg_odds",
    "no_probability": "no calibrated and no raw probability",
    "unparseable": "price or probability is not a number",
    "implausible_claim": "claimed EV over rule.max_claimed_ev",
    "no_market_probability": "cannot devig a market probability",
    "no_time": "no observed_utc or no scheduled_utc",
}

#: Strata the card could in principle stake if the rule in front of them were
#: relaxed: they carry a price and a probability, so composition can use them.
ADMISSIBLE_REASONS = frozenset({"refused_by_lane", "below_odds_floor", "implausible_claim"})


def load_pool(
    localdata: Path,
    rule: Rule,
    *,
    audit: Optional[List[dict]] = None,
    admit: Container[str] = frozenset(),
) -> Tuple[Dict[str, List[dict]], int]:
    """date -> eligible Bullion legs with grade attached.

    ``audit`` collects one record per leg that fails a gate, and ``admit`` names
    the reasons that stay in the pool instead of being dropped. Both default to
    "do nothing", so production behaviour is byte-for-byte what it was: the pool
    a card bets from still refuses everything the lane refused. They exist so
    the harness can see what the card never sees, and can price a rejected
    stratum by replaying with it allowed in.
    """
    pool: Dict[str, List[dict]] = defaultdict(list)
    implausible = 0

    def _reject(reason: str, row: dict, day, price=None, p=None, ev=None) -> bool:
        """Record the drop; return True when the leg should still be skipped."""
        # the first gate fires before price is read, but a census of a rejected
        # stratum is worthless without its price and outcome, so read them here
        if price is None:
            price = (row.get("book") or {}).get("selected_decimal_price")
        if p is None:
            p = row.get("calibrated_probability")
            if p is None:
                p = row.get("raw_probability")
        fid = str(row.get("forecast_id") or row.get("pick_id") or "")
        outcome = day.outcomes_by_fid.get(fid)
        grade = 1.0 if outcome == "win" else 0.0 if outcome == "loss" else None
        if audit is not None:
            audit.append(
                {
                    "reason": reason,
                    "date": day.date,
                    "forecast_id": fid,
                    "league": str(row.get("league") or day.league or day.lane).lower(),
                    "market": str(row.get("market") or "").lower(),
                    "price": float(price) if isinstance(price, (int, float)) else None,
                    "p": float(p) if isinstance(p, (int, float)) else None,
                    "claimed_ev": float(ev) if isinstance(ev, (int, float)) else None,
                    "grade": grade,
                    "admissible": reason in ADMISSIBLE_REASONS,
                }
            )
        return reason not in admit

    # Load via replay evidence (candidate_pool + outcomes)
    # This reads localdata/<lane>/auto_tickets_*.json and performance outcomes
    evidence = load_evidence(localdata)
    # Group outcomes per date already in evidence, but pool is per-row grade
    for day in evidence:
        for row in day.candidate_pool:
            # Admitted means the lane's gate said yes. Rows with no eligibility
            # block are legacy receipts frozen before the gate existed; they keep
            # flowing so an old day still reproduces, but nothing new takes that
            # path.
            elig = row.get("eligibility") or {}
            if elig and not elig.get("acca_eligible") and _reject("refused_by_lane", row, day):
                # The lane's own ticket gate is the only admission with
                # authority here: the card is a betting card, not a second
                # opinion. A refused leg was refused on evidence this file does
                # not re-check (the ROI band, Brier against the named book, the
                # sign of EV), and re-admitting it on a shorter list of "hard"
                # reasons made the card stake exactly what the lanes declined.
                # Measured on 2026-12-09..14: 22 of 22 legs on the last day came
                # from a lane whose own receipt said no bet, and ncaa_m — no bet
                # on 5 of the 6 days — supplied 26 of MODEL's 85 legs and
                # appeared in 26 of its 39 tickets. Dropping refused legs moves
                # MODEL from -14.74u to +6.47u over the same 6 days (39 -> 28
                # tickets) and BANKER from -4.35u to +3.86u.
                # ``sufficient_for_accas`` is not a substitute: it reports that
                # a calibration segment is wide enough, and stays true on legs
                # the gate refused for everything else.
                continue
            book = row.get("book") or {}
            price = book.get("selected_decimal_price")
            if not isinstance(price, (int, float)):
                if _reject("no_price", row, day, price):
                    continue
            elif price < rule.min_leg_odds and _reject("below_odds_floor", row, day, price):
                continue
            # p for autobet: calibrated if available else raw
            p = row.get("calibrated_probability")
            if p is None:
                p = row.get("raw_probability")
            if p is None:
                if _reject("no_probability", row, day, price):
                    continue
            try:
                p = float(p)
                price = float(price)
            except (TypeError, ValueError):
                if _reject("unparseable", row, day, price, p):
                    continue
            if p * price - 1.0 > rule.max_claimed_ev:
                implausible += 1
                if _reject("implausible_claim", row, day, price, p, p * price - 1.0):
                    continue
            # p_market via devig — strict two-sided for EDGE/MODEL, fallback
            # only for BANKER baseline. Using vig-inclusive 1/price for edge
            # selection contaminates claimed edge by ~4.5% (H-03).
            side_prices = book.get("side_prices") or {}
            sel = str(row.get("selection") or "")
            p_market_strict = devig_probability(side_prices, sel, price, allow_single_side_fallback=False)
            p_market_fallback = devig_probability(side_prices, sel, price, allow_single_side_fallback=True)
            if p_market_fallback is None:
                try:
                    p_market_fallback = 1.0 / price
                except ZeroDivisionError:
                    if _reject("no_market_probability", row, day, price, p):
                        continue
            # For pool we store the strict value when available; single-sided
            # legs get the fallback but are marked as fallback for later filter
            p_market = p_market_strict if p_market_strict is not None else p_market_fallback
            is_fallback = p_market_strict is None
            # grade: 1 win, 0 loss, None pending/push
            fid = str(row.get("forecast_id") or row.get("pick_id") or "")
            outcome = day.outcomes_by_fid.get(fid)
            if outcome == "win":
                grade = 1.0
            elif outcome == "loss":
                grade = 0.0
            else:
                grade = None
            # For push, treat as None (void, not win/loss) — Magolide pushes are excluded from grade
            if outcome == "push":
                grade = None
            league = str(row.get("league") or day.league or day.lane).lower()
            market = str(row.get("market") or "").lower()
            game_id = str(row.get("game_id") or "")
            # cutoff is per-leg price observation (book.observed_utc), not
            # lane-wide day.frozen_at. Using the receipt frozen_at made every
            # lane share one cutoff, so midday/afternoon/evening never had legs
            # (H-02). observed_utc is the true cutoff per leg.
            tip = str(row.get("scheduled_utc") or "")
            cutoff = str(book.get("observed_utc") or day.frozen_at)
            if not tip or not cutoff:
                if _reject("no_time", row, day, price, p):
                    continue
            pool[day.date].append({
                "league": league,
                "date": day.date,
                "game": game_id,
                "home": row.get("home") or "",
                "away": row.get("away") or "",
                "market": market,
                "selection": str(row.get("selection") or "").lower(),
                "line": row.get("line"),
                "price": price,
                "book": book.get("book") or "unknown",
                "p": p,
                "p_market": float(p_market),
                "edge": (p - float(p_market)) * 100.0,
                "cutoff": cutoff,
                "tip": tip,
                "grade": grade,
                "is_fallback": is_fallback,
                "badge": None,
                "close": None,
                "forecast_id": fid,
            })
    return {d: legs for d, legs in pool.items()}, implausible


BANKER_MIN_P = 0.60


#: What EDGE's header said while its bar was on the shrunk edge. Kept so a card for
#: one of those dates still describes the rule it was composed under.
EDGE_RULE_BEFORE_OBSERVED = "only legs whose lane/market has proven an edge over the market; otherwise no bet"


class CardSpec:
    def __init__(self, key: str, title: str, rule: str, max_legs: Optional[int] = None, min_legs: Optional[int] = None):
        self.key = key
        self.title = title
        self.rule = rule
        self.max_legs = max_legs
        self.min_legs = min_legs


CARDS = (
    CardSpec("edge", "EDGE", "the model's side, in lanes/markets where that side's results so far would beat the vig if they held up; a lead, not a proven edge"),
    CardSpec("model", "MODEL", "the model's most confident calls, tempered by each lane/market's realised edge, one per game, up to 5 legs, combined odds \u2264 5.00", min_legs=2),
    CardSpec("banker", "BANKER", f"a market baseline, not a model: favourites at {BANKER_MIN_P:.0%}+ market chance, 3 per ticket, expected to lose the vig", max_legs=3, min_legs=2),
)


def _leg_cap(leg: dict, stats: Dict[Tuple[str, str], CellStat], rule: Rule) -> int:
    """Legs this lane may put in ONE ticket: the flat cap, or two if proven.

    ``lower_bound_pp`` is the cell's own record at the verdict z, so the extra
    slot is earned by evidence and not by how many fixtures a league happens to
    play. Size is deliberately not the trigger: ncaa_m plays the most games in
    this warehouse and was the lane that most needed holding to one.
    """
    base = rule.max_per_league
    if not rule.proven_lane_legs or rule.proven_lane_legs <= base:
        return base
    stat = stats.get((leg["league"], leg["market"]))
    if stat is not None and stat.lower_bound_pp > 0.0:
        return rule.proven_lane_legs
    return base


#: Named orderings a ticket builder can use. ``card`` is not in here: it means
#: "each card's own ordering", the production path, and is the baseline every
#: other ordering is measured against. ``random`` is a seeded permutation.
#:
#: Sorting by a key is enough to express most orderings, including a barbell:
#: ranking by distance from a central price brings the cheapest and the longest
#: legs to the front, so a ticket is built from both ends at once instead of
#: from a band in the middle.
RANKINGS: Dict[str, Callable[[dict], float]] = {
    "ev": lambda leg: -leg.get("ev", 0.0),
    "edge": lambda leg: -leg.get("edge", 0.0),
    "price": lambda leg: -leg.get("price", 1.0),
    "short_price": lambda leg: leg.get("price", 1.0),
    "prob": lambda leg: -leg.get("p", 0.0),
    "market_prob": lambda leg: -leg.get("p_market", 0.0),
    "barbell": lambda leg: -abs(leg.get("price", 1.0) - 2.0),
    "barbell_wide": lambda leg: -abs(leg.get("price", 1.0) - 3.0),
}

RANKING_NAMES: Tuple[str, ...] = tuple(sorted(RANKINGS)) + ("random",)


def _stable_hash(text: str) -> float:
    """Deterministic across processes, unlike hash() on str."""
    import zlib

    return float(zlib.crc32(text.encode("utf-8")))


def _ranking_key(name: str, seed: int = 0):
    """Sort key for a named ordering; raises on an unknown name."""
    if name == "random":
        return lambda leg: _stable_hash(f"{seed}:{leg.get('forecast_id') or leg.get('game')}")
    try:
        return RANKINGS[name]
    except KeyError as exc:  # a typo must not quietly become the production ordering
        raise ValueError(f"unknown ranking {name!r}; known: card, {', '.join(RANKING_NAMES)}") from exc


def edge_observed_from(rule: Rule) -> str:
    return getattr(rule, "edge_observed_from", None) or EDGE_OBSERVED_FROM


def compose(legs: List[dict], stats: Dict[Tuple[str, str], CellStat], rule: Rule, spec: CardSpec, a: float = 1.0):
    observed = spec.key == "edge" and any(str(leg.get("date") or "") >= edge_observed_from(rule) for leg in legs)
    if observed:
        legs = [leg for leg in legs if model_prefers(leg)]
        stats = preferred_stats(stats)
    for leg in legs:
        leg["p_adj"], leg["ev"] = adjusted_value(leg, stats.get((leg["league"], leg["market"])))
    ranking = getattr(rule, "ranking", None)
    def _vig_metric(leg: dict) -> float:
        return float(leg["ev"])

    def _model_metric(leg: dict) -> float:
        if "model_ev" in leg:
            return float(leg["model_ev"])
        return float(leg.get("edge") or 0.0) / 100.0

    metric = _vig_metric
    if spec.key == "edge":
        threshold, keep = a * rule.min_ev, (lambda leg: True)
        if observed:

            def metric(leg: dict) -> float:
                value = observed_value(leg, stats.get((leg["league"], leg["market"])))
                return -math.inf if value is None else value

    elif spec.key == "model":
        # MODEL used to have no floor at all: it ordered legs and never refused
        # one, so a thin late board was staked regardless of what the model
        # thought. ``model_min_ev`` at 0 keeps that (the default, and what every
        # receipt in the vault was built with); above 0 the card refuses a leg
        # whose model EV is negative, and a freeze with no qualifying leg is a
        # no bet instead of a ticket.
        floor = float(getattr(rule, "model_min_ev", 0.0) or 0.0)
        threshold = a * floor if floor else None

        def keep(leg: dict) -> bool:  # noqa: ARG001  (MODEL refuses nothing here)
            return True

        # The floor is on the number MODEL ranks on, not on ``ev``: ``ev`` is the
        # vig-adjusted market value every leg is slightly negative on, so flooring
        # on it refused the entire card (measured: 63 -> 0 tickets). Before
        # MODEL_FADE_FROM the ranking is the raw claimed edge in percentage
        # points, so the floor follows the ranking into that scale rather than
        # silently meaning "no card" for the first five days.
        metric = _model_metric
    else:
        threshold, keep = None, (lambda leg: leg["p_market"] >= BANKER_MIN_P)
    if ranking:
        rank = _ranking_key(ranking, int(getattr(rule, "ranking_seed", 0) or 0))
    elif spec.key == "edge":
        rank = lambda leg: -leg["ev"]  # noqa: E731
    elif spec.key == "model":
        if any(str(leg.get("date") or "") >= MODEL_FADE_FROM for leg in legs):
            for leg in legs:
                leg["model_ev"] = model_value(leg, stats.get((leg["league"], leg["market"])))
            rank = lambda leg: -leg["model_ev"]  # noqa: E731
        else:
            rank = lambda leg: -leg["edge"]  # noqa: E731
    else:
        rank = lambda leg: -leg["p_market"]  # noqa: E731
    best_per_game: Dict[str, dict] = {}
    for leg in legs:
        # H-03: single-sided fallback legs have vig and must not drive EDGE/MODEL
        if leg.get("is_fallback") and spec.key in ("edge", "model"):
            continue
        if not keep(leg) or (threshold is not None and metric(leg) < threshold):
            continue
        cur = best_per_game.get(leg["game"])
        if cur is None or rank(leg) < rank(cur):
            best_per_game[leg["game"]] = leg
    ranked = sorted(best_per_game.values(), key=rank)
    position = {id(leg): i for i, leg in enumerate(ranked)}
    chosen: List[dict] = []
    combined = 1.0
    for leg in ranked:
        if len(chosen) >= (spec.max_legs or rule.max_legs):
            break
        if combined * leg["price"] > rule.max_combined:
            continue
        # Diversification: cap picks per league, raised only where that lane's
        # own realised record has proven an edge over the market.
        cap = _leg_cap(leg, stats, rule)
        if cap is not None and cap > 0:
            if sum(1 for c in chosen if c["league"] == leg["league"]) >= cap:
                continue
        cutoffs = [c["cutoff"] for c in chosen] + [leg["cutoff"]]
        tips = [c["tip"] for c in chosen] + [leg["tip"]]
        # max cutoff must be before min tip
        try:
            max_cut = max(cutoffs) if cutoffs else leg["cutoff"]
            min_tip = min(tips) if tips else leg["tip"]
            # parse as UTC
            from datetime import datetime

            def _utc(v: str):
                try:
                    return datetime.fromisoformat(v.replace("Z", "+00:00"))
                except Exception:
                    return None

            mc = _utc(max_cut)
            mt = _utc(min_tip)
            if mc and mt and mc >= mt:
                continue
        except Exception:
            pass
        leg["field_games"] = len(ranked)
        leg["field_rank"] = position.get(id(leg))
        chosen.append(leg)
        combined *= leg["price"]
    return chosen, combined, [leg for leg in legs if leg.get("ev", -1) > 0]


def settle(legs: List[dict], combined: float) -> Optional[float]:
    if not legs:
        return None
    grades = [leg["grade"] for leg in legs]
    if any(g == 0.0 for g in grades):
        return -1.0
    if any(g is None for g in grades):
        return None
    return combined - 1.0


def leg_profit(leg: dict) -> Optional[float]:
    if leg["grade"] is None:
        return None
    return leg["price"] - 1.0 if leg["grade"] == 1.0 else -1.0


def controller_multiplier(leg_profits: List[float], rule: Rule) -> float:
    if len(leg_profits) < rule.feedback_min:
        return 1.0
    recent = leg_profits[-rule.window :]
    roi = sum(recent) / len(recent) if recent else 0.0
    return min(rule.a_max, max(rule.a_min, 1.0 - rule.gain * roi))


def _utc(v: Any) -> Optional[datetime]:
    try:
        p = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return p if p.tzinfo else p.replace(tzinfo=timezone.utc)


def _frozen_before_and_tipping_after(leg: dict, at: datetime) -> bool:
    c, t = _utc(leg.get("cutoff")), _utc(leg.get("tip"))
    return c is not None and t is not None and c <= at and t > at


def _number_word(n: int) -> str:
    return {2: "two", 3: "three", 4: "four"}.get(n, str(n))


def _freeze_label(hour: float) -> str:
    h = int(hour) % 24
    m = int(round((hour - int(hour))*60))
    clock = f"{h:02d}:{m:02d}"
    return f"{clock} UTC next day" if hour >= 24 else f"{clock} UTC"


def _allocate_daily_pct(bank: float, n: int, stake_frac: float = AUTOBET_STAKE_FRAC) -> List[float]:
    """Mirror src/bullion/tickets._allocate_live_stakes daily_pct — single point of truth is tickets.py."""
    if n == 0 or bank <= 0:
        return [0.0] * n
    budget = bank * float(stake_frac)
    return [budget / n] * n


def walk_forward(
    pool: Dict[str, List[dict]],
    rule: Rule,
    *,
    starting_bank: float = AUTOBET_STARTING_BANK,
    stake_frac: float = AUTOBET_STAKE_FRAC,
) -> List[dict]:
    leg_profits: List[float] = []
    prior: List[dict] = []
    record: List[dict] = []
    # per-card paper banks — mirrors per-lane PAPER_BANK_UNITS, 25% daily deployment
    banks: Dict[str, float] = {spec.key: float(starting_bank) for spec in CARDS}
    for date in sorted(pool):
        stats = cell_stats(prior, rule.edge_prior_sd)
        a = controller_multiplier(leg_profits, rule)
        used_games: set = set()
        lane_used: Dict[str, int] = {}
        cards: Dict[str, dict] = {spec.key: {"tickets": []} for spec in CARDS}
        freezes: Dict[str, dict] = {}
        for freeze, _field in freezes_for(rule):
            at = rule.freeze_at(freeze, date)
            open_at = [leg for leg in pool[date] if leg["game"] not in used_games and _frozen_before_and_tipping_after(leg, at)]
            lane_cap = getattr(rule, "max_legs_per_lane_per_day", None)
            if lane_cap is not None and lane_cap > 0:
                open_at = [leg for leg in open_at if lane_used.get(leg["league"], 0) < lane_cap]
            freezes[freeze] = {
                "utc": _freeze_label(getattr(rule, _field)),
                "legs": len(open_at),
                "games": len({leg["game"] for leg in open_at}),
            }
            for spec in CARDS:
                if spec.key == "model" and date >= MODEL_RETIRED_FROM:
                    # Retired: no ticket, and the legs stay in ``remaining`` for
                    # BANKER, which composes after MODEL. EDGE already ran. See
                    # MODEL_RETIRED_FROM for the evidence; the card still renders
                    # its history below.
                    continue
                # generate up to tickets_per_freeze tickets per spec per freeze (bullion diversified)
                remaining = list(open_at)
                tickets_this_freeze = 0
                # respect Rule.tickets_per_freeze (default 3 to match per-lane limit)
                cap = getattr(rule, "tickets_per_freeze", 1) or 1
                for _ in range(cap):
                    chosen, combined, _ = compose(remaining, stats, rule, spec, a)
                    if not chosen:
                        break
                    if spec.min_legs is not None and len(chosen) < spec.min_legs:
                        # BANKER 3-leg only: don't emit short tickets, try next combination by consuming best leg?
                        # Skip this short acca and stop for this spec/freeze if cannot fill min — avoids 1-2 leg BANKER
                        break
                    if len(chosen) == 1 and not rule.allow_singles:
                        break
                    flat_profit = settle(chosen, combined)
                    cards[spec.key]["tickets"].append({"freeze": freeze, "legs": chosen, "combined": combined, "profit": flat_profit, "stake": None, "bank_before": None, "bank_after": None})
                    used_games.update(leg["game"] for leg in chosen)
                    for leg in chosen:
                        lane_used[leg["league"]] = lane_used.get(leg["league"], 0) + 1
                    if lane_cap is not None and lane_cap > 0:
                        # Refill against the cap, not only against ``used_games``:
                        # the next ticket in this freeze composes from ``remaining``.
                        remaining = [
                            leg for leg in remaining if lane_used.get(leg["league"], 0) < lane_cap
                        ]
                        open_at = [
                            leg for leg in open_at if lane_used.get(leg["league"], 0) < lane_cap
                        ]
                    remaining = [leg for leg in remaining if leg["game"] not in used_games]
                    open_at = [leg for leg in open_at if leg["game"] not in used_games]
                    tickets_this_freeze += 1
                    if not remaining:
                        break
        # --- staking: locked per-freeze so a placed bet never changes ---
        # Old: daily_pct 25% split among *all* tickets that day -> adding late tickets retro-shrinks evening stakes.
        # New: 25% split per freeze (budget_per_freeze = 25% / 4 freezes). Evening's 3 tickets keep their
        # stake even when late adds 3 more. Total day may be <25% if some freezes have no legs, which is
        # expected and matches write-once per-lane semantics. This fixes "what if I had placed a bet".
        for spec in CARDS:
            tickets = cards[spec.key]["tickets"]
            if not tickets:
                continue
            bank_before = banks[spec.key]
            # group by freeze, lock stake per freeze
            from collections import defaultdict
            by_freeze: dict = defaultdict(list)
            for tt in tickets:
                by_freeze[tt["freeze"]].append(tt)
            # fixed budget per freeze = 25% / 4 freezes (stable, never retro-changed)
            budget_per_freeze = bank_before * stake_frac / len(freezes_for(rule))
            for batch in by_freeze.values():
                k = len(batch)
                if k == 0:
                    continue
                stakes = _allocate_daily_pct(budget_per_freeze, k, stake_frac=1.0)  # already a per-freeze budget
                # _allocate_daily_pct expects bank*frac, we pass budget_per_freeze as bank with frac 1.0
                # simplify: each ticket gets budget_per_freeze / k
                per_ticket = budget_per_freeze / k if k else 0.0
                for ticket in batch:
                    stake = float(per_ticket)
                    ticket["stake"] = round(stake, 6)
                    ticket["bank_before"] = round(bank_before, 6)
                    if ticket["profit"] is not None:
                        if ticket["profit"] < 0:
                            ticket["profit"] = round(-stake, 6)
                        else:
                            ticket["profit"] = round(stake * (ticket["combined"] - 1.0), 6)
            realised = sum(t["profit"] for t in tickets if t["profit"] is not None)
            banks[spec.key] = max(1e-9, bank_before + realised)
            for ticket in tickets:
                ticket["bank_after"] = round(banks[spec.key], 6)
        # keep per-date snapshot of banks for render/harness
        banks_snapshot = {k: round(v, 6) for k, v in banks.items()}
        edge_settled = [t for t in cards["edge"]["tickets"] if t["profit"] is not None]
        if edge_settled:
            for ticket in edge_settled:
                leg_profits.extend(leg_profit(leg) for leg in ticket["legs"] if leg_profit(leg) is not None)
        else:
            # M-02: when EDGE starves (cold n<10), let MODEL inform the bar
            # so the threshold doesn't stay loose forever. Uses existing
            # mechanism, no new state.
            for ticket in cards["model"]["tickets"]:
                if ticket["profit"] is not None:
                    leg_profits.extend(leg_profit(leg) for leg in ticket["legs"] if leg_profit(leg) is not None)
        for leg in pool[date]:
            leg.setdefault("ev", leg["p_market"] * leg["price"] - 1.0)
        positive = sum(1 for leg in pool[date] if leg["ev"] > 0.0)
        record.append({"date": date, "a": a, "cards": cards, "freezes": freezes, "positive": positive, "pool": len(pool[date]), "stats": stats, "threshold": a * rule.min_ev, "banks": banks_snapshot, "bank_before": dict(banks_snapshot)})
        prior.extend(leg for leg in pool[date] if leg["grade"] is not None)
    return record


#: The floor a reader most likely means when asking what MODEL would do with one:
#: ``min_ev``, the number EDGE already applies to every leg it considers.
MODEL_FLOOR_CANDIDATE = 0.02


def _card_facets(record: List[dict], key: str) -> dict:
    """Everything the record knows about one card, counted rather than described."""
    tickets = [t for r in record for t in r["cards"][key]["tickets"]]
    settled = [t for t in tickets if t["profit"] is not None]
    legs = [leg for t in settled for leg in t["legs"]]
    won = sum(1 for leg in legs if leg["grade"] == 1.0)
    lost = sum(1 for leg in legs if leg["grade"] == 0.0)
    negative_legs = [leg for leg in legs if (leg.get("model_ev") or 0.0) < 0.0]
    all_negative = [
        t
        for t in settled
        if t["legs"] and all((leg.get("model_ev") or 0.0) < 0.0 for leg in t["legs"])
    ]
    unit_total = sum(t["profit"] for t in settled)
    narrow = [leg for leg in legs if (leg.get("field_games") or 0) <= 3]
    fields = sorted(leg["field_games"] for leg in legs if leg.get("field_games"))
    by_league = defaultdict(int)
    for leg in legs:
        by_league[leg["league"]] += 1
    soccer = sum(n for lg, n in by_league.items() if lg in SOCCER_LEAGUES)
    return {
        "leagues": dict(sorted(by_league.items(), key=lambda kv: (-kv[1], kv[0]))),
        "soccer_legs": soccer,
        "soccer_share": (soccer / len(legs)) if legs else None,
        "days": len({r["date"] for r in record if r["cards"][key]["tickets"]}),
        "tickets": len(tickets),
        "settled": len(settled),
        "won_tickets": sum(1 for t in settled if t["profit"] > 0),
        "units": unit_total,
        "flat": sum(_flat(t) for t in settled),
        "legs": len(legs),
        "leg_won": won,
        "leg_lost": lost,
        "leg_roi": (
            sum((leg["price"] - 1.0 if leg["grade"] == 1.0 else -1.0) for leg in legs) / len(legs)
            if legs
            else None
        ),
        "negative_legs": len(negative_legs),
        "negative_won": sum(1 for leg in negative_legs if leg["grade"] == 1.0),
        "negative_lost": sum(1 for leg in negative_legs if leg["grade"] == 0.0),
        "all_negative_tickets": len(all_negative),
        "all_negative_units": sum(t["profit"] for t in all_negative),
        "narrow_legs": len(narrow),
        "field_median": fields[len(fields) // 2] if fields else None,
    }


def facets(record: List[dict], pool: Dict[str, List[dict]], rule: Rule, *, floor: Optional[float] = None) -> str:
    """Per-card census plus what an EV floor on MODEL would have changed.

    Every number here is recomputable from the same record the card is built
    from: a leg the model rates negative, a ticket made only of those, a leg
    chosen when three games were all that was left. The shadow run repeats the
    walk-forward with the floor on, so "what would it have done" is a
    measurement rather than an opinion.
    """
    floor = MODEL_FLOOR_CANDIDATE if floor is None else float(floor)
    out: List[str] = []
    current = float(getattr(rule, "model_min_ev", 0.0) or 0.0)
    dates = [r["date"] for r in record]
    span = f"{dates[0]}..{dates[-1]} ({len(dates)} dates)" if dates else "no dates"
    out.append(
        f"FACETS · {span} · MODEL floor in force {current:+.3f} (0 = none) · "
        f"composed {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"
    )
    offered = [leg for d in dates for leg in pool.get(d, [])]
    offered_soccer = sum(1 for leg in offered if leg["league"] in SOCCER_LEAGUES)
    out.append(
        f"SLATE   pool {len(offered)} legs over {len(dates)} dates · soccer {offered_soccer} "
        f"({offered_soccer / len(offered) * 100 if offered else 0:.0f}%) · "
        f"{sum(1 for d in dates if any(leg['league'] in SOCCER_LEAGUES for leg in pool.get(d, [])))} "
        f"of {len(dates)} dates offered any"
    )
    out.append("")
    for spec in CARDS:
        f = _card_facets(record, spec.key)
        roi = "n/a" if f["leg_roi"] is None else f"{f['leg_roi'] * 100:+.1f}%"
        out.append(
            f"{spec.key:<7} {f['days']} of {len(record)} dates staked · {f['tickets']} tickets "
            f"({f['settled']} settled, {f['won_tickets']} won) · {f['units']:+.3f}u at card stakes · "
            f"{f['flat']:+.3f}u at 1u a ticket"
        )
        out.append(
            f"        {f['legs']} legs · {f['leg_won']}W-{f['leg_lost']}L · leg ROI {roi}"
        )
        if f["legs"]:
            mix = " ".join(f"{lg}:{n}" for lg, n in f["leagues"].items())
            out.append(
                f"        leagues {mix} · soccer {f['soccer_legs']} of {f['legs']} "
                f"({f['soccer_share'] * 100:.0f}%)"
            )
        if f["legs"]:
            share = f["negative_legs"] / f["legs"]
            out.append(
                f"        chosen with model EV < 0: {f['negative_legs']} ({share:.0%}) · "
                f"{f['negative_won']}W-{f['negative_lost']}L"
            )
            out.append(
                f"        tickets built only from those: {f['all_negative_tickets']} · "
                f"{f['all_negative_units']:+.3f}u of {f['units']:+.3f}u"
            )
            out.append(
                f"        chosen from a field of <=3 games: {f['narrow_legs']} · "
                f"median field {f['field_median']} games"
            )
    shadow_rule = Rule(**{**{k: getattr(rule, k) for k in _rule_fields()}, "model_min_ev": floor})
    # The shadow run writes ``model_ev``/``field_games``/``field_rank`` on the legs
    # it composes, so it must not share them with the card: a census that mutates
    # the record it describes also makes itself unreadable run to run.
    shadow = walk_forward(copy.deepcopy(pool), shadow_rule)
    out.append("")
    out.append(f"WITH MODEL floor {floor:+.3f} (a x {shadow_rule.model_min_ev:.3f})")
    for spec in CARDS:
        before = _card_facets(record, spec.key)
        after = _card_facets(shadow, spec.key)
        if spec.key != "model" and after["units"] == before["units"] and after["legs"] == before["legs"]:
            out.append(f"{spec.key:<7} unchanged · {after['tickets']} tickets · {after['units']:+.3f}u")
            continue
        out.append(
            f"{spec.key:<7} {before['tickets']} -> {after['tickets']} tickets · "
            f"{before['units']:+.3f}u -> {after['units']:+.3f}u "
            f"({after['units'] - before['units']:+.3f}) · "
            f"legs {before['legs']} -> {after['legs']} · "
            f"negative-EV legs {before['negative_legs']} -> {after['negative_legs']}"
        )
    return "\n".join(out)


#: ``min_ev`` grid for ``--bar-sweep``. 0.02 is production, so the anchor row is
#: the committed card itself; the negative arms are not proposals, they exist to
#: find where the card starts firing at all, which is the first thing to know
#: before arguing about where its bar belongs.
BAR_ARMS: Tuple[float, ...] = (0.02, 0.01, 0.005, 0.0, -0.02, -0.03, -0.04, -0.05)

#: Fixed before the first run, so an arm cannot be re-drawn until it looks good.
BAR_SWEEP_SEED = 20261220


#: Settled bet-days before the bar sweep may call an arm anything but LOW SAMPLE;
#: the same 30 the replay harness uses. Two winning days once read CANDIDATE here.
BAR_MIN_DAYS = 30


def _flat(ticket: dict) -> float:
    """A settled ticket's result per 1u staked. ``profit`` is in card stakes."""
    return ticket["profit"] / ticket["stake"] if ticket.get("stake") else ticket["profit"]


def _daily_units(record: List[dict], key: str) -> List[float]:
    """Settled profit per day that staked, at a flat 1u per ticket."""
    out: List[float] = []
    for row in record:
        settled = [_flat(t) for t in row["cards"][key]["tickets"] if t["profit"] is not None]
        if settled:
            out.append(sum(settled))
    return out


def bar_sweep(
    record: List[dict],
    pool: Dict[str, List[dict]],
    rule: Rule,
    *,
    card: str = "edge",
    arms: Sequence[float] = BAR_ARMS,
) -> str:
    """What the card would have bet at each ``min_ev``, with an interval on each arm.

    The bar is ``a x min_ev`` on ``ev = (p_market + cell_edge) * price - 1``. Through
    twelve dates it admitted nothing, which made "the bar is too high" a claim about
    an empty set. This replays the same pool through the same walk-forward at a grid
    of bars and reports what each arm did, using ``_card_facets`` for the counts so
    the anchor row is the card itself and cannot drift from it.

    Intervals are day-clustered -- tickets within a day share prices and outcomes --
    and MDE80 is printed before the estimate off the repo's own bootstrap, the way
    the calibration sweeps print it.

    The verdict vocabulary refuses the flattering read: an arm that bets nothing is
    NO EVIDENCE rather than NULL, a one-day arm carries no interval, and because the
    production arm bets nothing there is no paired test -- every arm is measured
    against zero, and the output says so instead of dressing a one-sample read as an
    A/B.
    """
    from seed_calibration_trial import MDE80_FACTOR, bootstrap

    current = float(getattr(rule, "min_ev", 0.0) or 0.0)
    dates = [r["date"] for r in record]
    span = f"{dates[0]}..{dates[-1]} ({len(dates)} dates)" if dates else "no dates"
    out: List[str] = [
        f"BAR SWEEP · {card} · bar = a x min_ev · per-day profit, flat 1u · "
        f"{span} · anchor min_ev {current:+.3f} · EDGE's current rule applied from {edge_observed_from(rule)}",
        "",
        f"{'min_ev':>8s} {'tickets':>8s} {'settled':>8s} {'legs':>5s} {'hit':>6s} "
        f"{'days':>5s} {'units':>8s} {'mean/day':>9s} {'95% CI':>18s} {'MDE80':>7s}  verdict",
    ]
    for arm in arms:
        if abs(arm - current) < 1e-12:
            arm_record = record
        else:
            arm_rule = Rule(**{**{k: getattr(rule, k) for k in _rule_fields()}, "min_ev": arm})
            # Same reason ``facets`` deep-copies: the walk-forward writes on the legs
            # it composes, and an arm must not mark the record it is measured against.
            arm_record = walk_forward(copy.deepcopy(pool), arm_rule)
        f = _card_facets(arm_record, card)
        per_day = _daily_units(arm_record, card)
        hit = "n/a"
        if f["leg_won"] + f["leg_lost"]:
            hit = f"{f['leg_won'] / (f['leg_won'] + f['leg_lost']) * 100:.1f}%"
        if not per_day:
            mean, ci, mde, verdict = "n/a", "n/a", "n/a", "NO EVIDENCE"
        elif len(per_day) < 2:
            mean, ci, mde, verdict = f"{per_day[0]:+.3f}", "n/a", "n/a", "SINGLE DAY"
        else:
            point, lo, hi, se = bootstrap(per_day, random.Random(BAR_SWEEP_SEED))
            mean, ci, mde = f"{point:+.3f}", f"[{lo:+.2f}, {hi:+.2f}]", f"{MDE80_FACTOR * se:.2f}"
            if lo <= 0.0 <= hi:
                verdict = "NULL"
            elif len(per_day) < BAR_MIN_DAYS:
                verdict = "LOW SAMPLE"
            else:
                verdict = "CANDIDATE" if lo > 0.0 else "LOSING"
        out.append(
            f"{arm:>+8.3f} {f['tickets']:>8d} {f['settled']:>8d} {f['legs']:>5d} "
            f"{hit:>6s} {f['days']:>5d} {sum(per_day):>+8.3f} {mean:>9s} {ci:>18s} {mde:>7s}  {verdict}"
        )
    out.append("")
    if _card_facets(record, card)["tickets"]:
        out.append("No paired test: every arm is measured against zero, not against the production arm.")
    else:
        out.append(
            "No paired test: the production arm places zero tickets, so every arm is measured "
            "against zero rather than against a baseline that bet."
        )
    out.append(
        f"CANDIDATE needs a day-clustered interval above 0 and {BAR_MIN_DAYS} days staked (LOW SAMPLE "
        "until then); an arm that bets nothing is NO EVIDENCE, not a null result."
    )
    return "\n".join(out)


def write_card(localdata: Path, record: List[dict], card: str) -> Path:
    """Write the card, and only the card.

    A census file lived here for one afternoon and was removed: rewritten on every
    tick it was bloat in the commit stream, and the numbers it carried are one
    command away in ``--facets``. Nothing needs them at 13 dispatches a day.
    """
    directory = localdata / TICKET_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"auto_ticket_{record[-1]['date']}.txt"
    path.write_text(card, encoding="utf-8")
    return path


def placed_rows(record: List[dict], rule: Rule, now: datetime) -> List[dict]:
    """One log line per freeze that has passed: what was placed, and on what numbers."""
    settings = {name: getattr(rule, name) for name in _rule_fields()}
    rows: List[dict] = []
    for r in record:
        for freeze, field in freezes_for(rule):
            at = rule.freeze_at(freeze, r["date"])
            if now < at:
                continue
            cards = {}
            for spec in CARDS:
                cards[spec.key] = [
                    {
                        "stake": ticket["stake"],
                        "combined": round(ticket["combined"], 6),
                        "legs": [_placed_leg(leg, r["stats"]) for leg in ticket["legs"]],
                    }
                    for ticket in r["cards"][spec.key]["tickets"]
                    if ticket["freeze"] == freeze
                ]
            rows.append(
                {
                    "date": r["date"],
                    "freeze": freeze,
                    "freeze_utc": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "logged_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "source": "composed",
                    "rule": settings,
                    "bar_multiplier": r["a"],
                    "offered_legs": r["freezes"][freeze]["legs"],
                    "offered_games": r["freezes"][freeze]["games"],
                    "cards": cards,
                }
            )
    return rows


def _placed_leg(leg: dict, stats: Dict[Tuple[str, str], CellStat]) -> dict:
    """The pick, both probabilities, and the lane/market record it was judged on."""
    out = {
        key: leg.get(key)
        for key in ("forecast_id", "league", "game", "market", "selection", "line", "price", "p", "p_market", "cutoff", "tip")
    }
    cell = stats.get((leg["league"], leg["market"]))
    side = cell.preferred if cell is not None else None
    out["cell_legs"] = None if cell is None else cell.n
    out["cell_edge_pp"] = None if cell is None else round(cell.class_edge_pp, 4)
    out["cell_observed_edge_pp"] = None if side is None else round(side.raw_class_edge_pp, 4)
    return out


def as_placed(localdata: Path) -> Dict[str, dict]:
    """card -> totals of the tickets on the log, graded from the lane receipts."""
    log = read_log(localdata)
    if not log:
        return {}
    outcomes = {(day.date, str(fid)): grade for day in load_evidence(localdata) for fid, grade in day.outcomes_by_fid.items()}
    tickets = placed_tickets(log, outcomes)
    return {spec.key: card_totals(tickets, spec.key) for spec in CARDS}


def _as_placed_line(spec: CardSpec, record: List[dict], placed: Optional[Dict[str, dict]]) -> Optional[str]:
    """Shown only where today's rules rebuild a different past from the one that was bet."""
    was = (placed or {}).get(spec.key)
    if not was or not was["tickets"]:
        return None
    every = [t for r in record for t in r["cards"][spec.key]["tickets"]]
    won = sum(1 for t in every if t["profit"] is not None and t["profit"] > 0)
    lost = sum(1 for t in every if t["profit"] is not None and t["profit"] <= 0)
    if (was["tickets"], was["won"], was["lost"]) == (len(every), won, lost):
        return None
    return (
        f"  AS PLACED  {was['tickets']} tickets · {was['won']} won, {was['lost']} lost, {was['open']} open · "
        f"{was['units']:+.3f}u staked as printed at the time · RECORD above replays every day under today's rules"
    )


def _rule_fields() -> List[str]:
    """The constructor's keyword names, so a rule can be copied without guessing."""
    import inspect

    return [
        name
        for name in inspect.signature(Rule.__init__).parameters
        if name != "self"
    ]


PENDING_BADGE = "⏳ PENDING"


def _grade_badge(leg: dict) -> str:
    return leg.get("badge") or {1.0: "✅ WIN", 0.0: "❌ LOSS"}.get(leg["grade"], PENDING_BADGE)


def _leg_line(leg: dict, width: int) -> str:
    line = _pick_line(leg["line"], leg["market"], leg["selection"])
    pick = leg["market"].upper() + (f" {line:+g}" if line is not None else "") + f" {leg['selection'].upper()}"
    # What the model believes vs what the book is charging (devigged), side by side:
    # without both, a reader cannot see why a leg was ranked where it was.
    p, mkt = leg.get("p"), leg.get("p_market")
    priced = "" if p is None or mkt is None else f"  p={p:.1%} mkt={mkt:.1%}"
    return f"  {leg['league']:<8}{leg['home'] + ' vs ' + leg['away']:<{width}}  {pick:<20}@{leg['price']:.3f}{priced}  {leg['book']}  · {_grade_badge(leg)}"


def _joint_p(legs: List[dict], combined: float) -> Optional[Tuple[float, float]]:
    """Model probability of the whole ticket and its claimed value against the offered price."""
    if not legs or any(leg.get("p") is None for leg in legs):
        return None
    joint = 1.0
    for leg in legs:
        joint *= leg["p"]
    return joint, joint * combined - 1.0


_RESULT_MARKS = {"WON": "✅", "LOST": "❌", "pending": "⏳"}


def _closest_lines(stats: Dict[Tuple[str, str], CellStat], limit: int = 3) -> List[str]:
    ahead = [(k, s) for k, s in stats.items() if s.n >= _MIN_CELL_LEGS and s.raw_class_edge_pp > 0]
    ahead.sort(key=lambda ks: ks[1].games_to_verdict or 0)
    if not ahead:
        return [f"  none yet: no lane/market with {_MIN_CELL_LEGS}+ settled legs is beating the market"]
    lines = []
    for key, s in ahead[:limit]:
        todo = s.games_to_verdict
        verdict = "proven" if todo == 0 else f"~{todo:,} games to go"
        market = 100.0 * s.market_p
        lines.append(f"  {' / '.join(key):<22}{s.games:>4} games  hit {market + s.raw_class_edge_pp:.1f}% vs market {market:.1f}% ±{s.raw_class_edge_se:.1f}   {verdict}")
    return lines


def _card_block(record: List[dict], rule: Rule, spec: CardSpec, placed: Optional[Dict[str, dict]] = None) -> List[str]:
    today = record[-1]
    tickets = today["cards"][spec.key]["tickets"]
    every = [t for r in record for t in r["cards"][spec.key]["tickets"]]
    settled = [t for t in every if t["profit"] is not None]
    wins = sum(1 for t in settled if t["profit"] > 0)
    if "banks" in today:
        bank_val = today["banks"].get(spec.key, AUTOBET_STARTING_BANK)
    else:
        bank_val = 100.0 + sum(t["profit"] for t in settled) if settled else 100.0
    observed = str(today["date"]) >= edge_observed_from(rule)
    # A retired card places nothing, so without this it renders like a card that
    # simply found no pick — the opposite of the truth, and it hides a deliberate
    # decision behind the generic "no qualifying eligible pick left" fallback.
    retired = spec.key == "model" and str(today["date"]) >= MODEL_RETIRED_FROM
    rule_text = EDGE_RULE_BEFORE_OBSERVED if spec.key == "edge" and not observed else spec.rule
    header = f"{spec.title} · {rule_text}"
    if retired:
        header += f"  [RETIRED {MODEL_RETIRED_FROM} — history retained, no new tickets]"
    out = [header]
    shown = [leg for t in tickets for leg in t["legs"]]
    width = max((len(f"{leg['home']} vs {leg['away']}") for leg in shown), default=0)
    for freeze, _field in freezes_for(rule):
        batch = [t for t in tickets if t["freeze"] == freeze]
        at = today["freezes"][freeze]
        if retired:
            out.append(f"  {freeze} · retired — no ticket placed from {MODEL_RETIRED_FROM}")
            continue
        if not batch:
            if at["legs"] == 0:
                why = f"nothing frozen by {at['utc']} was still to tip"
            elif spec.key == "banker":
                why = f"no favourite at {BANKER_MIN_P:.0%}+ left"
            elif spec.key == "edge":
                why = "no pick left in a lane/market whose results beat the vig" if observed else "nothing proven yet"
            else:
                why = "no qualifying eligible pick left"
            out.append(f"  {freeze} · no bet — {why}")
            continue
        for idx, ticket in enumerate(batch, start=1):
            legs, profit = ticket["legs"], ticket["profit"]
            stake = ticket.get("stake")
            stake_str = f"{stake:.3f}u" if isinstance(stake, (int, float)) else "1.000u"
            result = "pending" if profit is None else f"{'WON' if profit > 0 else 'LOST'} {profit:+.3f}u"
            mark = "⏳" if profit is None else ("✅" if profit > 0 else "❌")
            count = f"{len(legs)} leg{'s' if len(legs) > 1 else ''}"
            prefix = f"  {freeze} #{idx}" if len(batch) > 1 else f"  {freeze}"
            joint = _joint_p(legs, ticket["combined"])
            odds_str = f"@ {ticket['combined']:.3f}" + ("" if joint is None else f" · p={joint[0]:.1%} · cv {joint[1]:+.2f}")
            out.append(f"{prefix} · {count} {odds_str} · {stake_str} · RESULT {mark} {result}")
            out.extend(_leg_line(leg, width) for leg in legs)
    days = f"{len(record)} day{'s' if len(record) != 1 else ''}"
    if every:
        rec = f"  RECORD  {days} · {len(every)} ticket{'s' if len(every) != 1 else ''} · {wins} won, {len(settled)-wins} lost, {len(every)-len(settled)} open · bank {bank_val:.3f}u"
    else:
        rec = f"  RECORD  {days} · no tickets · bank {bank_val:.3f}u"
    out.append(rec)
    line = _as_placed_line(spec, record, placed)
    if line:
        out.append(line)
    return out


def lanes_short_of_history(localdata: Path) -> List[str]:
    out: List[str] = []
    for path in sorted(localdata.glob("*/history_status.json")):
        try:
            status = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        have, floor = int(status.get("reconciled_finals", 0)), int(status.get("first_forecast_floor", 0))
        if 0 < floor and have < floor:
            out.append(f"{path.parent.name} {have}/{floor}")
    return out


def render(record: List[dict], rule: Rule, pool: Optional[Dict[str, List[dict]]] = None, waiting: Optional[List[str]] = None, placed: Optional[Dict[str, dict]] = None) -> str:
    today = record[-1]
    title = f"BULLION AUTO TICKETS · {today['date']}"
    out = [title, "=" * len(title), ""]
    for spec in CARDS:
        out.extend(_card_block(record, rule, spec, placed))
        out.append("")
    if today["stats"]:
        out.append("CLOSEST TO PROVING AN EDGE")
        observed = str(today["date"]) >= edge_observed_from(rule)
        out.extend(_closest_lines(preferred_stats(today["stats"]) if observed else today["stats"]))
        out.append("")
    prior = None
    # measured prior SD
    cells = [s for s in today["stats"].values() if s.n >= _MIN_CELL_LEGS]
    if len(cells) >= 3:
        edges = [s.raw_class_edge_pp for s in cells]
        mean = sum(edges) / len(edges)
        between = sum((e - mean) ** 2 for e in edges) / (len(edges) - 1) if len(edges) > 1 else 0.0
        noise = sum(s.raw_class_edge_se ** 2 for s in cells) / len(cells) if cells else 0.0
        prior = math.sqrt(max(0.0, between - noise))
    prior_text = f"τ {rule.edge_prior_sd:.1f} pts is a stated prior (cells so far say ≈{prior:.1f})" if prior is not None else f"τ {rule.edge_prior_sd:.1f} pts is a stated prior"
    out.append(f"TODAY    {today['pool']} eligible leg(s): odds ≥ {rule.min_leg_odds:.2f}, claimed value ≤ {rule.max_claimed_ev*100:.0f}% · edge bar {today['threshold']*100:.1f}% (a = {today['a']:.2f}) · {prior_text}")
    clocks = [today["freezes"][freeze]["utc"] for freeze, _field in freezes_for(rule)]
    out.append(f"RULES    {_number_word(len(freezes_for(rule)))} freezes a day, {', '.join(clocks[:-1])} and {clocks[-1]}: each card places up to {rule.tickets_per_freeze} paper tickets per freeze from legs frozen by then and still to tip; singles allowed, one game per ticket, cards picking in order {' → '.join(s.title for s in CARDS)} · this file is re-composed at every tick; a placed ticket never changes, its result does")
    if waiting:
        out.append("HISTORY  lanes still short of a first forecast (reconciled finals on file / floor): " + " · ".join(waiting))
    # autobet now mirrors per-lane daily_pct 25% (was 1u flat pre-2026-12-08)
    out.append(f"STAKING  {AUTOBET_STAKE_MODE} {AUTOBET_STAKE_FRAC:.0%} of bank per day, locked per freeze (budget {AUTOBET_STAKE_FRAC/len(freezes_for(rule)):.2%} per freeze split among its tickets); a placed bet never changes when later freezes add tickets")
    return "\n".join(out) + "\n"


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Bullion Autobet — cross-league paper ticket from Bullion frozen pools (port of magolide_ticket)")
    parser.add_argument("--localdata", default="localdata")
    parser.add_argument("--date", default=None, help="ticket date (default: latest frozen date)")
    parser.add_argument("--min-ev", type=float, default=Rule.min_ev)
    parser.add_argument("--edge-prior-sd", type=float, default=Rule.edge_prior_sd)
    parser.add_argument("--gain", type=float, default=Rule.gain)
    parser.add_argument("--a-min", type=float, default=Rule.a_min)
    parser.add_argument("--a-max", type=float, default=Rule.a_max)
    parser.add_argument("--window", type=int, default=Rule.window)
    parser.add_argument("--feedback-min", type=int, default=Rule.feedback_min)
    parser.add_argument("--max-legs", type=int, default=Rule.max_legs)
    parser.add_argument("--max-combined", type=float, default=Rule.max_combined)
    parser.add_argument("--min-leg-odds", type=float, default=Rule.min_leg_odds)
    parser.add_argument("--max-claimed-ev", type=float, default=Rule.max_claimed_ev)
    parser.add_argument("--max-per-league", type=int, default=Rule.max_per_league, help="max legs from same league per ticket (1 = no saturation)")
    parser.add_argument("--proven-lane-legs", type=int, default=Rule.proven_lane_legs, help="legs per ticket allowed from a lane whose record is proven (<= --max-per-league disables)")
    parser.add_argument("--tickets-per-freeze", type=int, default=Rule.tickets_per_freeze, help="tickets per card per freeze (default 3)")
    parser.add_argument("--lane-cap", type=int, default=None, metavar="N", help="max legs from one league per day; two legs from one fixture are already refused, this is the same rule one level up (default: off)")
    parser.add_argument("--allow-singles", action=argparse.BooleanOptionalAction, default=Rule.allow_singles)
    parser.add_argument("--midday-freeze-hour", type=int, default=Rule.midday_freeze_hour)
    parser.add_argument("--afternoon-freeze-hour", type=int, default=Rule.afternoon_freeze_hour)
    parser.add_argument("--prime-freeze-hour", type=float, default=Rule.prime_freeze_hour)
    parser.add_argument("--evening-freeze-hour", type=int, default=Rule.evening_freeze_hour)
    parser.add_argument("--night-freeze-hour", type=float, default=Rule.night_freeze_hour)
    parser.add_argument("--late-freeze-hour", type=int, default=Rule.late_freeze_hour)
    parser.add_argument("--backfill", action="store_true", help="print walk-forward record for every date")
    parser.add_argument(
        "--model-min-ev",
        type=float,
        default=Rule.model_min_ev,
        help="MODEL's own EV floor; 0 (default) keeps MODEL ordering-only",
    )
    parser.add_argument(
        "--facets",
        nargs="?",
        type=float,
        const=MODEL_FLOOR_CANDIDATE,
        default=None,
        metavar="FLOOR",
        help="per-card census and a shadow run with MODEL's floor on (default 0.02)",
    )
    parser.add_argument(
        "--bar-sweep",
        nargs="?",
        const="current",
        default=None,
        choices=["current", "committed"],
        help="what the EDGE card would bet at a grid of min_ev, with day-clustered intervals; 'current' (default) applies EDGE's rule in force to every date, 'committed' keeps each date's own rule",
    )
    parser.add_argument("--write", action="store_true", help="write localdata/bullion/auto_ticket_<date>.txt")
    args = parser.parse_args(argv)
    rule = Rule(min_ev=args.min_ev, edge_prior_sd=args.edge_prior_sd, gain=args.gain, a_min=args.a_min, a_max=args.a_max, window=args.window, feedback_min=args.feedback_min, max_legs=args.max_legs, max_combined=args.max_combined, min_leg_odds=args.min_leg_odds, max_claimed_ev=args.max_claimed_ev, max_per_league=args.max_per_league, proven_lane_legs=args.proven_lane_legs, tickets_per_freeze=args.tickets_per_freeze, allow_singles=args.allow_singles, midday_freeze_hour=args.midday_freeze_hour, afternoon_freeze_hour=args.afternoon_freeze_hour, prime_freeze_hour=args.prime_freeze_hour, evening_freeze_hour=args.evening_freeze_hour, night_freeze_hour=args.night_freeze_hour, late_freeze_hour=args.late_freeze_hour, max_legs_per_lane_per_day=args.lane_cap, model_min_ev=args.model_min_ev)
    localdata = Path(args.localdata)
    pool, _ = load_pool(localdata, rule)
    if not pool:
        print("no eligible Bullion frozen legs found (need auto_tickets_*_decision.json pools)")
        return
    record = walk_forward(pool, rule)
    if args.backfill:
        print(f"{'date':12s}{'card':10s}{'freeze':8s}{'pool':>6s}{'legs':>5s}{'combined':>9s}  result")
        for r in record:
            for spec in CARDS:
                tickets = r["cards"][spec.key]["tickets"]
                if not tickets:
                    print(f"{r['date']:12s}{spec.key:10s}{'-':8s}{r['pool']:6d}{0:5d}{1.0:9.3f}  no bet")
                for t in tickets:
                    res = "pending" if t["profit"] is None else f"{t['profit']:+.3f}u"
                    print(f"{r['date']:12s}{spec.key:10s}{t['freeze']:8s}{r['pool']:6d}{len(t['legs']):5d}{t['combined']:9.3f}  {res}")
        print()
        for spec in CARDS:
            settled = [t for r in record for t in r["cards"][spec.key]["tickets"] if t["profit"] is not None]
            legs = [leg for t in settled for leg in t["legs"]]
            summary = f"{spec.key:<9} {len(record)} days · {len(settled)} ticket(s) settled ({sum(1 for t in settled if t['profit']>0)} won)"
            if legs:
                hit = sum(1 for leg in legs if leg["grade"]==1.0)/len(legs)
                roi = sum((leg["price"]-1.0 if leg["grade"]==1.0 else -1.0) for leg in legs)/len(legs)
                summary += f" · {len(legs)} legs · leg hit {hit*100:.1f}% · leg ROI {roi*100:+.1f}%"
            summary += f" · bank {100+sum(t['profit'] for t in settled):.3f}u"
            print(summary)
        print()
    if args.facets is not None:
        print(facets(record, pool, rule, floor=args.facets))
        if not args.write and not args.bar_sweep:
            return
        print()
    if args.bar_sweep:
        sweep_rule, sweep_record = rule, record
        if args.bar_sweep == "current":
            sweep_rule = Rule(**{**{k: getattr(rule, k) for k in _rule_fields()}, "edge_observed_from": min(pool)})
            sweep_record = walk_forward(copy.deepcopy(pool), sweep_rule)
        print(bar_sweep(sweep_record, pool, sweep_rule))
        if not args.write:
            return
        print()
    if args.date is not None:
        record = [r for r in record if r["date"] <= args.date]
        if not record:
            print(f"no eligible Bullion legs on {args.date}")
            return
    if args.write:
        if os.environ.get("ALLOW_BULLION_WRITES") != "true" and os.environ.get("ALLOW_MAGOLIDE_WRITES") != "true":
            sys.exit("refusing to write: set ALLOW_BULLION_WRITES=true (or ALLOW_MAGOLIDE_WRITES=true)")
    # The log must never cost the day its card.
    placed: Dict[str, dict] = {}
    try:
        if args.write:
            added = append_log(localdata, placed_rows(record, rule, datetime.now(timezone.utc)))
            print(f"placed-ticket log: {added} new freeze(s)")
        placed = as_placed(localdata)
    except Exception as exc:  # noqa: BLE001
        print(f"placed-ticket log failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    card = render(record, rule, pool, waiting=lanes_short_of_history(localdata), placed=placed)
    print(card)
    if args.write:
        print(f"wrote {write_card(localdata, record, card)}")


if __name__ == "__main__":
    main()
