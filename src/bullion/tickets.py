"""Calibrated value-ticket lane, acca assembly, immutable receipts, settlement.

Everything in a receipt is written once. Later scans may grade results and
refresh the human card; they may never rotate a frozen selection or price.
"""

from __future__ import annotations

import bisect
import hashlib
import heapq
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from .calibration import (
    DEFAULT_BRIER_CAP_2WAY,
    DEFAULT_BRIER_CAP_3WAY,
    DEFAULT_MIN_BOOK_BRIER_GAMES,
    DEFAULT_MIN_SAMPLES,
    CalibrationReport,
    brier_score,
    devig_probability,
)
from .models import (
    BookQuote,
    Forecast,
    League,
    format_sast,
    parse_utc,
    sast_cutoff_utc,
    to_utc_z,
)

TICKET_SCHEMA = "magolide.paper_ticket_receipt"
PERFORMANCE_SCHEMA = "magolide.paper_ticket_performance"
NO_BET_SCHEMA = "magolide.no_bet_decision"
# Version of the frozen pick-row shape, independent of receipt kind. Every bump
# is additive and every older shape stays pinned in
# ``tests/test_receipt_schema.py`` — never alter an existing entry; a changed
# pick shape requires a new version.
#   * the D3/D6 disclosure bump adds ``margin_orientation`` and ``model_fit``.
#   * the opening-line bump adds the pair (``brier_delta_vs_open``,
#     ``opening_book_brier``, ``paired_model_brier_vs_open``,
#     ``n_book_games_open``, ``n_book_games_moved``) to ``calibration`` and the
#     three ``eligibility`` counterparts. Nothing in ``src/`` READS any of them
#     — they are published evidence, and ``beats_book`` remains the only
#     close-vs-open decision — and ``replay.py`` gates on the receipt-level
#     ``schema_version`` (TICKET_SCHEMA/NO_BET_SCHEMA), which is unchanged, so a
#     receipt frozen before that bump still replays: it simply carries no
#     opening verdict, and absence means "not measured" rather than "tied".
#   * the cold-start bump adds the provisional fields (``hard_reasons``,
#     ``provisional_reasons``, ``provisional_sample_gate_bypassed``,
#     ``allow_provisional``) to ``eligibility`` so a lane can price from empty
#     without forging strict history.
RECEIPT_SCHEMA_VERSION = 9

MIN_LEG_ODDS = 1.20
MAX_LEG_ODDS = 3.00
PRICE_WEIGHT = 0.15
#: Settled ADMISSIBLE picks a lane must have before its prior ROI may gate
#: anything. Five samples cannot separate a profitable band from a lucky week,
#: and it let a 4W-1L run at @1.80 (ROI +0.44) admit a lane whose band was still
#: unknown. Twenty was chosen while the band counted every settled +EV pick,
#: including ones the gates refused; now that the band is built only from rows
#: the system would have acted on (``clean_only``), the count accrues far more
#: slowly — NBA moneyline had 9 clean rows after four settled days — and at 20 a
#: market with no admissible history is refused for roughly a fortnight past the
#: point it would have had ten independent observations. Ten is that point, and
#: the dual floor below is unchanged: ten rows still have to make money AND
#: survive the 5-unit shrinkage at +2%, which is what stops a lucky week.
MIN_ROI_SAMPLES = 10

# The calibration authority's floor. Not a hypothesis threshold: paired Brier
# deltas have a per-pick standard deviation near 0.08 on these receipts, so at
# n=8 the standard error is already 0.028 — bigger than any edge worth acting
# on. Below that the interval is wider than the effect, and the verdict says
# ``cold_start`` rather than pretending to have measured something.
#: Pairs a market needs before the calibration band will speak at all.
CALIBRATION_MIN_PAIRS = 8
#: ...and how many distinct FIXTURES, because the interval is taken across
#: games and a pair count alone does not buy degrees of freedom. Two clusters is
#: a standard error with one degree of freedom: eight rows from two games
#: produced `beats` at se=0.0025 before this floor existed. Four is where a
#: t-quantile (2.35 at df=3) first lands on the 2.33 admission bar, so the
#: interval stops being wider than the bar it is compared against.
CALIBRATION_MIN_GAMES = 4
#: Refusing on a trailing interval is cheap and self-healing: the market keeps
#: publishing its picks, they keep being graded, and a false refusal ends as
#: soon as its own record says otherwise. So a false refusal may be generous.
CALIBRATION_Z_REFUSE = 1.645
#: Admitting on a leading interval is expensive: it stakes money on a claim
#: nobody has checked twice. With ~31 lane-markets re-tested every day, a 90%
#: bar would keep roughly one spurious admission in flight at any moment, so
#: admission is held at 99% one-sided instead. The bars are deliberately
#: asymmetric and this is the reason, stated here rather than discovered later.
CALIBRATION_Z_ADMIT = 2.33
#: A shrunk ROI must clear this, not just zero. The 5-pseudo-unit prior pulls a
#: small sample toward 0, so a band sitting at +0.01 is noise wearing a plus
#: sign; +0.02 is the smallest edge worth acting on.
MIN_SHRUNK_ROI = 0.02
#: How old a band's newest settled pick may be before the verdict counts as a
#: statement about the past rather than about today. The weights decay on a
#: 30-day half-life and the paper ledger freezes daily, so a week is seven
#: independent chances to produce one clean row; a market that produced none in
#: seven days while still emitting dozens of rows is not being measured, it is
#: being remembered. A stale band degrades from a hard refusal to a flagged
#: probe (see ``gate_forecast``) so a lane can earn its way back.
#: The window a shadow record is read over. A refused lane is judged on the
#: picks it WOULD have staked inside this window — not on how long it has been
#: shut. Recency weighting alone lets a bad month hold a lane down long after it
#: stopped being true, so the window is hard-edged: what it did recently is the
#: question, and "recently" has to mean something.
SHADOW_WINDOW_DAYS = 14

#: Ranking objectives. ``probability_price_blend`` is the original
#: ``p**(1-w) * O**w`` score and is kept byte-for-byte for replaying receipts
#: frozen under it; ``kelly_log_growth`` is the exact full-Kelly log-growth of
#: the whole ticket and is the live objective.
RANKING_METRIC_BLEND = "probability_price_blend"
RANKING_METRIC_KELLY = "kelly_log_growth"
#: Barbell: build the ticket from both ends of the admissible price band — one
#: short-priced leg and one long-priced leg — instead of from whichever pair
#: scores best. The production score is kept as the tie-break, never as the
#: objective, so the difference against the blend is the shape and not the
#: quality bar. It exists to be measured, not because a wide price span is
#: believed to be worth more than an edge.
RANKING_METRIC_BARBELL = "price_barbell"
VALID_RANKING_METRICS = (RANKING_METRIC_BLEND, RANKING_METRIC_KELLY, RANKING_METRIC_BARBELL)


def _price_dispersion(prices: Sequence[float]) -> float:
    """Log spread of a ticket's legs: zero for one leg, wide for a barbell."""
    usable = [price for price in prices if price and price > 0.0]
    if len(usable) < 2:
        return 0.0
    return math.log(max(usable)) - math.log(min(usable))

DEFAULT_MIN_LEGS = 2

#: Minutes of lead time the frozen decision keeps before the card's earliest tip.
#: The freeze runs on the first scan at/after the cutoff, so this is a floor: the
#: scan must start while every leg in the pool is still pre-tip.
CUTOFF_MIN_LEAD_MINUTES = 15

#: Scheduled scan slots (UTC, ``HH:MM``), mirrored from the external scheduler
#: documented in ``.github/workflows/bullion_daily.yml``. They live here because
#: the cutoff is "the last scan that still leaves the card pre-tip", and only the
#: scan schedule can say which scan that is. ``tests/test_slate_day.py`` pins this
#: list against the workflow's cron table so the two cannot drift silently.
SCAN_TICKS_UTC = (
    "06:15",
    "10:15",
    "12:15",
    "14:15",
    "15:15",
    "17:15",
    "19:15",
    "21:15",
    "22:15",
    "23:15",
)
DEFAULT_MAX_LEGS = 3
DEFAULT_ACCA_LIMIT = 3
#: No lower bound on a ticket's combined price by default. The old 3.30 floor
#: was a hand-fit to three settled bet-days: it suppressed the short-priced
#: 2-leg tickets that actually won, and it turned "the pool has no in-band pair"
#: into a no-bet that taught calibration nothing. The upper bound stays, because
#: a long-shot ticket really is a different bet. ``None`` means "no floor";
#: a receiving receipt that froze a floor keeps it.
DEFAULT_MIN_COMBINED_ODDS: Optional[float] = None
DEFAULT_MAX_COMBINED_ODDS = 5.00

#: Two-tier edge tripwire. A claimed edge above ``EDGE_FLAG_THRESHOLD`` is
#: published with an audit tag but stays eligible; above ``MAX_CLAIMED_EDGE`` it
#: is treated as a broken input and blocked outright. The cap sits exactly where
#: the audit line used to: a probability that says "+15% on a priced market" is
#: already a broken input, not a signal worth trading.
EDGE_FLAG_THRESHOLD = 0.10
MAX_CLAIMED_EDGE = 0.15
#: The line a receipt frozen BEFORE ``edge_flag_threshold`` was recorded was
#: published under. Cards are views of frozen evidence, so a legacy card must
#: still print ``[EDGE>15% AUDIT]`` rather than today's tighter 10%.
LEGACY_EDGE_FLAG_THRESHOLD = 0.15
RECEIPT_RE = re.compile(r"^auto_tickets_(\d{4}-\d{2}-\d{2})_decision\.json$")
NO_BET_RE = re.compile(r"^auto_tickets_(\d{4}-\d{2}-\d{2})_no_bet\.json$")

# ---------------------------------------------------------------------------
# Paper staking — 25% daily deployment (mirrors Ma_Golide Satellites)
# ---------------------------------------------------------------------------
#: All supported live/replay stake modes. ``flat`` stakes 1u per position.
#: ``daily_pct`` deploys ``stake_frac`` of current bank per day divided equally
#: over the card's slots; a ``weights`` entry above zero claims a slot and zero
#: claims none, so an unclaimed slot leaves its share undeployed. ``per_acca_pct`` stakes ``stake_frac`` of bank per
#: ticket capped at 0.95 bank total. ``kelly`` is fractional Kelly capped at
#: ``stake_frac`` of bank per day. ``skim`` is a 0.1u probe (replay only).
VALID_STAKE_MODES = frozenset({"flat", "daily_pct", "per_acca_pct", "kelly", "skim"})
DEFAULT_STAKE_MODE = "daily_pct"
DEFAULT_STAKE_FRAC = 0.25
DEFAULT_KELLY_FRAC = 0.25
DEFAULT_SKIM = 0.0
# Live paper tickets deploy 25% of the settled bank each day, split among the
# day's positions. Replay harness shares the same constants so live == replay.
LIVE_STAKE_MODE = "daily_pct"
LIVE_STAKE_FRAC = 0.25
LIVE_KELLY_FRAC = 0.25
#: Combined-odds bands for the thorough replay report (mirrors Satellites).
ODDS_BANDS: Tuple[Tuple[str, float, float], ...] = (
    ("<2.0", 0.0, 2.0),
    ("2.0-3.0", 2.0, 3.0),
    ("3.0-4.0", 3.0, 4.0),
    ("4.0-6.0", 4.0, 6.0),
    (">=6.0", 6.0, float("inf")),
)


# ---------------------------------------------------------------------------
# Small math helpers
# ---------------------------------------------------------------------------


def expected_value(probability: float, push_probability: float, price: float) -> float:
    """EV per unit: win pays price-1, loss costs 1, push returns the stake."""
    loss = max(1.0 - probability - push_probability, 0.0)
    return probability * (price - 1.0) - loss


def _rank_score(probability: float, price: float, weight: float = PRICE_WEIGHT) -> float:
    if not (0.0 < probability <= 1.0) or price <= 1.0:
        return float("-inf")
    return (1.0 - weight) * math.log(probability) + weight * math.log(price)


def kelly_log_growth(probability: float, decimal_odds: float) -> float:
    """Exact log-growth of the full-Kelly stake on one bet.

    ``g*(p, O) = p*ln(p*O) + (1-p)*ln(O*(1-p)/(O-1))`` is the growth rate at the
    Kelly-optimal fraction ``f* = (p*O - 1)/(O - 1)``, where the two branches are
    ``ln(1 + f*(O-1))`` and ``ln(1 - f*)``. It is the honest way to compare bets
    of different prices: at the same +5% edge a 1.30 shot grows the bankroll
    roughly seven times faster than a 3.00 shot, because the 3.00 bet has to be
    staked at a fraction that punishes its much larger losing branch.

    Returns ``-inf`` for a bet that cannot be Kelly-staked at all (no edge, or
    an out-of-range input), so callers can rank without special cases.
    """
    if not (0.0 < probability < 1.0) or decimal_odds <= 1.0:
        return float("-inf")
    if probability * decimal_odds <= 1.0:
        return float("-inf")
    return probability * math.log(probability * decimal_odds) + (
        1.0 - probability
    ) * math.log((decimal_odds * (1.0 - probability)) / (decimal_odds - 1.0))


def kelly_stake_fraction(probability: float, decimal_odds: float) -> float:
    """Full-Kelly stake as a fraction of bankroll; ``0.0`` when there is no edge."""
    if decimal_odds <= 1.0:
        return 0.0
    return max((probability * decimal_odds - 1.0) / (decimal_odds - 1.0), 0.0)


def claimed_edge(probability: Optional[float], price: Optional[float]) -> Optional[float]:
    """``p*O - 1``: the edge the model claims at the price on offer."""
    if probability is None or price is None:
        return None
    if not (isinstance(price, (int, float)) and price > 1.0):
        return None
    try:
        return float(probability) * float(price) - 1.0
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return None


def _position_realised_profit(pos: Dict[str, Any]) -> Optional[float]:
    """One settled position's realised P&L, recomputed rather than trusted.

    ``profit_units`` is a stored claim; the legs are the evidence. When they
    disagree the recomputed value wins (H-01), and when they cannot be
    recomputed at all the position contributes nothing.

    Returns ``None`` for a position that is not settled.
    """
    stored = pos.get("profit_units")
    if stored is None:
        return None
    try:
        stake = _position_stake(pos)
        eff = pos.get("effective_decimal_odds")
        outcomes = pos.get("leg_outcomes")
        if outcomes is None:
            outcomes = [leg.get("outcome") for leg in pos.get("legs") or []]
        if any(o == "loss" for o in outcomes or []):
            expected = -stake if stake else 0.0
        elif outcomes and all(o == "push" for o in outcomes):
            expected = 0.0
        elif any(o is None for o in outcomes or []):
            return None
        elif eff is not None:
            expected = round(stake * (float(eff) - 1.0), 6)
        else:
            expected = float(stored)
        if abs(float(stored) - expected) > 1e-6:
            return expected
        return float(stored)
    except (TypeError, ValueError):
        try:
            return float(stored)
        except (TypeError, ValueError):
            return None


def settled_ticket_profit_by_market(localdata: Path, lane: str) -> Dict[str, float]:
    """Flat-unit realised P&L per market, counting only single-market tickets.

    Two corrections to how this was first written, both from the same review:

    * **Mixed tickets say nothing.** A ticket that carried a total and a
      moneyline wins or loses as one event, so *any* attribution of it is a
      fiction. Splitting it evenly looked neutral and was not: on a mixed ticket
      the blocked market collects half of whatever the market that actually
      earned it produced, which is the back door rebuilt at half width. Most
      lanes' settled tickets are mixed (nba 58%, ncaa_m 67%), so this is the
      common case, not a corner. Only a ticket that staked one market can speak
      for that market.
    * **Flat units, not staked ones.** The trigger is "did this market earn its
      way back", which is a claim about picks. A stake-path-dependent number
      answers a different question: lane sizes here compound 100u to 254u in six
      days, and one lane committed 35.5% of its bank in a day, so a market's
      sign could be an artefact of the sizing rule rather than its record.

    A win is ``price - 1``, a loss ``-1``, a push ``0``, at one unit — the same
    flat convention the counterfactual reads.
    """
    perf = Path(localdata) / lane / "auto_tickets_performance.json"
    if not perf.exists():
        return {}
    try:
        report = json.loads(perf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    profit: Dict[str, float] = {}
    for day in report.get("history") or []:
        if not isinstance(day, dict):
            continue
        for pos in day.get("positions") or []:
            if not isinstance(pos, dict):
                continue
            legs = [leg for leg in pos.get("legs") or [] if isinstance(leg, dict)]
            if _position_stake(pos) <= 0:
                # A publication is not a ticket: it risked nothing, so it cannot
                # speak for whether its market earned its way back. Its evidence
                # is the graded pick, which settled_pick_history_by_market reads.
                continue
            markets = {str(leg.get("market")) for leg in legs if leg.get("market")}
            if len(markets) != 1:
                continue
            outcomes = pos.get("leg_outcomes")
            if outcomes is None:
                outcomes = [leg.get("outcome") for leg in legs]
            if not outcomes or any(o is None for o in outcomes):
                continue
            if any(o == "loss" for o in outcomes):
                flat = -1.0
            elif all(o == "push" for o in outcomes):
                flat = 0.0
            else:
                eff = pos.get("effective_decimal_odds")
                try:
                    flat = float(eff) - 1.0 if eff is not None else 0.0
                except (TypeError, ValueError):
                    continue
            market = next(iter(markets))
            profit[market] = profit.get(market, 0.0) + flat
    return profit


def _current_paper_bank(localdata: Path, lane: str) -> float:
    """Settled paper bank for a lane: base + realised P&L, before today's stake.

    Reads ``auto_tickets_performance.json`` but recomputes each position's
    profit from its own ``leg_outcomes``/``effective_decimal_odds``/``stake_units``
    rather than trusting the stored ``profit_units``. A manual edit of
    ``profit_units`` alone therefore cannot inflate the bank (H-01). Pending
    positions are not deducted — the bank is the settled wealth, and
    ``reserved`` is shown separately. Falls back to 100u on missing/corrupt
    performance or any inconsistency that cannot be recomputed.
    """
    perf = Path(localdata) / lane / "auto_tickets_performance.json"
    if not perf.exists():
        return PAPER_BANK_UNITS
    try:
        report = json.loads(perf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return PAPER_BANK_UNITS
    settled = 0.0
    for day in report.get("history") or []:
        if not isinstance(day, dict):
            continue
        for pos in day.get("positions") or []:
            if not isinstance(pos, dict):
                continue
            realised = _position_realised_profit(pos)
            if realised is not None:
                settled += realised
    return PAPER_BANK_UNITS + settled


def _dial_weights(tickets: Sequence[Dict[str, Any]]) -> Optional[List[float]]:
    """Per-ticket weight from the legs' ``admission_stake``, or ``None``.

    A ticket is worth what its legs are worth, averaged: one leg sized at zero
    and one at two percent is a ticket nobody can price, so the mean is the
    conservative reading.

    ``None`` means "these tickets never met the dial" — every leg was frozen
    before the field existed — and the caller keeps the legacy equal split.
    A list of zeros is a *different* answer: the dial looked and declined, and
    the caller must not turn that into money. Detecting the difference by field
    absence rather than by ``any(w > 0)`` is the whole point; the first version
    of this function could not tell "no opinion" from "no stake" and split an
    all-declined card equally.

    Note what this does NOT do: a zero-stake leg can still be eligible and can
    still ride a ticket (the rescue paths — shadow unlock, lane-profit override,
    model-beats-book — admit legs whose market record is negative). It rides at
    zero money.

    That is the DECIDED state, not an oversight, and it is pinned by
    ``test_the_stake_does_not_decide_eligibility`` so it cannot drift quietly in
    either direction. Composition stays closed because a zero-stake leg buys no
    measurement the system lacks: the calibration ledger reads scans, not
    tickets, so ticketing a leg the dial declined adds no graded row — only
    signalling and pool growth. The one thing that would reopen it is a market
    whose calibration needs ticket-graded volume the scans do not cover. None
    does today. Revisit if that changes; do not reopen it to make a card look
    fuller.
    """
    measured = False
    weights: List[float] = []
    for ticket in tickets:
        stakes: List[float] = []
        for leg in ticket.get("legs") or []:
            eligibility = leg.get("eligibility") or {}
            if "admission_stake" in eligibility:
                measured = True
            stakes.append(float(eligibility.get("admission_stake") or 0.0))
        weights.append(sum(stakes) / len(stakes) if stakes else 0.0)
    return weights if measured else None


def _allocate_live_stakes(
    tickets: Sequence[Dict[str, Any]],
    bank: float,
    stake_mode: str,
    stake_frac: float,
    kelly_frac: float,
    weights: Optional[Sequence[float]] = None,
    skim: float = 0.0,
    slots: Optional[int] = None,
) -> List[float]:
    """Live stake allocator — mirrors ``forecasting.replay._allocate_stakes``.

    * flat: 1.0u per position
    * daily_pct: ``bank*stake_frac`` divided equally over the card's slots. A
      ``weight`` is a veto, not a size: a position the dial priced above zero
      takes one slot, one it priced at zero takes none, and a slot nothing claims
      stays unspent rather than being redistributed
    * per_acca_pct: ``bank*stake_frac`` per ticket capped at 0.95 bank total
    * kelly: fractional Kelly capped at ``stake_frac`` of bank per day
    * skim: 0.1u probe (kept for parity with replay)
    """
    n = len(tickets)
    if n == 0 or bank <= 0:
        return [0.0] * n
    if stake_mode == "flat":
        return [1.0] * n
    if stake_mode == "skim":
        return [0.1] * n
    if stake_mode == "daily_pct":
        budget = bank * float(stake_frac)
        if weights is not None:
            raw_w = [
                float(weights[i] if i < len(weights) else weights[-1]) for i in range(n)
            ]
            staked = [w > 0 for w in raw_w]
            n_staked = sum(staked)
            if n_staked:
                # The day's money is divided equally over the card's slots, and a
                # slot the dial refused stays unspent. Two earlier readings both
                # failed on the 2026-12-14 Espanyol card (one priced leg, two at
                # zero): paying each position its own dial fraction gave 2.36
                # units where the day allowed 63.58, and paying each position a
                # share of the budget gave that single leg all 63.58 — 25% of a
                # 254-unit bank on one selection of one match. Equal slots keep
                # the day's risk where the policy says it belongs while refusing
                # money to a leg the dial priced at zero, which is what stops the
                # card staking both sides of the same total.
                slot_count = max(int(slots or 0), n_staked)
                per_slot = budget / slot_count
                return [per_slot if is_staked else 0.0 for is_staked in staked]
            # The dial looked at every ticket and declined all of them. Falling
            # back to the equal split here would stake money the dial refused —
            # the exact failure it exists to prevent, reachable through any
            # rescue path that admits a zero-stake leg.
            return [0.0] * n
        return [budget / n] * n
    if stake_mode == "per_acca_pct":
        raw = [bank * float(stake_frac)] * n
        cap = bank * 0.95
        total = sum(raw)
        if total > cap and total > 0:
            scale = cap / total
            return [s * scale for s in raw]
        return raw
    # kelly
    fracs: List[float] = []
    for ticket in tickets:
        odds = float(ticket.get("combined_decimal_odds") or 0.0)
        p = float(ticket.get("estimated_joint_win_probability") or 0.0)
        if odds <= 1.0 or not 0.0 < p < 1.0:
            fracs.append(0.0)
            continue
        edge = p * odds - 1.0
        if edge <= 0.0:
            fracs.append(0.0)
            continue
        full_k = edge / (odds - 1.0)
        fracs.append(float(kelly_frac) * full_k)
    total_f = sum(fracs)
    if total_f > float(stake_frac) and total_f > 0:
        scale = float(stake_frac) / total_f
        fracs = [f * scale for f in fracs]
    return [bank * f for f in fracs]


def _stake_policy_label(stake_mode: str, stake_frac: float, kelly_frac: float) -> str:
    if stake_mode == "flat":
        return "flat_one_paper_unit_per_position_no_refill_no_real_money"
    if stake_mode == "daily_pct":
        return f"daily_pct_{stake_frac:g}_of_bank_per_day_split_equally_no_real_money"
    if stake_mode == "per_acca_pct":
        return f"per_acca_pct_{stake_frac:g}_of_bank_per_ticket_capped_0.95_no_real_money"
    if stake_mode == "kelly":
        return f"kelly_frac_{kelly_frac:g}_capped_{stake_frac:g}_of_bank_per_day_no_real_money"
    return f"{stake_mode}_{stake_frac:g}_no_real_money"


# ---------------------------------------------------------------------------
# Quote attachment
# ---------------------------------------------------------------------------


def _line_key(market: str, line: Optional[float]) -> Optional[float]:
    """Exact-line identity of a quote/forecast (moneyline has no line)."""
    return None if market == "moneyline" else round(float(line or 0), 3)


def _quotes_by_market_line(
    quotes: Iterable[BookQuote],
) -> Dict[Tuple[str, str, Optional[float]], List[BookQuote]]:
    index: Dict[Tuple[str, str, Optional[float]], List[BookQuote]] = {}
    for quote in quotes:
        key = (quote.game_id, quote.market, _line_key(quote.market, quote.line))
        index.setdefault(key, []).append(quote)
    return index


def latest_quotes(quotes: Sequence[BookQuote]) -> List[BookQuote]:
    """Keep only each book's most recent board for one ``(game, market)``.

    The warehouse stores every snapshot it has ever seen, keyed by observation
    time, so an 08:15Z scan and a 16:15Z scan of the same fixture sit side by
    side. Attaching the *best* of both is not a price — it is cherry-picking a
    line the book has already moved off. Each ``(game, book, market)`` group is
    therefore reduced to its latest ``observed_utc``:

    * ``line`` is deliberately **not** part of the grouping key, so a book that
      shifts a spread from ``-3.5`` to ``-6.5`` supersedes the dead ``-3.5``
      quote instead of offering both;
    * every quote sharing that latest timestamp survives, because one snapshot
      legitimately quotes several alt lines;
    * distinct books stay side by side, so choosing between ``DraftKings`` and
      ``Bet365`` is still a live comparison.

    Input order is preserved, and an empty input stays empty.
    """
    latest: Dict[Tuple[str, str, str], datetime] = {}
    for quote in quotes:
        key = (quote.game_id, quote.book, quote.market)
        stamp = parse_utc(quote.observed_utc)
        previous = latest.get(key)
        if previous is None or stamp > previous:
            latest[key] = stamp
    if not latest:
        return []
    return [
        quote
        for quote in quotes
        if parse_utc(quote.observed_utc) == latest[(quote.game_id, quote.book, quote.market)]
    ]


def attach_quotes(forecasts: Iterable[Forecast], quotes: Sequence[BookQuote]) -> List[Forecast]:
    """Attach the best pre-tip named-book quote per exact market/line/selection.

    Post-tip evidence raises ``ValueError`` — it is never silently dropped at
    this boundary, because a dropped price looks like "no edge" instead of
    "the pipeline was late". The check runs against every supplied quote, not
    only the ones that survive ``latest_quotes``: a late snapshot is a pipeline
    failure whether or not a newer one superseded it.

    Pricing itself reads ``latest_quotes(quotes)``, so a stale earlier-tick
    snapshot cannot outbid the book's live board (whether the price or the line
    is what moved).
    """
    supplied = list(quotes)
    by_key = _quotes_by_market_line(latest_quotes(supplied))
    supplied_by_key = _quotes_by_market_line(supplied)
    priced: List[Forecast] = []
    for forecast in forecasts:
        key = (
            forecast.game_id,
            forecast.market,
            _line_key(forecast.market, forecast.line),
        )
        for quote in supplied_by_key.get(key, []):
            if quote.provenance != "named_book" or not quote.price_for(forecast.selection):
                continue
            if not quote.pre_match or parse_utc(quote.observed_utc) >= parse_utc(
                forecast.scheduled_utc
            ):
                raise ValueError(
                    f"post-tip quote rejected for {forecast.game_id} {forecast.market} "
                    f"{forecast.selection}: observed {quote.observed_utc} "
                    f">= scheduled {forecast.scheduled_utc}"
                )
        options = [
            quote
            for quote in by_key.get(key, [])
            if quote.provenance == "named_book" and quote.price_for(forecast.selection)
        ]
        if not options:
            continue
        best = max(options, key=lambda quote: quote.price_for(forecast.selection) or 0.0)
        forecast.book = best
        forecast.calibration = dict(forecast.calibration)
        priced.append(forecast)
    return priced


# ---------------------------------------------------------------------------
# Row serialisation (Ma_Golide-compatible candidate/pick rows)
# ---------------------------------------------------------------------------


def _book_row(forecast: Forecast) -> Optional[Dict[str, Any]]:
    book = forecast.book
    if book is None:
        return None
    return {
        "provider": book.provider,
        "book": book.book,
        "observed_utc": book.observed_utc,
        "source_modified_utc": None,
        "pre_match": book.pre_match,
        "main_line": book.main_line,
        "frozen": True,
        "price_provenance": "named_book",
        "source_permission": "unresolved",
        "operational_validation": "probation",
        "game_id": forecast.game_id,
        "market": book.market,
        "period": "full_game",
        "line": book.line,
        "selected_decimal_price": book.price_for(forecast.selection),
        "side_prices": {key: value for key, value in sorted(book.side_prices.items())},
    }


def pick_row(forecast: Forecast, day: str) -> Dict[str, Any]:
    """One frozen pick/leg row. Field set mirrors ``Forecast.to_dict`` + pick keys."""
    price = forecast.decimal_price
    return {
        "forecast_id": forecast.forecast_id,
        "pick_id": forecast.forecast_id,
        "date": day,
        "game_id": forecast.game_id,
        "league": forecast.league,
        "scheduled_utc": forecast.scheduled_utc,
        "home": forecast.home_name,
        "away": forecast.away_name,
        "market": forecast.market,
        "period": forecast.period,
        "selection": forecast.selection,
        "line": forecast.line,
        "role": forecast.role,
        "model": forecast.source,
        "source": forecast.source,
        "raw_probability": round(forecast.raw_probability, 6),
        "calibrated_probability": (
            None
            if forecast.calibrated_probability is None
            else round(forecast.calibrated_probability, 6)
        ),
        "push_probability": round(forecast.push_probability, 6),
        "alternative_probabilities": {
            key: round(value, 6)
            for key, value in sorted(forecast.alternative_probabilities.items())
        },
        "expected_margin": forecast.expected_margin,
        "expected_total": forecast.expected_total,
        # D6 disclosure: ``expected_margin`` is the HOME-team fixture margin on
        # every row of a game (moneyline both sides, all spread lines). The
        # value is unchanged; this key only says so at the row level.
        "margin_orientation": "home",
        # D3 disclosure: the fitted state behind raw_probability (home factor,
        # league rate, sigmas, priors, n). Read-only provenance; no gate reads
        # it. Empty only for forecasts built outside an engine (tests, replay).
        "model_fit": dict(forecast.fit_params),
        "training_outcome_rows": int(forecast.calibration.get("n") or 0),
        # Reader trap (documented, kept): this counts calibration OUTCOME ROWS
        # (one per side per market), not games - the game count is
        # calibration.n_games. The population labels the calibration block
        # carries are the authority on what each number means.
        "book": _book_row(forecast),
        "prediction": {
            "provider": "espn",
            "model": forecast.source,
            "observed_utc": forecast.book.observed_utc if forecast.book else None,
            "frozen": True,
        },
        "calibration": dict(forecast.calibration),
        "calibration_version": forecast.calibration.get("calibration_version"),
        "eligibility": dict(forecast.eligibility),
        "bucket": "OK",
        "prior_heavy": False,
        "price_evidence": {
            "book": forecast.book.book if forecast.book else None,
            "selected_decimal_price": price,
            "observed_utc": forecast.book.observed_utc if forecast.book else None,
        },
        "grade_status": "pending",
        "outcome": None,
        "paper_only": True,
    }


def row_price(row: Dict[str, Any]) -> Optional[float]:
    book = row.get("book") or {}
    price = book.get("selected_decimal_price")
    if isinstance(price, (int, float)) and not isinstance(price, bool) and price > 1.0:
        return float(price)
    side = (book.get("side_prices") or {}).get(str(row.get("selection") or ""))
    if isinstance(side, (int, float)) and not isinstance(side, bool) and side > 1.0:
        return float(side)
    return None


# ---------------------------------------------------------------------------
# Eligibility gate
# ---------------------------------------------------------------------------


@dataclass
class GatePolicy:
    min_leg_odds: float = MIN_LEG_ODDS
    max_leg_odds: float = MAX_LEG_ODDS
    brier_cap_2way: float = DEFAULT_BRIER_CAP_2WAY
    brier_cap_3way: float = DEFAULT_BRIER_CAP_3WAY
    min_roi_samples: int = MIN_ROI_SAMPLES
    require_named_book: bool = True
    #: When true, sample-size gates (calibration sufficiency, Brier cap,
    #: ``prior_roi_insufficient_sample``, ``book_benchmark_implausible``) may be
    #: bypassed with an audit flag instead of refusing the leg. The flag travels
    #: in ``eligibility.provisional_sample_gate_bypassed`` and the ticket's
    #: ``provisional_leg_count`` so a cold lane can price from empty without
    #: forging a strict history it does not yet have.
    allow_provisional: bool = False
    #: Hard sanity cap on ``p*O - 1``. ``None`` disables the cap, which is what
    #: replay passes when rebuilding a receipt frozen before the cap existed —
    #: a legacy pool must not be retroactively re-filtered by a new constant.
    max_claimed_edge: Optional[float] = MAX_CLAIMED_EDGE
    #: Floor on ``p*O - 1``: refuse a leg the model itself prices below the
    #: offered price. The cap above says "+15% is a broken input"; this says
    #: "a negative claim is not a bet", and the two are the same coherence
    #: requirement from opposite ends. ``None`` disables it, which is what
    #: replay passes when rebuilding a receipt frozen before the floor existed.
    min_claimed_edge: Optional[float] = None
    #: Non-blocking audit threshold for ``p*O - 1``. ``None`` disables tagging.
    edge_flag_threshold: Optional[float] = EDGE_FLAG_THRESHOLD
    #: Admit legs the lane's own gate refused (``acca_eligible`` false). Default
    #: false: the lane's gate is the only admission with authority in
    #: production. It exists so the harness can replay the book a refused leg
    #: would have produced instead of only counting it, and it is never set by
    #: a production caller — the refusal ledger prices these legs at -6.2% flat.
    admit_refused: bool = False
    #: A model that cannot beat the devigged book price on the same fixtures is
    #: not calibrated, it is overconfident, so the paired Brier gates the lane.
    require_model_beats_book_brier: bool = True
    min_book_brier_games: int = DEFAULT_MIN_BOOK_BRIER_GAMES
    #: Two tickets on one card must not share a fixture: correlated tickets are
    #: one bet wearing two stakes, and the bankroll treats them as independent.
    require_disjoint_games: bool = True
    #: Fractional-Kelly multiplier the dial sizes a leg with. The dial can only
    #: ever return less than this, never more: it starts from full Kelly on the
    #: posterior edge and multiplies by a confidence in [0, 1].
    kelly_fraction: float = DEFAULT_KELLY_FRAC

    def brier_cap(self, league: League, market: str = "moneyline") -> float:
        """Brier capacity for one market: 3-way only where a draw is priced.

        The cap follows the market's cardinality, not the sport's. A soccer
        ``spread`` or ``total`` is a two-outcome market, so the looser 0.25 cap
        applies; only a 3-way ``moneyline`` earns the stricter 0.22.
        """
        three_way = league.has_draw and market == "moneyline"
        return self.brier_cap_3way if three_way else self.brier_cap_2way

    def to_policy_dict(self) -> Dict[str, Any]:
        return {
            "kelly_fraction": self.kelly_fraction,
            "min_leg_odds": self.min_leg_odds,
            "max_leg_odds": self.max_leg_odds,
            "brier_cap": self.brier_cap_2way,
            "brier_cap_three_way": self.brier_cap_3way,
            "min_roi_samples": self.min_roi_samples,
            "require_named_book": self.require_named_book,
            "max_claimed_edge": self.max_claimed_edge,
            "edge_flag_threshold": self.edge_flag_threshold,
            "require_model_beats_book_brier": self.require_model_beats_book_brier,
            "min_book_brier_games": self.min_book_brier_games,
            "require_disjoint_games": self.require_disjoint_games,
            "allow_provisional": self.allow_provisional,
        }


#: Pseudo-count the ROI band's realised figure is shrunk toward when it is
#: used as evidence ABOUT a claimed edge. Same five units ``roi_band`` shrinks
#: with, so the two cannot disagree about how much a short record is worth.
ROI_SHRINK_UNITS = 5.0


def _normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


#: Provisional reasons that let a leg onto a card but not into the bank.
#:
#: Both mean "the lane's own settled record says no, and something overrode it":
#: ``prior_roi_shadow_unlock`` (the picks it wanted and the gate refused were
#: winning) and ``prior_roi_not_positive_but_lane_profit_positive`` (the lane is
#: green on flat units overall). Either can be true by accident — ncaa_m's unlock
#: sat 0.65 standard errors from zero, nhl's override rested on +2.60u across
#: seven settled tickets — so they buy a place on the card and a graded record,
#: which is what an override is for, and not a stake, which is what it is not.
#:
#: Deliberately not in this set: ``prior_roi_insufficient_sample``. That is not a
#: verdict against the lane, it is the absence of one, and it is the only door a
#: new lane can come through. Zeroing it would mean no lane ever acquires the
#: picks that would let it earn a verdict. esp.1 sits behind that door today.
PROVISIONAL_STAKE_VETO_REASONS = frozenset(
    {
        "prior_roi_shadow_unlock",
        "prior_roi_not_positive_but_lane_profit_positive",
    }
)


def provisional_stake_veto(provisional_reasons: Sequence[str]) -> Optional[str]:
    """The reason that forbids a stake, or ``None`` when the leg may be staked.

    One place decides this, and the card records which reason it was
    (``admission_stake_vetoed_by``) so a zero is never unexplained.
    """
    for reason in provisional_reasons or ():
        if reason in PROVISIONAL_STAKE_VETO_REASONS:
            return str(reason)
    return None


def admission_stake(
    *,
    probability: float,
    price: float,
    prior_roi: Optional[Dict[str, Any]] = None,
    prior_calibration: Optional[Dict[str, Any]] = None,
    kelly_frac: float = DEFAULT_KELLY_FRAC,
) -> Dict[str, Any]:
    """How much of the bank this leg is worth — the dial, in one place.

    THE CONTRACT, because this round's whole argument was about two authorities
    being read as if they measured the same thing:

    * **The confidence axis has an interval.** ``prior_calibration`` is a paired
      Brier band whose spread is taken across fixtures, so it can say "beats the
      price" or "trails it" with a stated interval. It multiplies the stake and
      is the only input allowed to veto: a market that trails the closing line
      gets zero, whatever its claimed edge says.
    * **The direction axis has no interval and does not pretend to.** The ROI
      band is a shrunk point estimate by design — at odds near 1.9 a real test of
      a 2% ROI needs ~6,100 settled picks, so an interval there would be a
      verdict-shaped artefact. It is used only as a prior on the MEAN: how much
      of a claimed edge survived settlement historically. Its weight decides how
      far the posterior leans that way, and nothing more.

    The three answers this can give, in the order they are checked:

    * ``trails_closing_line`` — zero, and the reason is the calibration record.
    * ``no_edge_after_record`` — zero, because the claimed edge shrunk toward the
      realised one leaves nothing to bet. This is "level with the price" said as
      a number instead of a door.
    * ``stake`` — ``kelly_frac * kelly * confidence``, where kelly is the
      fractional-Kelly bet on the POSTERIOR edge and confidence is the
      calibration band's one-sided probability that the model is ahead.

    A market with no measurement is not penalised: absence of evidence is not
    evidence of parity, and the stake falls back to the claimed edge at full
    confidence (the cold-start behaviour the gate already had).
    """
    price = float(price)
    # ``claimed_edge`` is one leg's ``p*O - 1``. Any table that reports it must
    # say how it aggregated (mean or median) and over which population, because
    # the populations differ threefold while the aggregations do not. On ncaa_m
    # moneyline, the picks the gate can act on (``max_claimed_edge`` applied,
    # ``clean_only`` on, n=37) average +5.0% with a median of +3.4%, while the
    # uncapped pool (n=76) gives +17.8% / +15.6%. That gap is the edge cap, and
    # the uncapped tail is exactly what ``edge_implausible`` refuses.
    #
    # The first published version of this table also switched the clean filter
    # off (``clean_only=False``), which is the only rule that reproduces all six
    # of its rows: nba total +12.8% is a median over 24 rows where the gate's
    # population has 14, nfl spread +4.4% over 14 where it has 10, nhl moneyline
    # +12.2% over 25 where it has 14. Two filters were off and neither was
    # declared. Quoting any of that as "the model's claim" quotes picks the
    # system would never have bet — refused picks, at implausible edges.
    claimed = float(probability) * price - 1.0
    realised: Optional[float] = None
    weight = 0.0
    if prior_roi:
        status = str(prior_roi.get("status") or "")
        value = prior_roi.get("roi")
        if status in {"positive", "non_positive", "provisional_lane_profit_override"}:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                realised = float(value)
                weight = float(prior_roi.get("weight") or 0.0)
    posterior = claimed
    shrink = 0.0
    if realised is not None and weight > 0:
        shrink = weight / (weight + ROI_SHRINK_UNITS)
        posterior = (1.0 - shrink) * claimed + shrink * realised

    verdict = str((prior_calibration or {}).get("verdict") or "")
    if verdict == "trails":
        return {
            "stake": 0.0,
            "reason": "trails_closing_line",
            "claimed_edge": round(claimed, 6),
            "posterior_edge": round(posterior, 6),
            "roi_shrink": round(shrink, 6),
            "kelly": 0.0,
            "confidence": 0.0,
        }
    if verdict == "beats":
        confidence = 1.0
    elif verdict == "unknown":
        delta = (prior_calibration or {}).get("delta")
        se = (prior_calibration or {}).get("se")
        if isinstance(delta, (int, float)) and isinstance(se, (int, float)) and se > 0:
            confidence = _normal_cdf(-float(delta) / float(se))
        else:
            confidence = 1.0
    else:
        # cold_start, or no calibration opinion supplied at all.
        confidence = 1.0

    variance = price - 1.0
    kelly = max(0.0, posterior / variance) if variance > 0 else 0.0
    if kelly <= 0.0:
        return {
            "stake": 0.0,
            "reason": "no_edge_after_record",
            "claimed_edge": round(claimed, 6),
            "posterior_edge": round(posterior, 6),
            "roi_shrink": round(shrink, 6),
            "kelly": 0.0,
            "confidence": round(confidence, 6),
        }
    return {
        "stake": round(float(kelly_frac) * kelly * confidence, 6),
        "reason": "stake",
        "claimed_edge": round(claimed, 6),
        "posterior_edge": round(posterior, 6),
        "roi_shrink": round(shrink, 6),
        "kelly": round(kelly, 6),
        "confidence": round(confidence, 6),
    }


def _admission_authority(
    *,
    hard_reasons: Sequence[str],
    roi_status: Optional[str],
    calibration_beats: bool,
    cold_start: bool,
    shadow_unlocked: bool,
) -> str:
    """One word for what let this leg in — or what kept it out.

    Order matters and is the order the gate evaluates: a refusal is a refusal
    whoever else would have agreed; then the authorities that can admit on their
    own evidence (the lane's record, its shadow record, or its probabilities);
    then the plain ROI band.
    """
    if hard_reasons:
        return "refused"
    if cold_start:
        return "cold_start"
    if shadow_unlocked:
        return "shadow"
    if calibration_beats and roi_status != "positive":
        return "calibration"
    if roi_status == "positive":
        return "roi_band"
    return "provisional"


def gate_forecast(
    forecast: Forecast,
    *,
    report: CalibrationReport,
    league: League,
    prior_roi: Optional[Dict[str, Any]],
    policy: GatePolicy = GatePolicy(),
    calibrated_probability: Optional[float] = None,
    lane_profit: Optional[float] = None,
    prior_calibration: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Stamp ``eligibility`` + ``calibration`` on a forecast; returns the reasons.

    A lane with no settled history at all may admit a strictly gated pick once
    (``cold_start_no_settled_history``); every other missing gate fails closed.
    """
    price = forecast.decimal_price
    # The intercept is selection-specific: a 2-way market's away side is the
    # mirror of its home side, so calibrating both with one pooled offset was
    # quietly mis-pricing one of them. A 3-way market is handed the
    # simplex-normalised probability of its whole fixture instead (see
    # ``_market_normalised_probabilities``): independent per-class offsets sum to
    # 0.954..1.051, and every consumer downstream multiplies those numbers.
    probability = (
        float(calibrated_probability)
        if calibrated_probability is not None
        else report.calibrate(forecast.raw_probability, forecast.selection)
    )
    forecast.calibrated_probability = probability
    forecast.calibration = report.to_dict()
    hard_reasons: List[str] = []
    provisional_reasons: List[str] = []
    # The calibration authority. Two gates answer different questions: the ROI
    # band asks "did we get paid", the calibration band asks "was the number
    # better than the price". At these odds the first needs ~6,100 settled picks
    # to separate a 2% edge from noise and the second needs ~55, so the second
    # is the one that can actually carry a verdict — in either direction.
    calibration = prior_calibration or {}
    calibration_verdict = str(calibration.get("verdict") or "unknown")
    calibration_beats = calibration_verdict == "beats"
    calibration_trails = calibration_verdict == "trails"
    edge = claimed_edge(probability, price)
    flagged = bool(
        edge is not None
        and policy.edge_flag_threshold is not None
        and edge > policy.edge_flag_threshold
    )
    if forecast.book is None or (policy.require_named_book and forecast.book.provenance != "named_book"):
        hard_reasons.append("no_pre_tip_named_book_quote")
    if price is None:
        hard_reasons.append("no_price")
    else:
        if not (policy.min_leg_odds <= price <= policy.max_leg_odds):
            hard_reasons.append("price_outside_ticket_band")
        if expected_value(probability, forecast.push_probability, price) <= 0.0:
            # 2026-12-08 was backwards: EV>0 0W-7L -100% (nba), EV≤0 7W-0L +78% —
            # the EV uses a calibrated p that is noise when the model is not
            # sufficient or trails the book. Only hard-block when we trust the p
            # (sufficient && beats_book). Otherwise downgrade to provisional
            # audit — kelly ranking already de-prioritises EV≤0 (-inf), so fair
            # boards still produce no winning tickets, but real winners like
            # nba's 7W-0L are no longer hard-refused while cold.
            if not report.sufficient or report.beats_book is False:
                provisional_reasons.append("non_positive_expected_value_but_model_uncertain")
            else:
                hard_reasons.append("non_positive_expected_value")
        # A +15% edge on a priced market is not a signal, it is a broken input:
        # the probability and the price cannot both be right. Anything between
        # the flag threshold (10%) and the cap still trades, tagged for the
        # audit.
        if (
            policy.max_claimed_edge is not None
            and edge is not None
            and edge > policy.max_claimed_edge
        ):
            hard_reasons.append("edge_above_sanity_cap")
        # The mirror of the cap: a leg the model prices below the price it is
        # being offered is not a bet, it is a coherence failure. Only enforced
        # when a floor is set, so frozen receipts replay unchanged.
        if (
            policy.min_claimed_edge is not None
            and edge is not None
            and edge < policy.min_claimed_edge
        ):
            hard_reasons.append("claimed_edge_below_floor")
    # Sample-size gates that may be bypassed when the lane is cold. The model
    # has no settled evidence to measure yet, so refusing forever is the same as
    # refusing to learn. When ``allow_provisional`` is on these move to a
    # provisional list: they are audited but do not make the leg ineligible.
    # Hard gates (price, EV, cap, positive ROI, worse-than-book) still refuse.
    if not report.sufficient:
        if policy.allow_provisional:
            provisional_reasons.append("calibration_not_sufficient_for_accas")
        else:
            hard_reasons.append("calibration_not_sufficient_for_accas")
    capacity = policy.brier_cap(league, str(forecast.market))
    if report.brier is not None and report.brier > capacity:
        if policy.allow_provisional:
            provisional_reasons.append("brier_above_lane_cap")
        else:
            hard_reasons.append("brier_above_lane_cap")
    # The book is the sharpest publicly available forecast, so a model that
    # trails the devigged price on the same fixtures is selling a probability
    # with less information than the price it bets against. This lives HERE and
    # not in ``report.reasons``: the report's ``sufficient`` flag decides whether
    # Platt is fitted at all, and switching the fit off for a segment that
    # trails the book would make the raw tilt permanent.
    if (
        policy.require_model_beats_book_brier
        and report.beats_book is False
        and report.n_book_games >= policy.min_book_brier_games
    ):
        if policy.allow_provisional:
            provisional_reasons.append("worse_than_book")
        else:
            hard_reasons.append("worse_than_book")
    # Fail CLOSED on a benchmark that cannot be a book. A segment whose paired
    # book Brier is worse than an uninformative uniform split has been scored
    # against the wrong snapshot or the wrong side; ``beats_book`` is then a
    # statement about broken data, not about skill, so it may not admit a leg.
    # Deliberately not folded into ``worse_than_book``: "the benchmark is
    # unmeasurable" and "the model trails a real book" are different verdicts
    # and only one of them is the model's fault.
    if (
        policy.require_model_beats_book_brier
        and report.book_benchmark_implausible
    ):
        if policy.allow_provisional:
            provisional_reasons.append("book_benchmark_implausible")
        else:
            hard_reasons.append("book_benchmark_implausible")
    roi_status = (prior_roi or {}).get("status")
    if roi_status == "insufficient_sample":
        if policy.allow_provisional:
            provisional_reasons.append("prior_roi_insufficient_sample")
        else:
            hard_reasons.append("prior_roi_insufficient_sample")
    elif roi_status == "cold_start":
        pass  # self-terminating admission; flagged in the row for the card
    elif roi_status == "shadow_unlocked":
        # The lane's own record is not positive, but the picks it WANTED and the
        # gate refused have been winning inside the shadow window. That is the
        # question a shut lane should have to answer — "would I have won?" — and
        # it is answered by picks, not by a calendar. Flagged, never silent: the
        # leg is admitted with the shadow record on the row beside it.
        provisional_reasons.append("prior_roi_shadow_unlock")
    elif roi_status == "provisional_lane_profit_override":
        # Lane's settled *tickets* are net green — a single market's pick-ROI
        # must not hard-block the whole lane. Downgrade to audit, not refuse.
        provisional_reasons.append("prior_roi_not_positive_but_lane_profit_positive")
    elif roi_status != "positive":
        # Read the STATUS, not the raw number. ``roi_band`` already applied both
        # floors (unshrunk profit > 0 AND shrunk ROI > +2%) and labelled a band
        # that misses either one ``non_positive``. Re-deriving the verdict from
        # ``roi > 0`` here let a band at +1.5% through the very gate that exists
        # to refuse it.
        if calibration_beats:
            # The lane's cash record is not positive, but on this market its
            # probabilities have demonstrably beaten the closing line. The
            # money is the noisier of the two measurements, so it does not get
            # the final word: the leg is admitted, and the row says which
            # authority admitted it.
            provisional_reasons.append(
                "prior_roi_not_positive_but_model_beats_book"
            )
        else:
            hard_reasons.append("prior_roi_not_positive")
    # Trailing the closing line is a refusal even when the ROI band is green.
    # A green band on a model that loses to the price is luck being promoted to
    # a policy; the interval has to exclude zero on the wrong side before this
    # fires, so it cannot be a coin flip in the other direction either.
    if calibration_trails:
        hard_reasons.append("market_trails_closing_line")
    cold_start = roi_status == "cold_start"
    shadow_unlocked = roi_status == "shadow_unlocked" and not hard_reasons
    # An override buys a place on the card, never a stake. Resolved here, after
    # every provisional reason is known and before the dial is asked, so the two
    # cannot disagree: the stake is zero and the reason it is zero travels with
    # the leg.
    _stake_veto = provisional_stake_veto(provisional_reasons)
    # The dial. It runs after every hard refusal, so a leg that has already been
    # vetoed for a data reason gets zero without the arithmetic, and a leg that
    # has not is sized by the two authorities: calibration for confidence, the
    # ROI band for how much of the claim survived settlement. Hard reasons
    # multiply to zero; trails is a veto of its own.
    dial = admission_stake(
        probability=float(probability),
        price=float(price),
        prior_roi=prior_roi,
        prior_calibration=prior_calibration,
        kelly_frac=policy.kelly_fraction,
    )
    if hard_reasons and dial["stake"] > 0:
        dial = {**dial, "stake": 0.0, "reason": "refused_before_sizing"}
    # Deliberately NOT a refusal. A zero stake is a statement about money, and
    # turning it into an eligibility test would put a zero-stake leg on a ticket
    # that carries nothing — a worse answer than the door it replaced. The dial
    # sizes what may be staked; whether a market is priced at all is still the
    # gate's question, and the row now says both numbers so the two can be
    # compared instead of confused.
    provisional_bypassed = bool(provisional_reasons) and not hard_reasons
    # For audit completeness ``reasons`` carries every gate that fired (hard +
    # provisional) in gate-evaluation order. ``provisional_reasons`` is the
    # subset that was bypassed. Eligibility is decided by hard reasons only.
    reasons = hard_reasons + provisional_reasons
    eligibility = {
        "acca_eligible": not hard_reasons,
        "reasons": reasons,
        "hard_reasons": list(hard_reasons),
        "provisional_reasons": list(provisional_reasons),
        "provisional_sample_gate_bypassed": provisional_bypassed,
        "allow_provisional": bool(policy.allow_provisional),
        "evidence_state": "walk_forward_calibrated" if report.sufficient else "provisional",
        "cold_start_admitted": cold_start and not hard_reasons,
        "brier_cap": capacity,
        "model_brier": report.brier,
        "claimed_edge": None if edge is None else round(edge, 6),
        "edge_implausible": flagged,
        "prior_roi_cold_start_provisional": cold_start,
        # Which authority admitted (or refused) this leg. Named, never implied:
        # a reader must be able to tell a leg admitted on its cash record from
        # one admitted on its probabilities.
        "admission_authority": _admission_authority(
            hard_reasons=hard_reasons,
            roi_status=roi_status,
            calibration_beats=calibration_beats,
            cold_start=cold_start,
            shadow_unlocked=shadow_unlocked,
        ),
        "admission_stake": (
            dial["stake"] if _stake_veto is None else 0.0
        ),
        "admission_stake_reason": (
            dial["reason"] if _stake_veto is None else "provisional_override_no_stake"
        ),
        # Which override bought the leg a place on the card without buying it a
        # stake. Absent when the leg may carry money.
        "admission_stake_vetoed_by": _stake_veto,
        "admission_confidence": dial["confidence"],
        "admission_posterior_edge": dial["posterior_edge"],
        "admission_claimed_edge": dial["claimed_edge"],
        "admission_roi_shrink": dial["roi_shrink"],
        "prior_calibration_verdict": calibration_verdict,
        "prior_calibration_n": calibration.get("n"),
        "prior_calibration_delta": calibration.get("delta"),
        # A leg let back in because the picks this lane wanted and the gate
        # refused have been winning. The shadow record travels with the verdict
        # so the card can say what the lane was judged on.
        "prior_roi_shadow_unlock": shadow_unlocked,
        "prior_roi_shadow_n": (prior_roi or {}).get("shadow_n"),
        "prior_roi_shadow_roi": (prior_roi or {}).get("shadow_roi"),
        "beats_book": report.beats_book,
        "brier_delta_vs_book": (
            None if report.brier_delta is None else round(report.brier_delta, 6)
        ),
        # Published beside the close verdict, never in front of it: the gate
        # above reads ``beats_book`` only, so a lane cannot become ticketable
        # by beating an opening line the market has since moved off.
        "brier_delta_vs_open": (
            None
            if getattr(report, "brier_delta_vs_open", None) is None
            else round(report.brier_delta_vs_open, 6)
        ),
        "n_book_games_open": getattr(report, "n_book_games_open", 0),
        "n_book_games_moved": getattr(report, "n_book_games_moved", 0),
    }
    forecast.eligibility = eligibility
    return eligibility


def score_forecasts(
    forecasts: Iterable[Forecast],
    quotes: Sequence[BookQuote],
    *,
    league: League,
    reports: Dict[Tuple[str, str, str, str], CalibrationReport],
    prior_roi: Optional[Dict[str, Any]] = None,
    prior_roi_by_market: Optional[Dict[str, Dict[str, Any]]] = None,
    prior_calibration_by_market: Optional[Dict[str, Dict[str, Any]]] = None,
    policy: GatePolicy = GatePolicy(),
    lane_profit: Optional[float] = None,
) -> List[Forecast]:
    """Attach quotes, then stamp calibration + eligibility on every forecast.

    Only rows whose segment has a walk-forward report are returned; an
    uncalibrated segment is a coverage gap, not a reason to guess.

    ``prior_roi_by_market`` scopes the ROI gate to the market being priced. A
    market with no settled picks of its own is ``cold_start`` — it never
    inherits another market's losses, which is what let a bleeding uncalibrated
    ``total`` book veto a profitable ``moneyline`` one. When the mapping is
    omitted the lane-wide ``prior_roi`` band applies, unchanged.
    """
    attached = list(attach_quotes(forecasts, quotes))
    normalised = _market_normalised_probabilities(attached, reports)
    scored: List[Forecast] = []
    for forecast in attached:
        segment = (forecast.league, forecast.market, forecast.period, forecast.source)
        report = reports.get(segment)
        if report is None:
            continue
        gate_forecast(
            forecast,
            report=report,
            league=league,
            prior_roi=_market_prior_roi(forecast, prior_roi, prior_roi_by_market),
            policy=policy,
            calibrated_probability=normalised.get(id(forecast)),
            lane_profit=lane_profit,
            prior_calibration=_market_prior_calibration(
                forecast, prior_calibration_by_market
            ),
        )
        scored.append(forecast)
    return scored


def _market_normalised_probabilities(
    forecasts: Sequence[Forecast],
    reports: Dict[Tuple[str, str, str, str], CalibrationReport],
) -> Dict[int, float]:
    """``id(forecast) -> simplex-normalised probability`` for 3-way fixtures.

    A ``per_class`` report fits one intercept per selection, so calibrating
    ``home``/``draw``/``away`` independently does not preserve ``sum == 1``: a
    skewed soccer ladder measured sums of 0.954..1.051, which at FAIR odds
    manufactured claimed edges of +3%..+11% — inside the 15% cap, so they traded.
    The tuple is normalised once per fixture here, at the boundary where the
    published probability is set.

    ``calibrate_market`` renormalises only when the whole class set is present,
    so a fixture with a missing side is passed through per-class calibrated and
    unchanged.
    """
    groups: Dict[Tuple[Any, ...], List[Forecast]] = {}
    for forecast in forecasts:
        segment = (forecast.league, forecast.market, forecast.period, forecast.source)
        report = reports.get(segment)
        if report is None or not (report.per_class and report.sufficient):
            continue
        groups.setdefault(segment + (forecast.game_id, forecast.line), []).append(forecast)
    overrides: Dict[int, float] = {}
    for key, group in groups.items():
        report = reports[key[:4]]
        normalised = report.calibrate_market(
            {str(forecast.selection): float(forecast.raw_probability) for forecast in group}
        )
        for forecast in group:
            value = normalised.get(str(forecast.selection))
            if value is not None:
                overrides[id(forecast)] = float(value)
    return overrides


def _market_prior_roi(
    forecast: Forecast,
    prior_roi: Optional[Dict[str, Any]],
    prior_roi_by_market: Optional[Dict[str, Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """The ROI band that applies to one forecast's market.

    Missing markets are an explicit ``cold_start``: a market with no graded
    picks of its own must not be judged by its neighbours' results.
    """
    if prior_roi_by_market is None:
        return prior_roi
    scoped = prior_roi_by_market.get(str(forecast.market))
    if scoped is not None:
        return scoped
    return {
        "status": "cold_start",
        "n": 0,
        "roi": None,
        "weight": 0.0,
        "provisional": True,
        "flag": "prior_roi_cold_start_provisional",
    }


def _market_prior_calibration(
    forecast: Forecast,
    by_market: Optional[Dict[str, Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """The calibration band for this forecast's market, or ``None``.

    ``None`` (no mapping supplied) means "this caller has no measurement-ledger
    opinion", which leaves the gate exactly as it was. A market the mapping
    omits is the same: silence is not evidence, and must not be read as a
    refusal.
    """
    if by_market is None:
        return None
    return by_market.get(str(forecast.market))


# ---------------------------------------------------------------------------
# Prior ROI band from settled individual picks
# ---------------------------------------------------------------------------


def _book_probability(row: Dict[str, Any]) -> Optional[float]:
    """The devigged closing probability for the side this row took, or ``None``.

    A one-sided quote still has a price and is kept (its implied probability is
    the only evidence there is); a row with no book at all is dropped by the
    caller rather than scored against a guess.
    """
    book = row.get("book") or {}
    if not isinstance(book, dict):
        return None
    return devig_probability(
        book.get("side_prices") or {},
        str(row.get("selection")),
        book.get("selected_decimal_price"),
        allow_single_side_fallback=True,
    )


def calibration_history_by_market(
    localdata: Path,
    league: League,
    *,
    max_claimed_edge: Optional[float] = MAX_CLAIMED_EDGE,
) -> Dict[str, List[Tuple[float, float, int]]]:
    """``market -> [(model_prob, book_prob, result)]`` over EVERY graded pick.

    This is the measurement ledger, and it is deliberately **not** the ledger
    the gate decides on. ``clean_only=False`` here means a pick the gate refused
    still scores the model: a gate that could shrink its own calibration sample
    would be sealing its own evidence supply, which is exactly the defect the
    shadow channel was built to break on the capital side.

    Scoring forecasts is not betting them. Brier is a proper scoring rule on a
    probability, so every priced pick the model favoured is fair game whether or
    not a ticket was ever placed — and the sample grows ~10x faster than the
    bought-leg one.
    """
    grouped: Dict[str, List[Tuple[float, float, int, str]]] = {}
    for pick in _settled_pick_rows(
        localdata,
        league,
        max_claimed_edge=max_claimed_edge,
        clean_only=False,
    ):
        if pick.outcome not in {"win", "loss"}:
            continue
        if pick.probability is None or pick.book_probability is None:
            continue
        result = 1 if pick.outcome == "win" else 0
        grouped.setdefault(pick.market, []).append(
            (float(pick.probability), float(pick.book_probability), result, pick.game)
        )
    return grouped


def calibration_band(
    pairs: Sequence[Tuple[float, float, int, str]],
    *,
    min_pairs: int = CALIBRATION_MIN_PAIRS,
    min_games: int = CALIBRATION_MIN_GAMES,
    z_refuse: float = CALIBRATION_Z_REFUSE,
    z_admit: float = CALIBRATION_Z_ADMIT,
) -> Dict[str, Any]:
    """Is the model's probability better than the price's, and by how much?

    The interval decides, not a constant: ``beats`` needs the whole interval
    below zero at the admission bar, ``trails`` the whole interval above it at
    the refusal bar, and anything that straddles zero is ``unknown`` - which is
    an honest state, not a refusal. No time decay: calibration is a property of
    the model on this market, and a half-life would let a bad month age into a
    good verdict.

    Three guards, each of them a defect this function shipped with:

    * **Clustered by game.** One fixture contributes several markets, and those
      picks rise and fall with the same result. Treating them as independent
      divides the standard error by sqrt(k) and manufactures significance from a
      handful of games. The mean is still taken over picks, the interval over
      *games*: the unit of independent evidence is the fixture, not the row.
    * **Degenerate variance refuses to speak.** Eight identical deltas give a
      standard error of exactly zero, and any interval built on it is a
      verdict-shaped artefact. With zero spread there is nothing to be
      confident about, so the band says ``unknown``.
    * **Asymmetric bars.** See ``CALIBRATION_Z_ADMIT``.
    """
    usable = [(m, b, r, g) for m, b, r, g in pairs]
    n = len(usable)
    games = {str(g) for _m, _b, _r, g in usable} or {""}
    n_games = len(games)
    # Two floors, because a pair count does not buy degrees of freedom: the
    # interval is taken across fixtures, so fixtures are what must be counted.
    short = n < min_pairs or n_games < min_games
    band: Dict[str, Any] = {
        "status": "cold_start" if short else "measured",
        "n": n,
        "n_games": n_games,
        "roi": None,
        "weight": float(n),
        "provisional": short,
        "flag": "prior_calibration_cold_start_provisional" if short else None,
        "verdict": "cold_start" if short else "unknown",
        "delta": None,
        "se": None,
    }
    if short:
        return band
    deltas = [(float(m) - r) ** 2 - (float(b) - r) ** 2 for m, b, r, _g in usable]
    mean = sum(deltas) / n
    # Cluster-robust: average inside each game, then take the spread ACROSS games.
    per_game: Dict[str, List[float]] = {}
    for (m, b, r, g), delta in zip(usable, deltas):
        per_game.setdefault(str(g), []).append(delta)
    game_means = [sum(v) / len(v) for v in per_game.values()]
    band.update(
        {
            "delta": round(mean, 6),
            "model_brier": round(sum((float(m) - r) ** 2 for m, _b, r, _g in usable) / n, 6),
            "book_brier": round(sum((float(b) - r) ** 2 for _m, b, r, _g in usable) / n, 6),
        }
    )
    if len(game_means) < 2:
        return band
    grand = sum(game_means) / len(game_means)
    game_var = sum((x - grand) ** 2 for x in game_means) / (len(game_means) - 1)
    if game_var <= 0:
        # Every fixture scored identically: no spread, no interval, no verdict.
        return band
    se = math.sqrt(game_var / len(game_means))
    verdict = "unknown"
    if mean + z_admit * se < 0:
        verdict = "beats"
    elif mean - z_refuse * se > 0:
        verdict = "trails"
    band.update(
        {
            "verdict": verdict,
            "se": round(se, 6),
            "upper": round(mean + z_admit * se, 6),
            "lower": round(mean - z_refuse * se, 6),
        }
    )
    return band


def roi_band(
    settled: Sequence[Tuple[str, float, str]],
    *,
    as_of_day: str,
    min_samples: int = MIN_ROI_SAMPLES,
    half_life_days: float = 30.0,
) -> Dict[str, Any]:
    """Recency-weighted, shrunk ROI of prior settled individual picks.

    A point estimate, not an interval: there is no standard error here to
    cluster, so this is the one instrument in the file where a fixture pricing
    three markets is counted three times in ``n``. That is why the deciding gate
    reads a PER-MARKET band and treats a missing market as ``cold_start``
    rather than falling back to this one — the pooled number is for diagnostics
    and for the replay, and its ``n`` overstates independent evidence by roughly
    the markets-per-fixture ratio.

    ``settled`` is ``(result_day, decimal_price, outcome)``. Only strictly
    earlier result days count. Exactly zero settled picks is the ONLY
    ``cold_start`` — and it is flagged ``prior_roi_cold_start_provisional`` so
    the card says out loud that the lane was admitted on no evidence. Anything
    else must clear both bars: unshrunk weighted profit above zero (the band
    actually made money) AND shrunk ROI above ``MIN_SHRUNK_ROI`` (it made enough
    that the prior does not explain it away). A 4W-1L run at @1.80 clears
    neither once it is weighed against a shrinking prior. Pushes are dropped
    before weighting: a pushed stake returns exactly its own unit, so counting
    it as a zero-profit row drags ``shrunk`` ROI toward 0 and fakes a
    ``prior_roi_not_positive`` lockout.
    """
    rows = [
        (day, price, outcome)
        for day, price, outcome in settled
        if outcome in {"win", "loss"} and day < as_of_day
    ]
    if not rows:
        return {
            "status": "cold_start",
            "n": 0,
            "roi": None,
            # The floor travels with the count on every other status; a cold
            # start that omits it made the coverage dump read
            # ``{"n": 0, "minimum_samples": null}``, which is a count with no
            # standard to judge it against — the exact pairing the diagnostic
            # exists to preserve.
            "minimum_samples": min_samples,
            "weight": 0.0,
            "provisional": True,
            "flag": "prior_roi_cold_start_provisional",
        }
    weighted_profit = 0.0
    weight_sum = 0.0
    for day, price, outcome in rows:
        age = max(
            (parse_utc(f"{as_of_day}T00:00:00Z") - parse_utc(f"{day}T00:00:00Z")).days, 0
        )
        weight = 0.5 ** (age / half_life_days) if half_life_days > 0 else 1.0
        if outcome == "win":
            weighted_profit += weight * (price - 1.0)
        else:
            weighted_profit -= weight
        weight_sum += weight
    if len(rows) < min_samples:
        return {
            "status": "insufficient_sample",
            "n": len(rows),
            "roi": None,
            "minimum_samples": min_samples,
            "weight": round(weight_sum, 6),
        }
    newest_day = max(day for day, _price, _outcome in rows)
    age_days = (
        parse_utc(f"{as_of_day}T00:00:00Z") - parse_utc(f"{newest_day}T00:00:00Z")
    ).days
    shrunk = weighted_profit / (weight_sum + 5.0)  # 5 pseudo-units of prior at ROI 0
    # Two bars, one verdict: the band must have made money at all (unshrunk),
    # and it must still make money after the prior shrinks it (>= +2%). Either
    # one alone can be manufactured by a handful of short-priced wins.
    profitable = weighted_profit > 0.0 and shrunk > MIN_SHRUNK_ROI
    return {
        "status": "positive" if profitable else "non_positive",
        "n": len(rows),
        "roi": round(shrunk, 6),
        "weight": round(weight_sum, 6),
        "unshrunk_profit": round(weighted_profit, 6),
        "unshrunk_roi": (
            round(weighted_profit / weight_sum, 6) if weight_sum > 0 else None
        ),
        # The floor travels with the count here too. A decided band is the one
        # status a reader is most likely to compare across days, and omitting
        # the floor made ``{"n": 21, "minimum_samples": null, "status":
        # "positive"}`` the normal shape of a passing band in the coverage dump:
        # a verdict with no standard printed beside it.
        "minimum_samples": min_samples,
        "minimum_shrunk_roi": MIN_SHRUNK_ROI,
        "method": "recency_weighted_shrunk_roi_dual_floor",
        # When the newest pick landed travels with the verdict. It is a
        # DIAGNOSTIC, not a gate: how long a lane has been shut says nothing
        # about whether it would win now, and a rule that opens on elapsed time
        # opens a losing lane for the crime of being old.
        "newest_day": newest_day,
        "age_days": age_days,
    }


# ---------------------------------------------------------------------------
# Acca assembly (k-best heap walk, Ma_Golide semantics)
# ---------------------------------------------------------------------------


def _row_probability(row: Dict[str, Any]) -> float:
    value = row.get("calibrated_probability")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return 0.0


def _wager_key(row: Dict[str, Any]) -> tuple:
    return (
        row.get("league"),
        row.get("game_id"),
        row.get("market"),
        row.get("period"),
        row.get("selection"),
        row.get("line"),
    )


def _line_marker(value: Any) -> str:
    """A line's identity text. A malformed line must not abort the ROI read."""
    if value is None or isinstance(value, bool):
        return ""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _fixture_key(row: Dict[str, Any]) -> tuple:
    return (row.get("league"), row.get("game_id"))


def eligible_rows(
    rows: Sequence[Dict[str, Any]], *, policy: GatePolicy = GatePolicy()
) -> List[Dict[str, Any]]:
    """Every usable wager: eligibility passed, priced inside the band.

    Collapsing to one row per fixture here was wrong. The surviving row was
    almost always a heavy moneyline favourite (``@1.25-@1.45``), so two legs
    could not reach the ``@3.00`` acca floor and the lane starved — while the
    ``@1.90-@2.10`` spread/total legs that would have reached it were discarded
    as "the same game". Same-game exclusivity belongs in :func:`build_accas`,
    which assembles the combination and can enforce it per acca.
    """
    by_wager: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for row in rows:
        if not (row.get("eligibility") or {}).get("acca_eligible") and not policy.admit_refused:
            continue
        price = row_price(row)
        probability = _row_probability(row)
        if price is None or not (policy.min_leg_odds <= price <= policy.max_leg_odds):
            continue
        if not 0.0 < probability <= 1.0:
            continue
        # Enforced here as well as at admission, because a frozen pool carries
        # the eligibility it was stamped with: a floor added later would never
        # reach a row already marked ``acca_eligible``.
        if policy.min_claimed_edge is not None:
            row_edge = claimed_edge(probability, price)
            if row_edge is not None and row_edge < policy.min_claimed_edge:
                continue
        key = _wager_key(row)
        current = by_wager.get(key)
        # A duplicate wager (same fixture/market/selection/line) can only come
        # from a second model surface. Keep the more confident row instead of
        # whichever happened to arrive first.
        if current is None or probability > _row_probability(current):
            by_wager[key] = row
    return sorted(
        by_wager.values(),
        key=lambda row: (
            -_row_probability(row),
            str(row.get("league")),
            str(row.get("game_id")),
            str(row.get("market")),
            str(row.get("line")),
            str(row.get("forecast_id")),
        ),
    )


def _neighbors(state: Tuple[int, ...], population: int) -> Iterable[Tuple[int, ...]]:
    for index in range(len(state)):
        if index == 0 or state[index - 1] > state[index] + 1:
            if state[index] + 1 < population:
                yield state[:index] + (state[index] + 1,) + state[index + 1 :]


def _edge_fields(
    row: Dict[str, Any], threshold: Optional[float]
) -> Tuple[Optional[float], bool]:
    """``(claimed_edge, edge_implausible)`` for one row."""
    edge = claimed_edge(_row_probability(row), row_price(row))
    flagged = bool(
        edge is not None and threshold is not None and edge > threshold
    )
    return (None if edge is None else round(edge, 6)), flagged


def build_accas(
    rows: Sequence[Dict[str, Any]],
    *,
    legs: int = 2,
    limit: int = 3,
    price_weight: float = PRICE_WEIGHT,
    min_leg_odds: float = MIN_LEG_ODDS,
    max_leg_odds: float = MAX_LEG_ODDS,
    min_combined_odds: Optional[float] = None,
    max_combined_odds: Optional[float] = None,
    require_disjoint_legs: bool = True,
    forbid_conflicting_game_sides: bool = True,
    min_legs: Optional[int] = None,
    max_legs: Optional[int] = None,
    ranking_metric: str = RANKING_METRIC_BLEND,
    forbid_alt_line_reuse: bool = False,
    max_claimed_edge: Optional[float] = None,
    edge_flag_threshold: Optional[float] = None,
    require_disjoint_games: bool = True,
) -> List[Dict[str, Any]]:
    """Return the best-ranked accas over already-eligible rows.

    Two objectives share one contract. ``probability_price_blend`` is the
    original ``p**(1-w) * O**w`` score, kept byte-for-byte so a receipt frozen
    under it replays exactly. ``kelly_log_growth`` ranks whole tickets by the
    exact full-Kelly log-growth of the combination, which is the objective that
    actually compounds a bankroll: at equal edge it prefers the shorter-priced
    ticket, and it never rewards a longer price for its own sake.

    ``legs`` fixes both ends of the leg-count range (the pre-Option-1 contract,
    so ``build_accas(rows)`` still means "two-leg accas"). Pass ``min_legs`` /
    ``max_legs`` instead to let 2- and 3-leg tickets compete in one pool.

    ``require_disjoint_games`` keeps a card's tickets mutually exclusive by
    FIXTURE, not merely by wager: two tickets on one game are one opinion bought
    twice, and a bankroll that stakes them separately is double-counting a
    single correlated outcome.
    """
    if legs < 2 or legs > 6:
        raise ValueError("acca legs must be between two and six")
    if limit < 1:
        raise ValueError("limit must be positive")
    if ranking_metric not in VALID_RANKING_METRICS:
        raise ValueError(f"unknown ranking metric {ranking_metric!r}")
    # L-02: clamp price_weight to [0,1] — 1e9 would overflow _rank_score to inf
    try:
        price_weight = max(0.0, min(1.0, float(price_weight)))
    except (TypeError, ValueError):
        price_weight = 0.15
    eff_min_legs = legs if min_legs is None else int(min_legs)
    eff_max_legs = legs if max_legs is None else int(max_legs)
    if not (2 <= eff_min_legs <= eff_max_legs <= 6):
        raise ValueError("min_legs/max_legs must satisfy 2 <= min <= max <= 6")

    def _admissible(row: Dict[str, Any]) -> bool:
        price = row_price(row)
        probability = _row_probability(row)
        if price is None or probability is None:
            return False
        if not (min_leg_odds <= price <= max_leg_odds) or not 0.0 < probability <= 1.0:
            return False
        # Defensive twin of the gate's sanity cap: a pool built before the cap
        # existed, or handed to this function directly, still cannot smuggle a
        # broken probability into a ticket.
        if max_claimed_edge is not None:
            edge = claimed_edge(probability, price)
            if edge is not None and edge > max_claimed_edge:
                return False
        return True

    def _decorate(row: Dict[str, Any]) -> Dict[str, Any]:
        copy = dict(row)
        edge, flagged = _edge_fields(row, edge_flag_threshold)
        copy["claimed_edge"] = edge
        copy["edge_implausible"] = flagged
        return copy

    def _ticket(
        selected: Sequence[Dict[str, Any]],
        score: float,
        price: float,
        rank: int,
        metric: str,
    ) -> Dict[str, Any]:
        legs_selected = [_decorate(row) for row in selected]
        probability = math.exp(sum(math.log(_row_probability(row)) for row in selected))
        leg_ids = [str(row.get("forecast_id")) for row in selected]
        flagged = [leg for leg in legs_selected if leg.get("edge_implausible")]
        # A ticket that contains any provisional leg is itself provisional: it
        # was admitted only because the lane had not yet accrued a strict
        # sample, so the card must say so. The underlying legs keep their own
        # ``eligibility.provisional_sample_gate_bypassed`` for the audit.
        provisional_legs = [
            leg
            for leg in legs_selected
            if (leg.get("eligibility") or {}).get("provisional_sample_gate_bypassed")
            or (leg.get("eligibility") or {}).get("prior_roi_cold_start_provisional")
        ]
        provisional_bypassed = bool(provisional_legs)
        return {
            "acca_id": hashlib.sha256("|".join(leg_ids).encode()).hexdigest()[:20],
            "rank": rank,
            "legs": legs_selected,
            "leg_count": len(legs_selected),
            "estimated_joint_win_probability": round(probability, 8),
            "combined_decimal_odds": round(price, 4),
            "bookmaker_implied_probability": round(1.0 / price, 8),
            "estimated_ev_per_unit": round(probability * price - 1.0, 8),
            "kelly_fraction": round(kelly_stake_fraction(probability, price), 8),
            "ranking_metric": metric,
            "ranking_price_weight": price_weight if metric == RANKING_METRIC_BLEND else None,
            "ranking_score": round(score, 8),
            "ranking_status": (
                "paper_only_provisional_sample" if provisional_bypassed else "paper_only_strict_gates_passed"
            ),
            "edge_implausible": bool(flagged),
            "edge_implausible_leg_count": len(flagged),
            "provisional_sample_gate_bypassed": provisional_bypassed,
            "provisional_leg_count": len(provisional_legs),
            "dependence": {
                "same_game_legs": "prohibited",
                "cross_game_model": "conditional_independence",
                "limitation": (
                    "Shared league, weather, scheduling, or other latent "
                    "dependence is not estimated; no same-game parlay is built."
                ),
            },
        }

    # The legacy conflict rule forbade re-using one side of a fixture across
    # accas, alternate lines included; Option 1 splits that into its own switch
    # so a caller can allow the side while still banning the line clone.
    block_sides = forbid_alt_line_reuse or forbid_conflicting_game_sides
    reuse_policy = (
        "no_reused_wager_selections_or_opposing_game_sides"
        if block_sides
        else "no_reused_wager_selections"
    )
    if forbid_alt_line_reuse:
        reuse_policy = "no_reused_wager_selections_or_alternate_lines"

    def _distinct(selected: Sequence[Dict[str, Any]]) -> bool:
        if not forbid_conflicting_game_sides:
            return True
        return len({_fixture_key(row) for row in selected}) == len(selected)

    def _blend(rows_in: Sequence[Dict[str, Any]], metric: str) -> List[Dict[str, Any]]:
        candidates = []
        for row in rows_in:
            if not _admissible(row):
                continue
            candidates.append(row)
        if len(candidates) < eff_min_legs:
            return []
        candidates.sort(
            key=lambda row: (
                -_rank_score(_row_probability(row), float(row_price(row) or 0.0), price_weight),
                str(row.get("game_id")),
                str(row.get("forecast_id")),
            )
        )
        costs = [
            -_rank_score(_row_probability(row), float(row_price(row) or 0.0), price_weight)
            for row in candidates
        ]

        def _usable(selected: Sequence[Dict[str, Any]], price: float) -> bool:
            if not _distinct(selected):
                return False
            if min_combined_odds is not None and price < min_combined_odds:
                return False
            if max_combined_odds is not None and price > max_combined_odds:
                return False
            return True

        def _pair_tickets() -> List[Dict[str, Any]]:
            """Every two-leg combination, ranked. Complete by construction.

            A best-first heap cannot be both complete and bounded here: on a
            67-game CFB board the below-band favourite pairs ahead of the first
            in-band spread/total pair number 11,000+, so the old 5,000-pop
            budget returned zero accas on exactly the slates the product was
            built for. With two legs the state space is quadratic and cheap
            (201 rows -> 20k pairs), so it is enumerated instead of searched.
            """
            ranked: List[Tuple[float, int, int, float]] = []
            for first in range(len(candidates) - 1):
                first_row = candidates[first]
                for second in range(first + 1, len(candidates)):
                    second_row = candidates[second]
                    price = float(row_price(first_row) or 1.0) * float(
                        row_price(second_row) or 1.0
                    )
                    if not _usable([first_row, second_row], price):
                        continue
                    ranked.append((costs[first] + costs[second], first, second, price))
            if metric == RANKING_METRIC_BARBELL:
                # widest span first; the blend cost breaks ties, it does not lead
                ranked.sort(
                    key=lambda item: (
                        -_price_dispersion(
                            [
                                float(row_price(candidates[item[1]]) or 1.0),
                                float(row_price(candidates[item[2]]) or 1.0),
                            ]
                        ),
                        item[0],
                        str(candidates[item[1]].get("forecast_id")),
                        str(candidates[item[2]].get("forecast_id")),
                    )
                )
            else:
                ranked.sort(
                    key=lambda item: (
                        item[0],
                        str(candidates[item[1]].get("game_id")),
                        str(candidates[item[1]].get("forecast_id")),
                        str(candidates[item[2]].get("forecast_id")),
                    )
                )
            return [
                _ticket(
                    [candidates[first], candidates[second]], -cost, price, rank, metric
                )
                for rank, (cost, first, second, price) in enumerate(ranked[:limit], start=1)
            ]

        if eff_min_legs == eff_max_legs == 2:
            return _pair_tickets()

        initial = tuple(range(eff_min_legs))
        heap: List[Tuple[float, Tuple[int, ...]]] = [
            (sum(costs[i] for i in initial), initial)
        ]
        visited = {initial}
        output: List[Dict[str, Any]] = []
        # Three or more legs cannot be enumerated, so the walk stays bounded —
        # but the budget has to scale with the pool, not with the pool the old
        # one-row-per-game filter produced.
        pop_budget = max(5000, 200 * len(candidates))
        popped = 0
        while heap and len(output) < limit:
            if popped >= pop_budget:
                break
            cost, state = heapq.heappop(heap)
            popped += 1
            selected = [candidates[index] for index in state]
            price = math.prod(float(row_price(row) or 1.0) for row in selected)
            # Two legs from one fixture are one bet, not a parlay: keep walking
            # the heap instead of emitting a correlated acca.
            if _usable(selected, price):
                output.append(_ticket(selected, -cost, price, len(output) + 1, metric))
            for neighbor in _neighbors(state, len(candidates)):
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                heapq.heappush(heap, (sum(costs[i] for i in neighbor), neighbor))
        if metric == RANKING_METRIC_BARBELL:
            output.sort(
                key=lambda ticket: -_price_dispersion(
                    [float(row_price(row) or 1.0) for row in ticket.get("legs") or []]
                )
            )
            for position, ticket in enumerate(output, start=1):
                ticket["rank"] = position
        return output

    def _kelly(rows_in: Sequence[Dict[str, Any]], metric: str) -> List[Dict[str, Any]]:
        """Exact search over every in-band 2..max_legs combination.

        Rows are ordered by price, so the last leg's admissible price window is
        a contiguous slice and ``bisect`` visits exactly the legs that land the
        product inside the band. Every surviving combination is scored; nothing
        is truncated by a hop budget.
        """
        candidates = [row for row in rows_in if _admissible(row)]
        candidates.sort(
            key=lambda row: (
                float(row_price(row) or 0.0),
                str(row.get("game_id")),
                str(row.get("forecast_id")),
            )
        )
        n = len(candidates)
        if n < eff_min_legs:
            return []
        prices = [float(row_price(row) or 0.0) for row in candidates]
        probabilities = [_row_probability(row) for row in candidates]
        # Hoisted out of the inner loops: the walk asks these questions once per
        # candidate combination, and a dict lookup apiece was a third of the
        # runtime on a 390-row board.
        fixture_keys = [_fixture_key(row) for row in candidates]
        forecast_ids = [str(row.get("forecast_id")) for row in candidates]
        low_band = 0.0 if min_combined_odds is None else float(min_combined_odds)
        high_band = math.inf if max_combined_odds is None else float(max_combined_odds)
        # Float products sit on the band edges exactly often enough to matter.
        low_edge = low_band * (1.0 - 1e-12)
        high_edge = high_band * (1.0 + 1e-12)

        # A last leg beaten on BOTH probability and price by another in-band leg
        # can never be the best completion of this prefix: ``g*`` is strictly
        # increasing in both (see ``kelly_log_growth``). Prices are sorted, so
        # "another in-band leg with a higher price" is simply a later index, and
        # the frontier of a window is the run of strict probability maxima found
        # walking right to left. That is what keeps a 130-fixture slate exact
        # instead of quadratic-cubic slow.
        #
        # The trap a precomputed "previous strictly greater probability" chain
        # falls into: a leg from a fixture already in the ticket cannot be
        # chosen, so it cannot dominate anything either. Skipping it must NOT
        # raise the bar, or it masks every legal leg it happens to beat — on a
        # multi-market board (moneyline + spread + total on the same match) that
        # silently drops real optima. A max segment tree answering "rightmost
        # index in [lo, hi] with probability >= threshold" lets a colliding leg
        # be stepped over with the threshold left exactly where it was.
        size = 1
        while size < n:
            size <<= 1
        tree = [-1.0] * (2 * size)
        tree[size : size + n] = probabilities
        for node in range(size - 1, 0, -1):
            tree[node] = max(tree[2 * node], tree[2 * node + 1])

        def _rightmost_ge(lo: int, hi: int, threshold: float) -> int:
            """Largest index in ``[lo, hi]`` with ``probability >= threshold``."""
            if hi < lo:
                return -1
            left, right = lo + size, hi + size + 1
            cover_left: List[int] = []
            cover_right: List[int] = []
            while left < right:
                if left & 1:
                    cover_left.append(left)
                    left += 1
                if right & 1:
                    right -= 1
                    cover_right.append(right)
                left >>= 1
                right >>= 1
            # Canonical cover, right to left: the first qualifying node holds
            # the answer, then descend to its rightmost qualifying leaf.
            for node in cover_right + cover_left[::-1]:
                if tree[node] < threshold:
                    continue
                while node < size:
                    node = node * 2 + 1
                    if tree[node] < threshold:
                        node -= 1
                index = node - size
                return index if index < n else -1
            return -1

        # Legs that share a price and a probability are interchangeable for
        # scoring; keep each distinguishable value's smallest forecast id so the
        # deterministic tie-break still has something to compare.
        same_value: Dict[Tuple[float, float], List[int]] = {}
        for index in range(n):
            same_value.setdefault(
                (probabilities[index], prices[index]), []
            ).append(index)
        for members in same_value.values():
            members.sort(key=forecast_ids.__getitem__)

        def _walk(
            start: int, chosen: Tuple[int, ...], prefix_price: float, prefix_prob: float
        ) -> Iterable[Tuple[Tuple[int, ...], float, float]]:
            remaining = eff_max_legs - len(chosen)
            if len(chosen) >= eff_min_legs:
                yield chosen, prefix_price, prefix_prob
            if remaining <= 0 or start >= n:
                return
            # Prices only grow down the list, so a prefix already over the top
            # of the band cannot be rescued by a longer ticket.
            if prefix_price > high_edge:
                return
            needed = eff_min_legs - len(chosen)
            if needed > 0:
                # Bound with the FEWEST legs that still satisfy min_legs, not
                # with all ``remaining`` of them: a 2-leg ticket under
                # max_legs=3 must not be pruned by what a 3-leg completion
                # would cost. (That bug hid every pair on a short-priced pool.)
                if start + needed > n:
                    return
                cheapest = prefix_price * math.prod(prices[start : start + needed])
                if cheapest > high_edge:
                    return
            dearest = prefix_price * math.prod(
                prices[max(n - remaining, start) : n]
            )
            if dearest < low_edge:
                return
            if remaining == 1:
                first = bisect.bisect_left(prices, low_edge / prefix_price, start)
                last = bisect.bisect_right(prices, high_edge / prefix_price, start)
                used_fixtures = {fixture_keys[i] for i in chosen}
                cursor = last - 1
                threshold = 0.0
                while cursor >= first:
                    index = _rightmost_ge(first, cursor, threshold)
                    if index < 0:
                        break
                    cursor = index - 1
                    if fixture_keys[index] in used_fixtures:
                        # Unusable in this ticket, so it dominates nothing and
                        # the threshold must stay put.
                        continue
                    for member in same_value[(probabilities[index], prices[index])]:
                        if not (first <= member < last):
                            continue
                        if fixture_keys[member] in used_fixtures:
                            continue
                        yield (
                            chosen + (member,),
                            prefix_price * prices[member],
                            prefix_prob * probabilities[member],
                        )
                        break
                    # Strictly above this probability: an equal-probability leg
                    # to the left is the same trade at a lower price, and the
                    # right-hand one is already on offer.
                    threshold = math.nextafter(probabilities[index], math.inf)
                return
            # Only as many legs as are still *required* must survive the
            # choice; with min_legs already met the walk may take any index.
            need_after = max(needed - 1, 0)
            for index in range(start, n - need_after):
                yield from _walk(
                    index + 1,
                    chosen + (index,),
                    prefix_price * prices[index],
                    prefix_prob * probabilities[index],
                )

        scored: List[Tuple[float, float, float, Tuple[int, ...]]] = []
        if low_band <= high_band:
            for chosen, price, probability in _walk(0, (), 1.0, 1.0):
                if len(chosen) < eff_min_legs:
                    continue
                if not (low_edge <= price <= high_edge):
                    continue
                if len({fixture_keys[i] for i in chosen}) != len(chosen):
                    continue
                growth = kelly_log_growth(probability, price)
                if growth == float("-inf"):
                    continue
                scored.append((growth, probability, price, chosen))
        if ranking_metric == RANKING_METRIC_BARBELL:
            scored.sort(
                key=lambda item: (
                    -_price_dispersion([prices[index] for index in item[3]]),
                    -item[0],
                    -item[1],
                    item[2],
                    tuple(forecast_ids[index] for index in item[3]),
                )
            )
        else:
            scored.sort(
                key=lambda item: (
                    -item[0],
                    -item[1],
                    item[2],
                    tuple(forecast_ids[index] for index in item[3]),
                )
            )
        output: List[Dict[str, Any]] = []
        used_wagers: set[Tuple[Any, ...]] = set()
        used_sides: set[Tuple[Any, ...]] = set()
        for growth, _probability, price, chosen in scored:
            if len(output) >= limit:
                break
            selected = [candidates[index] for index in chosen]
            if any(_wager_key(row) in used_wagers for row in selected):
                continue
            if block_sides and any(
                (row.get("game_id"), row.get("market"), row.get("selection")) in used_sides
                for row in selected
            ):
                continue
            ticket = _ticket(selected, growth, price, len(output) + 1, metric)
            ticket["ticket_leg_reuse_policy"] = reuse_policy
            output.append(ticket)
            for row in selected:
                used_wagers.add(_wager_key(row))
                if block_sides:
                    used_sides.add(
                        (row.get("game_id"), row.get("market"), row.get("selection"))
                    )
        return output

    def _build(rows_in: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if ranking_metric == RANKING_METRIC_KELLY:
            return _kelly(rows_in, ranking_metric)
        return _blend(rows_in, ranking_metric)

    if not require_disjoint_legs:
        return _build(rows)[:limit]

    remaining = list(rows)
    used_wagers = set()
    used_sides = set()
    used_games: set[str] = set()
    output: List[Dict[str, Any]] = []
    while len(output) < limit:
        pool = [
            row
            for row in remaining
            if _wager_key(row) not in used_wagers
            and (not require_disjoint_games or str(row.get("game_id")) not in used_games)
            and (
                not block_sides
                or (row.get("game_id"), row.get("market"), row.get("selection")) not in used_sides
            )
        ]
        best = _build(pool)
        if not best:
            break
        ticket = best[0]
        ticket["rank"] = len(output) + 1
        ticket["ticket_leg_reuse_policy"] = reuse_policy
        if require_disjoint_games:
            ticket["ticket_fixture_policy"] = "no_cross_ticket_fixture_reuse"
        output.append(ticket)
        for leg in ticket["legs"]:
            used_wagers.add(_wager_key(leg))
            if require_disjoint_games:
                used_games.add(str(leg.get("game_id")))
            if block_sides:
                used_sides.add((leg.get("game_id"), leg.get("market"), leg.get("selection")))
    return output


# ---------------------------------------------------------------------------
# Decision freezing
# ---------------------------------------------------------------------------


def decision_cutoff(league: League, day: str, scheduled_utc: Iterable[str]) -> Optional[str]:
    """Lane cutoff: the last scan that still leaves the whole card pre-tip.

    The receipt is write-once, so the cutoff decides once and never revises. A
    fixed publication hour therefore spends the whole gap between that hour and
    the first kickoff unable to see price moves: on 2026-12-05 lane ``ger.1``
    froze at 10:15Z with one admissible leg, and at 14:15Z two legs were
    admissible -- the builder made a card that the lock discarded, roughly four
    hours of price movement too late.

    So the cutoff is anchored to the card's earliest tip instead of to a wall
    clock hour: it is the latest *scheduled scan* that still starts
    ``CUTOFF_MIN_LEAD_MINUTES`` before that tip. Freshness is maximised subject
    to the scan schedule, which is the only thing that can guarantee a scan
    exists between the cutoff and the tip.
    """
    tips = [to_utc_z(value) for value in scheduled_utc]
    if not tips:
        return None
    earliest_tip = parse_utc(min(tips))
    deadline = earliest_tip - timedelta(minutes=CUTOFF_MIN_LEAD_MINUTES)
    candidates = [
        parse_utc(f"{slot_day}T{tick}:00Z")
        for slot_day in _scan_days(deadline)
        for tick in SCAN_TICKS_UTC
    ]
    usable = [tick for tick in candidates if tick <= deadline]
    if not usable:
        # No scheduled scan exists far enough before tip. Fall back to the lane
        # publication hour so the decision stays deterministic; PRE-TIP is
        # enforced downstream by attach_quotes raising on a post-tip quote,
        # not by this branch.
        return sast_cutoff_utc(day, league.cutoff_hour_sast)
    return to_utc_z(max(usable))


def next_scan_slot(after: datetime) -> Optional[datetime]:
    """The first scheduled scan strictly after ``after``, across three UTC days.

    Used to answer "if this run does not take the decision, when is the next
    chance?" -- which is not the same as "the next slot after now" when the run
    itself was dispatched a few seconds early for the slot it belongs to.
    """
    day = after.date()
    candidates = [
        parse_utc(f"{(day + timedelta(days=offset)).isoformat()}T{tick}:00Z")
        for offset in (0, 1, 2)
        for tick in SCAN_TICKS_UTC
    ]
    later = [slot for slot in candidates if slot > after]
    return min(later) if later else None


def _scan_days(moment: datetime) -> Tuple[str, str]:
    """The UTC day of ``moment`` and the one before it.

    A card whose first tip is just after midnight UTC has its last safe scan on
    the previous UTC day (23:15Z), not on the calendar day of the tip.
    """
    day = moment.date()
    previous = day - timedelta(days=1)
    return previous.isoformat(), day.isoformat()



def _write_once(path: Path, payload: Dict[str, Any]) -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return True


def freeze_receipt(
    localdata: Path,
    *,
    league: League,
    day: str,
    captured_utc: str,
    candidate_pool: List[Dict[str, Any]],
    accas: List[Dict[str, Any]],
    singles: Optional[List[Dict[str, Any]]] = None,
    selection_policy: Optional[Dict[str, Any]] = None,
    decision_state: Optional[Dict[str, Any]] = None,
    reason: Optional[str] = None,
    supersede_no_bet: bool = False,
) -> Optional[Dict[str, Any]]:
    """Write the day's immutable receipt once; return it (existing or new).

    Returns ``None`` when a terminal no-bet lock already exists for the day.

    ``supersede_no_bet`` distinguishes a PLACEMENT from a PASS. A decision
    receipt is a bet that has been struck: it is never rewritten, and no later
    tick may touch it. A no-bet receipt is a verdict the model reached with the
    evidence it had — and if that evidence was a probe sample too thin to
    measure, or prices that had not arrived, the verdict is about the evidence,
    not about the day. While fixtures remain to tip, a later tick that CAN price
    a ticket is allowed to publish the day's first placement: the old no-bet is
    renamed aside (never deleted, never rewritten), so the audit trail keeps
    both verdicts and their order.
    """
    lane_dir = localdata / league.lane
    lane_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = lane_dir / f"auto_tickets_{day}_decision.json"
    if receipt_path.exists():
        return json.loads(receipt_path.read_text(encoding="utf-8"))
    no_bet_path = lane_dir / f"auto_tickets_{day}_no_bet.json"
    if no_bet_path.exists():
        if not (supersede_no_bet and (accas or singles)):
            return None
        superseded = lane_dir / (
            f"auto_tickets_{day}_no_bet.superseded-{captured_utc.replace(':', '')}.json"
        )
        no_bet_path.replace(superseded)
    decision_id = hashlib.sha256(
        f"{league.lane}|{day}|{captured_utc}".encode()
    ).hexdigest()[:20]

    def _freeze_age(row: Dict[str, Any]) -> None:
        """Hours between the observation and the tip, stamped on every row.

        A pool row priced hours before tip and one priced minutes before are
        not the same evidence; the receipt now says which it was.
        """
        scheduled = row.get("scheduled_utc")
        if scheduled:
            row["freeze_age_hours"] = round(
                (parse_utc(scheduled) - parse_utc(captured_utc)).total_seconds() / 3600.0, 2
            )

    for row in candidate_pool:
        _freeze_age(row)
    if not accas and not singles:
        # The pool travels with the no-bet lock: it is the only evidence of what
        # the model saw on a day it declined to bet, and settling it is what
        # lets ``prior_roi`` accrue instead of deadlocking below five picks.
        _write_once(
            no_bet_path,
            {
                "schema_version": NO_BET_SCHEMA,
                "receipt_schema_version": RECEIPT_SCHEMA_VERSION,
                "status": "frozen_no_bet",
                "league": league.receipt_league,
                "date": day,
                "target_date": day,
                "decision_id": decision_id,
                "captured_at": captured_utc,
                "frozen_at": captured_utc,
                "paper_only": True,
                "reason": reason or "no_qualifying_pre_tip_ticket_at_decision_cutoff",
                "ticket_decision": decision_state or {},
                "candidate_pool": candidate_pool,
                "selection_policy": selection_policy or {},
                "positions": [],
            },
        )
        return None
    # --- 25% staking: derive from selection_policy, fallback to flat for legacy ---
    pol = dict(selection_policy or {})
    # stake_mode: explicit key wins, otherwise flat (so old tests stay flat)
    stake_mode = str(pol.get("stake_mode") or "flat").lower()
    if stake_mode not in VALID_STAKE_MODES:
        stake_mode = "flat"
    # stake_frac aliases: stake_frac / daily_pct / stake_units_per_acca legacy
    raw_frac = pol.get("stake_frac")
    if raw_frac is None:
        raw_frac = pol.get("daily_pct")
    if raw_frac is None:
        raw_frac = pol.get("stake_units_per_acca")
    try:
        stake_frac = float(raw_frac) if raw_frac is not None else DEFAULT_STAKE_FRAC
    except (TypeError, ValueError):
        stake_frac = DEFAULT_STAKE_FRAC
    if not 0 < stake_frac <= 1:
        stake_frac = DEFAULT_STAKE_FRAC
    raw_k = pol.get("kelly_frac")
    if raw_k is None:
        raw_k = pol.get("kelly_fraction")
    try:
        kelly_frac = float(raw_k) if raw_k is not None else DEFAULT_KELLY_FRAC
    except (TypeError, ValueError):
        kelly_frac = DEFAULT_KELLY_FRAC
    raw_weights = pol.get("weights") or pol.get("stake_weights") or pol.get("stake_weights_per_position")
    weights: Optional[List[float]] = None
    if isinstance(raw_weights, (list, tuple)) and raw_weights:
        try:
            weights = [float(x) for x in raw_weights if float(x) > 0]
        except (TypeError, ValueError):
            weights = None
    try:
        skim = float(pol.get("skim") or DEFAULT_SKIM)
    except (TypeError, ValueError):
        skim = DEFAULT_SKIM
    # Current settled bank before today's risk
    bank = _current_paper_bank(localdata, league.lane)
    tickets_for_stake = [*accas, *(singles or [])]
    # Money follows the dial where the dial has an opinion, and only in the mode
    # that splits a budget: flat/skim/kelly modes answer a different question and
    # are left alone. An explicit policy weight always wins.
    if weights is None and stake_mode == "daily_pct":
        dial_weights = _dial_weights(tickets_for_stake)
        if dial_weights is not None:
            weights = dial_weights
            pol.setdefault("stake_weights_source", "admission_stake")
    stakes = _allocate_live_stakes(
        tickets_for_stake,
        bank,
        stake_mode,
        stake_frac,
        kelly_frac,
        weights,
        skim,
        slots=pol.get("limit"),
    )
    # Ensure selection_policy records the resolved staking so replay can audit it
    pol.setdefault("stake_mode", stake_mode)
    pol.setdefault("stake_frac", stake_frac)
    pol.setdefault("kelly_frac", kelly_frac)
    if weights is not None:
        pol.setdefault("weights", weights)
    if skim:
        pol.setdefault("skim", skim)
    # legacy flat key for old readers
    if stake_mode == "flat":
        pol.setdefault("stake_units_per_acca", 1.0)
        pol.setdefault("stake_units_per_position", 1.0)
    else:
        avg = round(sum(stakes) / len(stakes), 6) if stakes else 1.0
        pol.setdefault("stake_units_per_acca", avg)
        pol.setdefault("stake_units_per_position", avg)

    ticket_rows: Dict[str, List[Dict[str, Any]]] = {"acca": [], "single": []}
    for index, ticket in enumerate(
        tickets_for_stake, start=1
    ):
        ticket_type = "single" if ticket.get("leg_count") == 1 else "acca"
        legs = [dict(leg) for leg in ticket["legs"]]
        for leg in legs:
            _freeze_age(leg)
        stake_units = float(stakes[index - 1]) if index - 1 < len(stakes) else 1.0
        row = {
            "ticket_id": ticket.get("ticket_id") or ticket["acca_id"],
            "ticket_type": ticket_type,
            "publication_index": index,
            "leg_count": int(ticket.get("leg_count") or len(legs)),
            "combined_decimal_odds": ticket["combined_decimal_odds"],
            "stake_units": round(stake_units, 6),
            "estimated_joint_win_probability": ticket[
                "estimated_joint_win_probability"
            ],
            "paper_only": True,
            "provisional_sample_gate_bypassed": bool(ticket.get("provisional_sample_gate_bypassed")),
            "provisional_leg_count": int(ticket.get("provisional_leg_count") or 0),
            "ranking_status": ticket.get("ranking_status"),
            "bookmakers": sorted(
                {
                    (leg.get("book") or {}).get("book")
                    for leg in legs
                    if (leg.get("book") or {}).get("book")
                }
            ),
            "legs": legs,
        }
        if ticket_type == "single":
            row["estimated_win_probability"] = ticket["estimated_joint_win_probability"]
        ticket_rows[ticket_type].append(row)
    avg_stake = round(sum(stakes) / len(stakes), 6) if stakes else 1.0
    receipt = {
        "schema_version": TICKET_SCHEMA,
        "receipt_schema_version": RECEIPT_SCHEMA_VERSION,
        "date": day,
        "league": league.receipt_league,
        "decision_id": decision_id,
        "status": "frozen",
        "paper_only": True,
        "captured_at": captured_utc,
        "frozen_at": captured_utc,
        "ticket_decision": decision_state
        or {
            "status": "frozen",
            "planned_cutoff_utc": None,
            "candidate_count": len(candidate_pool),
        },
        "stake_mode": stake_mode,
        "stake_frac": stake_frac,
        "kelly_frac": kelly_frac,
        "stake_units_per_acca": avg_stake,
        "stake_units_per_position": avg_stake,
        "stake_units_allocated": [round(float(s), 6) for s in stakes],
        "accas": ticket_rows["acca"],
        "singles": ticket_rows["single"],
        "candidate_pool": candidate_pool,
        "selection_policy": pol,
    }
    _write_once(receipt_path, receipt)
    return json.loads(receipt_path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Grading and settlement
# ---------------------------------------------------------------------------


#: Which 1X2 outcomes each double-chance side covers.
DOUBLE_CHANCE_SIDES = {
    "home_draw": frozenset({"home", "draw"}),
    "home_or_draw": frozenset({"home", "draw"}),
    "draw_away": frozenset({"draw", "away"}),
    "draw_or_away": frozenset({"draw", "away"}),
    "home_away": frozenset({"home", "away"}),
    "home_or_away": frozenset({"home", "away"}),
}


def resolve_outcome(
    market: str,
    selection: str,
    line: Optional[float],
    home: float,
    away: float,
    *,
    has_draw: bool = True,
) -> Optional[str]:
    """Pure settlement rule for one selection against a final score.

    ``has_draw`` is the market's cardinality, not the sport's: a soccer 1X2
    moneyline grades a level game as a win for ``draw`` and a loss for both
    sides, while a two-way moneyline (NFL/CFB, where no draw price exists) voids
    to ``"push"``. Grading a 2-way tie as a loss would book a real stake loss on
    a market the book returns.
    """
    if market == "moneyline":
        if home == away and not has_draw:
            return "push"
        result = "home" if home > away else "away" if away > home else "draw"
        return "win" if selection == result else "loss"
    # --- markets that settle on the scoreline alone -----------------------
    # The provider quotes far more than three markets (a single EPL fixture
    # carries 24 prop types and a second book's own block). Settling these costs
    # no extra data, so the grader names them instead of returning None: a market
    # we cannot grade is a market we could never have measured, even if the price
    # were sitting in the payload.
    if market == "btts":
        both = home > 0 and away > 0
        if selection in ("yes", "over"):
            return "win" if both else "loss"
        if selection in ("no", "under"):
            return "loss" if both else "win"
        return None
    if market == "double_chance":
        result = "home" if home > away else "away" if away > home else "draw"
        covered = DOUBLE_CHANCE_SIDES.get(selection)
        if covered is None:
            return None
        return "win" if result in covered else "loss"
    if market == "draw_no_bet":
        if home == away:
            return "push"
        result = "home" if home > away else "away"
        return "win" if selection == result else "loss"
    if market == "odd_even":
        if home != int(home) or away != int(away):
            return None
        parity = "odd" if int(home + away) % 2 else "even"
        if selection not in ("odd", "even"):
            return None
        return "win" if selection == parity else "loss"
    if market == "correct_score":
        if home != int(home) or away != int(away):
            return None
        return "win" if str(selection).strip() == f"{int(home)}-{int(away)}" else "loss"
    if not isinstance(line, (int, float)) or isinstance(line, bool):
        return None
    if market == "total":
        difference = (home + away) - float(line)
        decisive = "over" if difference > 0 else "under" if difference < 0 else "push"
        return "push" if decisive == "push" else ("win" if selection == decisive else "loss")
    if market == "spread":
        cover = home + float(line) - away
        decisive = "home" if cover > 0 else "away" if cover < 0 else "push"
        return "push" if decisive == "push" else ("win" if selection == decisive else "loss")
    if market == "team_total":
        # ``home_over`` / ``away_over`` / ``home_under`` / ``away_under``
        side, _, direction = str(selection).partition("_")
        if side not in ("home", "away") or direction not in ("over", "under"):
            return None
        scored = home if side == "home" else away
        difference = scored - float(line)
        if difference == 0:
            return "push"
        decisive = "over" if difference > 0 else "under"
        return "win" if direction == decisive else "loss"
    if market == "asian_handicap":
        # A quarter line (x.25 / x.75) splits the stake across two lines, which a
        # binary grade would settle as a single win or loss. Only whole and half
        # lines are settled; a quarter line returns None and stays pending.
        if int(round(float(line) * 4)) % 2 != 0:
            return None
        cover = home + float(line) - away
        decisive = "home" if cover > 0 else "away" if cover < 0 else "push"
        return "push" if decisive == "push" else ("win" if selection == decisive else "loss")
    return None


def grade_row(row: Dict[str, Any], game: Any, *, has_draw: bool = True) -> Optional[str]:
    """Grade one frozen row against a reconciled final. Never guesses."""
    status_value = getattr(game, "status", None)
    status_value = getattr(status_value, "value", status_value)
    if status_value == "cancelled":
        # Standard book rule for a fixture that is off: every leg voids, so a
        # multi-leg ticket degrades to the product of its remaining prices
        # rather than dying as a loss. A postponed fixture is different — it
        # will be played, so its legs stay pending and nothing is refunded.
        return "push"
    actual = getattr(game, "actual", None)
    if actual is None or status_value is None:
        return None
    if status_value != "final":
        return None
    home = float(actual.home_score)
    away = float(actual.away_score)
    if has_draw and getattr(actual, "overtime_periods", 0) > 0:
        # A 3-way (soccer) market settles on 90 minutes + stoppage ONLY. Extra
        # time and shootout goals must never leak into a regulation grade.
        regulation = actual.regulation_scores()
        if regulation is None:
            # Fail closed: an ET match with no period breakdown stays pending
            # rather than being graded from the ET-inclusive total.
            return None
        home, away = regulation
    return resolve_outcome(
        str(row.get("market") or ""),
        str(row.get("selection") or ""),
        row.get("line"),
        home,
        away,
        has_draw=has_draw,
    )


def _positions(receipt: Dict[str, Any]) -> List[Dict[str, Any]]:
    positions: List[Dict[str, Any]] = []
    for collection, default_type in (("accas", "acca"), ("singles", "single")):
        for row in receipt.get(collection) or []:
            if isinstance(row, dict):
                row.setdefault("ticket_type", default_type)
                positions.append(row)
    return positions


def _settle_position(position: Dict[str, Any]) -> None:
    outcomes = [leg.get("outcome") for leg in position.get("legs") or []]
    position["leg_outcomes"] = outcomes
    position["push_legs"] = sum(1 for item in outcomes if item == "push")
    position["unresolved_legs"] = sum(1 for item in outcomes if item is None)
    effective_odds = 1.0
    for leg, outcome in zip(position.get("legs") or [], outcomes):
        if outcome == "push":
            continue
        price = row_price(leg)
        if price is None:
            position["grade_status"] = "pending"
            position["profit_units"] = None
            return
        effective_odds *= price
    position["effective_decimal_odds"] = round(effective_odds, 4)
    stake = _position_stake(position)
    if any(item == "loss" for item in outcomes):
        position["grade_status"] = "loss"
        position["profit_units"] = -stake if stake else 0.0
    elif any(item is None for item in outcomes):
        position["grade_status"] = "pending"
        position["profit_units"] = None
    elif outcomes and all(item == "push" for item in outcomes):
        position["grade_status"] = "push"
        position["profit_units"] = 0.0
    else:
        position["grade_status"] = "win"
        position["profit_units"] = round(stake * (effective_odds - 1.0), 6)


def _grade_pool(
    receipt: Dict[str, Any], games_by_id: Dict[str, Any], *, has_draw: bool = True
) -> Dict[str, str]:
    """Grade a frozen candidate pool: ``forecast_id -> win|loss|push``."""
    pool_outcomes: Dict[str, str] = {}
    for row in receipt.get("candidate_pool") or []:
        if not isinstance(row, dict):
            continue
        game = games_by_id.get(str(row.get("game_id")))
        outcome = grade_row(row, game, has_draw=has_draw) if game is not None else None
        if outcome in {"win", "loss", "push"}:
            pool_outcomes[str(row.get("forecast_id"))] = outcome
    return pool_outcomes


def settle_lane(
    localdata: Path, league: League, games_by_id: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Regrade every frozen receipt (ticket *and* no-bet) in the lane."""
    lane_dir = localdata / league.lane
    if not lane_dir.exists():
        return None
    history: List[Dict[str, Any]] = []
    graded_receipts: List[Tuple[str, Dict[str, Any]]] = []
    for path in sorted(lane_dir.iterdir()):
        receipt_match = RECEIPT_RE.match(path.name)
        no_bet_match = NO_BET_RE.match(path.name)
        if not (receipt_match or no_bet_match):
            continue
        receipt = json.loads(path.read_text(encoding="utf-8"))
        schema = receipt.get("schema_version")
        if no_bet_match and schema != NO_BET_SCHEMA:
            continue
        if receipt_match and schema != TICKET_SCHEMA:
            continue
        pool_outcomes = _grade_pool(receipt, games_by_id, has_draw=league.has_draw)
        positions: List[Dict[str, Any]] = []
        # A no-bet lock has no positions by definition, so its graded pool moves
        # ticket P&L by exactly nothing while still accruing ROI evidence.
        for position in _positions(receipt) if schema == TICKET_SCHEMA else []:
            for leg in position.get("legs") or []:
                game = games_by_id.get(str(leg.get("game_id")))
                outcome = (
                    grade_row(leg, game, has_draw=league.has_draw)
                    if game is not None
                    else None
                )
                leg["outcome"] = outcome
                leg["grade_status"] = outcome or "pending"
            _settle_position(position)
            positions.append(position)
        day = (
            receipt.get("date")
            or receipt.get("target_date")
            or (receipt_match or no_bet_match).group(1)
        )
        # A no-bet day is a frozen decision too, and the receipt alone is not
        # readable evidence for anyone who is not going to parse JSON: the pool
        # it priced, the gate line it failed, and the counts it failed on all
        # belong on a card. Ticket receipts win if a lane ever has both for one
        # day, so a published ticket is never shadowed by a no-bet view.
        if schema in {TICKET_SCHEMA, NO_BET_SCHEMA}:
            graded_receipts.append((str(day), receipt))
        history.append(
            {
                "date": day,
                "league": receipt.get("league"),
                "decision_id": receipt.get("decision_id") or "",
                "frozen_at": receipt.get("frozen_at"),
                "status": "frozen_no_bet" if schema == NO_BET_SCHEMA else "frozen",
                "positions": positions,
                "candidate_pool_outcomes": pool_outcomes,
            }
        )
    settled = [pos for day in history for pos in day["positions"] if pos["profit_units"] is not None]
    pending = [pos for day in history for pos in day["positions"] if pos["profit_units"] is None]
    # Only a position that carried a stake is a bet. A publication is graded and
    # kept in the history - its legs are evidence about the lane's picks - but it
    # cannot win, lose, or pay anything, because nothing was risked. Counting it
    # made Spain read 7W/2L when it was 6W/1L, and let a zero-stake win advertise
    # a hit rate no money stood behind.
    backed = [pos for pos in settled if _position_stake(pos) > 0]
    published = len(settled) - len(backed)
    profit = sum(float(pos["profit_units"]) for pos in backed)
    staked = sum(_position_stake(pos) for pos in backed)
    wins = sum(pos["grade_status"] == "win" for pos in backed)
    losses = sum(pos["grade_status"] == "loss" for pos in backed)
    # Derive stake_policy from most recent receipt if available, else flat
    recent = None
    for path in sorted(lane_dir.glob("auto_tickets_*_decision.json")):
        try:
            recent = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
    if recent is not None:
        rm = str(recent.get("stake_mode") or recent.get("selection_policy", {}).get("stake_mode") or "flat")
        rf = float(recent.get("stake_frac") or recent.get("selection_policy", {}).get("stake_frac") or 0.25)
        rk = float(recent.get("kelly_frac") or recent.get("selection_policy", {}).get("kelly_frac") or 0.25)
        stake_label = _stake_policy_label(rm, rf, rk)
    else:
        stake_label = "flat_one_paper_unit_per_position_no_refill_no_real_money"
    report = {
        "schema_version": PERFORMANCE_SCHEMA,
        "league": league.receipt_league,
        "settled_positions": len(backed),
        "published_positions": published,
        "pending_positions": len(pending),
        "wins": wins,
        "losses": losses,
        "pushes": sum(pos["grade_status"] == "push" for pos in backed),
        "hit_rate": (wins / (wins + losses)) if (wins + losses) else None,
        "settled_stake_units": staked,
        "profit_units": round(profit, 6),
        "roi": (profit / staked) if staked else None,
        "stake_policy": stake_label,
        "low_sample_flag": len(backed) < 30,
        "low_sample_note": (
            "[LOW SAMPLE: n < 30] no profit, edge, or readiness claim is supported"
            if len(backed) < 30
            else "sample >= 30 staked positions"
        ),
        "history": history,
    }
    # The card-level Brier lives in the JSON too, so the ledger's one line can
    # never be the only place a number exists.
    leg_brier = _selected_leg_brier(report)
    if leg_brier is not None:
        report.update(leg_brier)
    lane_dir.mkdir(parents=True, exist_ok=True)
    (lane_dir / "auto_tickets_performance.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (lane_dir / "auto_tickets_performance.txt").write_text(
        render_performance(report, games_by_id=games_by_id), encoding="utf-8"
    )
    # The dated card is a view, never evidence: rebuild it from the graded copy
    # of the immutable receipt so a settled leg cannot keep its frozen PENDING
    # label. Cards sit at the lane root, beside their receipts.
    for card_day, graded_receipt in graded_receipts:
        (lane_dir / f"auto_tickets_{card_day}.txt").write_text(
            render_card(graded_receipt, games_by_id=games_by_id, performance=report),
            encoding="utf-8",
        )
    return report


def _pool_band(policy: Dict[str, Any]) -> Tuple[float, float]:
    """The ticket odds band the day's pool was frozen under."""

    def _price(key: str, fallback: float) -> float:
        value = policy.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 1.0:
            return float(value)
        return fallback

    return _price("min_leg_odds", MIN_LEG_ODDS), _price("max_leg_odds", MAX_LEG_ODDS)


def _receipt_edge_cap(
    receipt_policy: Dict[str, Any], max_claimed_edge: Optional[float]
) -> Optional[float]:
    """The claimed-edge sanity cap that applies to one receipt's pool.

    ``max_claimed_edge=None`` from the caller is an explicit opt-out (legacy
    replay of a pool frozen before the cap existed). Otherwise the cap the pool
    was *frozen under* wins, so a later change to the constant can never
    retro-filter evidence that was already graded.
    """
    if max_claimed_edge is None:
        return None
    if "max_claimed_edge" not in receipt_policy:
        # Frozen before the cap existed. Replaying it under today's (tighter)
        # cap would retro-filter evidence that was already graded, which is the
        # same bug as re-tagging a legacy card with the new audit line.
        return None
    frozen = receipt_policy.get("max_claimed_edge")
    if frozen is None:
        return None
    try:
        return float(frozen)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return float(max_claimed_edge)


class SettledPick(NamedTuple):
    """One graded, model-favoured pick, with both probabilities kept.

    ``price``/``outcome`` are what the capital ledger needs; ``probability`` and
    ``book_probability`` are what the measurement ledger needs. They travel
    together because they come from the same scan: two functions that re-derive
    the same population are two populations the moment either one changes.
    """

    day: str
    market: str
    price: float
    outcome: str
    probability: Optional[float]
    book_probability: Optional[float]
    game: str = ""


def _settled_pick_rows(
    localdata: Path,
    league: League,
    *,
    max_claimed_edge: Optional[float] = MAX_CLAIMED_EDGE,
    market: Optional[str] = None,
    clean_only: bool = True,
    refused_only: bool = False,
    suppressed: Optional[Dict[str, int]] = None,
) -> List[SettledPick]:
    """Settled *model-favoured* picks, one per ``(game, market)``.

    ``candidate_pool`` deliberately contains both sides of every market, so
    feeding the whole pool to :func:`roi_band` measures the bookmaker's vig
    (about -4.5%) and would trip ``prior_roi_not_positive`` forever. Only the
    side the model made +EV, priced inside the frozen ticket band, counts — and
    at most one row per ``(game, market)`` so opposing sides cannot cancel out.

    Rows whose claimed edge is above the sanity cap are dropped *before* the
    best-side choice: a +40%-edge row is a broken probability/price pair, and
    letting one win its ``(game, market)`` slot would launder that error
    straight into the ROI band.

    No-bet locks contribute their graded pool too: otherwise a small slate that
    settles fewer than ``MIN_ROI_SAMPLES`` picks blocks the next day, which
    freezes another no-bet, which settles nothing, forever. Under ``clean_only``
    that matters more, not less: a no-bet day whose picks were eligible is the
    main way a clean band ever grows.

    ``market`` restricts the scan to one market; ``None`` spans the lane.

    ``clean_only`` keeps only rows the gates would have acted on — frozen
    ``acca_eligible``, or a segment calibrated enough for accas — so the band
    measures the model's record instead of the bookmaker's vig on bets that were
    never made. It is **default-on**: the deciding run is the only caller that
    matters, and a default of ``False`` meant the next caller added would
    silently inherit a contaminated band (ncaa_m spread read ``positive`` at
    n=57 off 0 eligible rows that way). A replay that must reproduce counts
    frozen before this filter existed passes ``clean_only=False`` explicitly —
    the legacy shape is now something a caller asks for, never something it gets
    by forgetting an argument.
    """
    lane_dir = localdata / league.lane
    perf_path = lane_dir / "auto_tickets_performance.json"
    if not perf_path.exists():
        return []
    report = json.loads(perf_path.read_text(encoding="utf-8"))
    receipts: Dict[str, Dict[str, Any]] = {}
    for pattern in ("auto_tickets_*_decision.json", "auto_tickets_*_no_bet.json"):
        for path in lane_dir.glob(pattern):
            match = RECEIPT_RE.match(path.name) or NO_BET_RE.match(path.name)
            if not match:
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("schema_version") in {TICKET_SCHEMA, NO_BET_SCHEMA}:
                receipts[match.group(1)] = payload
    rows: List[SettledPick] = []
    # A postponed fixture can be frozen into two consecutive pools and settle
    # against the same final; counting both would weight one intended bet twice.
    seen: set[Tuple[Any, ...]] = set()
    history = sorted(
        (entry for entry in report.get("history") or [] if isinstance(entry, dict)),
        key=lambda entry: str(entry.get("date") or ""),
    )
    for day in history:
        date = str(day.get("date") or "")
        receipt = receipts.get(date)
        if receipt is None:
            continue
        receipt_policy = dict(receipt.get("selection_policy") or {})
        low, high = _pool_band(receipt_policy)
        edge_cap = _receipt_edge_cap(receipt_policy, max_claimed_edge)
        outcomes = {
            str(key): str(value)
            for key, value in (day.get("candidate_pool_outcomes") or {}).items()
        }
        favoured: Dict[Tuple[Any, ...], Tuple[float, float, str, Tuple[Any, ...]]] = {}
        probabilities: Dict[Tuple[Any, ...], Tuple[Optional[float], Optional[float]]] = {}
        for row in receipt.get("candidate_pool") or []:
            if not isinstance(row, dict):
                continue
            row_market = str(row.get("market"))
            if market is not None and row_market != market:
                continue
            forecast_id = str(row.get("forecast_id"))
            outcome = outcomes.get(forecast_id)
            if outcome not in {"win", "loss", "push"}:
                continue
            price = row_price(row)
            if price is None or not (low <= price <= high):
                continue
            probability = row.get("calibrated_probability")
            if not isinstance(probability, (int, float)) or isinstance(probability, bool):
                probability = row.get("raw_probability")
            if not isinstance(probability, (int, float)) or isinstance(probability, bool):
                continue
            if edge_cap is not None:
                edge = claimed_edge(float(probability), price)
                if edge is not None and edge > edge_cap:
                    continue
            push = row.get("push_probability")
            push_probability = float(push) if isinstance(push, (int, float)) else 0.0
            value = expected_value(float(probability), push_probability, price)
            if value <= 0.0:
                continue
            if clean_only or refused_only:
                # A pick the gates REFUSED is the bookmaker's vig, not the
                # model's ROI. Pooling both made a band read ``positive`` off
                # rows that were never ticketable (ncaa_m spread, 2026-12-02,
                # n=57, zero of them eligible) and would have admitted the
                # market on a history composed entirely of refused bets. Only
                # evidence the system would actually have acted on counts here;
                # an empty result is ``cold_start``, which is the honest answer
                # to "we have no clean history", not a negative verdict.
                eligibility = row.get("eligibility") or {}
                calibration = row.get("calibration") or {}
                admitted = bool(
                    eligibility.get("acca_eligible")
                    or calibration.get("sufficient_for_accas")
                )
                if refused_only and admitted:
                    # The shadow channel is the complement of the clean one:
                    # the picks this lane wanted and the gate refused. It never
                    # feeds the band the gate reads — that contamination is the
                    # defect clean_only exists to prevent — it is a separate
                    # record used only to decide whether the lane has earned a
                    # re-test.
                    continue
                if not refused_only and not admitted:
                    # Tell the caller the market was suppressed rather than
                    # empty: "nothing settled yet" (a cold start, admitted
                    # provisionally) and "everything settled was refused" are
                    # different states and must not collapse into one verdict.
                    if suppressed is not None:
                        suppressed[row_market] = suppressed.get(row_market, 0) + 1
                    continue
            marker = (
                str(row.get("game_id")),
                row_market,
                str(row.get("period")),
                str(row.get("selection")),
                _line_marker(row.get("line")),
            )
            key = (str(row.get("game_id")), row_market)
            best = favoured.get(key)
            if best is None or value > best[0]:
                favoured[key] = (value, price, outcome, marker)
                probabilities[key] = (float(probability), _book_probability(row))
        for key, (value, price, outcome, marker) in favoured.items():
            # Postponed fixtures get forecast and frozen again the next day and
            # settle against the same final. Keep the earliest receipt only, so
            # one intended bet cannot weight the ROI band twice.
            if marker in seen:
                continue
            seen.add(marker)
            model_probability, book_probability = probabilities.get(key, (None, None))
            rows.append(
                SettledPick(
                    date,
                    str(key[1]),
                    price,
                    outcome,
                    model_probability,
                    book_probability,
                    str(key[0]),
                )
            )
    return rows


def settled_pick_history(
    localdata: Path,
    league: League,
    *,
    max_claimed_edge: Optional[float] = MAX_CLAIMED_EDGE,
    market: Optional[str] = None,
    clean_only: bool = True,
) -> List[Tuple[str, float, str]]:
    """``(result_day, price, outcome)`` for every settled model-favoured pick.

    Lane-wide by default; pass ``market`` to restrict the band to one market.
    ``clean_only`` keeps only picks the gates would have acted on — see
    :func:`_settled_pick_rows`.
    """
    return [
        (date, price, outcome)
        for date, _market, price, outcome, _prob, _book, _game in _settled_pick_rows(
            localdata,
            league,
            max_claimed_edge=max_claimed_edge,
            market=market,
            clean_only=clean_only,
        )
    ]


def shadow_pick_history_by_market(
    localdata: Path,
    league: League,
    *,
    as_of_day: str,
    window_days: int = SHADOW_WINDOW_DAYS,
    max_claimed_edge: Optional[float] = MAX_CLAIMED_EDGE,
) -> Dict[str, List[Tuple[str, float, str]]]:
    """The record the lane would have had: its REFUSED picks, inside a window.

    A lane that is refused keeps publishing its pool every day; those picks are
    graded like any other. This reads that record and nothing else, which makes
    it the exact question a shut lane should answer — "would I have won?" —
    without touching the clean band the gate decides on.
    """
    cutoff = (
        parse_utc(f"{as_of_day}T00:00:00Z") - timedelta(days=int(window_days))
    ).date().isoformat()
    grouped: Dict[str, List[Tuple[str, float, str]]] = {}
    for date, market, price, outcome, _prob, _book, _game in _settled_pick_rows(
        localdata,
        league,
        max_claimed_edge=max_claimed_edge,
        clean_only=False,
        refused_only=True,
    ):
        if date < cutoff or date >= as_of_day:
            continue
        grouped.setdefault(market, []).append((date, price, outcome))
    return grouped


def shadow_unlock(
    band: Dict[str, Any],
    shadow_rows: Sequence[Tuple[str, float, str]],
    *,
    as_of_day: str,
    min_samples: int = MIN_ROI_SAMPLES,
    window_days: int = SHADOW_WINDOW_DAYS,
) -> Optional[Dict[str, Any]]:
    """Open a refused band on its shadow record, or return None.

    The band says the lane's STAKED record is negative. This asks the other
    question: the picks it wanted and the gate refused — did they win? If that
    record clears the same dual floor over the window, the lane gets a flagged
    provisional admission and goes back to staking, which is how the clean band
    ever gets new evidence.

    Deliberately not time-based. A clock opens a lane for the crime of being old;
    this opens it for winning, and keeps it shut for losing. A lane that wanted
    to bet 75 spread picks across four days and lost 9.3u on them is not unlucky,
    it is wrong, and no amount of waiting changes that.
    """
    if band.get("status") != "non_positive":
        return None
    if len(shadow_rows) < min_samples:
        return None
    shadow = roi_band(shadow_rows, as_of_day=as_of_day, min_samples=min_samples)
    if shadow.get("status") != "positive":
        return None
    unlocked = dict(band)
    unlocked.update(
        {
            "status": "shadow_unlocked",
            "shadow_n": shadow["n"],
            "shadow_roi": shadow["roi"],
            "shadow_unshrunk_profit": shadow["unshrunk_profit"],
            "shadow_days": len({row[0] for row in shadow_rows}),
            "shadow_window_days": window_days,
        }
    )
    return unlocked


def settled_pick_history_by_market(
    localdata: Path,
    league: League,
    *,
    max_claimed_edge: Optional[float] = MAX_CLAIMED_EDGE,
    clean_only: bool = True,
    suppressed: Optional[Dict[str, int]] = None,
) -> Dict[str, List[Tuple[str, float, str]]]:
    """Per-market ``(result_day, price, outcome)`` bands for one lane.

    A lane's markets do not share an edge: an uncalibrated ``total`` book can
    bleed while the calibrated ``moneyline`` market makes money, and pooling
    them into one ROI band lets the losing market veto the profitable one.
    """
    grouped: Dict[str, List[Tuple[str, float, str]]] = {}
    for date, market, price, outcome, _prob, _book, _game in _settled_pick_rows(
        localdata,
        league,
        max_claimed_edge=max_claimed_edge,
        clean_only=clean_only,
        suppressed=suppressed,
    ):
        grouped.setdefault(market, []).append((date, price, outcome))
    return grouped


# ---------------------------------------------------------------------------
# Human-readable card and rolling performance rendering
# ---------------------------------------------------------------------------

#: Nominal paper bank every rolling ledger starts from. A position stakes one
#: unit of it; nothing here refills, compounds, or touches real money.
PAPER_BANK_UNITS = 100.0

_GRADE_BADGES = {
    "win": ("✅", "WIN"),
    "loss": ("❌", "LOSS"),
    "push": ("➖", "PUSH"),
    "pending": ("⏳", "PENDING"),
    "void": ("⚪", "VOID"),
}


def _grade_badge(status: Any) -> str:
    """Text marker for a grade, so a card never says "settled" ambiguously."""
    normalized = str(status or "unknown").lower()
    icon, label = _GRADE_BADGES.get(normalized, ("❔", normalized.upper()))
    return f"{icon} {label}"


def _grade_count_summary(counts: Dict[str, int], suffixes: Dict[str, str]) -> str:
    """``winner`` counts in stable grade order, e.g. ``✅ WIN 2W / ❌ LOSS 1L``."""
    normalized: Dict[str, int] = {}
    for status, count in counts.items():
        normalized[str(status or "unknown").lower()] = normalized.get(
            str(status or "unknown").lower(), 0
        ) + int(count)
    order = ["win", "loss", "push", "pending", "void"]
    order.extend(sorted(status for status in normalized if status not in order))
    parts = [
        f"{_grade_badge(status)} {normalized[status]}{suffixes.get(status, '')}"
        for status in order
        if normalized.get(status, 0) > 0
    ]
    return " / ".join(parts)


def pick_line(line: Any, market: str, selection: str) -> Optional[float]:
    """The handicap as the picked side actually carries it.

    A stored spread line is home-oriented: :func:`resolve_outcome` grades
    ``home + line - away``, and :func:`bullion.espn._spread_line` builds it that
    way (home's number, or the away number negated). So ``-7.5`` on a game with a
    home favourite is the *home* handicap, and the away side of it is ``+7.5``.

    Printing the stored line beside the away side reads as the opposite bet. On
    2026-12-19 the card showed ``SPREAD -7.5 AWAY`` for Miami vs Texas Tech, a
    pick that needed Texas Tech to lose by seven or fewer; anyone checking the
    score read it as a loss, because as printed it says the away team must win by
    eight. The grade was right; only the number beside the pick was wrong.
    """
    if line is None or isinstance(line, bool) or not isinstance(line, (int, float)):
        return None
    if market in {"spread", "asian_handicap"} and str(selection) == "away":
        # ``-0.0`` prints as "-0": a pick'em line is level for both sides.
        return 0.0 if float(line) == 0.0 else -float(line)
    if market in {"spread", "asian_handicap", "total"}:
        return float(line)
    return None


def _selection_label(row: Dict[str, Any]) -> str:
    market = str(row.get("market") or "?").replace("_", " ").upper()
    raw_selection = str(row.get("selection") or "")
    selection = (raw_selection or "?").upper()
    line = pick_line(row.get("line"), str(row.get("market") or ""), raw_selection)
    line_text = "" if line is None else f" {line:+g}"
    return f"{market}{line_text} -> {selection}"


def _sast(value: Any) -> str:
    return "unknown" if value is None else format_sast(value)


def _pct_label(value: Any) -> str:
    return "n/a" if value is None else f"{float(value) * 100:g}%"


def _leg_range_label(policy: Dict[str, Any]) -> str:
    """``2-3`` for an Option-1 range, ``2`` for a pinned legacy leg count."""
    min_legs = policy.get("min_legs")
    max_legs = policy.get("max_legs")
    if min_legs is not None and max_legs is not None:
        if int(min_legs) == int(max_legs):
            return str(int(min_legs))
        return f"{int(min_legs)}-{int(max_legs)}"
    requested = policy.get("requested_legs")
    return "n/a" if requested is None else str(int(requested))


def _edge_audit_tag(leg: Dict[str, Any], threshold: Optional[float]) -> str:
    """``[EDGE>15% AUDIT]`` on a leg whose claimed edge is above the flag line.

    The tag is informational: the leg trades. It exists so a +22% claim is
    visibly different from a +2% one on the same card, without pretending the
    model has been validated at that edge.
    """
    flagged = leg.get("edge_implausible")
    if flagged is None:
        flagged = (leg.get("eligibility") or {}).get("edge_implausible")
    if not flagged:
        return ""
    if threshold is None:
        # A receipt frozen before the key existed was published under the old
        # 15% line; printing today's 10% on it would relabel frozen evidence.
        threshold = LEGACY_EDGE_FLAG_THRESHOLD
    return f" [EDGE>{float(threshold) * 100:g}% AUDIT]"


def _clock(value: Any) -> str:
    parts = _sast(value).split()
    return parts[2] if len(parts) >= 4 else _sast(value)


def _leg_score(leg: Dict[str, Any], games_by_id: Optional[Dict[str, Any]]) -> str:
    """`` · FINAL 24-17`` once the fixture has an official result."""
    if not games_by_id:
        return ""
    game = games_by_id.get(str(leg.get("game_id")))
    actual = getattr(game, "actual", None)
    if game is None or actual is None or not getattr(game, "final", False):
        return ""
    return f" · FINAL {actual.home_score:g}-{actual.away_score:g}"


def _position_stake(position: Dict[str, Any]) -> float:
    """The units a position actually risked - ``0.0`` for a publication.

    A missing or unusable ``stake_units`` is a legacy flat receipt: one paper
    unit. An explicit ``0.0`` is a publication, which was graded but moved no
    money. ``or 1.0`` cannot tell those apart, because zero is falsy; that is how
    nhl's zero-stake loss on 2026-12-14 booked a phantom -1.00, and how a
    zero-stake win would have credited a unit of profit that was never at risk -
    including inside the record the lane-profit override reads.
    """
    stake = position.get("stake_units")
    return float(stake) if isinstance(stake, (int, float)) and not isinstance(stake, bool) else 1.0


def _bank_totals(report: Dict[str, Any]) -> Tuple[float, float, float]:
    """``(bank, free, reserved)`` from the report's own graded history."""
    settled = 0.0
    reserved = 0.0
    for day in report.get("history") or []:
        for position in day.get("positions") or []:
            profit = position.get("profit_units")
            if profit is None:
                reserved += _position_stake(position)
            else:
                settled += float(profit)
    bank = PAPER_BANK_UNITS + settled
    return bank, bank - reserved, reserved


def _position_label(position: Dict[str, Any], indexes: Dict[str, int]) -> str:
    ticket_type = "single" if position.get("ticket_type") == "single" else "acca"
    indexes[ticket_type] = indexes.get(ticket_type, 0) + 1
    if ticket_type == "single":
        return f"PAPER SINGLE #{indexes[ticket_type]}"
    leg_count = int(position.get("leg_count") or len(position.get("legs") or []))
    return f"PAPER {leg_count}-LEG ACCA #{indexes[ticket_type]}"


def _books(position: Dict[str, Any]) -> str:
    return ", ".join(position.get("bookmakers") or []) or "multiple/no book"


def _basis_gap_line(receipt: Dict[str, Any]) -> Optional[str]:
    """Say when the deciding tick was later than the planned cutoff.

    ``decision_cutoff`` is a floor, not a timestamp: the freeze happens on the
    first tick at or after it, using *that* tick's board. With a 15-minute cron
    the gap is 15 minutes; with an hour's gap in the schedule (nba's 18:00Z
    cutoff, whose next tick is 19:15Z) the frozen prices are 75 minutes newer
    than the cutoff the receipt records. Nothing on the card said so, and a
    reader would take ``planned_cutoff_utc`` for the basis of the decision.
    """
    planned = (receipt.get("ticket_decision") or {}).get("planned_cutoff_utc")
    if not planned:
        return None
    stamps: List[str] = []
    for leg in _positions(receipt):
        for row in leg.get("legs") or []:
            stamp = (row.get("price_evidence") or {}).get("observed_utc")
            if isinstance(stamp, str) and stamp:
                stamps.append(stamp)
    if not stamps:
        fallback = receipt.get("captured_at")
        if isinstance(fallback, str) and fallback:
            stamps.append(fallback)
    if not stamps:
        return None
    basis = max(stamps)
    try:
        gap_minutes = int(
            (parse_utc(basis) - parse_utc(planned)).total_seconds() // 60
        )
    except (TypeError, ValueError):
        return None
    if gap_minutes < 1:
        return None
    return (
        f"decision basis {_clock(basis)} from quotes observed then · "
        f"planned cutoff {_clock(planned)} (+{gap_minutes} min later)"
    )


def _book_gate_text(policy: Dict[str, Any]) -> str:
    """The book-benchmark gate as the frozen policy states it, or ``""``.

    The card lists the gates a ticket had to clear. Until this line existed the
    book gate was the one gate that never appeared: a reader of a cold-start
    ticket saw ``calibrated n>=30`` and nothing that said the model-vs-book
    comparison — a separate floor — had never been evaluated.
    """
    floor = policy.get("min_book_brier_games")
    if not isinstance(floor, int) or isinstance(floor, bool) or floor <= 0:
        return ""
    text = f"book n>={floor}"
    if policy.get("require_model_beats_book_brier"):
        # Name what the gate DOES. ``require_model_beats_book_brier`` reads as
        # "the model must have beaten the book", but the predicate is
        # ``beats_book is False and n_book_games >= floor``: an unmeasured
        # comparison admits, a measured trail blocks. "must beat book" claimed
        # a requirement the gate does not impose.
        text += " (blocks only on a measured trail)"
    return text


def _book_verdict_line(leg: Dict[str, Any], policy: Dict[str, Any]) -> Optional[str]:
    """Per-leg book-benchmark state, including ``UNMEASURED``.

    ``beats_book`` is ``None`` whenever fewer than ``min_book_brier_games``
    paired model-vs-book settlements exist, and the gate then admits the leg
    without the comparison ever running. Printing that state is the disclosure:
    an unmeasured admission must not read like a measured one. Old receipts
    that carry neither field render nothing rather than guessing.
    """
    calibration = leg.get("calibration") or {}
    eligibility = leg.get("eligibility") or {}
    beats = eligibility.get("beats_book")
    if beats is None:
        beats = calibration.get("beats_book")
    n_book = calibration.get("n_book_games")
    floor = policy.get("min_book_brier_games")
    delta = eligibility.get("brier_delta_vs_book")
    if delta is None:
        delta = calibration.get("brier_delta_vs_book")
    paired = isinstance(n_book, int) and not isinstance(n_book, bool)
    floored = isinstance(floor, int) and not isinstance(floor, bool)
    if beats is None and not paired:
        return None
    if beats is True or beats is False:
        verdict = "beaten" if beats is True else "trails"
        over = f"over {n_book:g} paired games" if paired else "over paired games"
        try:
            verdict = f"book: {verdict} ({float(delta):+.4f} {over})"
        except (TypeError, ValueError):
            verdict = f"book: {verdict} ({over})"
    elif paired and floored and n_book < floor:
        verdict = f"book: UNMEASURED ({n_book} of {floor} paired games)"
    elif paired:
        verdict = f"book: no verdict ({n_book} paired games)"
    else:
        verdict = "book: UNMEASURED (no paired games)"
    parts = [verdict]
    if eligibility.get("cold_start_admitted"):
        parts.append("cold-start admission")
    if eligibility.get("prior_roi_cold_start_provisional"):
        parts.append("ROI cold start (0 settled rows)")
    return " · ".join(parts)


def render_card(
    receipt: Dict[str, Any],
    *,
    games_by_id: Optional[Dict[str, Any]] = None,
    performance: Optional[Dict[str, Any]] = None,
) -> str:
    """The mutable human card for one frozen day.

    The receipt is immutable evidence, so this view is re-rendered after every
    grading pass: a leg that has since been graded shows its live status and
    official score instead of the ``PENDING`` it was frozen with.
    """
    positions = _positions(receipt)
    acca_count = sum(position.get("ticket_type") == "acca" for position in positions)
    single_count = len(positions) - acca_count
    labels: List[str] = []
    if acca_count:
        labels.append(f"{acca_count} paper acca" + ("" if acca_count == 1 else "s"))
    if single_count:
        labels.append(f"{single_count} paper single" + ("" if single_count == 1 else "s"))
    lines = [
        f"BULLION PAPER TICKETS — {receipt.get('league')} {receipt.get('date')}",
        "=" * 72,
    ]
    if performance is not None:
        bank, free, reserved = _bank_totals(performance)
        lines.append(
            f"CURRENT PAPER BANK (all dates): {bank:.3f} units · "
            f"free {free:.3f} / reserved {reserved:.3f}"
        )
    decision = receipt.get("ticket_decision") or {}
    no_bet_day = not positions and str(receipt.get("schema_version")) == NO_BET_SCHEMA
    if no_bet_day:
        priced = decision.get("candidate_count")
        eligible = decision.get("eligible_count")
        counts = (
            f"pool {priced} priced · {eligible} eligible · "
            if isinstance(priced, int) and isinstance(eligible, int)
            else ""
        )
        reason = str(receipt.get("reason") or "")
        header = (
            f"no paper bet · {counts}day frozen · times in SAST"
            + (f"\nreason: {reason}" if reason else "")
        )
    else:
        header = f"{', '.join(labels) or '0 paper positions'} · 1 ticket publication · times in SAST"
    # Staking disclosure — mirrors live allocation (read before policy var)
    _pol = receipt.get("selection_policy") or {}
    _pol_stake = _pol.get("stake_mode") or receipt.get("stake_mode") or "flat"
    _pol_frac = _pol.get("stake_frac") or receipt.get("stake_frac") or 1.0
    _pol_slots = _pol.get("limit") or len(receipt.get("positions") or []) or 1
    if _pol_stake == "flat":
        stake_line = "PAPER ONLY — flat one unit per position; no automatic betting writes."
    elif _pol_stake == "daily_pct":
        stake_line = (
            f"PAPER ONLY — {float(_pol_frac)*100:g}% of settled bank per day, divided equally over "
            f"{int(_pol_slots)} slots; a slot the dial refuses stays unspent; "
            "no automatic betting writes."
        )
    elif _pol_stake == "per_acca_pct":
        stake_line = f"PAPER ONLY — {float(_pol_frac)*100:g}% of bank per position (capped 0.95 bank); no automatic betting writes."
    elif _pol_stake == "kelly":
        _kf = _pol.get("kelly_frac", receipt.get("kelly_frac", 0.25))
        stake_line = f"PAPER ONLY — fractional Kelly (kelly_frac {float(_kf):g}) capped {float(_pol_frac)*100:g}% of bank/day; no automatic betting writes."
    else:
        stake_line = f"PAPER ONLY — staking {_pol_stake} {float(_pol_frac):g}; no automatic betting writes."
    lines.extend(
        [
            header,
            stake_line,
            "Frozen tickets retain their original decision basis; empty scans do not cancel them.",
            "",
        ]
    )
    if not positions:
        lines.extend(["NO PAPER BET — no single or multi-leg paper ticket at publication.", ""])
    indexes: Dict[str, int] = {}
    policy = receipt.get("selection_policy") or {}
    unmeasured_legs = 0
    for position in positions:
        status = str(position.get("grade_status") or "pending")
        profit = position.get("profit_units")
        settlement = f" · net {float(profit):+.3f}u" if status != "pending" and profit is not None else ""
        lines.append(
            f"[{_position_label(position, indexes)}] "
            f"@{float(position['combined_decimal_odds']):.3f} — "
            f"{_position_stake(position):.6f} paper units — {_books(position)} "
            f"· {_grade_badge(status)}{settlement}"
        )
        lines.append(
            f"   Published {_sast(receipt.get('frozen_at'))} · "
            f"joint p={float(position['estimated_joint_win_probability']):.1%}"
        )
        for leg in position.get("legs") or []:
            price = row_price(leg)
            probability = leg.get("calibrated_probability")
            book = (leg.get("book") or {}).get("book")
            price_text = "@n/a" if price is None else f"@{price:.3f}"
            detail = (
                (f"· p={float(probability):.1%} " if probability is not None else "")
                + (f"· {book} " if book else "")
                + f"· {_grade_badge(leg.get('grade_status') or 'pending')}"
                + _leg_score(leg, games_by_id)
                + _edge_audit_tag(
                    leg,
                    ((receipt.get("selection_policy") or {}).get("edge_flag_threshold")),
                )
            )
            lines.append(
                f"   {leg.get('home')} vs {leg.get('away')} · "
                f"TIP-OFF {_sast(leg.get('scheduled_utc'))}"
            )
            lines.append(f"      {_selection_label(leg)} {price_text} {detail}")
            book_line = _book_verdict_line(leg, policy)
            if book_line:
                lines.append(f"      {book_line}")
                if book_line.startswith("book: UNMEASURED"):
                    unmeasured_legs += 1
        lines.append("")
    leg_range = _leg_range_label(policy)
    ranking = (
        f"{policy.get('ranking_metric')} · "
        f"edge cap {_pct_label(policy.get('max_claimed_edge'))} · "
        f"audit >{_pct_label(policy.get('edge_flag_threshold'))}"
        if policy.get("ranking_metric")
        else ""
    )
    book_gate = _book_gate_text(policy)
    gates_line = (
        "gates: named-book pre-tip only · calibrated n>="
        f"{policy.get('min_samples', DEFAULT_MIN_SAMPLES)} · "
        f"brier<={policy.get('brier_cap') or DEFAULT_BRIER_CAP_2WAY} · "
        + (f"{book_gate} · " if book_gate else "")
        + f"legs {policy.get('min_leg_odds')}-{policy.get('max_leg_odds')} · "
        f"accas {leg_range} · limit {policy.get('limit')}"
    )
    pol_stake2 = policy.get("stake_mode") or receipt.get("stake_mode") or "flat"
    pol_frac2 = policy.get("stake_frac") or receipt.get("stake_frac")
    stake_text = pol_stake2 if pol_stake2 == "flat" else f"{pol_stake2} {float(pol_frac2)*100:g}%" if pol_frac2 is not None else pol_stake2
    lines.extend(
        [
            f"DECISION FROZEN AT {_clock(receipt.get('frozen_at'))}",
            gates_line + (f"\nranking: {ranking} · staking {stake_text}" if ranking else f"staking {stake_text}"),
        ]
    )
    gap_line = _basis_gap_line(receipt)
    if gap_line:
        lines.append(gap_line)
    if unmeasured_legs:
        total_legs = sum(len(position.get("legs") or []) for position in positions)
        lines.append(
            f"book benchmark UNMEASURED on {unmeasured_legs} of {total_legs} leg(s): "
            "the book gate could not be evaluated, so admission rested on "
            "calibration, price, and cold-start rules alone."
        )
    lines.extend(
        [
            "Selections, prices, and stakes stay frozen; displayed grades refresh "
            "when reconciled results arrive.",
            "No profit, edge, or readiness claim is made from an unsettled paper card.",
            "Paper only. No real-money stakes or automatic promotion.",
            "",
        ]
    )
    return "\n".join(lines)


def _selected_leg_brier(report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Model-vs-book Brier over the legs this card actually BOUGHT.

    The calibration gate measures the model on everything it priced; this line
    measures it on the tickets a reader could have held, which is the only
    sample the paper ledger is allowed to speak for. Pushes and voids are
    dropped (a push is a refund, not a forecast), a wager frozen on two
    consecutive days is counted once, and only legs whose snapshot lets us
    devig the book's own price are paired — a one-sided quote has no fair price
    to compare against. Returns ``None`` when nothing can be paired.

    Population warning (D4/D7): this is a BOUGHT-LEGS population - a third
    Brier number, neither the cap input nor the paired verdict. It sits beside
    per-segment numbers with different populations; the calibration block's
    population labels and the README's "Which Brier is authoritative" section
    are the authority on which one answers what.
    """
    seen: set[Tuple[Any, ...]] = set()
    model_pairs: List[Tuple[float, int]] = []
    book_pairs: List[Tuple[float, int]] = []
    # Paired Brier on bought legs pools markets, and a fixture contributes one
    # pair per market it was priced in. The count of distinct fixtures is the
    # denominator any honest interval has to be taken over, so it ships beside
    # the delta instead of being inferred from it.
    paired_games: set[str] = set()
    # The same pairing, kept per market. A lane is not one model: it prices
    # totals, spreads and moneylines with different fits, and the 2026-12
    # receipts show the split is the whole story (totals beat the closing line
    # at n=41 while spreads and moneylines cannot be told apart from it). A
    # lane-level delta averages that away and hides which market to fix.
    market_model: Dict[str, List[Tuple[float, int]]] = {}
    market_book: Dict[str, List[Tuple[float, int]]] = {}
    for day in report.get("history") or []:
        for position in day.get("positions") or []:
            for leg in position.get("legs") or []:
                outcome = leg.get("outcome")
                if outcome not in {"win", "loss"}:
                    continue
                marker = _wager_key(leg)
                if marker in seen:
                    continue
                seen.add(marker)
                probability = leg.get("calibrated_probability")
                if not isinstance(probability, (int, float)) or isinstance(probability, bool):
                    probability = leg.get("raw_probability")
                if not isinstance(probability, (int, float)) or isinstance(probability, bool):
                    continue
                book = leg.get("book") or {}
                book_probability = devig_probability(
                    book.get("side_prices") or {},
                    str(leg.get("selection")),
                    book.get("selected_decimal_price"),
                    # A frozen leg whose quote was compacted to one side still
                    # has a real price; its implied probability is the only
                    # evidence there is, so the ledger keeps it rather than
                    # hiding a settled leg.
                    allow_single_side_fallback=True,
                )
                if book_probability is None:
                    continue
                result = 1 if outcome == "win" else 0
                model_pairs.append((float(probability), result))
                book_pairs.append((book_probability, result))
                paired_games.add(str(leg.get("game_id") or ""))
                market = str(leg.get("market") or "unknown")
                market_model.setdefault(market, []).append((float(probability), result))
                market_book.setdefault(market, []).append((book_probability, result))
    if not model_pairs:
        return None
    model = brier_score(model_pairs)
    bench = brier_score(book_pairs)
    if model is None or bench is None:
        return None
    by_market: Dict[str, Dict[str, Any]] = {}
    for market in sorted(market_model):
        market_value = brier_score(market_model[market])
        market_bench = brier_score(market_book[market])
        if market_value is None or market_bench is None:
            continue
        by_market[market] = {
            "n": len(market_model[market]),
            "model_brier": round(market_value, 6),
            "book_brier": round(market_bench, 6),
            "delta": round(market_value - market_bench, 6),
        }
    return {
        "selected_leg_n": len(model_pairs),
        "selected_leg_games": len(paired_games),
        "selected_leg_model_brier": round(model, 6),
        "selected_leg_book_brier": round(bench, 6),
        "selected_leg_brier_delta": round(model - bench, 6),
        "selected_leg_brier_by_market": by_market,
    }


def _book_brier_line(report: Dict[str, Any]) -> str:
    """The one-line ``Brier x vs book y (±z)`` verdict, or nothing."""
    model = report.get("selected_leg_model_brier")
    bench = report.get("selected_leg_book_brier")
    delta = report.get("selected_leg_brier_delta")
    if model is None or bench is None or delta is None:
        return "BRIER    n/a (no settled leg with a usable book price yet)"
    # Signed on purpose: negative means the model BEAT the book (lower Brier),
    # positive means it trailed it. ``abs()`` here made the two look identical.
    return (
        f"BRIER    Brier {float(model):.4f} vs book {float(bench):.4f} "
        f"({float(delta):+.4f}) over "
        f"{int(report.get('selected_leg_n') or 0)} settled legs"
    )


def render_performance(
    report: Dict[str, Any], *, games_by_id: Optional[Dict[str, Any]] = None
) -> str:
    """The rolling paper ledger, in the same shape as the ticket card.

    Every figure is reconstructed from ``report['history']`` — the JSON stays
    the single source of truth, and this view never invents a number the
    receipt cannot back.

    Day-level only: per-position and per-leg detail, including final scores,
    lives on the dated card (``auto_tickets_YYYY-MM-DD.txt``). Printing the last
    few settled days again here duplicated that card inside the ledger and made
    the two disagree as soon as one was re-rendered and the other was not.
    ``games_by_id`` is still accepted because the writer renders both views from
    one signature; the ledger itself no longer needs the score lookup.
    """
    history = list(report.get("history") or [])
    bank, free, reserved = _bank_totals(report)
    settled_positions = [
        position
        for day in history
        for position in day.get("positions") or []
        if position.get("profit_units") is not None
    ]
    pending_positions = [
        position
        for day in history
        for position in day.get("positions") or []
        if position.get("profit_units") is None
    ]
    lines = [
        f"BULLION AUTO-TICKETS (ROLLING) — {report.get('league')} paper performance",
        "=" * 72,
        f"BANK     {bank:.3f} units   x{bank / PAPER_BANK_UNITS:.3f} of the "
        f"{PAPER_BANK_UNITS:.0f}-unit base",
        f"CAPITAL  {free:.3f} free / {reserved:.3f} reserved paper units",
    ]
    record = _grade_count_summary(
        {
            "win": int(report.get("wins") or 0),
            "loss": int(report.get("losses") or 0),
            "push": int(report.get("pushes") or 0),
        },
        suffixes={"win": "W", "loss": "L", "push": "P"},
    )
    hit_rate = report.get("hit_rate")
    roi = report.get("roi")
    roi_text = "n/a" if roi is None else f"{float(roi):+.1%}"
    if record:
        hit_text = "" if hit_rate is None else f" ({float(hit_rate):.1%} hit)"
        lines.append(f"RECORD   {record}{hit_text} · ROI {roi_text} · stakes only")
    elif settled_positions:
        lines.append(f"RECORD   no win/loss decisions yet · ROI {roi_text}")
    else:
        lines.append("RECORD   no settled paper positions yet")
    awaiting_legs = sum(
        1
        for position in pending_positions
        for leg in position.get("legs") or []
        if leg.get("outcome") is None
    )
    settled_legs = sum(
        1
        for position in settled_positions
        for leg in position.get("legs") or []
        if leg.get("outcome") in {"win", "loss", "push"}
    )
    lines.extend(
        [
            f"OPEN     {len(pending_positions)} held paper positions · "
            f"{awaiting_legs} awaiting legs in open tickets",
            f"LEGS     {settled_legs} settled legs across "
            f"{len(settled_positions)} settled positions",
        ]
    )
    published = int(report.get("published_positions") or 0)
    if published:
        lines.append(
            f"PAPER    {published} position(s) graded with no stake - counted in "
            f"LEGS and BRIER, never in RECORD, BANK or ROI"
        )
    # Exactly ONE summary line: the leg-level grade rows this used to print were
    # the dated card's job, and duplicating them here made the two disagree.
    if report.get("selected_leg_book_brier") is not None:
        lines.append(_book_brier_line(report))
    if report.get("low_sample_flag"):
        lines.append(
            "SAMPLE   " + str(report.get("low_sample_note") or "[LOW SAMPLE: n < 30]")
        )
    lines.extend(["", f"BET-DAYS, oldest first ({len(history)})"])
    running = PAPER_BANK_UNITS
    for day in history:
        positions = day.get("positions") or []
        settled = [p for p in positions if p.get("profit_units") is not None]
        pending = [p for p in positions if p.get("profit_units") is None]
        staked = sum(_position_stake(position) for position in settled)
        net = sum(float(position["profit_units"]) for position in settled)
        running += net
        wins = sum(position.get("grade_status") == "win" for position in settled)
        losses = sum(position.get("grade_status") == "loss" for position in settled)
        record_text = f"{wins}W-{losses}L" if settled else "—"
        returned_text = f"{staked + net:.3f}" if settled else "—"
        net_text = f"{net:+.3f}" if settled else "—"
        lines.append(
            f"  {day.get('date')}  {record_text:<6} staked {staked:.3f}  "
            f"returned {returned_text:<9} net {net_text:<8} "
            f"pending {sum(_position_stake(p) for p in pending):.3f}  "
            f"bank* {running:.3f}"
        )
    lines.extend(["", "HELD (not yet settled; stake counted as committed)"])
    if not pending_positions:
        lines.append("  None.")
    else:
        indexes: Dict[str, int] = {}
        for day in history:
            for position in day.get("positions") or []:
                if position.get("profit_units") is not None:
                    continue
                lines.append(
                    f"  {day.get('date')} {_position_label(position, indexes)} "
                    f"@{float(position['combined_decimal_odds']):.3f} "
                    f"stake {_position_stake(position):.3f} · receipt {day.get('decision_id')}"
                )
                for leg in position.get("legs") or []:
                    price = row_price(leg)
                    book = (leg.get("book") or {}).get("book") or "no matched book"
                    lines.append(
                        f"      {leg.get('home')} vs {leg.get('away')} · "
                        f"TIP-OFF {_sast(leg.get('scheduled_utc'))} · "
                        f"{_selection_label(leg)} "
                        f"{'@n/a' if price is None else f'@{price:.3f}'} · {book} · "
                        f"{_grade_badge(leg.get('grade_status') or 'pending')}"
                    )
    lines.extend(
        [
            "",
            "NOTES",
            "  bank* is reconstructed from latest known results by ticket date; pending is held at cost.",
            "  This is not a settlement-time equity curve or certified betting ROI.",
            "  A known losing leg settles its paper position as a loss even if other legs remain unresolved.",
            "  Receipts are immutable: this ledger re-derives from them, it never rewrites them.",
            "  Paper only. No real-money stakes or automatic promotion.",
            "",
        ]
    )
    return "\n".join(lines)
